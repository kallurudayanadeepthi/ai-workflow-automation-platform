"""Start and inspect workflow runs.

POST /runs is the ONLY way to make tools run, and it always goes through
the validator first: unknown tools, bad inputs or missing permissions are
rejected before anything executes, and high-risk steps wait for approval.

The role is still sent in the body for now; a later milestone takes it
from the signed-in (simulated) user instead.
"""

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel

from app.engine.graph import WorkflowEngine
from app.engine.models import RunStatus, RunSummary, WorkflowRun
from app.planning.validator import validate_plan
from app.registry.base import Domain
from app.registry.registry import ToolRegistry, get_registry
from app.security.roles import Role

from .deps import get_engine
from .plans import EXAMPLES

router = APIRouter(prefix="/runs", tags=["Workflow runs"])


class StartRunRequest(BaseModel):
    role: Role
    plan: dict[str, Any]


@router.post("", response_model=WorkflowRun, status_code=status.HTTP_201_CREATED)
async def start_run(
    request: StartRunRequest = Body(openapi_examples=EXAMPLES),
    registry: ToolRegistry = Depends(get_registry),
    engine: WorkflowEngine = Depends(get_engine),
) -> WorkflowRun:
    """Validate a plan, then run it until it completes, fails or needs approval."""
    result = validate_plan(request.plan, registry=registry, role=request.role)
    if not result.valid:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "message": "Plan failed validation; nothing was run",
                "errors": [issue.model_dump() for issue in result.errors],
            },
        )
    return await engine.start(result.plan)


@router.get("", response_model=list[RunSummary])
async def list_runs(
    status_filter: RunStatus | None = Query(default=None, alias="status"),
    domain: Domain | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    engine: WorkflowEngine = Depends(get_engine),
) -> list[RunSummary]:
    """Run history, newest first."""
    return await engine.list_runs(limit=limit, offset=offset, status=status_filter, domain=domain)


@router.get("/{run_id}", response_model=WorkflowRun)
async def get_run(
    run_id: str = Path(pattern=r"^run_[a-f0-9]{12}$"),
    engine: WorkflowEngine = Depends(get_engine),
) -> WorkflowRun:
    run = await engine.get(run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Run '{run_id}' not found")
    return run
