"""Approvals API tests (Milestone 7, Part C).

The first group drives the real HTTP routes with the in-memory stores and
a fake clock. The last group repeats the critical paths on PostgreSQL
(database `ai_workflow_test`, never the demo database), including a
"server restart" while a refund is waiting for approval.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest

from app.api.deps import get_approvals, get_engine
from app.approvals.service import ApprovalError, ApprovalService
from app.db.setup import open_postgres
from app.engine.graph import WorkflowEngine
from app.main import app
from app.mock_enterprise.data_store import get_store, reset_store
from app.planning.examples import REFUND_PLAN, REFUND_REQUEST_TEXT, SUPPORT_REPLACEMENT_PLAN
from app.planning.validator import validate_plan
from app.security.auth import DEMO_USERS

pytestmark = pytest.mark.anyio


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


ASHA = bearer("demo-agent-asha")  # support agent: starts the refund run
RAVI = bearer("demo-agent-ravi")  # another support agent: may not approve
VIKRAM = bearer("demo-supervisor-vikram")  # support supervisor: may approve
NEHA = bearer("demo-supervisor-neha")  # another support supervisor
MEERA = bearer("demo-analyst-meera")  # HR analyst: other domain
ARJUN = bearer("demo-employee-arjun")  # employee: no access


def in_process_http() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


class Clock:
    """A clock the test can move forward."""

    def __init__(self) -> None:
        self.now = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


@pytest.fixture
async def api(registry):
    """HTTP client for the app, with a fresh in-memory engine and approval service."""
    reset_store()
    engine = WorkflowEngine(registry, in_process_http, retry_base_delay=0)
    clock = Clock()
    service = ApprovalService(engine, engine.store, ttl=timedelta(hours=24), now=clock)
    app.dependency_overrides[get_engine] = lambda: engine
    app.dependency_overrides[get_approvals] = lambda: service
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as http:
            yield SimpleNamespace(http=http, engine=engine, service=service, clock=clock)
    finally:
        app.dependency_overrides.clear()
        await engine.aclose()


async def start_refund(api, headers=ASHA, plan=REFUND_PLAN) -> dict:
    response = await api.http.post("/runs", json={"plan": plan, "request_text": REFUND_REQUEST_TEXT}, headers=headers)
    assert response.status_code == 201, response.text
    run = response.json()
    assert run["status"] == "awaiting_approval"
    return run


async def pending_id(api, run_id: str) -> str:
    approvals = (await api.http.get("/approvals", params={"run_id": run_id}, headers=VIKRAM)).json()
    assert len(approvals) == 1
    return approvals[0]["approval_id"]


async def decide(api, approval_id, headers=VIKRAM, decision="approve", comment="Photos confirm the damage"):
    return await api.http.post(
        f"/approvals/{approval_id}/decision", json={"decision": decision, "comment": comment}, headers=headers
    )


def steps(run: dict) -> dict:
    return {s["step_id"]: s for s in run["steps"]}


def refunds() -> list:
    return list(get_store().refunds.values())


# --- pausing and listing --------------------------------------------------------------------


async def test_paused_refund_is_listed_for_reviewers(api):
    run = await start_refund(api)
    assert run["requested_by"] == "agent.asha" and run["request_text"] == REFUND_REQUEST_TEXT

    listed = (await api.http.get("/approvals", params={"status": "pending"}, headers=VIKRAM)).json()
    assert len(listed) == 1
    approval = listed[0]
    assert approval["run_id"] == run["run_id"] and approval["step_id"] == "s5"
    assert approval["tool"] == "issue_refund" and approval["risk_level"] == "high"
    assert approval["status"] == "pending" and approval["requested_by"] == "agent.asha"
    proposal = approval["request"]["inputs"]["proposal"]
    assert proposal["order_id"] == "ORD-1001" and proposal["refund_amount"] == "72000.00"

    requested = datetime.fromisoformat(approval["requested_at"])
    assert datetime.fromisoformat(approval["expires_at"]) - requested == timedelta(hours=24)
    assert refunds() == []


async def test_who_can_see_an_approval(api):
    run = await start_refund(api)
    approval_id = await pending_id(api, run["run_id"])

    # The requester sees their own request; reviewers see everything they could decide.
    assert [a["approval_id"] for a in (await api.http.get("/approvals", headers=ASHA)).json()] == [approval_id]
    assert (await api.http.get(f"/approvals/{approval_id}", headers=NEHA)).status_code == 200
    # Another agent, another domain, or an employee: nothing.
    for headers in (RAVI, MEERA, ARJUN):
        assert (await api.http.get("/approvals", headers=headers)).json() == []
        assert (await api.http.get(f"/approvals/{approval_id}", headers=headers)).status_code == 404
    assert (await api.http.get("/approvals")).status_code == 401


async def test_runs_are_scoped_to_the_users_domain(api):
    run = await start_refund(api)
    run_id = run["run_id"]
    assert (await api.http.get(f"/runs/{run_id}", headers=RAVI)).status_code == 200
    assert [r["run_id"] for r in (await api.http.get("/runs", headers=RAVI)).json()] == [run_id]
    for headers in (MEERA, ARJUN):
        assert (await api.http.get(f"/runs/{run_id}", headers=headers)).status_code == 404
        assert (await api.http.get("/runs", headers=headers)).json() == []
    assert (await api.http.get("/runs", params={"domain": "hr_payroll"}, headers=VIKRAM)).json() == []


# --- approving and rejecting --------------------------------------------------------------------


async def test_approval_resumes_the_same_run_and_refunds_once(api):
    run = await start_refund(api)
    approval_id = await pending_id(api, run["run_id"])

    response = await decide(api, approval_id)
    assert response.status_code == 200, response.text
    body = response.json()
    resumed, approval = body["run"], body["approval"]

    assert resumed["run_id"] == run["run_id"] and resumed["status"] == "completed"
    s = steps(resumed)
    assert s["s5"]["status"] == "succeeded" and s["s6"]["status"] == "succeeded"
    assert s["s5"]["approval"]["decided_by"] == "supervisor.vikram"
    # Steps finished before the pause kept their results and were not run again.
    assert s["s4"]["output"] == steps(run)["s4"]["output"]
    assert [e["type"] for e in resumed["events"]].count("step_started") == 6

    [refund] = refunds()
    assert refund.order_id == "ORD-1001" and str(refund.amount) == "72000.00"
    assert refund.idempotency_key == f"{run['run_id']}:s5"

    assert approval["status"] == "approved" and approval["decided_by"] == "supervisor.vikram"
    assert approval["comment"] == "Photos confirm the damage"
    assert approval["decided_at"] and approval["resumed_at"] and approval["resume_error"] is None
    # The stored run matches what the decision returned.
    assert (await api.http.get(f"/runs/{run['run_id']}", headers=ASHA)).json() == resumed


async def test_rejection_closes_the_run_without_refund(api):
    run = await start_refund(api)
    approval_id = await pending_id(api, run["run_id"])

    response = await decide(api, approval_id, decision="reject", comment="Damage not visible in the photos")
    assert response.status_code == 200
    resumed, approval = response.json()["run"], response.json()["approval"]
    assert resumed["status"] == "rejected"
    assert steps(resumed)["s5"]["status"] == "rejected"
    assert steps(resumed)["s6"]["status"] == "skipped"
    assert approval["status"] == "rejected" and approval["comment"] == "Damage not visible in the photos"
    assert refunds() == []


async def test_rejection_needs_a_reason(api):
    run = await start_refund(api)
    approval_id = await pending_id(api, run["run_id"])

    response = await decide(api, approval_id, decision="reject", comment="  ")
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "invalid_decision"
    assert (await api.http.get(f"/approvals/{approval_id}", headers=VIKRAM)).json()["status"] == "pending"
    bad_verb = await api.http.post(f"/approvals/{approval_id}/decision", json={"decision": "yes"}, headers=VIKRAM)
    assert bad_verb.status_code == 422


async def test_only_authorized_reviewers_can_decide(api):
    run = await start_refund(api)
    approval_id = await pending_id(api, run["run_id"])

    assert (await decide(api, approval_id, headers={})).status_code == 401
    other_agent = await decide(api, approval_id, headers=RAVI)
    assert other_agent.status_code == 403 and other_agent.json()["detail"]["code"] == "not_a_reviewer"
    requester = await decide(api, approval_id, headers=ASHA)
    assert requester.status_code == 403
    for headers in (MEERA, ARJUN):
        assert (await decide(api, approval_id, headers=headers)).status_code == 404

    approval = (await api.http.get(f"/approvals/{approval_id}", headers=VIKRAM)).json()
    assert approval["status"] == "pending" and refunds() == []


async def test_requester_cannot_approve_their_own_run(api):
    run = await start_refund(api, headers=NEHA)  # a supervisor starts the run herself
    approval_id = await pending_id(api, run["run_id"])

    own = await decide(api, approval_id, headers=NEHA)
    assert own.status_code == 403 and own.json()["detail"]["code"] == "own_request"
    assert refunds() == []
    assert (await decide(api, approval_id, headers=VIKRAM)).status_code == 200
    assert len(refunds()) == 1


async def test_duplicate_decisions_do_not_refund_twice(api):
    run = await start_refund(api)
    approval_id = await pending_id(api, run["run_id"])

    assert (await decide(api, approval_id)).status_code == 200
    again = await decide(api, approval_id, headers=NEHA)
    assert again.status_code == 409 and again.json()["detail"]["code"] == "already_decided"
    late_reject = await decide(api, approval_id, decision="reject", comment="Changed my mind")
    assert late_reject.status_code == 409
    assert len(refunds()) == 1
    assert (await api.http.get(f"/runs/{run['run_id']}", headers=ASHA)).json()["status"] == "completed"


async def test_simultaneous_decisions_refund_once(api):
    run = await start_refund(api)
    approval_id = await pending_id(api, run["run_id"])

    results = await asyncio.gather(
        decide(api, approval_id, headers=VIKRAM),
        decide(api, approval_id, headers=NEHA),
        decide(api, approval_id, headers=VIKRAM, decision="reject", comment="Not convinced"),
    )
    assert sorted(r.status_code for r in results) == [200, 409, 409]
    # Whichever decision reached the database first wins; the others change nothing.
    [winner] = [r.json()["approval"] for r in results if r.status_code == 200]
    assert len(refunds()) == (1 if winner["status"] == "approved" else 0)


# --- expiry, failures and recovery ---------------------------------------------------------------


async def test_expired_approval_cannot_be_approved(api):
    run = await start_refund(api)
    approval_id = await pending_id(api, run["run_id"])
    api.clock.advance(hours=25)

    response = await decide(api, approval_id)
    assert response.status_code == 409 and response.json()["detail"]["code"] == "expired"

    approval = (await api.http.get(f"/approvals/{approval_id}", headers=VIKRAM)).json()
    assert approval["status"] == "expired" and approval["decided_by"] == "system"
    stored = (await api.http.get(f"/runs/{run['run_id']}", headers=ASHA)).json()
    assert stored["status"] == "rejected"
    assert steps(stored)["s5"]["status"] == "rejected"
    assert "approval_expired" in [e["type"] for e in stored["events"]]
    assert refunds() == []


async def test_listing_expires_overdue_approvals(api):
    run = await start_refund(api)
    api.clock.advance(hours=23)
    assert (await api.http.get("/approvals", params={"status": "pending"}, headers=VIKRAM)).json() != []
    api.clock.advance(hours=2)
    assert (await api.http.get("/approvals", params={"status": "pending"}, headers=VIKRAM)).json() == []
    expired = (await api.http.get("/approvals", params={"status": "expired"}, headers=VIKRAM)).json()
    assert [a["run_id"] for a in expired] == [run["run_id"]]


async def test_refund_api_failure_after_approval_is_recorded(api):
    run = await start_refund(api)
    approval_id = await pending_id(api, run["run_id"])
    get_store().refund_outage = True

    response = await decide(api, approval_id)
    assert response.status_code == 200
    resumed, approval = response.json()["run"], response.json()["approval"]
    assert resumed["status"] == "failed"
    s5 = steps(resumed)["s5"]
    assert s5["status"] == "failed" and s5["attempts"] == 3 and s5["error"]
    assert steps(resumed)["s6"]["status"] == "skipped"
    # The decision itself stands, and the run did resume.
    assert approval["status"] == "approved" and approval["resumed_at"]
    assert refunds() == []


async def test_missing_checkpoint_is_reported_not_ignored(api):
    run = await start_refund(api)
    approval_id = await pending_id(api, run["run_id"])
    await api.engine.checkpointer.adelete_thread(run["run_id"])

    response = await decide(api, approval_id)
    assert response.status_code == 409 and response.json()["detail"]["code"] == "checkpoint_unavailable"
    approval = (await api.http.get(f"/approvals/{approval_id}", headers=VIKRAM)).json()
    assert approval["status"] == "approved" and approval["resumed_at"] is None
    assert approval["resume_error"].startswith("unknown_run")
    recovery = await api.http.post(f"/runs/{run['run_id']}/resume", headers=VIKRAM)
    assert recovery.status_code == 409
    assert refunds() == []


async def test_recovery_resumes_a_decision_that_was_saved_but_not_applied(api):
    run = await start_refund(api)
    approval_id = await pending_id(api, run["run_id"])
    # Simulate a crash right after the decision was saved, before the run resumed.
    await api.service.store.decide_approval(
        approval_id, status="approved", decided_by="supervisor.vikram",
        decided_at=api.clock(), comment="Photos confirm the damage",
    )
    assert refunds() == []

    assert (await api.http.post(f"/runs/{run['run_id']}/resume", headers=ASHA)).status_code == 403
    response = await api.http.post(f"/runs/{run['run_id']}/resume", headers=VIKRAM)
    assert response.status_code == 200 and response.json()["status"] == "completed"
    assert len(refunds()) == 1
    again = await api.http.post(f"/runs/{run['run_id']}/resume", headers=VIKRAM)
    assert again.status_code == 409 and again.json()["detail"]["code"] == "nothing_to_resume"
    assert len(refunds()) == 1


async def test_replacement_uses_the_same_approval_flow(api):
    run = await start_refund(api, plan=SUPPORT_REPLACEMENT_PLAN)
    approval_id = await pending_id(api, run["run_id"])
    response = await decide(api, approval_id, comment="Replacement approved")
    assert response.status_code == 200 and response.json()["run"]["status"] == "completed"
    assert len(get_store().replacements) == 1 and refunds() == []


# --- PostgreSQL ------------------------------------------------------------------------------------


def validated(plan, role="support_agent"):
    result = validate_plan(plan, registry=_registry(), role=role)
    assert result.valid, result.errors
    return result.plan


def _registry():
    from app.registry.registry import build_default_registry

    return build_default_registry()


async def test_postgres_approval_survives_restart(test_db_url, wipe):
    """Pause a refund, close every connection (a server stop), reopen and approve."""
    reset_store()
    asha, vikram = DEMO_USERS["demo-agent-asha"], DEMO_USERS["demo-supervisor-vikram"]

    async with open_postgres(test_db_url) as (store, checkpointer):
        await wipe(test_db_url)
        engine = WorkflowEngine(_registry(), in_process_http, checkpointer=checkpointer, store=store,
                                retry_base_delay=0)
        run = await ApprovalService(engine, store).start_run(validated(REFUND_PLAN), asha, REFUND_REQUEST_TEXT)
        await engine.aclose()
    assert run.status == "awaiting_approval" and refunds() == []

    async with open_postgres(test_db_url) as (store, checkpointer):  # "restarted server"
        engine = WorkflowEngine(_registry(), in_process_http, checkpointer=checkpointer, store=store,
                                retry_base_delay=0)
        service = ApprovalService(engine, store)
        [approval] = await service.list_visible(vikram, status="pending")
        assert approval.run_id == run.run_id and approval.requested_by == "agent.asha"

        outcome = await service.decide(vikram, approval.approval_id, "approve", "Photos confirm the damage")
        assert outcome.run.run_id == run.run_id and outcome.run.status == "completed"
        assert outcome.approval.status == "approved" and outcome.approval.resumed_at is not None

        stored = await store.get(run.run_id)
        assert stored == outcome.run and stored.request_text == REFUND_REQUEST_TEXT
        types = [e.type for e in stored.events]
        assert types.count("approval_requested") == 1 and types.count("approval_granted") == 1
        with pytest.raises(ApprovalError) as duplicate:
            await service.decide(DEMO_USERS["demo-supervisor-neha"], approval.approval_id, "approve", None)
        assert duplicate.value.code == "already_decided"
        await engine.aclose()

    assert len(refunds()) == 1


async def test_postgres_decision_is_atomic(test_db_url, wipe):
    reset_store()
    async with open_postgres(test_db_url) as (store, checkpointer):
        await wipe(test_db_url)
        engine = WorkflowEngine(_registry(), in_process_http, checkpointer=checkpointer, store=store,
                                retry_base_delay=0)
        service = ApprovalService(engine, store)
        run = await service.start_run(validated(REFUND_PLAN), DEMO_USERS["demo-agent-asha"])
        [approval] = await store.list_approvals(run_id=run.run_id)

        # Two reviewers decide at the same moment: exactly one wins.
        results = await asyncio.gather(
            service.decide(DEMO_USERS["demo-supervisor-vikram"], approval.approval_id, "approve", None),
            service.decide(DEMO_USERS["demo-supervisor-neha"], approval.approval_id, "approve", None),
            return_exceptions=True,
        )
        errors = [r for r in results if isinstance(r, ApprovalError)]
        assert len(errors) == 1 and errors[0].code == "already_decided"
        assert (await store.get(run.run_id)).status == "completed"
        await engine.aclose()

    assert len(refunds()) == 1


async def test_postgres_store_lets_only_one_decision_win(test_db_url, wipe):
    reset_store()
    async with open_postgres(test_db_url) as (store, checkpointer):
        await wipe(test_db_url)
        engine = WorkflowEngine(_registry(), in_process_http, checkpointer=checkpointer, store=store)
        run = await ApprovalService(engine, store).start_run(validated(REFUND_PLAN), DEMO_USERS["demo-agent-asha"])
        [approval] = await store.list_approvals(run_id=run.run_id)

        now = datetime.now(UTC)
        results = await asyncio.gather(*(
            store.decide_approval(approval.approval_id, status=status, decided_by=who, decided_at=now,
                                  comment="race")
            for status, who in [("approved", "supervisor.vikram"), ("rejected", "supervisor.neha"),
                                ("approved", "supervisor.neha"), ("expired", "system")]
        ))
        winners = [r for r in results if r is not None]
        assert len(winners) == 1
        assert (await store.get_approval(approval.approval_id)).status == winners[0].status
        await engine.aclose()


async def test_two_waiting_refunds_for_one_order_pay_only_once(api):
    # Both runs were checked before either refund existed, so both pause for approval.
    # Approving both must still refund the order only once (shown in the dashboard demo).
    first = await start_refund(api)
    second = await start_refund(api)
    assert (await decide(api, await pending_id(api, first["run_id"]))).json()["run"]["status"] == "completed"

    outcome = (await decide(api, await pending_id(api, second["run_id"]))).json()
    assert outcome["approval"]["status"] == "approved"
    assert outcome["run"]["status"] == "failed"
    assert "already" in steps(outcome["run"])["s5"]["error"].lower()
    assert len(refunds()) == 1


# --- rare failures around decisions (Milestone 12) -----------------------------------------


async def test_expiry_loses_to_a_decision_made_meanwhile(api):
    run = await start_refund(api)
    approval_id = await pending_id(api, run["run_id"])
    stale = await api.service.store.get_approval(approval_id)  # read by the expiry job...
    assert (await decide(api, approval_id)).status_code == 200  # ...then a reviewer approves first

    await api.service._expire(stale)  # the expiry job continues with its stale copy
    approval = await api.service.store.get_approval(approval_id)
    assert approval.status == "approved" and approval.decided_by == "supervisor.vikram"
    assert len(refunds()) == 1


async def test_expiry_without_a_checkpoint_is_recorded(api, caplog):
    run = await start_refund(api)
    approval_id = await pending_id(api, run["run_id"])
    await api.engine.checkpointer.adelete_thread(run["run_id"])
    api.clock.advance(hours=25)

    listed = await api.http.get("/approvals", headers=VIKRAM)  # listing closes overdue approvals
    assert listed.status_code == 200
    approval = await api.service.store.get_approval(approval_id)
    assert approval.status == "expired" and "checkpoint" in approval.resume_error
    assert any("Expired approval" in r.message for r in caplog.records)
    assert refunds() == []


async def test_crash_while_resuming_is_recorded_and_recoverable(api, monkeypatch):
    run = await start_refund(api)
    approval_id = await pending_id(api, run["run_id"])
    real_resume = api.engine.resume

    async def crash(*args, **kwargs):
        raise RuntimeError("worker died")

    monkeypatch.setattr(api.engine, "resume", crash)
    with pytest.raises(RuntimeError, match="worker died"):
        await decide(api, approval_id)
    approval = await api.service.store.get_approval(approval_id)
    assert approval.status == "approved" and approval.resume_error == "error: worker died"
    assert approval.resumed_at is None and refunds() == []

    # After the fix, recovery replays the saved decision: nobody decides twice.
    monkeypatch.setattr(api.engine, "resume", real_resume)
    response = await api.http.post(f"/runs/{run['run_id']}/resume", headers=VIKRAM)
    assert response.status_code == 200 and response.json()["status"] == "completed"
    assert len(refunds()) == 1


async def test_recovery_after_the_resume_already_happened_changes_nothing(api):
    run = await start_refund(api)
    approval_id = await pending_id(api, run["run_id"])
    assert (await decide(api, approval_id)).json()["run"]["status"] == "completed"
    # Simulate a crash after the run resumed but before that was written down.
    store = api.service.store
    store._approvals[approval_id] = store._approvals[approval_id].model_copy(update={"resumed_at": None})

    response = await api.http.post(f"/runs/{run['run_id']}/resume", headers=VIKRAM)
    assert response.status_code == 200 and response.json()["status"] == "completed"
    assert (await store.get_approval(approval_id)).resumed_at is not None
    assert len(refunds()) == 1
