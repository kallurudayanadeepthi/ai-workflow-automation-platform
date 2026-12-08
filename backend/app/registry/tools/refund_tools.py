"""Returns and refunds tools (customer support domain).

    check_refund_eligibility   business rule: may this order be refunded?
    calculate_refund_amount    business rule: how much, and why?  -> a refund proposal
    issue_refund               HIGH RISK: moves money; always needs human approval

The money path is locked down in three layers:
  1. The amount is calculated by plain Python here, never by the LLM.
  2. issue_refund only accepts a proposal produced by calculate_refund_amount
     (a "trusted input" the plan validator enforces).
  3. issue_refund re-checks the proposal against the live order before
     paying, and pays with an idempotency key so a retry cannot pay twice.
"""

from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.mock_enterprise.models import Order, Policy, Refund

from ..base import ToolContext, ToolExecutionError, tool
from .common import call_api

ReturnReason = Literal["damaged_on_arrival", "defective", "changed_mind"]

CENT = Decimal("0.01")


def _money(value: Decimal, currency: str = "INR") -> str:
    return f"{currency} {value:,.2f}"


class Check(BaseModel):
    check: str
    passed: bool
    detail: str


# --- check_refund_eligibility (business rule) -------------------------------------


class RefundEligibilityInput(BaseModel):
    order: Order
    policy: Policy
    reason: ReturnReason = Field(description="Why the customer wants their money back")


class RefundEligibility(BaseModel):
    order_id: str
    policy_id: str
    reason: ReturnReason
    eligible: bool
    days_since_delivery: int | None
    checks: list[Check]


@tool(
    name="check_refund_eligibility",
    description=(
        "Apply the refund policy to an order: checks the policy applies, the item was "
        "delivered, the return window, the reason, and that the order was not refunded before."
    ),
    domain="customer_support",
    permission="refunds:evaluate",
    risk_level="low",
    idempotent=True,
)
async def check_refund_eligibility(args: RefundEligibilityInput, ctx: ToolContext) -> RefundEligibility:
    order, policy = args.order, args.policy
    checks: list[Check] = []

    checks.append(Check(
        check="policy_applies",
        passed=policy.policy_type == "refund" and policy.category == order.category,
        detail=f"{policy.policy_id} is a {policy.policy_type} policy for {policy.category}; "
               f"the order is {order.category}",
    ))

    if policy.requires_delivery:
        checks.append(Check(
            check="delivered",
            passed=order.status == "delivered" and order.delivery_date is not None,
            detail=f"Order status is '{order.status}'",
        ))

    days = (ctx.today - order.delivery_date).days if order.delivery_date else None
    checks.append(Check(
        check="within_window",
        passed=days is not None and 0 <= days <= policy.window_days,
        detail=(f"Delivered {days} days ago; refund window is {policy.window_days} days"
                if days is not None else "No delivery date yet"),
    ))

    checks.append(Check(
        check="reason_allowed",
        passed=args.reason in policy.eligible_reasons,
        detail=f"Reason '{args.reason}'; allowed: {', '.join(policy.eligible_reasons)}",
    ))

    previous = await call_api(ctx, "GET", f"/mock/crm/orders/{order.order_id}/refunds")
    checks.append(Check(
        check="not_already_refunded",
        passed=not previous,
        detail=("No earlier refund" if not previous
                else f"Already refunded: {', '.join(r['refund_id'] for r in previous)}"),
    ))

    return RefundEligibility(
        order_id=order.order_id,
        policy_id=policy.policy_id,
        reason=args.reason,
        eligible=all(c.passed for c in checks),
        days_since_delivery=days,
        checks=checks,
    )


# --- calculate_refund_amount (business rule) -------------------------------------


class RefundAmountInput(BaseModel):
    order: Order
    policy: Policy
    eligibility: RefundEligibility


class RefundProposal(BaseModel):
    """Everything a reviewer needs to approve or reject a refund."""

    order_id: str
    customer_id: str
    product_name: str
    reason: ReturnReason
    currency: str
    amount_paid: Decimal
    restocking_fee: Decimal
    refund_amount: Decimal
    eligible: bool
    policy_id: str
    approval_threshold: Decimal
    above_approval_threshold: bool
    explanation: str


@tool(
    name="calculate_refund_amount",
    description=(
        "Calculate the refund for an eligible order (full refund for damaged or defective "
        "items, minus the policy's restocking fee if the customer changed their mind). "
        "Returns a refund proposal for human review."
    ),
    domain="customer_support",
    permission="refunds:evaluate",
    risk_level="low",
    idempotent=True,
)
async def calculate_refund_amount(args: RefundAmountInput, ctx: ToolContext) -> RefundProposal:
    order, policy, eligibility = args.order, args.policy, args.eligibility
    if eligibility.order_id != order.order_id or eligibility.policy_id != policy.policy_id:
        raise ToolExecutionError("Eligibility result belongs to a different order or policy")
    if not eligibility.eligible:
        failed = [c.check for c in eligibility.checks if not c.passed]
        raise ToolExecutionError(f"Order {order.order_id} is not eligible for a refund ({', '.join(failed)})")

    paid = order.total_amount
    fee_percent = policy.restocking_fee_percent if eligibility.reason == "changed_mind" else Decimal("0")
    fee = (paid * fee_percent / 100).quantize(CENT, rounding=ROUND_HALF_UP)
    refund = paid - fee

    if fee:
        rule = f"{fee_percent}% restocking fee applies because the customer changed their mind"
    else:
        rule = f"full refund because the reason is '{eligibility.reason}'"
    explanation = (
        f"Order {order.order_id} ({order.product_name}) passed all {len(eligibility.checks)} "
        f"eligibility checks under {policy.policy_id}, delivered {eligibility.days_since_delivery} "
        f"days ago within the {policy.window_days}-day window. Refund {_money(refund, order.currency)} "
        f"of {_money(paid, order.currency)} paid: {rule}."
    )
    return RefundProposal(
        order_id=order.order_id,
        customer_id=order.customer_id,
        product_name=order.product_name,
        reason=eligibility.reason,
        currency=order.currency,
        amount_paid=paid,
        restocking_fee=fee,
        refund_amount=refund,
        eligible=True,
        policy_id=policy.policy_id,
        approval_threshold=policy.approval_required_above_amount,
        above_approval_threshold=refund > policy.approval_required_above_amount,
        explanation=explanation,
    )


# --- issue_refund (moves money) -----------------------------------------------------


class IssueRefundInput(BaseModel):
    proposal: RefundProposal = Field(
        description="The whole output of a calculate_refund_amount step (must be a $step.output reference)"
    )


@tool(
    name="issue_refund",
    description=(
        "Send the refund from an approved refund proposal to the customer's original payment "
        "method. High risk: always requires human approval."
    ),
    domain="customer_support",
    permission="refunds:issue",
    risk_level="high",
    # Safe to retry: the payment API returns the original refund for a repeated idempotency key.
    idempotent=True,
    trusted_inputs={"proposal": "calculate_refund_amount"},
)
async def issue_refund(args: IssueRefundInput, ctx: ToolContext) -> Refund:
    proposal = args.proposal

    # Defence in depth: re-check the proposal against the live order before paying.
    order = Order.model_validate(await call_api(ctx, "GET", f"/mock/crm/orders/{proposal.order_id}"))
    if not proposal.eligible:
        raise ToolExecutionError("Refund proposal is not marked eligible")
    if proposal.currency != order.currency:
        raise ToolExecutionError("Refund currency does not match the order")
    if not (Decimal("0") < proposal.refund_amount <= order.total_amount):
        raise ToolExecutionError(
            f"Refund {_money(proposal.refund_amount)} is outside 0 to {_money(order.total_amount)} paid"
        )

    return await call_api(
        ctx,
        "POST",
        "/mock/crm/refunds",
        json={
            "order_id": proposal.order_id,
            "amount": str(proposal.refund_amount),
            "currency": proposal.currency,
            "reason": proposal.reason,
            "idempotency_key": ctx.idempotency_key,
        },
    )


TOOLS = [check_refund_eligibility, calculate_refund_amount, issue_refund]
