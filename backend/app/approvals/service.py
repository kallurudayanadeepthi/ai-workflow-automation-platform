"""The approval rules, in one place.

    start_run   run a validated plan for a signed-in user; if it pauses,
                open an approval record (with an expiry time)
    list_visible / get_visible   what a user may see
    decide      approve or reject, then resume the SAME run from its checkpoint
    recover     finish resuming a run whose decision was saved but whose
                resume did not complete (for example the server stopped)

Order of checks in decide (each one stops the request):
    404  approval not found (or in a domain the user cannot see)
    403  user may not approve in this domain
    403  user is the one who asked (four-eyes principle)
    409  already decided
    422  invalid decision (for example a rejection without a reason)
    409  expired (it is marked expired and the run is closed, nothing runs)
    409  someone else decided at the same moment (atomic update lost)
    409  the run's checkpoint is missing, so it cannot be resumed
"""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from pydantic import BaseModel, ValidationError

from app.db.store import ApprovalStore
from app.engine.graph import ResumeError, WorkflowEngine
from app.engine.models import ApprovalDecision, WorkflowRun
from app.planning.models import ValidatedPlan
from app.security.redaction import redact
from app.security.auth import APPROVAL_PERMISSION, User, can_approve, can_see_domain

from .models import Approval

logger = logging.getLogger(__name__)

SYSTEM_USER = "system"
_VERB = {"approve": "approved", "reject": "rejected"}


class ApprovalError(Exception):
    """A request the rules refuse. The API turns it into an HTTP error."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code, self.code, self.message = status_code, code, message


class DecisionOutcome(BaseModel):
    approval: Approval
    run: WorkflowRun


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ApprovalService:
    def __init__(
        self,
        engine: WorkflowEngine,
        store: ApprovalStore,
        *,
        ttl: timedelta = timedelta(hours=24),
        now: Callable[[], datetime] = _utcnow,
    ) -> None:
        self.engine = engine
        self.store = store
        self.ttl = ttl
        self.now = now  # tests replace this to move time forward

    # --- starting runs ------------------------------------------------------------

    async def start_run(
        self,
        plan: ValidatedPlan,
        user: User,
        request_text: str | None = None,
        planning: dict[str, Any] | None = None,
    ) -> WorkflowRun:
        run = await self.engine.start(
            plan, requested_by=user.user_id, request_text=request_text, planning=planning
        )
        await self._open_pending(run)
        return run

    async def _open_pending(self, run: WorkflowRun) -> None:
        """Create the approval record for the step the run is paused at, if any."""
        for step in run.steps:
            if step.status != "awaiting_approval" or step.approval_request is None:
                continue
            request = step.approval_request
            now = self.now()
            await self.store.create_approval(Approval(
                approval_id=request.approval_id,
                run_id=run.run_id,
                step_id=step.step_id,
                tool=step.tool,
                domain=run.domain,
                requested_by=run.requested_by,
                requested_at=now,
                expires_at=now + self.ttl,
                request=request.model_dump(mode="json"),
            ))

    # --- reading --------------------------------------------------------------------

    @staticmethod
    def _approvable_domains(user: User) -> list[str]:
        return [domain for domain in APPROVAL_PERMISSION if can_approve(user, domain)]

    def _visible(self, user: User, approval: Approval) -> bool:
        """Reviewers see every approval they could decide; others only their own requests."""
        if not can_see_domain(user, approval.domain):
            return False
        return can_approve(user, approval.domain) or approval.requested_by == user.user_id

    async def list_visible(
        self, user: User, *, status: str | None = None, run_id: str | None = None, limit: int = 50
    ) -> list[Approval]:
        await self.expire_overdue()
        domains = self._approvable_domains(user)
        if domains:
            return await self.store.list_approvals(status=status, run_id=run_id, domains=domains, limit=limit)
        return await self.store.list_approvals(
            status=status, run_id=run_id, requested_by=user.user_id, limit=limit
        )

    async def get_visible(self, user: User, approval_id: str) -> Approval:
        await self.expire_overdue()
        approval = await self.store.get_approval(approval_id)
        if approval is None or not self._visible(user, approval):
            raise ApprovalError(404, "not_found", f"Approval '{approval_id}' not found")
        return approval

    # --- deciding -------------------------------------------------------------------

    async def decide(self, user: User, approval_id: str, decision: str, comment: str | None) -> DecisionOutcome:
        approval = await self.store.get_approval(approval_id)
        if approval is None or not can_see_domain(user, approval.domain):
            raise ApprovalError(404, "not_found", f"Approval '{approval_id}' not found")
        if not can_approve(user, approval.domain):
            raise ApprovalError(
                403, "not_a_reviewer",
                f"{user.user_id} ({user.role}) may not approve {approval.domain} actions",
            )
        if approval.requested_by == user.user_id:
            raise ApprovalError(
                403, "own_request",
                "You started this run, so someone else must approve it (four-eyes principle)",
            )
        if approval.status != "pending":
            raise ApprovalError(
                409, "already_decided",
                f"Approval was already {approval.status} by {approval.decided_by} at {approval.decided_at}",
            )

        now = self.now()
        try:
            verdict = ApprovalDecision(
                step_id=approval.step_id,
                decision=_VERB[decision],
                decided_by=user.user_id,
                comment=redact((comment or "").strip())[0] or None,
                decided_at=now.isoformat(),
            )
        except (KeyError, ValidationError) as exc:
            message = "; ".join(e["msg"] for e in exc.errors()) if isinstance(exc, ValidationError) else str(exc)
            raise ApprovalError(422, "invalid_decision", message) from exc

        if now >= approval.expires_at:
            await self._expire(approval)
            raise ApprovalError(
                409, "expired",
                f"Approval expired at {approval.expires_at.isoformat()}; the action was not run",
            )

        decided = await self.store.decide_approval(
            approval_id, status=verdict.decision, decided_by=user.user_id, decided_at=now, comment=verdict.comment
        )
        if decided is None:  # someone else decided between our read and our update
            current = await self.store.get_approval(approval_id)
            raise ApprovalError(
                409, "already_decided",
                f"Approval was already {current.status} by {current.decided_by}" if current else "Already decided",
            )

        run = await self._resume(decided, verdict)
        return DecisionOutcome(approval=await self.store.get_approval(approval_id), run=run)

    async def _resume(self, approval: Approval, verdict: ApprovalDecision) -> WorkflowRun:
        """Continue the run from its checkpoint and record the outcome on the approval."""
        try:
            run = await self.engine.resume(approval.run_id, verdict)
        except ResumeError as exc:
            await self.store.record_resume(approval.approval_id, resume_error=f"{exc.code}: {exc}")
            raise ApprovalError(
                409, "checkpoint_unavailable",
                f"The decision was recorded but the run could not be resumed ({exc.code}): {exc}",
            ) from exc
        except Exception as exc:
            await self.store.record_resume(approval.approval_id, resume_error=f"error: {exc}")
            raise
        await self.store.record_resume(approval.approval_id, resumed_at=self.now())
        await self._open_pending(run)  # the run may pause again at a later step
        return run

    # --- expiry -------------------------------------------------------------------

    async def _expire(self, approval: Approval) -> None:
        hours = self.ttl.total_seconds() / 3600
        comment = f"No decision within {hours:g} hours"
        expired = await self.store.decide_approval(
            approval.approval_id, status="expired", decided_by=SYSTEM_USER, decided_at=self.now(), comment=comment
        )
        if expired is None:
            return  # decided by someone else meanwhile
        verdict = ApprovalDecision(
            step_id=approval.step_id, decision="expired", decided_by=SYSTEM_USER, comment=comment,
            decided_at=self.now().isoformat(),
        )
        try:
            await self._resume(expired, verdict)
        except ApprovalError as exc:
            logger.warning("Expired approval %s: %s", approval.approval_id, exc.message)

    async def expire_overdue(self) -> int:
        """Expire every pending approval past its deadline. Returns how many."""
        now = self.now()
        overdue = [a for a in await self.store.list_approvals(status="pending", limit=500) if now >= a.expires_at]
        for approval in overdue:
            await self._expire(approval)
        return len(overdue)

    # --- recovery -------------------------------------------------------------------

    async def recover(self, user: User, run_id: str) -> WorkflowRun:
        """Resume a run whose approval was decided but never resumed.

        This covers a crash between saving the decision and resuming the
        run. The stored decision is replayed; nobody decides twice.
        """
        stuck = [
            a for a in await self.store.list_approvals(run_id=run_id)
            if a.status != "pending" and a.resumed_at is None
        ]
        if not stuck:
            raise ApprovalError(409, "nothing_to_resume", f"Run '{run_id}' has no decided approval waiting to resume")
        approval = stuck[0]
        if not can_approve(user, approval.domain):
            raise ApprovalError(403, "not_a_reviewer", f"{user.user_id} may not resume {approval.domain} runs")

        pending = await self.engine.pending_approval(run_id)
        if pending is None or pending.step_id != approval.step_id:
            run = await self.engine.get(run_id)
            if run is None:
                raise ApprovalError(404, "not_found", f"Run '{run_id}' not found")
            step = next(s for s in run.steps if s.step_id == approval.step_id)
            if step.status == "awaiting_approval":
                # The run still says "paused" but its checkpoint is gone.
                message = "The run's checkpoint is missing, so it cannot be resumed"
                await self.store.record_resume(approval.approval_id, resume_error=f"unknown_run: {message}")
                raise ApprovalError(409, "checkpoint_unavailable", message)
            # Otherwise the resume had already gone through before the crash.
            await self.store.record_resume(approval.approval_id, resumed_at=self.now())
            return run

        verdict = ApprovalDecision(
            step_id=approval.step_id,
            decision=approval.status,
            decided_by=approval.decided_by or SYSTEM_USER,
            comment=approval.comment,
            decided_at=(approval.decided_at or self.now()).isoformat(),
        )
        return await self._resume(approval, verdict)
