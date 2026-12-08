"""Human approvals for paused high-risk steps.

    GET  /approvals                          what the signed-in user may see
    GET  /approvals/{approval_id}            one approval, with the exact inputs
    POST /approvals/{approval_id}/decision   approve or reject; the run resumes

Only reviewers with the domain's approval permission may decide, never
the person who started the run, and every approval is decided at most once.
"""

from typing import Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Path, Query
from pydantic import BaseModel, Field

from app.approvals.models import Approval, ApprovalStatus
from app.approvals.service import ApprovalError, ApprovalService, DecisionOutcome
from app.security.auth import User, get_current_user

from .deps import get_approvals
from .runs import approval_http_error

router = APIRouter(prefix="/approvals", tags=["Approvals"])

APPROVAL_ID = Path(pattern=r"^apr_[a-f0-9]{12}_[A-Za-z0-9_-]{1,32}$")


class DecisionRequest(BaseModel):
    decision: Literal["approve", "reject"]
    comment: str | None = Field(default=None, max_length=1000, description="Required when rejecting")


DECISION_EXAMPLES = {
    "approve": {
        "summary": "Approve",
        "value": {"decision": "approve", "comment": "Photos confirm the damage"},
    },
    "reject": {
        "summary": "Reject (a reason is required)",
        "value": {"decision": "reject", "comment": "Damage is not visible in the photos"},
    },
}


@router.get("", response_model=list[Approval])
async def list_approvals(
    status_filter: ApprovalStatus | None = Query(default=None, alias="status"),
    run_id: str | None = Query(default=None, pattern=r"^run_[a-f0-9]{12}$"),
    limit: int = Query(default=50, ge=1, le=200),
    user: User = Depends(get_current_user),
    approvals: ApprovalService = Depends(get_approvals),
) -> list[Approval]:
    """Reviewers see every approval they could decide; others see their own requests."""
    return await approvals.list_visible(user, status=status_filter, run_id=run_id, limit=limit)


@router.get("/{approval_id}", response_model=Approval)
async def get_approval(
    approval_id: str = APPROVAL_ID,
    user: User = Depends(get_current_user),
    approvals: ApprovalService = Depends(get_approvals),
) -> Approval:
    try:
        return await approvals.get_visible(user, approval_id)
    except ApprovalError as exc:
        raise approval_http_error(exc) from exc


@router.post("/{approval_id}/decision", response_model=DecisionOutcome)
async def decide(
    approval_id: str = APPROVAL_ID,
    body: DecisionRequest = Body(openapi_examples=DECISION_EXAMPLES),
    user: User = Depends(get_current_user),
    approvals: ApprovalService = Depends(get_approvals),
) -> DecisionOutcome:
    """Approve or reject a paused step. The run continues from its checkpoint:
    approved, the step runs (exactly once); rejected, it never runs."""
    try:
        return await approvals.decide(user, approval_id, body.decision, body.comment)
    except ApprovalError as exc:
        raise approval_http_error(exc) from exc
