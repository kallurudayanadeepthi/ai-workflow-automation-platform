"""Start and inspect workflow runs.

POST /runs is the ONLY way to make tools run, and it always goes through
the validator first: unknown tools, bad inputs or missing permissions are
rejected before anything executes, and high-risk steps wait for approval.

Every route needs a (demo) signed-in user. The plan is validated against
THAT user's role; the role can no longer be chosen in the request body.
Users only see runs in their own business domain; employees only their own runs,
and their plans may only touch their own records.
"""

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, Field

from app.approvals.service import ApprovalError, ApprovalService
from app.engine.graph import WorkflowEngine
from app.engine.models import RunStatus, RunSummary, WorkflowRun
from app.planning.examples import (
    PAYROLL_COMPARISON_PLAN,
    REFUND_PLAN,
    REFUND_REQUEST_TEXT,
    SUPPORT_REPLACEMENT_PLAN,
)
from app.planning.validator import validate_plan
from app.registry.base import Domain
from app.registry.registry import ToolRegistry, get_registry
from app.security.redaction import redact
from app.security.auth import (
    ROLE_DOMAINS,
    User,
    can_see_domain,
    get_current_user,
    sees_only_own_runs,
    subject_of,
)

from .deps import get_approvals, get_engine

router = APIRouter(prefix="/runs", tags=["Workflow runs"])

RUN_ID = Path(pattern=r"^run_[a-f0-9]{12}$")


class StartRunRequest(BaseModel):
    plan: dict[str, Any]
    request_text: str | None = Field(
        default=None, max_length=2000, description="The business request in the user's own words"
    )


RUN_EXAMPLES = {
    "refund": {
        "summary": "Damaged laptop refund (sign in as a support agent; pauses for approval)",
        "value": {"request_text": REFUND_REQUEST_TEXT, "plan": REFUND_PLAN},
    },
    "replacement": {
        "summary": "Laptop replacement (sign in as a support agent)",
        "value": {"plan": SUPPORT_REPLACEMENT_PLAN},
    },
    "payroll": {
        "summary": "Payroll comparison (sign in as the HR analyst)",
        "value": {"plan": PAYROLL_COMPARISON_PLAN},
    },
}


def approval_http_error(exc: ApprovalError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message})


@router.post("", response_model=WorkflowRun, status_code=status.HTTP_201_CREATED)
async def start_run(
    request: StartRunRequest = Body(openapi_examples=RUN_EXAMPLES),
    user: User = Depends(get_current_user),
    registry: ToolRegistry = Depends(get_registry),
    approvals: ApprovalService = Depends(get_approvals),
) -> WorkflowRun:
    """Validate a plan for the signed-in user's role, then run it until it
    completes, fails or needs approval."""
    result = validate_plan(request.plan, registry=registry, role=user.role, subject=subject_of(user))
    if not result.valid:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "message": "Plan failed validation; nothing was run",
                "errors": [issue.model_dump() for issue in result.errors],
            },
        )
    request_text = redact(request.request_text)[0] if request.request_text else None
    return await approvals.start_run(result.plan, user, request_text)


@router.get("", response_model=list[RunSummary])
async def list_runs(
    status_filter: RunStatus | None = Query(default=None, alias="status"),
    domain: Domain | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    engine: WorkflowEngine = Depends(get_engine),
) -> list[RunSummary]:
    """Run history in the signed-in user's domain, newest first."""
    visible = ROLE_DOMAINS.get(user.role, frozenset())
    if domain is not None:
        visible = visible & {domain}
    if not visible:
        return []
    mine = user.user_id if sees_only_own_runs(user) else None
    return await engine.list_runs(
        limit=limit, offset=offset, status=status_filter, domains=visible, requested_by=mine
    )


@router.get("/{run_id}", response_model=WorkflowRun)
async def get_run(
    run_id: str = RUN_ID,
    user: User = Depends(get_current_user),
    engine: WorkflowEngine = Depends(get_engine),
) -> WorkflowRun:
    run = await engine.get(run_id)
    if run is None or not can_see_domain(user, run.domain) or (
        sees_only_own_runs(user) and run.requested_by != user.user_id
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Run '{run_id}' not found")
    return run


@router.post("/{run_id}/resume", response_model=WorkflowRun)
async def resume_run(
    run_id: str = RUN_ID,
    user: User = Depends(get_current_user),
    approvals: ApprovalService = Depends(get_approvals),
) -> WorkflowRun:
    """Recovery only: finish resuming a run whose approval was decided but
    whose resume never completed (for example the server stopped mid-way).
    Normal approvals resume the run themselves."""
    try:
        return await approvals.recover(user, run_id)
    except ApprovalError as exc:
        raise approval_http_error(exc) from exc
