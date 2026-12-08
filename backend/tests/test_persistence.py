"""PostgreSQL persistence tests (Milestone 6).

These use the separate database `ai_workflow_test` (created by
scripts/check_db.py), never your demo database `ai_workflow`.
They are skipped when DATABASE_URL is not configured.
"""

import asyncio
import sys

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import get_settings
from app.db.setup import ensure_compatible_event_loop, open_postgres
from app.engine.graph import WorkflowEngine
from app.main import app
from app.mock_enterprise.data_store import reset_store
from app.planning.examples import PAYROLL_COMPARISON_PLAN, SUPPORT_REPLACEMENT_PLAN
from app.planning.validator import validate_plan

pytestmark = pytest.mark.anyio

LOOP_OPTIONS = {"loop_factory": asyncio.SelectorEventLoop} if sys.platform == "win32" else {}
TEST_DATABASE = "ai_workflow_test"


def in_process_http() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


@pytest.fixture
def test_db_url() -> str:
    url = get_settings().database_url
    if not url:
        pytest.skip("DATABASE_URL is not set; PostgreSQL tests skipped")
    return make_url(url).set(database=TEST_DATABASE).render_as_string(hide_password=False)


async def wipe(url: str) -> None:
    engine = create_async_engine(url)
    async with engine.begin() as conn:
        await conn.execute(text(
            "TRUNCATE workflow_runs, audit_events, checkpoints, checkpoint_blobs, checkpoint_writes"
        ))
    await engine.dispose()


@pytest.fixture
async def pg(test_db_url):
    """(store, checkpointer) on a freshly emptied test database."""
    reset_store()
    async with open_postgres(test_db_url) as (store, checkpointer):
        await wipe(test_db_url)
        yield store, checkpointer


def make_engine(registry, store, checkpointer) -> WorkflowEngine:
    return WorkflowEngine(registry, in_process_http, store=store, checkpointer=checkpointer,
                          retry_base_delay=0)


async def run_plan(engine, plan, role):
    result = validate_plan(plan, registry=engine.registry, role=role)
    return await engine.start(result.plan)


async def count(url: str, sql: str, **params) -> int:
    engine = create_async_engine(url)
    async with engine.connect() as conn:
        value = (await conn.execute(text(sql), params)).scalar()
    await engine.dispose()
    return value


# --- run store ---------------------------------------------------------------------------


async def test_completed_run_is_stored(pg, registry, test_db_url):
    store, checkpointer = pg
    engine = make_engine(registry, store, checkpointer)
    run = await run_plan(engine, PAYROLL_COMPARISON_PLAN, "hr_analyst")

    assert await store.get(run.run_id) == run
    assert await count(test_db_url, "SELECT count(*) FROM workflow_runs") == 1
    events = await count(test_db_url, "SELECT count(*) FROM audit_events WHERE run_id = :r", r=run.run_id)
    assert events == len(run.events) == 12


async def test_timestamps_are_stored_in_utc(pg, registry):
    store, checkpointer = pg
    run = await run_plan(make_engine(registry, store, checkpointer), PAYROLL_COMPARISON_PLAN, "hr_analyst")
    stored = await store.get(run.run_id)
    assert stored.created_at == run.created_at and stored.created_at.endswith("+00:00")


async def test_saving_again_does_not_duplicate_events(pg, registry, test_db_url):
    store, checkpointer = pg
    run = await run_plan(make_engine(registry, store, checkpointer), PAYROLL_COMPARISON_PLAN, "hr_analyst")
    await store.save(run)
    await store.save(run)
    assert await count(test_db_url, "SELECT count(*) FROM audit_events") == len(run.events)


async def test_history_is_newest_first_and_filterable(pg, registry):
    store, checkpointer = pg
    engine = make_engine(registry, store, checkpointer)
    payroll = await run_plan(engine, PAYROLL_COMPARISON_PLAN, "hr_analyst")
    support = await run_plan(engine, SUPPORT_REPLACEMENT_PLAN, "support_agent")

    history = await store.list_runs()
    assert [r.run_id for r in history] == [support.run_id, payroll.run_id]
    assert history[0].step_counts == {"succeeded": 3, "awaiting_approval": 1, "pending": 1, "skipped": 1}

    waiting = await store.list_runs(status="awaiting_approval")
    assert [r.run_id for r in waiting] == [support.run_id]
    hr = await store.list_runs(domain="hr_payroll")
    assert [r.run_id for r in hr] == [payroll.run_id]
    assert len(await store.list_runs(limit=1)) == 1


async def test_unknown_run_is_none(pg):
    store, _ = pg
    assert await store.get("run_000000000000") is None


async def test_paused_run_survives_restart(registry, test_db_url):
    """Close every connection (like stopping the server), reopen, and the run is still there."""
    reset_store()
    async with open_postgres(test_db_url) as (store, checkpointer):
        await wipe(test_db_url)
        first = make_engine(registry, store, checkpointer)
        run = await run_plan(first, SUPPORT_REPLACEMENT_PLAN, "support_agent")
        await first.aclose()

    async with open_postgres(test_db_url) as (store, checkpointer):  # "restarted server"
        second = make_engine(registry, store, checkpointer)
        assert await second.get(run.run_id) == run

        # LangGraph's own checkpoint is also back, which Milestone 7 needs to resume.
        state = await second.graph.aget_state({"configurable": {"thread_id": run.run_id}})
        assert state.values["status"] == "awaiting_approval"
        assert state.values["steps"]["s4"]["status"] == "awaiting_approval"


# --- the real app startup, against the test database ---------------------------------------


@pytest.fixture
def live_client(test_db_url, monkeypatch):
    """Start the app with its real lifespan, pointed at the test database."""
    monkeypatch.setenv("DATABASE_URL", test_db_url)
    get_settings.cache_clear()
    reset_store()
    asyncio.run(wipe(test_db_url), loop_factory=LOOP_OPTIONS.get("loop_factory"))
    try:
        with TestClient(app, backend_options=LOOP_OPTIONS) as client:
            app.state.engine.http_factory = in_process_http  # call mock APIs in-process
            yield client
    finally:
        get_settings.cache_clear()


def test_api_stores_and_lists_runs(live_client):
    assert live_client.get("/health").json()["storage"] == "postgresql"

    created = live_client.post("/runs", json={"role": "hr_analyst", "plan": PAYROLL_COMPARISON_PLAN})
    assert created.status_code == 201
    run_id = created.json()["run_id"]

    history = live_client.get("/runs").json()
    assert [r["run_id"] for r in history] == [run_id]
    assert live_client.get(f"/runs/{run_id}").json()["status"] == "completed"
    assert live_client.get("/runs", params={"status": "failed"}).json() == []


def test_app_falls_back_to_memory_without_database(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "")
    get_settings.cache_clear()
    try:
        with TestClient(app) as client:
            assert client.get("/health").json()["storage"] == "memory"
    finally:
        get_settings.cache_clear()


@pytest.mark.skipif(sys.platform != "win32", reason="ProactorEventLoop only exists on Windows")
def test_wrong_event_loop_gives_a_clear_error():
    async def check():
        ensure_compatible_event_loop()

    with pytest.raises(RuntimeError, match="python run.py"):
        asyncio.run(check(), loop_factory=asyncio.ProactorEventLoop)
