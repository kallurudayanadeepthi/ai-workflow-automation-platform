"""Clearer answers (Milestone 10, Part C).

* A request about several months stops with "one month at a time".
* Parts of a request the platform does not do (e.g. "pay him the difference")
  are listed in the answer, never silently dropped and never acted on.
"""

from datetime import date

import pytest

from app.llm.client import FakeLLM
from app.planning.examples import PAYROLL_COMPARISON_PLAN
from app.planning.planner import plan_request, to_model_format
from app.planning.understanding import UNDERSTANDING_SCHEMA, understand_request

pytestmark = pytest.mark.anyio

TODAY = date(2026, 1, 15)


def answer(**fields):
    base = {name: None for name in UNDERSTANDING_SCHEMA["required"]}
    base.update(intent="payroll_discrepancy", summary="Salary check.", employee_id="E102", month="2025-12")
    base.update(fields)
    return base


async def understand(**fields):
    return await understand_request(FakeLLM(answer(**fields)), "Some request", today=TODAY)


# --- several months --------------------------------------------------------------------------


async def test_other_months_are_kept_apart():
    u = await understand(month="2025-12", other_months=["2025-11"])
    assert u.details.month == "2025-12" and u.extra_months == ["2025-11"]
    assert not u.ready_to_plan and u.missing_information == []


async def test_first_listed_month_fills_a_missing_month():
    u = await understand(month=None, other_months=["2025-11", "2025-12"])
    assert u.details.month == "2025-11" and u.extra_months == ["2025-12"]
    assert "month (YYYY-MM)" not in u.missing_information


async def test_duplicate_and_malformed_months_are_ignored():
    u = await understand(month="2025-12", other_months=["2025-12", "November", "2025-13", 7])
    assert u.extra_months == [] and u.ready_to_plan


async def test_several_months_stop_before_planning(registry):
    u = await understand(month="2025-11", other_months=["2025-12"])
    llm = FakeLLM()
    result = await plan_request(llm, registry, u, role="hr_analyst")
    assert result.status == "not_ready"
    assert result.message == "Please ask about one month at a time; the request mentions 2025-11, 2025-12"
    assert llm.calls == []


# --- parts the platform does not do ----------------------------------------------------------


async def test_not_handled_phrases_are_tidied():
    u = await understand(not_handled=["  pay him   the difference ", "pay him the difference", "", 5, "x" * 300])
    assert u.not_handled == ["pay him the difference", "x" * 120]
    assert u.ready_to_plan  # the supported part can still go ahead


async def test_not_handled_is_capped():
    u = await understand(not_handled=[f"thing {i}" for i in range(9)])
    assert len(u.not_handled) == 5


async def test_unsupported_request_has_no_not_handled_list():
    u = await understand(intent="unsupported", unsupported_reason="Asks to raise a salary",
                         not_handled=["raise my salary"])
    assert u.not_handled == []


async def test_plan_goes_ahead_and_says_what_was_not_done(registry):
    u = await understand(employee_id="E104", not_handled=["pay him the difference"])
    result = await plan_request(FakeLLM(to_model_format(PAYROLL_COMPARISON_PLAN)), registry, u, role="hr_analyst")
    assert result.status == "planned"
    assert result.message.startswith("Plan ready (5 steps, attempt 1)")
    assert "Not done by this platform: pay him the difference" in result.message
    assert result.audit_record()["not_handled"] == ["pay him the difference"]
    # The plan itself only analyses: no tool can pay anyone.
    assert all(not s["tool"].startswith(("issue", "pay")) for s in result.plan["steps"])


async def test_stop_messages_carry_the_note_too(registry):
    u = await understand(month=None, not_handled=["pay me the difference"])
    result = await plan_request(FakeLLM(), registry, u, role="hr_analyst")
    assert result.status == "not_ready"
    assert result.message.startswith("More information is needed: month (YYYY-MM).")
    assert "Not done by this platform: pay me the difference" in result.message


async def test_no_note_when_everything_is_handled(registry):
    u = await understand(not_handled=[])
    result = await plan_request(FakeLLM(to_model_format(PAYROLL_COMPARISON_PLAN)), registry, u, role="hr_analyst")
    assert result.message == "Plan ready (5 steps, attempt 1)"


def test_prompt_explains_what_each_intent_does():
    from app.planning.understanding import SYSTEM_PROMPT
    assert "never pays, corrects, changes or approves salaries" in SYSTEM_PROMPT
    assert "other_months" in SYSTEM_PROMPT and "not_handled" in SYSTEM_PROMPT
