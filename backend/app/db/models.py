"""Database tables owned by this application (SQLAlchemy 2.0 style).

workflow_runs   one row per run: what was asked, by which role, the
                validated plan, the latest state of every step.
audit_events    an append-only timeline: one row per thing that happened.
                Rows are only ever inserted, never updated or deleted
                (except when the whole run is deleted).

LangGraph also creates its own checkpoint tables (checkpoints,
checkpoint_blobs, checkpoint_writes, checkpoint_migrations); those hold
the engine's internal state so a paused run can resume.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class RunRow(Base):
    __tablename__ = "workflow_runs"

    run_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    goal: Mapped[str] = mapped_column(Text)
    domain: Mapped[str] = mapped_column(String(32), index=True)
    role: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(32), index=True)
    # JSONB stores JSON in a binary format PostgreSQL can search and index.
    plan: Mapped[dict[str, Any]] = mapped_column(JSONB)
    stages: Mapped[list[Any]] = mapped_column(JSONB)
    steps: Mapped[list[Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AuditEventRow(Base):
    __tablename__ = "audit_events"
    # The same event can never be stored twice for a run.
    __table_args__ = (UniqueConstraint("run_id", "seq", name="uq_audit_events_run_seq"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("workflow_runs.run_id", ondelete="CASCADE"), index=True
    )
    seq: Mapped[int] = mapped_column(comment="Position of the event within its run, from 0")
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    type: Mapped[str] = mapped_column(String(40), index=True)
    step_id: Mapped[str | None] = mapped_column(String(32))
    message: Mapped[str] = mapped_column(Text)
