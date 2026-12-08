"""The approval record kept for every step that paused for a human decision.

The engine's checkpoint knows a run is paused; this record adds what the
business needs around it: who asked, when it expires, who decided, when
and why, and whether the run was actually resumed afterwards.
"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, computed_field

ApprovalStatus = Literal["pending", "approved", "rejected", "expired"]


class Approval(BaseModel):
    approval_id: str
    run_id: str
    step_id: str
    tool: str
    domain: str
    status: ApprovalStatus = "pending"
    requested_by: str | None = Field(default=None, description="User who started the run")
    requested_at: datetime
    expires_at: datetime
    decided_by: str | None = None
    decided_at: datetime | None = None
    comment: str | None = None
    resumed_at: datetime | None = Field(default=None, description="When the run continued after the decision")
    resume_error: str | None = Field(default=None, description="Why the run could not be continued, if it failed")
    request: dict[str, Any] = Field(description="What the reviewer is asked to approve, including the exact inputs")

    @computed_field
    @property
    def risk_level(self) -> str:
        return self.request.get("risk_level", "")

    @computed_field
    @property
    def reason(self) -> str:
        return self.request.get("reason", "")

    @computed_field
    @property
    def purpose(self) -> str:
        return self.request.get("purpose", "")
