"""Customer support tools.

Most tools fetch data from the CRM API. check_replacement_eligibility is
different: it is pure business logic (no HTTP, no AI), so the decision
"may this customer get a replacement?" is deterministic and testable.

Business outcomes are results, not errors: "we have no refund policy for
furniture" or "not eligible" end the workflow normally with an explanation
the customer can be sent. Errors are kept for real failures (the CRM is
down) and for refusals (an order that belongs to another customer).

Note: these tools reuse the mock CRM's data models to keep the project
small. In a real integration you would define your own models here, so
a change in the vendor's API cannot silently change your contracts.
"""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.mock_enterprise.models import Notification, Order, Policy, Replacement

from ..base import ToolContext, ToolExecutionError, tool
from .common import Check, CustomerReason, SafeId, allowed_reasons_text, call_api, explain

ReplacementReason = CustomerReason
EligibilityCheck = Check  # kept for readability in this module


# --- find_customer_order ----------------------------------------------------


class FindOrderInput(BaseModel):
    customer_id: SafeId = Field(description="Customer ID", examples=["C001"])
    product_hint: str = Field(
        min_length=2,
        max_length=50,
        description="Word describing the product, taken from the request, e.g. 'laptop'",
        examples=["laptop"],
    )


@tool(
    name="find_customer_order",
    description=(
        "Find a customer's most recent order whose product name or category matches a "
        "hint such as 'laptop'. Use when the customer did not give an order ID."
    ),
    domain="customer_support",
    permission="orders:read",
    risk_level="low",
    idempotent=True,
)
async def find_customer_order(args: FindOrderInput, ctx: ToolContext) -> Order:
    orders = await call_api(ctx, "GET", f"/mock/crm/customers/{args.customer_id}/orders")
    hint = args.product_hint.strip().lower()
    for raw in orders:  # the API returns newest first, so the first match is the latest
        if hint in raw["product_name"].lower() or hint == raw["category"].lower():
            return Order.model_validate(raw)
    raise ToolExecutionError(
        f"Customer {args.customer_id} has no order matching '{args.product_hint}'",
        retryable=False,
    )


# --- get_order ----------------------------------------------------------------


class OrderRef(BaseModel):
    order_id: SafeId = Field(description="Order ID", examples=["ORD-1001"])
    customer_id: SafeId = Field(
        description="The customer the request is about; the order must belong to them", examples=["C001"]
    )


@tool(
    name="get_order",
    description=(
        "Get one of the customer's orders by its order ID (product, price, status, delivery date). "
        "Refuses orders that belong to a different customer."
    ),
    domain="customer_support",
    permission="orders:read",
    risk_level="low",
    idempotent=True,
)
async def get_order(args: OrderRef, ctx: ToolContext) -> Order:
    order = Order.model_validate(await call_api(ctx, "GET", f"/mock/crm/orders/{args.order_id}"))
    if order.customer_id != args.customer_id:
        # Same message as a missing order: do not reveal that the order exists.
        raise ToolExecutionError(
            f"Customer {args.customer_id} has no order {args.order_id}", retryable=False
        )
    return order


# --- get_policy ---------------------------------------------------------------


class PolicyQuery(BaseModel):
    policy_type: Literal["replacement", "refund"]
    category: str = Field(
        pattern=r"^[a-z_]{2,30}$",
        description="Product category, usually the order's category",
        examples=["electronics"],
    )


class PolicyLookup(BaseModel):
    found: bool = Field(description="False when the company has no such policy for this category")
    policy_type: str
    category: str
    policy: Policy | None = Field(description="Pass this to the eligibility check, e.g. $s2.output.policy")


@tool(
    name="get_policy",
    description=(
        "Look up the company policy for a request type (replacement or refund) and product category. "
        "found is false when no policy covers that category (the eligibility check then says no)."
    ),
    domain="customer_support",
    permission="policies:read",
    risk_level="low",
    idempotent=True,
)
async def get_policy(args: PolicyQuery, ctx: ToolContext) -> PolicyLookup:
    policies = await call_api(
        ctx,
        "GET",
        "/mock/crm/policies",
        params={"policy_type": args.policy_type, "category": args.category},
    )
    return PolicyLookup(
        found=bool(policies),
        policy_type=args.policy_type,
        category=args.category,
        policy=policies[0] if policies else None,
    )


def policy_checks(
    kind: Literal["replacement", "refund"], order: Order, policy: Policy | None, reason: str, ctx: ToolContext
) -> tuple[list[Check], int | None]:
    """The checks shared by refunds and replacements. Returns (checks, days since delivery)."""
    days = (ctx.today - order.delivery_date).days if order.delivery_date else None
    if policy is None:
        return [Check(
            check="policy_exists",
            passed=False,
            detail=f"No {kind} policy for category '{order.category}'",
            customer_message=f"We do not offer {kind}s for {order.category} products.",
        )], days

    checks = [Check(
        check="policy_applies",
        passed=policy.policy_type == kind and policy.category == order.category,
        detail=f"{policy.policy_id} is a {policy.policy_type} policy for {policy.category}; "
               f"the order is {order.category}",
        customer_message=f"Our {kind} policy does not cover {order.category} products.",
    )]

    delivered = order.status == "delivered" and order.delivery_date is not None
    if policy.requires_delivery:
        checks.append(Check(
            check="delivered",
            passed=delivered,
            detail=f"Order status is '{order.status}'",
            customer_message=f"Your order has not been delivered yet (current status: {order.status}).",
        ))

    window_days = policy.window_days
    window = f"refund window is {window_days} days" if kind == "refund" else f"window is {window_days} days"
    checks.append(Check(
        check="within_window",
        passed=days is not None and 0 <= days <= policy.window_days,
        detail=f"Delivered {days} days ago; {window}" if days is not None else "No delivery date yet",
        # When there is no delivery date the "delivered" check already explains it.
        customer_message=(
            f"Your order was delivered {days} days ago; a {kind} is only possible within "
            f"{policy.window_days} days of delivery."
            if days is not None else ""
        ),
    ))

    checks.append(Check(
        check="reason_allowed",
        passed=reason in policy.eligible_reasons,
        detail=f"Reason '{reason}'; allowed: {', '.join(policy.eligible_reasons)}",
        customer_message=allowed_reasons_text(policy.eligible_reasons),
    ))
    return checks, days


# --- check_replacement_eligibility (business rule) ---------------------------


class EligibilityInput(BaseModel):
    order: Order
    policy: Policy | None = Field(description="The policy from get_policy ($s2.output.policy); null if none")
    reason: ReplacementReason = Field(description="Why the customer wants a replacement")


class EligibilityDecision(BaseModel):
    order_id: str
    policy_id: str | None
    eligible: bool
    requires_approval: bool = Field(
        description="True when eligible but the order value is above the policy's approval threshold"
    )
    days_since_delivery: int | None
    checks: list[EligibilityCheck]
    explanation: str = Field(description="Plain-language decision that can be sent to the customer")


@tool(
    name="check_replacement_eligibility",
    description=(
        "Apply the replacement policy to an order: checks a policy exists and applies, delivery status, "
        "the return window and the reason, and says whether supervisor approval is needed. "
        "explanation is a customer-ready sentence about the decision."
    ),
    domain="customer_support",
    permission="replacements:evaluate",
    risk_level="low",
    idempotent=True,
)
async def check_replacement_eligibility(
    args: EligibilityInput, ctx: ToolContext
) -> EligibilityDecision:
    order, policy = args.order, args.policy
    checks, days = policy_checks("replacement", order, policy, args.reason, ctx)
    eligible = all(c.passed for c in checks)
    threshold: Decimal | None = policy.approval_required_above_amount if policy else None
    return EligibilityDecision(
        order_id=order.order_id,
        policy_id=policy.policy_id if policy else None,
        eligible=eligible,
        requires_approval=eligible and threshold is not None and order.total_amount > threshold,
        days_since_delivery=days,
        checks=checks,
        explanation=explain("replacement", order.order_id, order.product_name, checks),
    )


# --- create_replacement (writes to the CRM) -----------------------------------


class CreateReplacementInput(BaseModel):
    order_id: SafeId
    reason: ReplacementReason


@tool(
    name="create_replacement",
    description="Create a replacement shipment for an order. Only after eligibility is confirmed.",
    domain="customer_support",
    permission="replacements:create",
    risk_level="high",
    # Safe to retry: the CRM returns the existing replacement instead of creating a second one.
    idempotent=True,
)
async def create_replacement(args: CreateReplacementInput, ctx: ToolContext) -> Replacement:
    return await call_api(
        ctx,
        "POST",
        "/mock/crm/replacements",
        json={"order_id": args.order_id, "reason": args.reason},
    )


# --- send_customer_notification ----------------------------------------------


class NotificationInput(BaseModel):
    customer_id: SafeId
    channel: Literal["email", "sms"] = "email"
    message: str = Field(min_length=1, max_length=1000)


@tool(
    name="send_customer_notification",
    description="Send an email or SMS to a customer, e.g. to confirm a replacement or explain a decision.",
    domain="customer_support",
    permission="notifications:send",
    risk_level="medium",
    # Not safe to retry blindly: a retry after a timeout could send the message twice.
    idempotent=False,
)
async def send_customer_notification(args: NotificationInput, ctx: ToolContext) -> Notification:
    return await call_api(ctx, "POST", "/mock/crm/notifications", json=args.model_dump())


TOOLS = [
    find_customer_order,
    get_order,
    get_policy,
    check_replacement_eligibility,
    create_replacement,
    send_customer_notification,
]
