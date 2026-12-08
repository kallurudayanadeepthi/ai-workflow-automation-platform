"""Support business rules hardened in Milestone 9.

  * "no policy" and "not eligible" are business outcomes: the run completes
    and the customer is told why, in plain language
  * get_order refuses orders that belong to another customer
  * reasons a policy does not list ("other") are answered, not rejected
"""

import copy

import httpx
import pytest

from app.engine.graph import WorkflowEngine
from app.main import app
from app.mock_enterprise.data_store import get_store, reset_store
from app.planning.examples import REFUND_PLAN, SUPPORT_REPLACEMENT_PLAN
from app.planning.understanding import RequestDetails, RequestUnderstanding
from app.planning.validator import validate_plan
from app.registry.base import ToolExecutionError

pytestmark = pytest.mark.anyio


async def run(registry, ctx, name, **inputs):
    return await registry.get(name).run(inputs, ctx)


async def decide(registry, ctx, kind, order_id, customer_id, reason="damaged_on_arrival"):
    order = await run(registry, ctx, "get_order", order_id=order_id, customer_id=customer_id)
    lookup = await run(registry, ctx, "get_policy", policy_type=kind, category=order["category"])
    tool = "check_refund_eligibility" if kind == "refund" else "check_replacement_eligibility"
    return await run(registry, ctx, tool, order=order, policy=lookup["policy"], reason=reason)


def failed(decision):
    return [c["check"] for c in decision["checks"] if not c["passed"]]


# --- policies ------------------------------------------------------------------------------


async def test_missing_policy_is_a_result_not_an_error(registry, tool_ctx):
    lookup = await run(registry, tool_ctx, "get_policy", policy_type="refund", category="furniture")
    assert lookup == {"found": False, "policy_type": "refund", "category": "furniture", "policy": None}
    found = await run(registry, tool_ctx, "get_policy", policy_type="refund", category="electronics")
    assert found["found"] is True and found["policy"]["policy_id"] == "POL-RFND-ELEC"


async def test_no_policy_means_not_eligible_with_a_clear_explanation(registry, tool_ctx):
    decision = await decide(registry, tool_ctx, "refund", "ORD-1003", "C003")
    assert decision["eligible"] is False and decision["policy_id"] is None
    assert failed(decision) == ["policy_exists"]
    assert decision["explanation"] == (
        "We cannot offer a refund for order ORD-1003 (ErgoFlex Office Chair). "
        "We do not offer refunds for furniture products."
    )


# --- explanations ----------------------------------------------------------------------------


async def test_eligible_explanation(registry, tool_ctx):
    decision = await decide(registry, tool_ctx, "refund", "ORD-1001", "C001")
    assert decision["eligible"] is True
    assert decision["explanation"] == (
        "Your order ORD-1001 (Nimbus Pro 14 Laptop) qualifies for a refund under our policy."
    )


async def test_window_explanation_gives_the_numbers(registry, tool_ctx):
    decision = await decide(registry, tool_ctx, "refund", "ORD-1002", "C002", reason="defective")
    assert failed(decision) == ["within_window"]
    assert "delivered 45 days ago; a refund is only possible within 10 days of delivery" in decision["explanation"]


async def test_undelivered_order_is_explained_once(registry, tool_ctx):
    decision = await decide(registry, tool_ctx, "replacement", "ORD-1003", "C003")
    assert {"delivered", "within_window"} <= set(failed(decision))
    explanation = decision["explanation"]
    assert "has not been delivered yet (current status: shipped)" in explanation
    assert "days of delivery" not in explanation  # no second, confusing sentence about the window


# --- reasons --------------------------------------------------------------------------------


async def test_other_reason_is_answered_with_the_allowed_reasons(registry, tool_ctx):
    decision = await decide(registry, tool_ctx, "replacement", "ORD-1001", "C001", reason="other")
    assert failed(decision) == ["reason_allowed"]
    assert decision["explanation"].endswith("This is only possible when the item arrived damaged or is defective.")


async def test_changed_mind_explanation_for_replacement(registry, tool_ctx):
    decision = await decide(registry, tool_ctx, "replacement", "ORD-1001", "C001", reason="changed_mind")
    assert failed(decision) == ["reason_allowed"]


# --- order ownership --------------------------------------------------------------------------


async def test_get_order_refuses_another_customers_order(registry, tool_ctx):
    with pytest.raises(ToolExecutionError) as caught:
        await run(registry, tool_ctx, "get_order", order_id="ORD-1001", customer_id="C002")
    # Same wording as a missing order: it does not confirm that ORD-1001 exists.
    assert str(caught.value).endswith("Customer C002 has no order ORD-1001")
    assert caught.value.retryable is False
    with pytest.raises(ToolExecutionError) as missing:
        await run(registry, tool_ctx, "get_order", order_id="ORD-9999", customer_id="C002")
    assert "ORD-9999" in str(missing.value)


async def test_get_order_needs_the_customer(registry):
    result = validate_plan({"goal": "Look up order", "domain": "customer_support",
                            "steps": [{"id": "s1", "tool": "get_order", "inputs": {"order_id": "ORD-1001"}}]},
                           registry=registry, role="support_agent")
    assert [e.code for e in result.errors] == ["missing_input"]


# --- whole workflows ----------------------------------------------------------------------------


def in_process_http() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


def for_customer(plan, customer_id, product):
    plan = copy.deepcopy(plan)
    plan["steps"][0]["inputs"] = {"customer_id": customer_id, "product_hint": product}
    for step in plan["steps"]:
        if "customer_id" in step["inputs"] and step["tool"] == "send_customer_notification":
            step["inputs"]["customer_id"] = customer_id
    return plan


async def start(registry, plan):
    reset_store()
    engine = WorkflowEngine(registry, in_process_http, retry_base_delay=0)
    try:
        result = validate_plan(plan, registry=registry, role="support_agent")
        assert result.valid, result.errors
        return await engine.start(result.plan)
    finally:
        await engine.aclose()


async def test_furniture_refund_completes_and_tells_the_customer(registry):
    run = await start(registry, for_customer(REFUND_PLAN, "C003", "chair"))
    steps = {s.step_id: s for s in run.steps}
    assert run.status == "completed"  # a business "no", not a system failure
    assert steps["s2"].output["found"] is False
    assert steps["s4"].status == steps["s5"].status == "skipped"
    [notification] = get_store().notifications
    assert notification.customer_id == "C003"
    assert "We do not offer refunds for furniture products." in notification.message
    assert get_store().refunds == {}


async def test_plan_cannot_reach_another_customers_order(registry):
    plan = copy.deepcopy(REFUND_PLAN)
    plan["steps"][0] = {"id": "s1", "tool": "get_order", "purpose": "Get the order",
                        "inputs": {"order_id": "ORD-1001", "customer_id": "C002"}}
    for step in plan["steps"]:
        if step["tool"] == "send_customer_notification":
            step["inputs"]["customer_id"] = "C002"
    run = await start(registry, plan)
    assert run.status == "failed"
    assert "Customer C002 has no order ORD-1001" in run.steps[0].error
    assert get_store().refunds == {} and get_store().notifications == []


async def test_eligible_replacement_still_waits_for_approval(registry):
    run = await start(registry, SUPPORT_REPLACEMENT_PLAN)
    assert run.status == "awaiting_approval"
    assert run.steps[2].output["explanation"].startswith("Your order ORD-1001")


def test_understanding_accepts_other_reason():
    understanding = RequestUnderstanding(
        request_text="My chair hasn't arrived, refund please", intent="refund_request", summary="x",
        details=RequestDetails(customer_id="C003", product="chair", reason="other"),
    )
    assert understanding.ready_to_plan and understanding.missing_information == []
