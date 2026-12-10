"""Records the engine keeps about a run: one StepRun per step, plus a timeline of events.

Everything is stored as plain JSON-friendly data so LangGraph can save it
in a checkpoint now, and Milestone 6 can write it to PostgreSQL.
"""

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

StepStatus = Literal[
    "pending",  # not started yet
    "running",  # handed to run_step
    "succeeded",
    "failed",
    "skipped",  # condition false, or an upstream step was skipped/failed/rejected
    "awaiting_approval",  # paused: needs a human decision before it can run
    "rejected",  # a human (or an expiry) decided it must not run
]
RunStatus = Literal["running", "completed", "failed", "awaiting_approval", "rejected"]

EventType = Literal[
    "run_started",
    "step_started",
    "step_retrying",
    "step_succeeded",
    "step_failed",
    "step_skipped",
    "approval_requested",
    "approval_granted",
    "approval_rejected",
    "approval_expired",
    "run_finished",
]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class StepRun(BaseModel):
    step_id: str
    tool: str
    purpose: str = ""
    status: StepStatus = "pending"
    resolved_inputs: dict[str, Any] | None = None
    output: dict[str, Any] | None = None
    error: str | None = None
    error_retryable: bool | None = None
    skip_reason: str | None = None
    attempts: int = 0
    started_at: str | None = None
    finished_at: str | None = None
    duration_ms: int | None = None
    approval_request: "ApprovalRequest | None" = None
    approval: "ApprovalDecision | None" = None


class RunEvent(BaseModel):
    at: str = Field(default_factory=now_iso)
    type: EventType
    step_id: str | None = None
    tool: str | None = Field(default=None, description="Tool of the step, e.g. issue_refund")
    message: str


class ApprovalRequest(BaseModel):
    """What a reviewer sees: the exact action that will run if they approve.

    `inputs` are the step's inputs with every reference already filled in,
    so for issue_refund it contains the full refund proposal.
    """

    approval_id: str = Field(description="Stable ID: apr_<run>_<step>, so it can be created idempotently")
    run_id: str
    step_id: str
    tool: str
    purpose: str
    risk_level: str
    reason: str
    requested_at: str = Field(default_factory=now_iso)
    inputs: dict[str, Any]


class ApprovalDecision(BaseModel):
    """A human decision (or an automatic expiry) that resumes a paused run."""

    step_id: str
    decision: Literal["approved", "rejected", "expired"]
    decided_by: str = Field(min_length=1, max_length=100)
    comment: str | None = Field(default=None, max_length=1000)
    decided_at: str = Field(default_factory=now_iso)

    @model_validator(mode="after")
    def rejection_needs_a_reason(self) -> "ApprovalDecision":
        if self.decision == "rejected" and len((self.comment or "").strip()) < 3:
            raise ValueError("A rejection needs a reason in `comment` (at least 3 characters)")
        return self


class WorkflowRun(BaseModel):
    """Everything about one run, as returned by the API."""

    run_id: str
    status: RunStatus
    goal: str
    domain: str
    role: str
    created_at: str
    updated_at: str
    stages: list[list[str]]
    steps: list[StepRun]
    events: list[RunEvent]
    plan: dict[str, Any] = Field(description="The validated plan this run executed")
    requested_by: str | None = Field(default=None, description="User who started the run")
    request_text: str | None = Field(default=None, description="The business request, in the user's words")
    planning: dict[str, Any] | None = Field(
        default=None, description="How the plan was made: by the LLM planner (model, attempts, tokens) or by hand"
    )

    def summary(self) -> "RunSummary":
        counts: dict[str, int] = {}
        for step in self.steps:
            counts[step.status] = counts.get(step.status, 0) + 1
        return RunSummary(
            run_id=self.run_id,
            status=self.status,
            goal=self.goal,
            domain=self.domain,
            role=self.role,
            created_at=self.created_at,
            updated_at=self.updated_at,
            step_counts=counts,
            requested_by=self.requested_by,
            request_text=self.request_text,
        )


class RunSummary(BaseModel):
    """One line of run history (no step details)."""

    run_id: str
    status: RunStatus
    goal: str
    domain: str
    role: str
    created_at: str
    updated_at: str
    step_counts: dict[str, int]
    requested_by: str | None = None
    request_text: str | None = Field(default=None, description="The request in the user's words (redacted)")
