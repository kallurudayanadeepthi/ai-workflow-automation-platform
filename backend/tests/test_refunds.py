"""Refund capability tests (Milestone 7, Part A): mock payment API, refund tools,
trusted-input validation and the refund plan up to its approval pause."""

import copy
from datetime import timedelta
from decimal import Decimal

import httpx
import pytest

from app.engine.graph import WorkflowEngine
from app.main import app
from app.mock_enterprise.data_store import get_store
from app.planning.examples import REFUND_PLAN
from app.planning.validator import validate_plan
from app.registry.base import ToolContext, ToolExecutionError

pytestmark = pytest.mark.anyio

REFUND_BODY = {"order_id": "ORD-1001", "amount": "72000.00", "currency": "INR",
               "reason": "damaged_on_arrival", "idempotency_key": "run_test:s5"}


# Who owns each demo order (get_order refuses other customers' orders).
OWNER = {"ORD-1001": "C001", "ORD-1002": "C002", "ORD-1003": "C003", "ORD-1004": "C001"}


async def run(registry, ctx, name, **inputs):
    return await registry.get(name).run(inputs, ctx)


async def proposal_for(registry, ctx, order_id, reason="damaged_on_arrival"):
    """s1 to s4 of the refund flow, chained by hand."""
    order = await run(registry, ctx, "get_order", order_id=order_id, customer_id=OWNER[order_id])
    lookup = await run(registry, ctx, "get_policy", policy_type="refund", category=order["category"])
    policy = lookup["policy"]
    eligibility = await run(registry, ctx, "check_refund_eligibility", order=order, policy=policy, reason=reason)
    if not eligibility["eligible"]:
        return eligibility, None
    proposal = await run(registry, ctx, "calculate_refund_amount", order=order, policy=policy, eligibility=eligibility)
    return eligibility, proposal


def workflow_ctx(ctx: ToolContext, step_id="s5") -> ToolContext:
    return ToolContext(http=ctx.http, today=ctx.today, run_id="run_test", step_id=step_id)


# --- mock payment API ------------------------------------------------------------------


def test_refund_api_is_idempotent(client):
    first = client.post("/mock/crm/refunds", json=REFUND_BODY)
    again = client.post("/mock/crm/refunds", json=REFUND_BODY)
    assert first.status_code == 201 and again.status_code == 200
    assert again.json()["refund_id"] == first.json()["refund_id"]
    assert again.json()["already_existed"] is True
    assert len(get_store().refunds) == 1


def test_second_refund_for_same_order_is_refused(client):
    client.post("/mock/crm/refunds", json=REFUND_BODY)
    other_key = {**REFUND_BODY, "idempotency_key": "run_other:s5"}
    assert client.post("/mock/crm/refunds", json=other_key).status_code == 409


def test_refund_cannot_exceed_amount_paid(client):
    too_much = {**REFUND_BODY, "amount": "72000.01"}
    assert client.post("/mock/crm/refunds", json=too_much).status_code == 422
    assert get_store().refunds == {}


def test_payment_outage_returns_503(client):
    get_store().refund_outage = True
    assert client.post("/mock/crm/refunds", json=REFUND_BODY).status_code == 503


# --- business rules ---------------------------------------------------------------------


async def test_damaged_laptop_gets_full_refund(registry, tool_ctx):
    eligibility, proposal = await proposal_for(registry, tool_ctx, "ORD-1001")
    assert eligibility["eligible"] is True
    assert len(eligibility["checks"]) == 5
    assert Decimal(proposal["refund_amount"]) == Decimal("72000.00")
    assert Decimal(proposal["restocking_fee"]) == 0
    assert proposal["above_approval_threshold"] is True  # policy threshold is INR 20,000
    assert proposal["product_name"] == "Nimbus Pro 14 Laptop"
    assert "full refund" in proposal["explanation"]


async def test_changed_mind_pays_restocking_fee(registry, tool_ctx):
    _, proposal = await proposal_for(registry, tool_ctx, "ORD-1001", reason="changed_mind")
    assert Decimal(proposal["restocking_fee"]) == Decimal("7200.00")
    assert Decimal(proposal["refund_amount"]) == Decimal("64800.00")


async def test_order_outside_refund_window(registry, tool_ctx):
    eligibility, proposal = await proposal_for(registry, tool_ctx, "ORD-1002")  # delivered 45 days ago
    assert eligibility["eligible"] is False and proposal is None
    assert [c["check"] for c in eligibility["checks"] if not c["passed"]] == ["within_window"]


async def test_undelivered_order_is_not_refundable(registry, tool_ctx):
    order = await run(registry, tool_ctx, "get_order", order_id="ORD-1003", customer_id="C003")  # furniture, shipping
    policy = (await run(registry, tool_ctx, "get_policy", policy_type="refund", category="electronics"))["policy"]
    result = await run(registry, tool_ctx, "check_refund_eligibility", order=order, policy=policy,
                       reason="damaged_on_arrival")
    failed = {c["check"] for c in result["checks"] if not c["passed"]}
    assert {"policy_applies", "delivered", "within_window"} <= failed


async def test_already_refunded_order_is_not_eligible(registry, tool_ctx):
    _, proposal = await proposal_for(registry, tool_ctx, "ORD-1001")
    await run(registry, workflow_ctx(tool_ctx), "issue_refund", proposal=proposal)
    eligibility, _ = await proposal_for(registry, tool_ctx, "ORD-1001")
    assert eligibility["eligible"] is False
    assert [c["check"] for c in eligibility["checks"] if not c["passed"]] == ["not_already_refunded"]


async def test_amount_cannot_be_calculated_for_ineligible_order(registry, tool_ctx):
    order = await run(registry, tool_ctx, "get_order", order_id="ORD-1002", customer_id="C002")
    policy = (await run(registry, tool_ctx, "get_policy", policy_type="refund", category="electronics"))["policy"]
    eligibility = await run(registry, tool_ctx, "check_refund_eligibility", order=order, policy=policy,
                            reason="defective")
    with pytest.raises(ToolExecutionError, match="not eligible"):
        await run(registry, tool_ctx, "calculate_refund_amount", order=order, policy=policy, eligibility=eligibility)


# --- issue_refund ------------------------------------------------------------------------


async def test_issue_refund_retry_pays_once(registry, tool_ctx):
    _, proposal = await proposal_for(registry, tool_ctx, "ORD-1001")
    ctx = workflow_ctx(tool_ctx)
    first = await run(registry, ctx, "issue_refund", proposal=proposal)
    retry = await run(registry, ctx, "issue_refund", proposal=proposal)  # same run + step = same key
    assert retry["refund_id"] == first["refund_id"]
    assert len(get_store().refunds) == 1


async def test_issue_refund_rejects_inflated_amount(registry, tool_ctx):
    _, proposal = await proposal_for(registry, tool_ctx, "ORD-1001")
    tampered = {**proposal, "refund_amount": "90000.00"}
    with pytest.raises(ToolExecutionError, match="outside"):
        await run(registry, workflow_ctx(tool_ctx), "issue_refund", proposal=tampered)
    assert get_store().refunds == {}


async def test_issue_refund_needs_a_workflow_context(registry, tool_ctx):
    _, proposal = await proposal_for(registry, tool_ctx, "ORD-1001")
    with pytest.raises(ToolExecutionError, match="idempotency key"):
        await run(registry, tool_ctx, "issue_refund", proposal=proposal)  # no run/step IDs


async def test_payment_outage_is_retryable(registry, tool_ctx):
    _, proposal = await proposal_for(registry, tool_ctx, "ORD-1001")
    get_store().refund_outage = True
    with pytest.raises(ToolExecutionError) as caught:
        await run(registry, workflow_ctx(tool_ctx), "issue_refund", proposal=proposal)
    assert caught.value.retryable is True


# --- plan validation -----------------------------------------------------------------------


def codes(result):
    return {(e.code, e.step_id) for e in result.errors}


def test_refund_plan_is_valid_and_refund_needs_approval(registry):
    result = validate_plan(REFUND_PLAN, registry=registry, role="support_agent")
    assert result.valid, result.errors
    s5 = next(s for s in result.plan.steps if s.id == "s5")
    assert s5.tool == "issue_refund" and s5.requires_approval is True


def test_refund_amount_cannot_be_written_into_the_plan(registry):
    """An LLM inventing a refund proposal (e.g. a bigger amount) is rejected."""
    plan = copy.deepcopy(REFUND_PLAN)
    plan["steps"][4]["inputs"]["proposal"] = {
        "order_id": "ORD-1001", "customer_id": "C001", "product_name": "Laptop",
        "reason": "damaged_on_arrival", "currency": "INR", "amount_paid": "72000.00",
        "restocking_fee": "0", "refund_amount": "72000.00", "eligible": True,
        "policy_id": "POL-RFND-ELEC", "approval_threshold": "20000", "above_approval_threshold": True,
        "explanation": "made up",
    }
    assert ("untrusted_input", "s5") in codes(validate_plan(plan, registry=registry, role="support_agent"))


@pytest.mark.parametrize("bad_ref", ["$s1.output", "$s4.output.refund_amount"])
def test_proposal_must_be_whole_calculation_output(registry, bad_ref):
    plan = copy.deepcopy(REFUND_PLAN)
    plan["steps"][4]["inputs"]["proposal"] = bad_ref
    plan["steps"][4]["depends_on"] = ["s1", "s4"]
    assert ("untrusted_input", "s5") in codes(validate_plan(plan, registry=registry, role="support_agent"))


def test_hr_analyst_cannot_refund(registry):
    result = validate_plan(REFUND_PLAN, registry=registry, role="hr_analyst")
    assert ("permission_denied", "s5") in codes(result)


# --- the refund plan in the engine (pause point; resume comes in Part B) ---------------------------


def in_process_http() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


async def test_refund_plan_pauses_before_paying(registry, tool_ctx):
    engine = WorkflowEngine(registry, in_process_http, retry_base_delay=0)
    plan = validate_plan(REFUND_PLAN, registry=registry, role="support_agent").plan
    result = await engine.start(plan)

    steps = {s.step_id: s for s in result.steps}
    assert result.status == "awaiting_approval"
    assert [steps[s].status for s in ("s1", "s2", "s3", "s4")] == ["succeeded"] * 4
    assert steps["s5"].status == "awaiting_approval"
    assert steps["s6"].status == "pending" and steps["s7"].status == "skipped"
    assert get_store().refunds == {}  # no money moved


async def test_order_bought_10_days_ago_is_still_in_window(registry, tool_ctx):
    """The story says 'purchased 10 days ago'; the window counts from delivery (4 days ago)."""
    order = get_store().orders["ORD-1001"]
    assert tool_ctx.today - order.order_date == timedelta(days=10)
    assert tool_ctx.today - order.delivery_date == timedelta(days=4)


# --- the last checks before money moves (Milestone 12) ---------------------------------------


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"eligible": False}, "not marked eligible"),
        ({"currency": "USD"}, "currency does not match"),
        ({"refund_amount": "0.00"}, "outside"),
    ],
)
async def test_issue_refund_refuses_a_tampered_proposal(registry, tool_ctx, change, error):
    _, proposal = await proposal_for(registry, tool_ctx, "ORD-1001")
    with pytest.raises(ToolExecutionError, match=error):
        await run(registry, workflow_ctx(tool_ctx), "issue_refund", proposal={**proposal, **change})
    assert get_store().refunds == {}


async def test_refund_amount_needs_the_eligibility_of_the_same_order(registry, tool_ctx):
    # Mixing two orders' data (e.g. a wrong reference in a plan) must not produce a proposal.
    order = await run(registry, tool_ctx, "get_order", order_id="ORD-1001", customer_id="C001")
    lookup = await run(registry, tool_ctx, "get_policy", policy_type="refund", category=order["category"])
    eligibility = await run(registry, tool_ctx, "check_refund_eligibility", order=order,
                            policy=lookup["policy"], reason="damaged_on_arrival")
    other = {**eligibility, "order_id": "ORD-1004"}
    with pytest.raises(ToolExecutionError, match="different order or policy"):
        await run(registry, tool_ctx, "calculate_refund_amount", order=order, policy=lookup["policy"],
                  eligibility=other)
