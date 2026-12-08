"""Open PostgreSQL connections for the app (and the tests).

Two connection pools are opened against the same database:
  * SQLAlchemy (async) for our own tables, workflow_runs and audit_events.
  * psycopg_pool for LangGraph's AsyncPostgresSaver, which writes the
    engine checkpoints. LangGraph talks to psycopg directly.

Tables are created if they are missing. A larger project would manage
schema changes with a migration tool such as Alembic.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from .models import Base
from .store import PostgresRunStore


def ensure_compatible_event_loop() -> None:
    """Fail fast, with a clear message, on Windows' default ProactorEventLoop.

    psycopg's async mode needs a SelectorEventLoop. On Windows, uvicorn picks
    the Proactor loop unless told otherwise, so the server must be started
    with `python run.py`, which selects the right loop.
    """
    proactor = getattr(asyncio, "ProactorEventLoop", None)  # only exists on Windows
    if proactor is not None and isinstance(asyncio.get_running_loop(), proactor):
        raise RuntimeError(
            "PostgreSQL async access cannot run on Windows' ProactorEventLoop. "
            "Start the server with `python run.py` (it selects a compatible event loop)."
        )


def _libpq_url(database_url: str) -> str:
    """'postgresql+psycopg://...' (SQLAlchemy style) -> 'postgresql://...' (psycopg style)."""
    return make_url(database_url).set(drivername="postgresql").render_as_string(hide_password=False)


@asynccontextmanager
async def open_postgres(database_url: str) -> AsyncIterator[tuple[PostgresRunStore, AsyncPostgresSaver]]:
    """Yield (run store, LangGraph checkpointer); close everything on exit."""
    ensure_compatible_event_loop()

    sql_engine = create_async_engine(database_url, pool_pre_ping=True)
    try:
        async with sql_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        pool = AsyncConnectionPool(
            conninfo=_libpq_url(database_url),
            max_size=10,
            open=False,
            # Settings LangGraph's Postgres saver requires.
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        )
        async with pool:
            checkpointer = AsyncPostgresSaver(pool)
            await checkpointer.setup()  # creates/updates LangGraph's checkpoint tables
            sessions = async_sessionmaker(sql_engine, expire_on_commit=False)
            yield PostgresRunStore(sessions), checkpointer
    finally:
        await sql_engine.dispose()
