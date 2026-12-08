"""Plan validation endpoint.

Validating is safe to expose: it only reads the plan and reports
problems. Nothing is executed.

The role is sent in the request body for now. In a later milestone it
comes from the (simulated) signed-in user instead, so a caller cannot
simply claim a more powerful role.
"""

from typing import Any

from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel

from app.planning.examples import PAYROLL_COMPARISON_PLAN, REFUND_PLAN, SUPPORT_REPLACEMENT_PLAN
from app.planning.models import PlanValidationResult
from app.planning.validator import validate_plan
from app.registry.registry import ToolRegistry, get_registry
from app.security.roles import Role

router = APIRouter(prefix="/plans", tags=["Plans"])


class ValidatePlanRequest(BaseModel):
    role: Role
    # A plain dict on purpose: format problems are reported by the validator
    # as readable issues instead of FastAPI rejecting the request outright.
    plan: dict[str, Any]


EXAMPLES = {
    "refund_valid": {
        "summary": "Damaged laptop refund (valid for support_agent; pauses for approval)",
        "value": {"role": "support_agent", "plan": REFUND_PLAN},
    },
    "support_valid": {
        "summary": "Laptop replacement (valid for support_agent)",
        "value": {"role": "support_agent", "plan": SUPPORT_REPLACEMENT_PLAN},
    },
    "payroll_valid": {
        "summary": "Payroll comparison (valid for hr_analyst)",
        "value": {"role": "hr_analyst", "plan": PAYROLL_COMPARISON_PLAN},
    },
    "payroll_wrong_role": {
        "summary": "Payroll plan from a support agent (permission denied)",
        "value": {"role": "support_agent", "plan": PAYROLL_COMPARISON_PLAN},
    },
    "unknown_tool": {
        "summary": "Plan using a tool that does not exist",
        "value": {
            "role": "support_agent",
            "plan": {
                "goal": "Refund everything",
                "domain": "customer_support",
                "steps": [{"id": "s1", "tool": "wire_money_abroad", "inputs": {"order_id": "ORD-1001"}}],
            },
        },
    },
}


@router.post("/validate", response_model=PlanValidationResult)
def validate(
    request: ValidatePlanRequest = Body(openapi_examples=EXAMPLES),
    registry: ToolRegistry = Depends(get_registry),
) -> PlanValidationResult:
    """Check a plan without running it. Always returns 200; see `valid` and `errors`."""
    return validate_plan(request.plan, registry=registry, role=request.role)
