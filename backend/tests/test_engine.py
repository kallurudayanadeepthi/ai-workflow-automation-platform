"""Tests for the workflow engine (Milestone 5).

Business scenarios use the real tools and example plans. Retry, timeout
and parallelism are tested with small fake tools, so failures can be
produced on demand.
"""

import asyncio
import copy
import time

import httpx
import pytest
from pydantic import BaseModel

from app.api.deps import get_approvals, get_engine
from app.approvals.service import ApprovalService
from app.engine.graph import WorkflowEngine
from app.engine.references import ReferenceResolutionError, condition_holds, resolve
from app.main import app
from app.mock_enterprise.data_store import get_store, reset_store
from app.planning.examples import PAYROLL_COMPARISON_PLAN, SUPPORT_REPLACEMENT_PLAN
from app.planning.models import Condition
from app.planning.validator import validate_plan
from app.registry.base import ToolContext, ToolExecutionError, tool
from app.registry.registry import ToolRegistry

pytestmark = pytest.mark.anyio


def in_process_http() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


def make_engine(registry, **options) -> WorkflowEngine:
    options.setdefault("retry_base_delay", 0)  # no waiting between retries in tests
    return WorkflowEngine(registry, in_process_http, **options)


async def run_plan(engine, plan, role):
    result = validate_plan(plan, registry=engine.registry, role=role)
    assert result.valid, result.errors
    return await engine.start(result.plan)


def by_id(run):
    return {s.step_id: s for s in run.steps}


@pytest.fixture
def engine(registry):
    reset_store()
    return make_engine(registry)


# --- business scenarios ------------------------------------------------------------


async def test_payroll_plan_runs_to_completion(engine):
    run = await run_plan(engine, PAYROLL_COMPARISON_PLAN, "hr_analyst")
    assert run.status == "completed"
    steps = by_id(run)
    assert all(s.status == "succeeded" and s.attempts == 1 for s in run.steps)
    assert steps["s5"].output["net_difference"] == "-14100.00"
    # References were filled in with real values before the tool ran.
    assert steps["s4"].resolved_inputs["working_days"] == 23
    assert steps["s4"].resolved_inputs["structure"]["grade"] == "G4"


async def test_support_plan_stops_for_approval(engine):
    run = await run_plan(engine, SUPPORT_REPLACEMENT_PLAN, "support_agent")
    steps = by_id(run)
    assert run.status == "awaiting_approval"
    assert [steps[s].status for s in ("s1", "s2", "s3")] == ["succeeded"] * 3
    assert steps["s4"].status == "awaiting_approval"
    assert steps["s5"].status == "pending"  # waits for s4
    assert steps["s6"].status == "skipped"  # eligible is true, so the "sorry" email is not sent
    # Nothing irreversible happened.
    assert get_store().replacements == {}
    assert get_store().notifications == []


async def test_ineligible_order_takes_the_other_branch(engine):
    plan = copy.deepcopy(SUPPORT_REPLACEMENT_PLAN)
    plan["steps"][0]["inputs"] = {"customer_id": "C002", "product_hint": "headphones"}
    for step in plan["steps"][4:]:
        step["inputs"]["customer_id"] = "C002"

    run = await run_plan(engine, plan, "support_agent")
    steps = by_id(run)
    assert run.status == "completed"
    assert steps["s3"].output["eligible"] is False  # delivered 45 days ago
    assert steps["s4"].status == "skipped" and "Condition not met" in steps["s4"].skip_reason
    assert steps["s5"].status == "skipped" and "s4" in steps["s5"].skip_reason
    assert steps["s6"].status == "succeeded"
    # The reference inside the message text was replaced with the real order ID.
    message = steps["s6"].output["message"]
    assert "We cannot offer a replacement for order ORD-1002" in message
    assert "delivered 45 days ago" in message and "within 30 days" in message
    assert len(get_store().notifications) == 1


async def test_failure_stops_the_run(engine):
    plan = copy.deepcopy(SUPPORT_REPLACEMENT_PLAN)
    plan["steps"][0]["inputs"]["product_hint"] = "sofa"  # C001 never bought a sofa

    run = await run_plan(engine, plan, "support_agent")
    steps = by_id(run)
    assert run.status == "failed"
    assert steps["s1"].status == "failed"
    assert steps["s1"].attempts == 1  # "no matching order" will not change on retry
    assert steps["s1"].error_retryable is False
    for sid in ("s2", "s3", "s4", "s5", "s6"):
        assert steps[sid].status == "skipped"
        assert "s1 failed" in steps[sid].skip_reason


async def test_run_can_be_read_back(engine):
    run = await run_plan(engine, PAYROLL_COMPARISON_PLAN, "hr_analyst")
    again = await engine.get(run.run_id)
    assert again == run
    assert await engine.get("run_000000000000") is None


async def test_timeline_records_every_step(engine):
    run = await run_plan(engine, PAYROLL_COMPARISON_PLAN, "hr_analyst")
    types = [e.type for e in run.events]
    assert types[0] == "run_started" and types[-1] == "run_finished"
    assert types.count("step_started") == 5 and types.count("step_succeeded") == 5


# --- retries, timeouts, parallelism (fake tools) ------------------------------------------


class Ping(BaseModel):
    delay: float = 0.0


class Pong(BaseModel):
    calls: int


def fake_tool(name, *, idempotent=True, fail_times=0, retryable=True):
    """A tool that fails its first `fail_times` calls, then succeeds."""
    calls = {"n": 0}

    @tool(name=name, description="Fake tool used by engine tests.", domain="hr_payroll",
          permission="payroll:read", risk_level="low", idempotent=idempotent)
    async def handler(args: Ping, ctx: ToolContext) -> Pong:
        calls["n"] += 1
        if calls["n"] <= fail_times:
            raise ToolExecutionError("temporary outage", retryable=retryable)
        await asyncio.sleep(args.delay)
        return Pong(calls=calls["n"])

    return handler


def single_step_plan(tool_name, **inputs):
    return {"goal": "Test plan", "domain": "hr_payroll",
            "steps": [{"id": "s1", "tool": tool_name, "inputs": inputs}]}


async def run_fake(spec, **options):
    engine = make_engine(ToolRegistry([spec]), **options)
    run = await run_plan(engine, single_step_plan(spec.name), "hr_analyst")
    return run, run.steps[0]


async def test_retryable_error_is_retried_until_success():
    run, step = await run_fake(fake_tool("flaky_read", fail_times=2))
    assert run.status == "completed"
    assert step.attempts == 3
    assert [e.type for e in run.events].count("step_retrying") == 2


async def test_retries_are_limited():
    run, step = await run_fake(fake_tool("always_down", fail_times=99))
    assert run.status == "failed"
    assert step.attempts == 3


async def test_non_idempotent_tool_is_never_retried():
    run, step = await run_fake(fake_tool("send_once", idempotent=False, fail_times=1))
    assert run.status == "failed"
    assert step.attempts == 1
    assert "not retried" in step.error


async def test_permanent_error_is_not_retried():
    run, step = await run_fake(fake_tool("bad_request", fail_times=1, retryable=False))
    assert step.status == "failed"
    assert step.attempts == 1


async def test_slow_step_times_out():
    spec = fake_tool("very_slow", idempotent=False)
    engine = make_engine(ToolRegistry([spec]), step_timeout=0.05)
    run = await run_plan(engine, single_step_plan("very_slow", delay=2), "hr_analyst")
    assert run.status == "failed"
    assert "Timed out" in run.steps[0].error


async def test_steps_in_the_same_wave_run_in_parallel():
    specs = [fake_tool(f"slow_{i}") for i in range(3)]
    engine = make_engine(ToolRegistry(specs))
    plan = {"goal": "Parallel test", "domain": "hr_payroll",
            "steps": [{"id": f"s{i}", "tool": f"slow_{i}", "inputs": {"delay": 0.3}} for i in range(3)]}

    started = time.perf_counter()
    run = await run_plan(engine, plan, "hr_analyst")
    elapsed = time.perf_counter() - started

    assert run.status == "completed"
    assert run.stages == [["s0", "s1", "s2"]]
    assert elapsed < 0.75, f"three 0.3s steps took {elapsed:.2f}s, so they did not overlap"


async def test_one_failure_in_a_wave_lets_siblings_finish():
    specs = [fake_tool("ok_a"), fake_tool("broken", fail_times=99, retryable=False), fake_tool("after")]
    engine = make_engine(ToolRegistry(specs))
    plan = {"goal": "Partial failure", "domain": "hr_payroll", "steps": [
        {"id": "a", "tool": "ok_a"},
        {"id": "b", "tool": "broken"},
        {"id": "c", "tool": "after", "depends_on": ["a"]},
    ]}
    run = await run_plan(engine, plan, "hr_analyst")
    steps = by_id(run)
    assert run.status == "failed"
    assert steps["a"].status == "succeeded"  # was already running alongside b
    assert steps["b"].status == "failed"
    assert steps["c"].status == "skipped"  # no new work starts after a failure


# --- reference resolution ------------------------------------------------------------------

OUTPUTS = {"s1": {"order_id": "ORD-1", "amount": 5, "items": [{"sku": "A"}], "ok": True}}


def test_whole_reference_keeps_type():
    assert resolve("$s1.output.amount", OUTPUTS) == 5
    assert resolve("$s1.output", OUTPUTS) == OUTPUTS["s1"]


def test_reference_inside_text_becomes_text():
    assert resolve("Order $s1.output.order_id costs $s1.output.amount", OUTPUTS) == "Order ORD-1 costs 5"


def test_nested_values_and_list_indexes():
    assert resolve({"x": ["$s1.output.items.0.sku"]}, OUTPUTS) == {"x": ["A"]}


def test_missing_field_raises():
    with pytest.raises(ReferenceResolutionError):
        resolve("$s1.output.nothing_here", OUTPUTS)


def test_reference_to_step_without_output_raises():
    with pytest.raises(ReferenceResolutionError):
        resolve("$s9.output", OUTPUTS)


def test_condition_compares_booleans_strictly():
    assert condition_holds(Condition(ref="$s1.output.ok", value=True), OUTPUTS)
    assert not condition_holds(Condition(ref="$s1.output.ok", value=1), OUTPUTS)
    assert condition_holds(Condition(ref="$s1.output.ok", operator="not_equals", value=False), OUTPUTS)


# --- API ---------------------------------------------------------------------------------------

AGENT = {"Authorization": "Bearer demo-agent-asha"}
ANALYST = {"Authorization": "Bearer demo-analyst-meera"}


@pytest.fixture
def api(client, registry):
    # One engine instance for the whole test, so GET can find runs created by POST.
    engine = make_engine(registry)
    service = ApprovalService(engine, engine.store)
    app.dependency_overrides[get_engine] = lambda: engine
    app.dependency_overrides[get_approvals] = lambda: service
    yield client
    app.dependency_overrides.clear()


def test_post_runs_executes_plan(api):
    response = api.post("/runs", json={"plan": PAYROLL_COMPARISON_PLAN}, headers=ANALYST)
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "completed"
    assert body["role"] == "hr_analyst" and body["requested_by"] == "analyst.meera"

    fetched = api.get(f"/runs/{body['run_id']}", headers=ANALYST)
    assert fetched.status_code == 200
    assert fetched.json()["status"] == "completed"


def test_invalid_plan_is_rejected_before_running(api):
    response = api.post("/runs", json={"plan": PAYROLL_COMPARISON_PLAN}, headers=AGENT)
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "nothing was run" in detail["message"]
    assert detail["errors"][0]["code"] == "permission_denied"


def test_unknown_run_is_404(api):
    assert api.get("/runs/run_000000000000", headers=AGENT).status_code == 404
    assert api.get("/runs/not-a-run-id", headers=AGENT).status_code == 422


def test_runs_need_sign_in(api):
    assert api.post("/runs", json={"plan": PAYROLL_COMPARISON_PLAN}).status_code == 401
    assert api.get("/runs").status_code == 401
    bad = {"Authorization": "Bearer not-a-real-token"}
    assert api.get("/runs", headers=bad).status_code == 401


def test_role_comes_from_the_user_not_the_body(api):
    # A support agent cannot claim to be the HR analyst; an unknown body field is ignored.
    response = api.post("/runs", json={"role": "hr_analyst", "plan": PAYROLL_COMPARISON_PLAN}, headers=AGENT)
    assert response.status_code == 422
    assert response.json()["detail"]["errors"][0]["code"] == "permission_denied"


# --- references that only fail at run time (Milestone 12) ---------------------------------
#
# The validator can only check references into fields it knows. Inside a free-form
# dict it cannot, so a wrong key there is found at run time: the step must fail
# clearly (and nothing after it run), never crash or silently skip.


class Blob(BaseModel):
    data: dict[str, int]


class Anything(BaseModel):
    value: int = 0


@tool(name="make_blob", description="Returns a free-form dict.", domain="hr_payroll",
      permission="payroll:read", risk_level="low", idempotent=True)
async def make_blob(args: Ping, ctx: ToolContext) -> Blob:
    return Blob(data={"present": 1})


@tool(name="use_value", description="Takes one value.", domain="hr_payroll",
      permission="payroll:read", risk_level="low", idempotent=True)
async def use_value(args: Anything, ctx: ToolContext) -> Pong:
    return Pong(calls=args.value)


async def run_blob_plan(second_step):
    engine = make_engine(ToolRegistry([make_blob, use_value]))
    plan = {"goal": "Runtime reference test", "domain": "hr_payroll", "steps": [
        {"id": "s1", "tool": "make_blob"},
        {"id": "s2", "tool": "use_value", "depends_on": ["s1"], **second_step},
    ]}
    run = await run_plan(engine, plan, "hr_analyst")
    return run, by_id(run)["s2"]


async def test_working_reference_into_a_dict():
    run, step = await run_blob_plan({"inputs": {"value": "$s1.output.data.present"}})
    assert run.status == "completed" and step.output == {"calls": 1}


async def test_missing_key_in_inputs_fails_the_step():
    run, step = await run_blob_plan({"inputs": {"value": "$s1.output.data.missing"}})
    assert run.status == "failed" and step.status == "failed"
    assert "missing" in step.error and step.attempts == 0  # the tool never ran


async def test_missing_key_in_a_condition_fails_the_step():
    run, step = await run_blob_plan(
        {"condition": {"ref": "$s1.output.data.missing", "operator": "equals", "value": 1}})
    assert run.status == "failed" and step.status == "failed"
    assert "Condition could not be checked" in [e.message for e in run.events if e.step_id == "s2"][0]


async def test_missing_key_before_an_approval_fails_instead_of_asking():
    # A reviewer must never be asked to approve inputs that cannot be filled in.
    run, step = await run_blob_plan({"inputs": {"value": "$s1.output.data.missing"}, "requires_approval": True})
    assert run.status == "failed" and step.status == "failed"
    assert step.approval_request is None
    assert "approval_requested" not in [e.type for e in run.events]
