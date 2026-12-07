"""Records the engine keeps about a run: one StepRun per step, plus a timeline of events.

Everything is stored as plain JSON-friendly data so LangGraph can save it
in a checkpoint now, and Milestone 6 can write it to PostgreSQL.
"""

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field

StepStatus = Literal[
    "pending",  # not started yet
    "running",  # handed to run_step
    "succeeded",
    "failed",
    "skipped",  # condition false, or an upstream step was skipped/failed
    "awaiting_approval",  # needs a human decision before it can run
]
RunStatus = Literal["running", "completed", "failed", "awaiting_approval"]

EventType = Literal[
    "run_started",
    "step_started",
    "step_retrying",
    "step_succeeded",
    "step_failed",
    "step_skipped",
    "step_awaiting_approval",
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


class RunEvent(BaseModel):
    at: str = Field(default_factory=now_iso)
    type: EventType
    step_id: str | None = None
    message: str


class WorkflowRun(BaseModel):
    """Everything about one run, as returned by the API."""

    run_id: str
    status: RunStatus
    goal: str
    domain: str
    role: str
    stages: list[list[str]]
    steps: list[StepRun]
    events: list[RunEvent]
