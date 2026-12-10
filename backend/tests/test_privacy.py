"""Personal data never leaves the HR system through this platform (Milestone 10, Part A).

Two kinds of protection are tested:
  * data minimisation: tools never return bank account, PAN or email fields
  * redaction: numbers a user types into a request are replaced before the
    text reaches the model, a run record, the audit trail or an approval
"""

import json
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.api.deps import get_approvals, get_engine, get_llm
from app.approvals.service import ApprovalService
from app.db.setup import open_postgres
from app.engine.graph import WorkflowEngine
from app.llm.client import FakeLLM
from app.main import app
from app.mock_enterprise.data_store import reset_store
from app.planning.examples import PAYROLL_COMPARISON_PLAN, REFUND_PLAN
from app.planning.planner import to_model_format
from app.planning.understanding import UNDERSTANDING_SCHEMA, understand_request
from app.planning.validator import validate_plan
from app.security.redaction import redact

pytestmark = pytest.mark.anyio

HR = json.loads(Path("app/mock_enterprise/data/hr.json").read_text(encoding="utf-8"))
SENSITIVE = [v for e in HR["employees"] for v in (e["bank_account_number"], e["pan_number"], e["email"])]

LEAKY_REQUEST = ("E102 says his December 2025 pay was short. His PAN is AAAPS0102B, account 000111222102, "
                 "phone 9876543210, email arjun.sharma@example.com.")


def leaks(blob) -> list[str]:
    dumped = blob if isinstance(blob, str) else json.dumps(blob, default=str)
    return [value for value in SENSITIVE + ["9876543210"] if value in dumped]


# --- redaction ------------------------------------------------------------------------------


@pytest.mark.parametrize("original, expected, kinds", [
    ("PAN AAAPS0102B", "PAN [PAN]", ["PAN"]),
    ("pan aaaps0102b", "pan [PAN]", ["PAN"]),
    ("account 000111222102", "account [BANK_ACCOUNT]", ["BANK_ACCOUNT"]),
    ("phone +91 98765 43210", "phone [PHONE]", ["PHONE"]),
    ("call 9876543210", "call [PHONE]", ["PHONE"]),
    ("card 4111 1111 1111 1111", "card [CARD]", ["CARD"]),
    ("aadhaar 1234 5678 9012", "aadhaar [AADHAAR]", ["AADHAAR"]),
    ("ifsc HDFC0001234", "ifsc [IFSC]", ["IFSC"]),
    ("mail arjun.sharma@example.com", "mail [EMAIL]", ["EMAIL"]),
])
def test_personal_data_is_replaced(original, expected, kinds):
    assert redact(original) == (expected, kinds)


@pytest.mark.parametrize("safe", [
    "Refund ORD-1001 for customer C001: INR 72,000 (72000.00), not 150000.",
    "Check E102's salary for 2025-12; he was promoted on 2025-12-01.",
    "Order 12345678 arrived 10 days ago.",
])
def test_ids_amounts_and_dates_are_kept(safe):
    assert redact(safe) == (safe, [])


def test_a_long_number_that_is_not_a_card_is_still_removed():
    # Fails the card checksum, so it is treated as an account number instead.
    assert redact("ref 4111111111111112") == ("ref [BANK_ACCOUNT]", ["BANK_ACCOUNT"])


# --- the model never sees it ---------------------------------------------------------------------


def understood(**fields):
    base = {name: None for name in UNDERSTANDING_SCHEMA["required"]}
    base.update(fields)
    return base


PAYROLL_ANSWER = understood(intent="payroll_discrepancy", summary="Salary check for E102.",
                            employee_id="E102", month="2025-12")


async def test_understanding_redacts_before_calling_the_model():
    llm = FakeLLM(PAYROLL_ANSWER)
    result = await understand_request(llm, LEAKY_REQUEST)
    assert leaks(llm.calls) == []
    assert "[PAN]" in llm.calls[0]["user"] and "[BANK_ACCOUNT]" in llm.calls[0]["user"]
    assert result.request_text.startswith("E102 says his December 2025 pay was short. His PAN is [PAN]")
    assert result.redacted == ["BANK_ACCOUNT", "EMAIL", "PAN", "PHONE"]
    assert result.details.employee_id == "E102"  # our own IDs survive


# --- nothing is stored ----------------------------------------------------------------------------


def in_process_http() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


@pytest.fixture
async def api(registry):
    reset_store()
    engine = WorkflowEngine(registry, in_process_http, retry_base_delay=0)
    service = ApprovalService(engine, engine.store, ttl=timedelta(hours=24))
    holder = {"llm": FakeLLM()}
    app.dependency_overrides.update({get_engine: lambda: engine, get_approvals: lambda: service,
                                     get_llm: lambda: holder["llm"]})
    try:
        async with in_process_http() as http:
            http.holder = holder
            yield http
    finally:
        app.dependency_overrides.clear()
        await engine.aclose()


ANALYST = {"Authorization": "Bearer demo-analyst-meera"}


async def test_payroll_request_leaks_nothing_anywhere(api):
    llm = api.holder["llm"] = FakeLLM(PAYROLL_ANSWER, to_model_format(PAYROLL_COMPARISON_PLAN))
    response = await api.post("/requests", json={"text": LEAKY_REQUEST}, headers=ANALYST)
    assert response.status_code == 201, response.text

    body = response.json()
    run = body["run"]
    assert run["status"] == "completed"
    assert leaks(llm.calls) == []  # prompts
    assert leaks(body) == []  # what the API returned: understanding, plan, run, tool outputs
    stored = (await api.get(f"/runs/{run['run_id']}", headers=ANALYST)).json()
    assert leaks(stored) == []  # the stored run, including its timeline
    assert "[PAN]" in stored["request_text"] and stored["planning"]["redacted"] == [
        "BANK_ACCOUNT", "EMAIL", "PAN", "PHONE"]
    # The employee lookup returned a profile without the HR system's sensitive fields.
    employee = next(s for s in stored["steps"] if s["tool"] == "get_employee")["output"]
    assert employee["full_name"] == "Arjun Sharma"
    assert not {"bank_account_number", "pan_number", "email"} & set(employee)


async def test_hand_written_run_text_is_redacted(api):
    response = await api.post("/runs", json={"plan": PAYROLL_COMPARISON_PLAN, "request_text": LEAKY_REQUEST},
                              headers=ANALYST)
    assert response.status_code == 201 and leaks(response.json()) == []


async def test_reviewer_comment_is_redacted(api):
    agent, supervisor = {"Authorization": "Bearer demo-agent-asha"}, {"Authorization": "Bearer demo-supervisor-vikram"}
    run = (await api.post("/runs", json={"plan": REFUND_PLAN}, headers=agent)).json()
    [approval] = (await api.get("/approvals", params={"run_id": run["run_id"]}, headers=supervisor)).json()
    decided = await api.post(f"/approvals/{approval['approval_id']}/decision", headers=supervisor,
                             json={"decision": "approve", "comment": "Verified, customer phone 9876543210"})
    assert decided.status_code == 200
    assert decided.json()["approval"]["comment"] == "Verified, customer phone [PHONE]"
    assert leaks(decided.json()) == []


# --- PostgreSQL: scan every stored row ---------------------------------------------------------


async def test_nothing_sensitive_is_written_to_postgres(registry, test_db_url, wipe):
    reset_store()
    async with open_postgres(test_db_url) as (store, checkpointer):
        await wipe(test_db_url)
        engine = WorkflowEngine(registry, in_process_http, checkpointer=checkpointer, store=store)
        plan = validate_plan(PAYROLL_COMPARISON_PLAN, registry=registry, role="hr_analyst").plan
        request_text, _ = redact(LEAKY_REQUEST)
        await engine.start(plan, requested_by="analyst.meera", request_text=request_text)
        await engine.aclose()

    db = create_async_engine(test_db_url)
    try:
        async with db.connect() as conn:
            dumps = []
            for table in ("workflow_runs", "audit_events", "approvals", "checkpoint_writes"):
                rows = (await conn.execute(text(f"SELECT * FROM {table}"))).all()
                dumps.append(repr(rows))
            blobs = (await conn.execute(text("SELECT blob FROM checkpoint_blobs"))).scalars().all()
            dumps.append(repr([bytes(b) if b is not None else b"" for b in blobs]))
    finally:
        await db.dispose()
    everything = "\n".join(dumps)
    assert "Arjun Sharma" in everything  # the scan really sees stored data
    assert leaks(everything) == []
