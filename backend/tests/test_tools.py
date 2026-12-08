"""Business scenario tests for the registered tools (Milestone 3).

Each test chains tools by hand, passing one tool's output into the next,
exactly as the workflow engine will do automatically in Milestone 5.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.mock_enterprise.data_store import get_store
from app.registry.base import ToolContext, ToolExecutionError, ToolInputError

pytestmark = pytest.mark.anyio


# Who owns each demo order (get_order refuses other customers' orders).
OWNER = {"ORD-1001": "C001", "ORD-1002": "C002", "ORD-1003": "C003", "ORD-1004": "C001"}


async def run(registry, ctx, name, **inputs):
    return await registry.get(name).run(inputs, ctx)


# --- customer support ---------------------------------------------------------


async def eligibility_for(registry, ctx, order_id, reason="damaged_on_arrival"):
    order = await run(registry, ctx, "get_order", order_id=order_id, customer_id=OWNER[order_id])
    lookup = await run(
        registry, ctx, "get_policy", policy_type="replacement", category=order["category"]
    )
    policy = lookup["policy"]
    return await run(
        registry, ctx, "check_replacement_eligibility", order=order, policy=policy, reason=reason
    )


async def test_find_order_by_product_hint(registry, tool_ctx):
    order = await run(registry, tool_ctx, "find_customer_order", customer_id="C001", product_hint="Laptop")
    assert order["order_id"] == "ORD-1001"


async def test_find_order_with_no_match(registry, tool_ctx):
    with pytest.raises(ToolExecutionError) as caught:
        await run(registry, tool_ctx, "find_customer_order", customer_id="C001", product_hint="sofa")
    assert caught.value.retryable is False


async def test_damaged_laptop_is_eligible_and_needs_approval(registry, tool_ctx):
    decision = await eligibility_for(registry, tool_ctx, "ORD-1001")
    assert decision["eligible"] is True
    assert decision["requires_approval"] is True  # INR 72,000 is above the 50,000 threshold
    assert decision["days_since_delivery"] == 4


async def test_cheap_eligible_item_needs_no_approval(registry, tool_ctx):
    """ORD-1004 is outside the window, so move 'today' back to test the threshold alone."""
    order = get_store().orders["ORD-1004"]
    ctx = ToolContext(http=tool_ctx.http, today=order.delivery_date + timedelta(days=2))
    decision = await eligibility_for(registry, ctx, "ORD-1004")
    assert decision["eligible"] is True
    assert decision["requires_approval"] is False


async def test_order_outside_window_is_not_eligible(registry, tool_ctx):
    decision = await eligibility_for(registry, tool_ctx, "ORD-1002")
    assert decision["eligible"] is False
    failed = [c["check"] for c in decision["checks"] if not c["passed"]]
    assert failed == ["within_window"]


async def test_undelivered_order_is_not_eligible(registry, tool_ctx):
    decision = await eligibility_for(registry, tool_ctx, "ORD-1003")
    assert decision["eligible"] is False
    assert decision["requires_approval"] is False
    failed = {c["check"] for c in decision["checks"] if not c["passed"]}
    assert {"delivered", "within_window"} <= failed


async def test_changed_mind_is_not_a_replacement_reason(registry, tool_ctx):
    decision = await eligibility_for(registry, tool_ctx, "ORD-1001", reason="changed_mind")
    assert decision["eligible"] is False


async def test_create_replacement_is_safe_to_retry(registry, tool_ctx):
    first = await run(registry, tool_ctx, "create_replacement", order_id="ORD-1001", reason="damaged_on_arrival")
    retry = await run(registry, tool_ctx, "create_replacement", order_id="ORD-1001", reason="damaged_on_arrival")
    assert retry["replacement_id"] == first["replacement_id"]
    assert len(get_store().replacements) == 1


async def test_send_notification(registry, tool_ctx):
    sent = await run(
        registry, tool_ctx, "send_customer_notification",
        customer_id="C001", channel="email", message="Your replacement laptop ships today.",
    )
    assert sent["status"] == "sent"
    assert sent["recipient"] == "ananya.rao@example.com"


# --- HR / payroll ---------------------------------------------------------------


async def compare_payroll(registry, ctx, employee_id, month):
    """The full payroll analysis chain, wired by hand."""
    actual = await run(registry, ctx, "get_payroll_record", employee_id=employee_id, month=month)
    grade = await run(registry, ctx, "get_salary_structure_for_month", employee_id=employee_id, month=month)
    expected = await run(
        registry, ctx, "calculate_expected_salary",
        employee_id=employee_id, month=month, structure=grade["structure"],
        working_days=actual["working_days"], loss_of_pay_days=actual["loss_of_pay_days"],
    )
    return await run(registry, ctx, "compare_salary_with_payroll", expected=expected, actual=actual)


async def test_employee_profile_hides_sensitive_fields(registry, tool_ctx):
    profile = await run(registry, tool_ctx, "get_employee", employee_id="E102")
    assert profile["full_name"] == "Arjun Sharma"
    assert "bank_account_number" not in profile
    assert "pan_number" not in profile


async def test_grade_in_effect_follows_promotion(registry, tool_ctx):
    november = await run(registry, tool_ctx, "get_salary_structure_for_month", employee_id="E102", month="2025-11")
    december = await run(registry, tool_ctx, "get_salary_structure_for_month", employee_id="E102", month="2025-12")
    assert (november["grade"], december["grade"]) == ("G3", "G4")


async def test_e102_december_underpayment_is_found(registry, tool_ctx):
    result = await compare_payroll(registry, tool_ctx, "E102", "2025-12")
    assert result["matches"] is False
    assert Decimal(result["expected_net"]) == Decimal("84400.00")
    assert Decimal(result["credited_net"]) == Decimal("70300.00")
    assert Decimal(result["net_difference"]) == Decimal("-14100.00")
    assert (result["grade_expected"], result["grade_applied"]) == ("G4", "G3")
    assert "underpaid by INR 14,100.00" in result["summary"]


async def test_loss_of_pay_month_is_correct(registry, tool_ctx):
    """E103 had 2 unpaid days in December; prorated pay should match exactly."""
    result = await compare_payroll(registry, tool_ctx, "E103", "2025-12")
    assert result["matches"] is True
    assert result["discrepancies"] == []


async def test_only_e102_december_is_wrong(registry, tool_ctx):
    """Run the analysis for every payroll record: exactly one discrepancy is planted."""
    wrong = []
    for employee_id, month in sorted(get_store().payroll):
        result = await compare_payroll(registry, tool_ctx, employee_id, month)
        if not result["matches"]:
            wrong.append((employee_id, month))
    assert wrong == [("E102", "2025-12")]


async def test_comparison_rejects_mismatched_months(registry, tool_ctx):
    november = await run(registry, tool_ctx, "get_payroll_record", employee_id="E102", month="2025-11")
    grade = await run(registry, tool_ctx, "get_salary_structure_for_month", employee_id="E102", month="2025-12")
    expected = await run(
        registry, tool_ctx, "calculate_expected_salary",
        employee_id="E102", month="2025-12", structure=grade["structure"],
        working_days=23, loss_of_pay_days=0,
    )
    with pytest.raises(ToolInputError):
        await run(registry, tool_ctx, "compare_salary_with_payroll", expected=expected, actual=november)


async def test_loss_of_pay_cannot_exceed_working_days(registry, tool_ctx):
    grade = await run(registry, tool_ctx, "get_salary_structure_for_month", employee_id="E103", month="2025-12")
    with pytest.raises(ToolInputError):
        await run(
            registry, tool_ctx, "calculate_expected_salary",
            employee_id="E103", month="2025-12", structure=grade["structure"],
            working_days=20, loss_of_pay_days=25,
        )
