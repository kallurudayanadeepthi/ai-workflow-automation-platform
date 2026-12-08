"""Data shapes for the simulated enterprise systems.

Each class describes one kind of record. Pydantic checks every record
against its class when the JSON data is loaded, so a typo in the data
file fails loudly at startup instead of producing a wrong answer later.

Money uses Decimal, not float, so values like 0.1 + 0.2 add up exactly.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, computed_field

# ---------------------------------------------------------------------------
# CRM / order management (customer support use case)
# ---------------------------------------------------------------------------

OrderStatus = Literal["placed", "shipped", "delivered", "cancelled"]


class Customer(BaseModel):
    customer_id: str
    full_name: str
    email: str
    phone: str
    loyalty_tier: Literal["standard", "silver", "gold"]


class Order(BaseModel):
    order_id: str
    customer_id: str
    product_id: str
    product_name: str
    category: str
    quantity: int = Field(gt=0)
    unit_price: Decimal
    currency: str
    status: OrderStatus
    order_date: date
    delivery_date: date | None = None

    @computed_field
    @property
    def total_amount(self) -> Decimal:
        return self.unit_price * self.quantity


class Policy(BaseModel):
    policy_id: str
    policy_type: Literal["replacement", "refund"]
    category: str
    window_days: int
    eligible_reasons: list[str]
    requires_delivery: bool
    approval_required_above_amount: Decimal
    max_replacements_per_order: int
    restocking_fee_percent: Decimal = Field(
        default=Decimal("0"),
        description="Fee deducted from refunds when the customer simply changed their mind",
    )
    summary: str


class ReplacementRequest(BaseModel):
    """What a caller sends to create a replacement."""

    order_id: str
    reason: str = Field(min_length=3, max_length=200)


class Replacement(BaseModel):
    replacement_id: str
    order_id: str
    reason: str
    status: Literal["created"]
    created_at: datetime
    already_existed: bool = Field(
        default=False,
        description="True when this order already had a replacement and the existing one was returned.",
    )


class NotificationRequest(BaseModel):
    customer_id: str
    channel: Literal["email", "sms"]
    message: str = Field(min_length=1, max_length=1000)


class Notification(BaseModel):
    notification_id: str
    customer_id: str
    channel: Literal["email", "sms"]
    recipient: str
    message: str
    status: Literal["sent"]
    sent_at: datetime


class RefundRequest(BaseModel):
    """What a caller sends to issue a refund."""

    order_id: str
    amount: Decimal = Field(gt=0)
    currency: str
    reason: str = Field(min_length=3, max_length=200)
    idempotency_key: str = Field(
        min_length=8,
        max_length=100,
        description="Unique per refund attempt. Repeating a key returns the original refund.",
    )


class Refund(BaseModel):
    refund_id: str
    order_id: str
    amount: Decimal
    currency: str
    reason: str
    status: Literal["processed"]
    idempotency_key: str
    created_at: datetime
    already_existed: bool = Field(
        default=False,
        description="True when this idempotency key was used before and the original refund was returned.",
    )


# ---------------------------------------------------------------------------
# HR / payroll (payroll analysis use case)
# ---------------------------------------------------------------------------


class GradeChange(BaseModel):
    grade: str
    effective_from: date


class Employee(BaseModel):
    employee_id: str
    full_name: str
    email: str
    department: str
    designation: str
    location: str
    join_date: date
    manager_id: str | None
    grade_history: list[GradeChange]
    # Sensitive fields. The mock HR system returns them like a real system
    # of record would; later milestones mask them based on the caller's role.
    bank_account_number: str
    pan_number: str

    @computed_field
    @property
    def current_grade(self) -> str:
        return max(self.grade_history, key=lambda g: g.effective_from).grade


class SalaryEarnings(BaseModel):
    basic: Decimal
    hra: Decimal
    special_allowance: Decimal


class SalaryStructure(BaseModel):
    grade: str
    currency: str
    monthly_earnings: SalaryEarnings
    provident_fund_percent_of_basic: Decimal
    professional_tax_monthly: Decimal
    income_tax_percent_of_gross: Decimal


class PayrollDeductions(BaseModel):
    provident_fund: Decimal
    professional_tax: Decimal
    income_tax: Decimal


class PayrollRecord(BaseModel):
    employee_id: str
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="YYYY-MM")
    working_days: int
    loss_of_pay_days: int
    grade_applied: str
    earnings: SalaryEarnings
    gross_pay: Decimal
    deductions: PayrollDeductions
    total_deductions: Decimal
    net_credited: Decimal
    credited_on: date
