"""HR and payroll tools.

Two kinds of tool live here:

* Lookups that call the HR API (employee, payroll record, salary structure).
* Pure business logic (calculate_expected_salary, compare_salary_with_payroll).
  Money is never calculated by the LLM: these functions apply fixed rules
  with Decimal arithmetic, so the same input always gives the same answer.

Payroll rules (synthetic, simplified):
  1. The grade in effect on the 1st of the month sets the salary structure.
  2. Each earning is prorated: amount x (working days - loss-of-pay days) / working days.
  3. Provident fund = PF % of prorated basic.
  4. Professional tax = fixed monthly amount.
  5. Income tax = tax % of gross pay.
  6. Every amount is rounded half-up to 2 decimal places.
"""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel, Field, model_validator

from app.mock_enterprise.models import (
    GradeChange,
    PayrollDeductions,
    PayrollRecord,
    SalaryEarnings,
    SalaryStructure,
)

from ..base import ToolContext, ToolExecutionError, tool
from .common import Month, SafeId, call_api

CENT = Decimal("0.01")


def _round(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _money(value: Decimal) -> str:
    return f"INR {value:,.2f}"


# --- get_employee ---------------------------------------------------------------


class EmployeeRef(BaseModel):
    employee_id: SafeId = Field(examples=["E102"])


class EmployeeProfile(BaseModel):
    """Employee data with sensitive fields left out on purpose.

    The HR system also returns bank account and PAN numbers. Payroll
    analysis does not need them, so this model simply has no such fields
    and Pydantic drops them. That data never reaches the LLM, the logs
    or the UI. This is called data minimisation.
    """

    employee_id: str
    full_name: str
    department: str
    designation: str
    location: str
    manager_id: str | None
    grade_history: list[GradeChange]
    current_grade: str


@tool(
    name="get_employee",
    description="Get an employee's profile: name, department, designation, manager and grade history.",
    domain="hr_payroll",
    permission="employees:read",
    risk_level="low",
    idempotent=True,
)
async def get_employee(args: EmployeeRef, ctx: ToolContext) -> EmployeeProfile:
    return await call_api(ctx, "GET", f"/mock/hr/employees/{args.employee_id}")


# --- get_payroll_record ---------------------------------------------------------


class PayrollQuery(BaseModel):
    employee_id: SafeId = Field(examples=["E102"])
    month: Month


@tool(
    name="get_payroll_record",
    description=(
        "Get what payroll actually paid an employee for one month (YYYY-MM): earnings, "
        "deductions, net credited, the grade payroll applied, working and loss-of-pay days."
    ),
    domain="hr_payroll",
    permission="payroll:read",
    risk_level="low",
    idempotent=True,
)
async def get_payroll_record(args: PayrollQuery, ctx: ToolContext) -> PayrollRecord:
    return await call_api(ctx, "GET", f"/mock/hr/employees/{args.employee_id}/payroll/{args.month}")


# --- get_salary_structure_for_month ---------------------------------------------


class GradeSalaryStructure(BaseModel):
    employee_id: str
    month: str
    grade: str
    grade_effective_from: date
    structure: SalaryStructure


@tool(
    name="get_salary_structure_for_month",
    description=(
        "Find which grade an employee held on the 1st of a month (YYYY-MM) and return that "
        "grade's salary structure. Use this to know what the employee SHOULD have been paid."
    ),
    domain="hr_payroll",
    permission="payroll:read",
    risk_level="low",
    idempotent=True,
)
async def get_salary_structure_for_month(
    args: PayrollQuery, ctx: ToolContext
) -> GradeSalaryStructure:
    employee = await call_api(ctx, "GET", f"/mock/hr/employees/{args.employee_id}")
    year, month = (int(part) for part in args.month.split("-"))
    first_of_month = date(year, month, 1)

    history = [GradeChange.model_validate(g) for g in employee["grade_history"]]
    in_effect = [g for g in history if g.effective_from <= first_of_month]
    if not in_effect:
        raise ToolExecutionError(
            f"{args.employee_id} had no grade on {first_of_month} (joined later?)",
            retryable=False,
        )
    current = max(in_effect, key=lambda g: g.effective_from)

    structure = await call_api(ctx, "GET", f"/mock/hr/salary-structures/{current.grade}")
    return GradeSalaryStructure(
        employee_id=args.employee_id,
        month=args.month,
        grade=current.grade,
        grade_effective_from=current.effective_from,
        structure=structure,
    )


# --- calculate_expected_salary (business rule) -----------------------------------


class ExpectedSalaryInput(BaseModel):
    employee_id: SafeId
    month: Month
    structure: SalaryStructure = Field(description="Salary structure of the grade in effect")
    working_days: int = Field(gt=0, le=31)
    loss_of_pay_days: int = Field(ge=0, le=31)

    @model_validator(mode="after")
    def lop_not_more_than_working_days(self) -> "ExpectedSalaryInput":
        if self.loss_of_pay_days > self.working_days:
            raise ValueError("loss_of_pay_days cannot exceed working_days")
        return self


class ExpectedSalary(BaseModel):
    employee_id: str
    month: str
    grade: str
    earnings: SalaryEarnings
    gross_pay: Decimal
    deductions: PayrollDeductions
    total_deductions: Decimal
    net_pay: Decimal
    rules_applied: list[str]


def compute_expected_salary(args: ExpectedSalaryInput) -> ExpectedSalary:
    """The payroll formula, kept as a plain function so it is easy to test and read."""
    s = args.structure
    paid_days = args.working_days - args.loss_of_pay_days
    factor = Decimal(paid_days) / Decimal(args.working_days)

    earnings = SalaryEarnings(
        basic=_round(s.monthly_earnings.basic * factor),
        hra=_round(s.monthly_earnings.hra * factor),
        special_allowance=_round(s.monthly_earnings.special_allowance * factor),
    )
    gross = earnings.basic + earnings.hra + earnings.special_allowance

    deductions = PayrollDeductions(
        provident_fund=_round(earnings.basic * s.provident_fund_percent_of_basic / 100),
        professional_tax=_round(s.professional_tax_monthly),
        income_tax=_round(gross * s.income_tax_percent_of_gross / 100),
    )
    total_deductions = (
        deductions.provident_fund + deductions.professional_tax + deductions.income_tax
    )

    return ExpectedSalary(
        employee_id=args.employee_id,
        month=args.month,
        grade=s.grade,
        earnings=earnings,
        gross_pay=gross,
        deductions=deductions,
        total_deductions=total_deductions,
        net_pay=gross - total_deductions,
        rules_applied=[
            f"Grade {s.grade} structure",
            f"Prorated for {paid_days} of {args.working_days} working days",
            f"Provident fund {s.provident_fund_percent_of_basic}% of basic",
            f"Professional tax {_money(s.professional_tax_monthly)}",
            f"Income tax {s.income_tax_percent_of_gross}% of gross",
        ],
    )


@tool(
    name="calculate_expected_salary",
    description=(
        "Calculate what an employee should have been paid for a month, using the grade's "
        "salary structure and the month's working and loss-of-pay days. Deterministic."
    ),
    domain="hr_payroll",
    permission="payroll:analyze",
    risk_level="low",
    idempotent=True,
)
async def calculate_expected_salary(args: ExpectedSalaryInput, ctx: ToolContext) -> ExpectedSalary:
    return compute_expected_salary(args)


# --- compare_salary_with_payroll (business rule) ---------------------------------


class ComparisonInput(BaseModel):
    expected: ExpectedSalary
    actual: PayrollRecord

    @model_validator(mode="after")
    def same_employee_and_month(self) -> "ComparisonInput":
        if (self.expected.employee_id, self.expected.month) != (
            self.actual.employee_id,
            self.actual.month,
        ):
            raise ValueError("expected and actual must be for the same employee and month")
        return self


class LineItem(BaseModel):
    component: str
    expected: Decimal
    actual: Decimal
    difference: Decimal = Field(description="actual - expected; negative means underpaid")


class SalaryComparison(BaseModel):
    employee_id: str
    month: str
    matches: bool
    grade_expected: str
    grade_applied: str
    expected_net: Decimal
    credited_net: Decimal
    net_difference: Decimal = Field(description="credited - expected; negative means underpaid")
    discrepancies: list[LineItem]
    line_items: list[LineItem]
    summary: str


@tool(
    name="compare_salary_with_payroll",
    description=(
        "Compare an expected salary (from calculate_expected_salary) with the payroll record "
        "actually credited. Lists every component that differs and explains the gap."
    ),
    domain="hr_payroll",
    permission="payroll:analyze",
    risk_level="low",
    idempotent=True,
)
async def compare_salary_with_payroll(args: ComparisonInput, ctx: ToolContext) -> SalaryComparison:
    exp, act = args.expected, args.actual
    pairs = [
        ("basic", exp.earnings.basic, act.earnings.basic),
        ("hra", exp.earnings.hra, act.earnings.hra),
        ("special_allowance", exp.earnings.special_allowance, act.earnings.special_allowance),
        ("gross_pay", exp.gross_pay, act.gross_pay),
        ("provident_fund", exp.deductions.provident_fund, act.deductions.provident_fund),
        ("professional_tax", exp.deductions.professional_tax, act.deductions.professional_tax),
        ("income_tax", exp.deductions.income_tax, act.deductions.income_tax),
        ("total_deductions", exp.total_deductions, act.total_deductions),
        ("net_pay", exp.net_pay, act.net_credited),
    ]
    items = [
        LineItem(component=name, expected=e, actual=a, difference=a - e) for name, e, a in pairs
    ]
    discrepancies = [item for item in items if item.difference != 0]
    net_difference = act.net_credited - exp.net_pay
    grade_mismatch = exp.grade != act.grade_applied

    if not discrepancies:
        summary = f"Payroll for {exp.employee_id} in {exp.month} is correct: {_money(act.net_credited)} credited."
    else:
        direction = "underpaid" if net_difference < 0 else "overpaid"
        summary = (
            f"{exp.employee_id} was {direction} by {_money(abs(net_difference))} in {exp.month}: "
            f"credited {_money(act.net_credited)}, expected {_money(exp.net_pay)}."
        )
        if grade_mismatch:
            summary += (
                f" Payroll applied grade {act.grade_applied}, but grade {exp.grade} was in effect."
            )

    return SalaryComparison(
        employee_id=exp.employee_id,
        month=exp.month,
        matches=not discrepancies,
        grade_expected=exp.grade,
        grade_applied=act.grade_applied,
        expected_net=exp.net_pay,
        credited_net=act.net_credited,
        net_difference=net_difference,
        discrepancies=discrepancies,
        line_items=items,
        summary=summary,
    )


TOOLS = [
    get_employee,
    get_payroll_record,
    get_salary_structure_for_month,
    calculate_expected_salary,
    compare_salary_with_payroll,
]
