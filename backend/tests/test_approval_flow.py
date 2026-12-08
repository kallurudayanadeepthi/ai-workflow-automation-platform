"""Pause / resume tests for the approval gate (Milestone 7, Part B).

The engine runs with LangGraph's in-memory checkpointer here; the same
flow against PostgreSQL (including a restart while paused) is tested in
Part C.
"""

import asyncio
import copy

import httpx
import pytest
from pydantic import BaseModel, ValidationError

from app.engine.graph import ResumeError, WorkflowEngine
from app.engine.models import ApprovalDecision
from app.main import app
from app.mock_enterprise.data_store import get_store, reset_store
from app.planning.examples import PAYROLL_COMPARISON_PLAN, REFUND_PLAN, SUPPORT_REPLACEMENT_PLAN
from app.planning.validator import validate_plan
from app.registry.base import ToolContext, tool
from app.registry.registry import ToolRegistry

pytestmark = pytest.mark.anyio


def in_process_http() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


@pytest.fixture
def engine(registry):
    reset_store()
    return WorkflowEngine(registry, in_process_http, retry_base_delay=0)


async def start(engine, plan=REFUND_PLAN, role="support_agent"):
    result = validate_plan(plan, registry=engine.registry, role=role)
    assert result.valid, result.errors
    return await engine.start(result.plan)


def approve(step_id="s5", by="supervisor.vikram", comment="Photos confirm the damage"):
    return ApprovalDecision(step_id=step_id, decision="approved", decided_by=by, comment=comment)


def reject(step_id="s5", by="supervisor.vikram", comment="Damage not visible in the photos"):
    return ApprovalDecision(step_id=step_id, decision="rejected", decided_by=by, comment=comment)


def steps(run):
    return {s.step_id: s for s in run.steps}


def event_types(run, tool_name=None):
    return [e.type for e in run.events if tool_name is None or e.tool == tool_name]


# --- pausing ------------------------------------------------------------------------------


async def test_eligible_refund_pauses_for_approval(engine):
    run = await start(engine)
    s = steps(run)
    assert run.status == "awaiting_approval"
    assert s["s5"].status == "awaiting_approval"
    assert get_store().refunds == {}

    request = s["s5"].approval_request
    proposal = request.inputs["proposal"]
    assert request.run_id == run.run_id and request.tool == "issue_refund"
    assert request.risk_level == "high" and "high-risk" in request.reason
    # Everything the reviewer needs is in the request.
    assert proposal["order_id"] == "ORD-1001"
    assert proposal["product_name"] == "Nimbus Pro 14 Laptop"
    assert proposal["reason"] == "damaged_on_arrival"
    assert proposal["amount_paid"] == proposal["refund_amount"] == "72000.00"
    assert proposal["eligible"] is True and "full refund" in proposal["explanation"]
    assert event_types(run, "issue_refund") == ["approval_requested"]


async def test_paused_run_is_waiting_in_its_checkpoint(engine):
    run = await start(engine)
    pending = await engine.pending_approval(run.run_id)
    assert pending is not None and pending.step_id == "s5"
    assert pending == steps(run)["s5"].approval_request


# --- approving ------------------------------------------------------------------------------


async def test_approval_resumes_the_same_run_and_refunds_once(engine):
    paused = await start(engine)
    done = await engine.resume(paused.run_id, approve())
    s = steps(done)

    assert done.run_id == paused.run_id
    assert done.status == "completed"
    assert s["s5"].status == "succeeded" and s["s5"].attempts == 1
    assert s["s5"].approval.decided_by == "supervisor.vikram"
    assert s["s6"].status == "succeeded"
    assert s["s5"].output["refund_id"] in s["s6"].output["message"]

    refunds = list(get_store().refunds.values())
    assert len(refunds) == 1 and str(refunds[0].amount) == "72000.00"
    assert refunds[0].idempotency_key == f"{paused.run_id}:s5"
    assert event_types(done, "issue_refund") == [
        "approval_requested", "approval_granted", "step_started", "step_succeeded",
    ]


async def test_resume_does_not_rerun_finished_steps(engine):
    paused = await start(engine)
    done = await engine.resume(paused.run_id, approve())
    # s1 to s4 started exactly once, before the pause; their results are unchanged.
    for sid in ("s1", "s2", "s3", "s4"):
        assert [e.type for e in done.events if e.step_id == sid] == ["step_started", "step_succeeded"]
        assert steps(done)[sid].output == steps(paused)[sid].output


async def test_approved_proposal_is_exactly_what_was_paid(engine):
    paused = await start(engine)
    done = await engine.resume(paused.run_id, approve())
    proposal = steps(paused)["s5"].approval_request.inputs["proposal"]
    assert steps(done)["s5"].resolved_inputs["proposal"] == proposal


# --- rejecting and expiring -------------------------------------------------------------------


async def test_rejection_never_refunds(engine):
    paused = await start(engine)
    done = await engine.resume(paused.run_id, reject())
    s = steps(done)

    assert done.status == "rejected"
    assert s["s5"].status == "rejected"
    assert s["s5"].approval.comment == "Damage not visible in the photos"
    assert "Rejected by supervisor.vikram" in s["s5"].skip_reason
    assert s["s6"].status == "skipped" and "s5 was rejected" in s["s6"].skip_reason
    assert get_store().refunds == {}
    assert get_store().notifications == []
    assert "step_started" not in event_types(done, "issue_refund")
    assert event_types(done, "issue_refund") == ["approval_requested", "approval_rejected"]


async def test_rejection_requires_a_reason():
    with pytest.raises(ValidationError):
        ApprovalDecision(step_id="s5", decision="rejected", decided_by="supervisor.vikram")


async def test_expired_approval_does_not_refund(engine):
    paused = await start(engine)
    expired = ApprovalDecision(step_id="s5", decision="expired", decided_by="system")
    done = await engine.resume(paused.run_id, expired)
    assert done.status == "rejected"
    assert "expired" in steps(done)["s5"].skip_reason
    assert "approval_expired" in event_types(done)
    assert get_store().refunds == {}


# --- duplicates and invalid resumes ------------------------------------------------------------


async def test_second_decision_is_refused(engine):
    paused = await start(engine)
    await engine.resume(paused.run_id, approve())
    with pytest.raises(ResumeError) as caught:
        await engine.resume(paused.run_id, approve())
    assert caught.value.code == "not_paused"
    assert len(get_store().refunds) == 1


async def test_simultaneous_decisions_refund_once(engine):
    paused = await start(engine)
    results = await asyncio.gather(
        engine.resume(paused.run_id, approve(by="supervisor.vikram")),
        engine.resume(paused.run_id, approve(by="supervisor.neha")),
        return_exceptions=True,
    )
    assert sum(isinstance(r, ResumeError) for r in results) == 1
    assert len(get_store().refunds) == 1


async def test_reject_after_approve_is_refused(engine):
    paused = await start(engine)
    await engine.resume(paused.run_id, approve())
    with pytest.raises(ResumeError):
        await engine.resume(paused.run_id, reject())
    assert len(get_store().refunds) == 1  # the refund stands; nothing was undone or redone


async def test_decision_for_wrong_step_is_refused(engine):
    paused = await start(engine)
    with pytest.raises(ResumeError) as caught:
        await engine.resume(paused.run_id, approve(step_id="s6"))
    assert caught.value.code == "wrong_step"
    assert (await engine.pending_approval(paused.run_id)).step_id == "s5"  # still paused


async def test_completed_run_cannot_be_resumed(engine):
    run = await start(engine, PAYROLL_COMPARISON_PLAN, "hr_analyst")
    with pytest.raises(ResumeError) as caught:
        await engine.resume(run.run_id, approve())
    assert caught.value.code == "not_paused"


async def test_unknown_run_cannot_be_resumed(engine):
    with pytest.raises(ResumeError) as caught:
        await engine.resume("run_000000000000", approve())
    assert caught.value.code == "unknown_run"


# --- failures after approval -------------------------------------------------------------------


async def test_refund_failure_after_approval_is_recorded(engine):
    paused = await start(engine)
    get_store().refund_outage = True  # payment system down
    done = await engine.resume(paused.run_id, approve())
    s5 = steps(done)["s5"]

    assert done.status == "failed"
    assert s5.status == "failed"
    assert s5.attempts == 3  # idempotent tool + retryable 503 -> retried
    assert "503" in s5.error
    assert s5.approval.decision == "approved"  # the approval itself is still on record
    assert steps(done)["s6"].status == "skipped"
    assert event_types(done, "issue_refund")[-1] == "step_failed"
    assert get_store().refunds == {}


async def test_ineligible_order_never_asks_for_approval(engine):
    plan = copy.deepcopy(REFUND_PLAN)
    plan["steps"][0]["inputs"] = {"customer_id": "C002", "product_hint": "headphones"}  # 45 days ago
    for step in plan["steps"][5:]:
        step["inputs"]["customer_id"] = "C002"
    run = await start(engine, plan)
    s = steps(run)
    assert run.status == "completed"
    assert s["s4"].status == s["s5"].status == s["s6"].status == "skipped"
    assert s["s7"].status == "succeeded"
    assert "approval_requested" not in event_types(run)


# --- the same gate works for any high-risk tool ------------------------------------------------


async def test_replacement_uses_the_same_gate(engine):
    paused = await start(engine, SUPPORT_REPLACEMENT_PLAN)
    assert steps(paused)["s4"].status == "awaiting_approval"
    done = await engine.resume(paused.run_id, approve(step_id="s4"))
    assert done.status == "completed"
    assert len(get_store().replacements) == 1


class _In(BaseModel):
    label: str = "x"


class _Out(BaseModel):
    label: str


def _fake(name, risk):
    @tool(name=name, description="Fake tool for gate ordering tests.", domain="hr_payroll",
          permission="payroll:read", risk_level=risk, idempotent=True)
    async def handler(args: _In, ctx: ToolContext) -> _Out:
        return _Out(label=args.label)

    return handler


async def test_other_ready_work_runs_before_the_gate():
    """A risky step and an independent safe step: the safe one runs, then the run pauses."""
    registry = ToolRegistry([_fake("risky_write", "high"), _fake("safe_read", "low")])
    engine = WorkflowEngine(registry, in_process_http)
    plan = {"goal": "Gate ordering", "domain": "hr_payroll", "steps": [
        {"id": "a", "tool": "risky_write"},
        {"id": "b", "tool": "safe_read"},
    ]}
    paused = await start(engine, plan, "hr_analyst")
    assert steps(paused)["b"].status == "succeeded"
    assert steps(paused)["a"].status == "awaiting_approval"

    done = await engine.resume(paused.run_id, approve(step_id="a"))
    assert done.status == "completed"
