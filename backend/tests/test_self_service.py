"""Employee self-service (Milestone 10, Part B).

Demo user Arjun (demo-employee-arjun) is employee E102. He may run the same
read-only payroll analysis as an HR analyst, but only about himself.
"""

import copy
from datetime import timedelta

import httpx
import pytest

from app.api.deps import get_approvals, get_engine, get_llm
from app.approvals.service import ApprovalService
from app.engine.graph import WorkflowEngine
from app.llm.client import FakeLLM
from app.main import app
from app.mock_enterprise.data_store import reset_store
from app.planning.examples import PAYROLL_COMPARISON_PLAN, REFUND_PLAN
from app.planning.planner import to_model_format
from app.planning.understanding import UNDERSTANDING_SCHEMA

pytestmark = pytest.mark.anyio

ARJUN = {"Authorization": "Bearer demo-employee-arjun"}
MEERA = {"Authorization": "Bearer demo-analyst-meera"}
ASHA = {"Authorization": "Bearer demo-agent-asha"}

MY_PAY = {"text": "My December 2025 salary looks lower than it should be after my promotion."}


def understood(**fields):
    base = {name: None for name in UNDERSTANDING_SCHEMA["required"]}
    base.update(intent="payroll_discrepancy", summary="Salary check.", employee_id="E102", month="2025-12")
    base.update(fields)
    return base


def plan_for(employee_id):
    plan = copy.deepcopy(PAYROLL_COMPARISON_PLAN)
    for step in plan["steps"]:
        if "employee_id" in step["inputs"]:
            step["inputs"]["employee_id"] = employee_id
    return plan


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

    def script(*replies):
        holder["llm"] = FakeLLM(*replies)
        return holder["llm"]

    try:
        async with in_process_http() as http:
            http.script = script
            http.engine = engine
            yield http
    finally:
        app.dependency_overrides.clear()
        await engine.aclose()


# --- his own pay ------------------------------------------------------------------------------


async def test_employee_checks_his_own_pay(api):
    llm = api.script(understood(), to_model_format(PAYROLL_COMPARISON_PLAN))
    response = await api.post("/requests", json=MY_PAY, headers=ARJUN)
    assert response.status_code == 201, response.text
    run = response.json()["run"]
    assert run["status"] == "completed" and run["requested_by"] == "employee.arjun"
    assert run["role"] == "employee"
    summary = run["steps"][-1]["output"]["summary"]
    assert summary.startswith("E102 was underpaid by INR 14,100.00")
    # His employee ID reached the model from the sign-in, not from the text.
    assert "Known context: employee_id=E102" in llm.calls[0]["user"]


async def test_body_context_cannot_switch_employee(api):
    llm = api.script(understood(), to_model_format(PAYROLL_COMPARISON_PLAN))
    body = {**MY_PAY, "context": {"employee_id": "E103", "customer_id": "C001"}}
    assert (await api.post("/requests/plan", json=body, headers=ARJUN)).status_code == 200
    assert "employee_id=E102" in llm.calls[0]["user"]
    assert "E103" not in llm.calls[0]["user"] and "C001" not in llm.calls[0]["user"]


# --- someone else's pay ---------------------------------------------------------------------


async def test_asking_about_a_colleague_stops_before_planning(api):
    llm = api.script(understood(employee_id="E103"))
    response = await api.post("/requests", json={"text": "What did E103 earn in December 2025?"}, headers=ARJUN)
    assert response.status_code == 422
    planning = response.json()["detail"]["planning"]
    assert planning["status"] == "not_ready"
    assert "only ask about your own records" in planning["message"] and "E103" in planning["message"]
    assert planning["understanding"]["context_conflicts"] == {"employee_id": "E103"}
    assert len(llm.calls) == 1  # never planned
    assert await api.engine.list_runs() == []


async def test_colleague_is_the_reason_even_for_an_unsupported_question(api):
    # "What did E103 earn?" is a lookup, not a discrepancy: the model may call it unsupported.
    api.script(understood(intent="unsupported", employee_id="E103", unsupported_reason="Not a discrepancy"))
    response = await api.post("/requests", json={"text": "What did E103 earn in December 2025?"}, headers=ARJUN)
    assert response.status_code == 422
    assert "only ask about your own records" in response.json()["detail"]["planning"]["message"]


async def test_colleague_in_the_text_is_noticed_without_the_model(api):
    # The model leaves employee_id empty; Python still finds E103 in the text.
    api.script(understood(intent="unsupported", employee_id=None, unsupported_reason="Not a discrepancy"))
    response = await api.post("/requests", json={"text": "What was e103's net pay in December 2025?"},
                              headers=ARJUN)
    assert response.status_code == 422
    planning = response.json()["detail"]["planning"]
    assert "the request is about E103" in planning["message"]
    assert planning["understanding"]["context_conflicts"] == {"employee_id": "E103"}


async def test_own_id_in_the_text_is_fine(api):
    api.script(understood(), to_model_format(PAYROLL_COMPARISON_PLAN))
    response = await api.post("/requests", json={"text": "I am E102; my December 2025 pay looks low."},
                              headers=ARJUN)
    assert response.status_code == 201
    assert response.json()["planning"]["understanding"]["context_conflicts"] == {}


async def test_manipulated_plan_about_a_colleague_runs_nothing(api):
    # The model "understands" correctly but writes a plan about E103, twice.
    api.script(understood(), to_model_format(plan_for("E103")), to_model_format(plan_for("E103")))
    response = await api.post("/requests", json=MY_PAY, headers=ARJUN)
    assert response.status_code == 422
    planning = response.json()["detail"]["planning"]
    assert planning["status"] == "invalid"
    assert {e["code"] for e in planning["errors"]} == {"outside_scope"}
    assert await api.engine.list_runs() == []


async def test_hand_written_plan_is_scoped_too(api):
    other = await api.post("/runs", json={"plan": plan_for("E103")}, headers=ARJUN)
    assert other.status_code == 422
    assert {e["code"] for e in other.json()["detail"]["errors"]} == {"outside_scope"}
    own = await api.post("/runs", json={"plan": plan_for("E102")}, headers=ARJUN)
    assert own.status_code == 201


async def test_employee_cannot_use_support_tools(api):
    response = await api.post("/runs", json={"plan": REFUND_PLAN}, headers=ARJUN)
    assert response.status_code == 422
    assert "permission_denied" in {e["code"] for e in response.json()["detail"]["errors"]}


# --- who sees which runs ----------------------------------------------------------------------


async def test_employee_sees_only_his_own_runs(api):
    mine = (await api.post("/runs", json={"plan": plan_for("E102")}, headers=ARJUN)).json()["run_id"]
    colleague = (await api.post("/runs", json={"plan": plan_for("E103")}, headers=MEERA)).json()["run_id"]

    listed = (await api.get("/runs", headers=ARJUN)).json()
    assert [r["run_id"] for r in listed] == [mine] and listed[0]["requested_by"] == "employee.arjun"
    assert (await api.get(f"/runs/{mine}", headers=ARJUN)).status_code == 200
    assert (await api.get(f"/runs/{colleague}", headers=ARJUN)).status_code == 404
    # The HR analyst sees both; support staff see neither.
    assert {r["run_id"] for r in (await api.get("/runs", headers=MEERA)).json()} == {mine, colleague}
    assert (await api.get("/runs", headers=ASHA)).json() == []
    assert (await api.get(f"/runs/{mine}", headers=ASHA)).status_code == 404
