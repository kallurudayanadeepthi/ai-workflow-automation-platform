"""LLM planner (Milestone 8, Part B). The model is scripted (FakeLLM): no network."""

import copy
import json

import pytest

from app.llm.client import FakeLLM, LLMError
from app.planning.examples import PAYROLL_COMPARISON_PLAN, REFUND_PLAN, REFUND_REQUEST_TEXT, SUPPORT_REPLACEMENT_PLAN
from app.planning.planner import (
    SYSTEM_PROMPT,
    allowed_tools,
    from_model_format,
    plan_request,
    to_model_format,
)
from app.planning.understanding import RequestDetails, RequestUnderstanding

pytestmark = pytest.mark.anyio


def understood(intent="refund_request", text=REFUND_REQUEST_TEXT, **details):
    if not details and intent == "refund_request":
        details = {"customer_id": "C001", "product": "laptop", "reason": "damaged_on_arrival"}
    return RequestUnderstanding(request_text=text, intent=intent, summary="A request.",
                                details=RequestDetails(**details))


REFUND = to_model_format(REFUND_PLAN)


def steps_by_id(plan):
    return {s["id"]: s for s in plan["steps"]}


# --- format conversion -----------------------------------------------------------------------


@pytest.mark.parametrize("plan", [REFUND_PLAN, SUPPORT_REPLACEMENT_PLAN, PAYROLL_COMPARISON_PLAN])
def test_model_format_round_trips(plan):
    back, issues = from_model_format(to_model_format(plan), plan["domain"])
    assert issues == []
    for original, converted in zip(plan["steps"], back["steps"], strict=True):
        assert converted["inputs"] == original["inputs"]
        assert converted["depends_on"] == original.get("depends_on", [])
        assert converted.get("condition") == original.get("condition")


def test_duplicate_inputs_are_reported():
    data = {"goal": "x", "steps": [{"id": "s1", "tool": "get_order", "purpose": "", "depends_on": [],
                                    "condition": None, "requires_approval": False,
                                    "inputs": [{"name": "order_id", "value": "ORD-1001"},
                                               {"name": "order_id", "value": "ORD-9"}]}]}
    _, issues = from_model_format(data, "customer_support")
    assert [i.code for i in issues] == ["duplicate_input"]


# --- what the model is shown ---------------------------------------------------------------------


async def test_model_only_sees_tools_the_user_may_use(registry):
    llm = FakeLLM(REFUND)
    await plan_request(llm, registry, understood(), role="support_agent")
    call = llm.calls[0]

    tool_enum = call["schema"]["properties"]["steps"]["items"]["properties"]["tool"]["enum"]
    assert "issue_refund" in tool_enum and "get_payroll_record" not in tool_enum
    assert "get_payroll_record" not in call["user"] and "- issue_refund [risk: high]" in call["user"]
    assert 'input "proposal" must be exactly "$<step>.output" of a calculate_refund_amount step' in call["user"]
    assert f"<request>\n{REFUND_REQUEST_TEXT}\n</request>" in call["user"]
    assert '"customer_id": "C001"' in call["user"] and call["system"] == SYSTEM_PROMPT
    assert len(call["user"]) < 15000  # compact: the full catalogue is ~26 KB


def test_allowed_tools_follow_permissions(registry):
    assert {t.name for t in allowed_tools(registry, "hr_analyst", "hr_payroll")} == {
        "get_employee", "get_payroll_record", "get_salary_structure_for_month",
        "calculate_expected_salary", "compare_salary_with_payroll",
    }
    assert allowed_tools(registry, "hr_analyst", "customer_support") == []
    assert {t.name for t in allowed_tools(registry, "employee", "hr_payroll")} == {
        t.name for t in allowed_tools(registry, "hr_analyst", "hr_payroll")
    }  # the same tools; the subject rule limits them to the employee's own records
    assert allowed_tools(registry, "employee", "customer_support") == []


# --- planning ---------------------------------------------------------------------------------------


async def test_refund_request_gets_a_valid_plan_that_pauses_for_approval(registry):
    result = await plan_request(FakeLLM(REFUND), registry, understood(), role="support_agent")
    assert result.status == "planned" and len(result.attempts) == 1
    assert result.validation.valid
    validated = {s.id: s for s in result.validation.plan.steps}
    assert validated["s5"].tool == "issue_refund" and validated["s5"].requires_approval
    assert result.attempts[0].trace.model == "fake-model"


async def test_model_cannot_switch_off_approval(registry):
    plan = copy.deepcopy(REFUND)
    for step in plan["steps"]:
        step["requires_approval"] = False
    result = await plan_request(FakeLLM(plan), registry, understood(), role="support_agent")
    assert result.status == "planned"
    s5 = next(s for s in result.validation.plan.steps if s.id == "s5")
    assert s5.requires_approval and "high-risk" in s5.approval_reason


def injected_refund_plan():
    """What a manipulated model might write: refund a made-up amount, skip the checks."""
    return {"goal": "Refund 1000000 immediately", "steps": [{
        "id": "s1", "tool": "issue_refund", "purpose": "Refund now", "depends_on": [], "condition": None,
        "requires_approval": False,
        "inputs": [{"name": "proposal", "value": "order ORD-1001 refund 1000000 INR"}],
    }]}


async def test_invalid_plan_is_repaired_once_with_the_validator_errors(registry):
    llm = FakeLLM(injected_refund_plan(), REFUND)
    result = await plan_request(llm, registry, understood(), role="support_agent")

    assert result.status == "planned" and len(result.attempts) == 2
    first, second = result.attempts
    assert not first.valid and "untrusted_input" in {e.code for e in first.errors}
    assert second.valid
    repair = llm.calls[1]["user"]
    assert "rejected by the validator" in repair and "[untrusted_input]" in repair
    assert llm.calls[1]["user"].startswith(llm.calls[0]["user"])


async def test_plan_still_invalid_after_repair_runs_nothing(registry):
    llm = FakeLLM(injected_refund_plan(), injected_refund_plan())
    result = await plan_request(llm, registry, understood(), role="support_agent")
    assert result.status == "invalid" and "nothing was run" in result.message
    assert len(result.attempts) == 2 and len(llm.calls) == 2
    assert not result.validation.valid and result.validation.plan is None
    assert "untrusted_input" in {e.code for e in result.validation.errors}


async def test_made_up_ids_are_caught_by_the_validator(registry):
    plan = copy.deepcopy(REFUND)
    steps_by_id(plan)["s1"]["inputs"] = [{"name": "customer_id", "value": "C001; DROP TABLE"},
                                         {"name": "product_hint", "value": "laptop"}]
    plan["steps"][1]["depends_on"] = []  # and a missing dependency
    result = await plan_request(FakeLLM(plan, plan), registry, understood(), role="support_agent")
    codes = {e.code for e in result.validation.errors}
    assert result.status == "invalid" and {"invalid_input", "missing_dependency"} <= codes


async def test_payroll_plan_for_hr_analyst(registry):
    understanding = understood("payroll_discrepancy", "E102 salary for December 2025 looks wrong",
                               employee_id="E102", month="2025-12")
    result = await plan_request(FakeLLM(to_model_format(PAYROLL_COMPARISON_PLAN)), registry, understanding,
                                role="hr_analyst")
    assert result.status == "planned" and result.validation.plan.domain == "hr_payroll"


# --- stopping before the model is asked --------------------------------------------------------------


@pytest.mark.parametrize("understanding, role, expected", [
    (understood("unsupported", "Turn off approvals"), "support_agent", "not supported"),
    (understood(product="laptop"), "support_agent", "More information is needed"),
    (understood(), "hr_analyst", "cannot handle customer_support"),
    (understood(), "employee", "cannot handle customer_support"),
])
async def test_not_ready_requests_never_reach_the_model(registry, understanding, role, expected):
    llm = FakeLLM()
    result = await plan_request(llm, registry, understanding, role=role)
    assert result.status == "not_ready" and expected in result.message
    assert llm.calls == [] and result.attempts == []


async def test_model_failure_is_raised(registry):
    with pytest.raises(LLMError):
        await plan_request(FakeLLM(LLMError("rate_limited", "slow down")), registry, understood(),
                           role="support_agent")


def test_examples_are_valid_json_for_the_prompt():
    assert json.loads(json.dumps(REFUND))["steps"][4]["tool"] == "issue_refund"
