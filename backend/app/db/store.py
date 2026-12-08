"""Run stores: where finished (or paused) runs and their audit events are kept.

Both stores offer the same three methods, so the engine works with
either one without knowing which it has:

    InMemoryRunStore   a dict; used by unit tests and when DATABASE_URL is empty
    PostgresRunStore   the real thing: workflow_runs + audit_events tables
"""

from datetime import datetime, timezone
from typing import Protocol

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.engine.models import RunEvent, RunSummary, WorkflowRun

from .models import AuditEventRow, RunRow


class RunStore(Protocol):
    async def save(self, run: WorkflowRun) -> None: ...

    async def get(self, run_id: str) -> WorkflowRun | None: ...

    async def list_runs(
        self, *, limit: int = 50, offset: int = 0, status: str | None = None, domain: str | None = None
    ) -> list[RunSummary]: ...


def _matches(run: WorkflowRun | RunSummary, status: str | None, domain: str | None) -> bool:
    return (status is None or run.status == status) and (domain is None or run.domain == domain)


class InMemoryRunStore:
    def __init__(self) -> None:
        self._runs: dict[str, WorkflowRun] = {}

    async def save(self, run: WorkflowRun) -> None:
        self._runs[run.run_id] = run.model_copy(deep=True)

    async def get(self, run_id: str) -> WorkflowRun | None:
        run = self._runs.get(run_id)
        return run.model_copy(deep=True) if run else None

    async def list_runs(self, *, limit=50, offset=0, status=None, domain=None) -> list[RunSummary]:
        runs = sorted(self._runs.values(), key=lambda r: r.created_at, reverse=True)
        matching = [r.summary() for r in runs if _matches(r, status, domain)]
        return matching[offset : offset + limit]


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
                events=[
                    RunEvent(at=_to_iso(e.at), type=e.type, step_id=e.step_id, message=e.message)
                    for e in events
                ],
            )

    async def list_runs(self, *, limit=50, offset=0, status=None, domain=None) -> list[RunSummary]:
        query = select(RunRow).order_by(RunRow.created_at.desc()).limit(limit).offset(offset)
        if status is not None:
            query = query.where(RunRow.status == status)
        if domain is not None:
            query = query.where(RunRow.domain == domain)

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
                )
            )
        return summaries
