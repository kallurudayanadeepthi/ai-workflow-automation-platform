"""Run stores: where runs, their audit events and their approvals are kept.

Both stores offer the same methods, so the engine and the approval
service work with either one without knowing which they have:

    InMemoryRunStore   a dict; used by unit tests and when DATABASE_URL is empty
    PostgresRunStore   the real thing: workflow_runs + audit_events tables
"""

from collections.abc import Collection
from datetime import datetime, timezone
from typing import Protocol

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.approvals.models import Approval, ApprovalStatus
from app.engine.models import RunEvent, RunSummary, WorkflowRun

from .models import ApprovalRow, AuditEventRow, RunRow


class RunStore(Protocol):
    async def save(self, run: WorkflowRun) -> None: ...

    async def get(self, run_id: str) -> WorkflowRun | None: ...

    async def list_runs(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        status: str | None = None,
        domain: str | None = None,
        domains: Collection[str] | None = None,
        requested_by: str | None = None,
    ) -> list[RunSummary]: ...


class ApprovalStore(Protocol):
    async def create_approval(self, approval: Approval) -> Approval:
        """Store a new pending approval; if it already exists, return the stored one unchanged."""

    async def get_approval(self, approval_id: str) -> Approval | None: ...

    async def list_approvals(
        self,
        *,
        status: ApprovalStatus | None = None,
        domains: Collection[str] | None = None,
        requested_by: str | None = None,
        run_id: str | None = None,
        limit: int = 50,
    ) -> list[Approval]: ...

    async def decide_approval(
        self, approval_id: str, *, status: ApprovalStatus, decided_by: str, decided_at: datetime,
        comment: str | None,
    ) -> Approval | None:
        """Record a decision ONLY if the approval is still pending (atomic).

        Returns None when someone else decided first, so two simultaneous
        decisions can never both succeed.
        """

    async def record_resume(
        self, approval_id: str, *, resumed_at: datetime | None = None, resume_error: str | None = None
    ) -> None: ...


def _matches(run: WorkflowRun, status, domain, domains, requested_by) -> bool:
    return (
        (status is None or run.status == status)
        and (domain is None or run.domain == domain)
        and (domains is None or run.domain in domains)
        and (requested_by is None or run.requested_by == requested_by)
    )


def _approval_matches(a: Approval, status, domains, requested_by, run_id) -> bool:
    return (
        (status is None or a.status == status)
        and (domains is None or a.domain in domains)
        and (requested_by is None or a.requested_by == requested_by)
        and (run_id is None or a.run_id == run_id)
    )


class InMemoryRunStore:
    """Keeps everything in dicts. Methods never await mid-update, so each
    one runs without interruption on the event loop (that is what makes
    decide_approval atomic here)."""

    def __init__(self) -> None:
        self._runs: dict[str, WorkflowRun] = {}
        self._approvals: dict[str, Approval] = {}

    async def save(self, run: WorkflowRun) -> None:
        self._runs[run.run_id] = run.model_copy(deep=True)

    async def get(self, run_id: str) -> WorkflowRun | None:
        run = self._runs.get(run_id)
        return run.model_copy(deep=True) if run else None

    async def list_runs(
        self, *, limit=50, offset=0, status=None, domain=None, domains=None, requested_by=None
    ) -> list[RunSummary]:
        runs = sorted(self._runs.values(), key=lambda r: r.created_at, reverse=True)
        matching = [r.summary() for r in runs if _matches(r, status, domain, domains, requested_by)]
        return matching[offset : offset + limit]

    async def create_approval(self, approval: Approval) -> Approval:
        existing = self._approvals.get(approval.approval_id)
        if existing is None:
            existing = self._approvals[approval.approval_id] = approval.model_copy(deep=True)
        return existing.model_copy(deep=True)

    async def get_approval(self, approval_id: str) -> Approval | None:
        approval = self._approvals.get(approval_id)
        return approval.model_copy(deep=True) if approval else None

    async def list_approvals(self, *, status=None, domains=None, requested_by=None, run_id=None, limit=50):
        approvals = sorted(self._approvals.values(), key=lambda a: a.requested_at, reverse=True)
        matching = [a for a in approvals if _approval_matches(a, status, domains, requested_by, run_id)]
        return [a.model_copy(deep=True) for a in matching[:limit]]

    async def decide_approval(self, approval_id, *, status, decided_by, decided_at, comment):
        approval = self._approvals.get(approval_id)
        if approval is None or approval.status != "pending":
            return None
        approval.status, approval.decided_by = status, decided_by
        approval.decided_at, approval.comment = decided_at, comment
        return approval.model_copy(deep=True)

    async def record_resume(self, approval_id, *, resumed_at=None, resume_error=None) -> None:
        approval = self._approvals[approval_id]
        approval.resumed_at, approval.resume_error = resumed_at, resume_error


# --- PostgreSQL ----------------------------------------------------------------------


def _to_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _to_iso(value: datetime) -> str:
    # PostgreSQL returns times in the server's time zone; normalise to UTC
    # so a value reads back exactly as it was written.
    return value.astimezone(timezone.utc).isoformat()


class PostgresRunStore:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def save(self, run: WorkflowRun) -> None:
        """Insert or update the run row, then append any events not stored yet.

        Safe to call repeatedly for the same run (for example after each
        pause and resume): the row is updated in place and only new events
        are added, because events are numbered and (run_id, seq) is unique.
        """
        values = {
            "run_id": run.run_id,
            "goal": run.goal,
            "domain": run.domain,
            "role": run.role,
            "status": run.status,
            "plan": run.plan,
            "stages": run.stages,
            "steps": [s.model_dump(mode="json") for s in run.steps],
            "created_at": _to_datetime(run.created_at),
            "updated_at": _to_datetime(run.updated_at),
            "requested_by": run.requested_by,
            "request_text": run.request_text,
            "planning": run.planning,
        }
        upsert = insert(RunRow).values(**values)
        upsert = upsert.on_conflict_do_update(
            index_elements=[RunRow.run_id],
            set_={k: upsert.excluded[k] for k in ("status", "steps", "updated_at")},
        )

        async with self._sessions.begin() as session:  # one transaction: all or nothing
            await session.execute(upsert)
            stored = await session.scalar(
                select(func.count()).select_from(AuditEventRow).where(AuditEventRow.run_id == run.run_id)
            )
            new_events = [
                AuditEventRow(
                    run_id=run.run_id,
                    seq=seq,
                    at=_to_datetime(event.at),
                    type=event.type,
                    step_id=event.step_id,
                    tool=event.tool,
                    message=event.message,
                )
                for seq, event in enumerate(run.events)
                if seq >= (stored or 0)
            ]
            session.add_all(new_events)

    async def get(self, run_id: str) -> WorkflowRun | None:
        async with self._sessions() as session:
            row = await session.get(RunRow, run_id)
            if row is None:
                return None
            events = await session.scalars(
                select(AuditEventRow).where(AuditEventRow.run_id == run_id).order_by(AuditEventRow.seq)
            )
            return WorkflowRun(
                run_id=row.run_id,
                status=row.status,
                goal=row.goal,
                domain=row.domain,
                role=row.role,
                created_at=_to_iso(row.created_at),
                updated_at=_to_iso(row.updated_at),
                stages=row.stages,
                steps=row.steps,
                plan=row.plan,
                requested_by=row.requested_by,
                request_text=row.request_text,
                planning=row.planning,
                events=[
                    RunEvent(at=_to_iso(e.at), type=e.type, step_id=e.step_id, tool=e.tool, message=e.message)
                    for e in events
                ],
            )

    async def list_runs(
        self, *, limit=50, offset=0, status=None, domain=None, domains=None, requested_by=None
    ) -> list[RunSummary]:
        query = select(RunRow).order_by(RunRow.created_at.desc()).limit(limit).offset(offset)
        if status is not None:
            query = query.where(RunRow.status == status)
        if domain is not None:
            query = query.where(RunRow.domain == domain)
        if domains is not None:
            query = query.where(RunRow.domain.in_(list(domains)))
        if requested_by is not None:
            query = query.where(RunRow.requested_by == requested_by)

        async with self._sessions() as session:
            rows = (await session.scalars(query)).all()

        summaries = []
        for row in rows:
            counts: dict[str, int] = {}
            for step in row.steps:
                counts[step["status"]] = counts.get(step["status"], 0) + 1
            summaries.append(
                RunSummary(
                    run_id=row.run_id,
                    status=row.status,
                    goal=row.goal,
                    domain=row.domain,
                    role=row.role,
                    created_at=_to_iso(row.created_at),
                    updated_at=_to_iso(row.updated_at),
                    step_counts=counts,
                    requested_by=row.requested_by,
                    request_text=row.request_text,
                )
            )
        return summaries

    # --- approvals ------------------------------------------------------------------

    async def create_approval(self, approval: Approval) -> Approval:
        values = approval.model_dump(exclude={"risk_level", "reason", "purpose"})
        # Creating the same approval twice is harmless: the second insert does nothing.
        statement = insert(ApprovalRow).values(**values).on_conflict_do_nothing()
        async with self._sessions.begin() as session:
            await session.execute(statement)
        stored = await self.get_approval(approval.approval_id)
        assert stored is not None
        return stored

    async def get_approval(self, approval_id: str) -> Approval | None:
        async with self._sessions() as session:
            row = await session.get(ApprovalRow, approval_id)
            return _approval(row) if row else None

    async def list_approvals(self, *, status=None, domains=None, requested_by=None, run_id=None, limit=50):
        query = select(ApprovalRow).order_by(ApprovalRow.requested_at.desc()).limit(limit)
        if status is not None:
            query = query.where(ApprovalRow.status == status)
        if domains is not None:
            query = query.where(ApprovalRow.domain.in_(list(domains)))
        if requested_by is not None:
            query = query.where(ApprovalRow.requested_by == requested_by)
        if run_id is not None:
            query = query.where(ApprovalRow.run_id == run_id)
        async with self._sessions() as session:
            return [_approval(row) for row in (await session.scalars(query)).all()]

    async def decide_approval(self, approval_id, *, status, decided_by, decided_at, comment):
        # "WHERE status = 'pending'" makes this a compare-and-set: PostgreSQL
        # locks the row, so if two reviewers decide at the same moment only
        # one UPDATE matches; the other gets no row back.
        statement = (
            update(ApprovalRow)
            .where(ApprovalRow.approval_id == approval_id, ApprovalRow.status == "pending")
            .values(status=status, decided_by=decided_by, decided_at=decided_at, comment=comment)
            .returning(ApprovalRow)
        )
        async with self._sessions.begin() as session:
            row = (await session.scalars(statement)).one_or_none()
            return _approval(row) if row else None

    async def record_resume(self, approval_id, *, resumed_at=None, resume_error=None) -> None:
        statement = (
            update(ApprovalRow)
            .where(ApprovalRow.approval_id == approval_id)
            .values(resumed_at=resumed_at, resume_error=resume_error)
        )
        async with self._sessions.begin() as session:
            await session.execute(statement)


def _utc(value: datetime | None) -> datetime | None:
    return value.astimezone(timezone.utc) if value else None


def _approval(row: ApprovalRow) -> Approval:
    return Approval(
        approval_id=row.approval_id,
        run_id=row.run_id,
        step_id=row.step_id,
        tool=row.tool,
        domain=row.domain,
        status=row.status,
        requested_by=row.requested_by,
        requested_at=_utc(row.requested_at),
        expires_at=_utc(row.expires_at),
        decided_by=row.decided_by,
        decided_at=_utc(row.decided_at),
        comment=row.comment,
        resumed_at=_utc(row.resumed_at),
        resume_error=row.resume_error,
        request=row.request,
    )
