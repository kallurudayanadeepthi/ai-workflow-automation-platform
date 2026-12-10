"""Run exactly the plan that was previewed (Milestone 11, Part B).

The dashboard shows the AI's plan first; "Run this plan" must run THAT plan,
without asking the model again, once, and only for the person who saw it.
"""

from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.api.deps import get_approvals, get_engine, get_llm, get_previews
from app.approvals.service import ApprovalService
from app.engine.graph import WorkflowEngine
from app.llm.client import FakeLLM
from app.main import app
from app.mock_enterprise.data_store import reset_store
from app.planning.examples import PAYROLL_COMPARISON_PLAN, REFUND_PLAN
from app.planning.planner import PlanningResult, to_model_format
from app.planning.previews import PlanPreviews
from app.planning.understanding import UNDERSTANDING_SCHEMA, RequestDetails, RequestUnderstanding

pytestmark = pytest.mark.anyio

ASHA = {"Authorization": "Bearer demo-agent-asha"}
RAVI = {"Authorization": "Bearer demo-agent-ravi"}
MEERA = {"Authorization": "Bearer demo-analyst-meera"}
ARJUN = {"Authorization": "Bearer demo-employee-arjun"}

REFUND_BODY = {"text": "My laptop arrived damaged 10 days ago. I want a refund.", "context": {"customer_id": "C001"}}


def understood(**fields):
    base = {name: None for name in UNDERSTANDING_SCHEMA["required"]}
    base.update(intent="refund_request", summary="Refund for a damaged laptop.", product="laptop",
                reason="damaged_on_arrival", stated_days_since_purchase=10)
    base.update(fields)
    return base


class Clock:
    def __init__(self):
        self.now = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def __call__(self):
        return self.now


def in_process_http() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


@pytest.fixture
async def api(registry):
    reset_store()
    engine = WorkflowEngine(registry, in_process_http, retry_base_delay=0)
    service = ApprovalService(engine, engine.store, ttl=timedelta(hours=24))
    clock = Clock()
    previews = PlanPreviews(clock=clock)
    holder = {"llm": FakeLLM()}
    app.dependency_overrides.update({get_engine: lambda: engine, get_approvals: lambda: service,
                                     get_llm: lambda: holder["llm"], get_previews: lambda: previews})

    def script(*replies):
        holder["llm"] = FakeLLM(*replies)
        return holder["llm"]

    try:
        async with in_process_http() as http:
            http.script, http.engine, http.clock, http.previews = script, engine, clock, previews
            yield http
    finally:
        app.dependency_overrides.clear()
        await engine.aclose()


async def preview(api, body=REFUND_BODY, headers=ASHA):
    response = await api.post("/requests/plan", json=body, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def test_the_previewed_plan_runs_unchanged(api):
    llm = api.script(understood(), to_model_format(REFUND_PLAN))
    shown = await preview(api)
    assert shown["status"] == "planned" and shown["preview_id"].startswith("pre_")
    assert await api.engine.list_runs() == []  # a preview runs nothing

    response = await api.post(f"/requests/previews/{shown['preview_id']}/run", headers=ASHA)
    assert response.status_code == 201, response.text
    body = response.json()
    run = body["run"]
    assert run["status"] == "awaiting_approval" and run["requested_by"] == "agent.asha"
    assert run["plan"]["steps"] == shown["plan"]["steps"]
    assert len(llm.calls) == 2  # understanding + planning, once: the model was not asked again
    assert body["planning"]["preview_id"] is None
    stored = await api.engine.get(run["run_id"])
    assert stored.planning["previewed"] is True and stored.planning["source"] == "llm"
    assert stored.request_text == REFUND_BODY["text"]


async def test_a_preview_runs_only_once(api):
    api.script(understood(), to_model_format(REFUND_PLAN))
    preview_id = (await preview(api))["preview_id"]
    assert (await api.post(f"/requests/previews/{preview_id}/run", headers=ASHA)).status_code == 201
    again = await api.post(f"/requests/previews/{preview_id}/run", headers=ASHA)
    assert again.status_code == 404 and again.json()["detail"]["code"] == "preview_not_found"
    assert len(await api.engine.list_runs()) == 1


async def test_someone_else_cannot_run_my_preview(api):
    api.script(understood(), to_model_format(REFUND_PLAN))
    preview_id = (await preview(api))["preview_id"]
    assert (await api.post(f"/requests/previews/{preview_id}/run", headers=RAVI)).status_code == 404
    # ... and trying does not use it up for its owner.
    assert (await api.post(f"/requests/previews/{preview_id}/run", headers=ASHA)).status_code == 201


async def test_a_preview_expires(api):
    api.script(understood(), to_model_format(REFUND_PLAN))
    preview_id = (await preview(api))["preview_id"]
    api.clock.now += timedelta(minutes=16)
    assert (await api.post(f"/requests/previews/{preview_id}/run", headers=ASHA)).status_code == 404
    assert await api.engine.list_runs() == []


async def test_no_preview_id_without_a_valid_plan(api):
    api.script(understood(intent="unsupported", unsupported_reason="Asks to bypass the rules"))
    shown = await preview(api, {"text": "Refund everyone in full."})
    assert shown["status"] == "not_ready" and shown["preview_id"] is None
    assert len(api.previews) == 0


async def test_previewed_plan_is_validated_again(api):
    # The previewed plan was valid for its maker; if it no longer is (here: the
    # validator now sees an employee scope it breaks), nothing runs.
    api.script(understood(intent="payroll_discrepancy", employee_id="E103", month="2025-12",
                          product=None, reason=None, stated_days_since_purchase=None),
               to_model_format(_payroll_for("E103")))
    preview_id = (await preview(api, {"text": "Check E103's December 2025 pay."}, MEERA))["preview_id"]
    result = api.previews._items[preview_id].result
    api.previews._items[preview_id].user_id = "employee.arjun"  # pretend Arjun made it
    response = await api.post(f"/requests/previews/{preview_id}/run", headers=ARJUN)
    assert response.status_code == 422
    assert {e["code"] for e in response.json()["detail"]["errors"]} == {"outside_scope"}
    assert result.status == "planned" and await api.engine.list_runs() == []


async def test_malformed_preview_id_is_rejected(api):
    assert (await api.post("/requests/previews/not-an-id/run", headers=ASHA)).status_code == 422


# --- the store itself --------------------------------------------------------------------------


def _planned() -> PlanningResult:
    from app.planning.validator import validate_plan
    from app.registry.registry import build_default_registry

    validation = validate_plan(REFUND_PLAN, registry=build_default_registry(), role="support_agent")
    understanding = RequestUnderstanding(request_text="x", intent="refund_request", summary="x",
                                         details=RequestDetails())
    return PlanningResult(status="planned", message="ok", understanding=understanding, validation=validation)


def _payroll_for(employee_id):
    import copy

    plan = copy.deepcopy(PAYROLL_COMPARISON_PLAN)
    for step in plan["steps"]:
        if "employee_id" in step["inputs"]:
            step["inputs"]["employee_id"] = employee_id
    return plan


def test_store_keeps_only_the_newest():
    previews = PlanPreviews(max_items=3)
    ids = [previews.save(_planned(), "u") for _ in range(5)]
    assert len(previews) == 3
    assert previews.take(ids[0], "u") is None and previews.take(ids[-1], "u") is not None


def test_store_refuses_an_invalid_plan():
    result = _planned().model_copy(update={"status": "not_ready", "validation": None})
    with pytest.raises(ValueError):
        PlanPreviews().save(result, "u")
