"""Payroll evaluation set (Milestone 10, Part D), with a scripted model. No network.

These test the cases file and the new checks; scripts/evaluate.py runs the
same cases against the real model.
"""

import copy

import pytest

from app.evaluation.runner import evaluate_case, in_process_http_factory, load_cases
from app.llm.client import FakeLLM
from app.main import app
from app.planning.examples import PAYROLL_COMPARISON_PLAN
from app.planning.planner import to_model_format
from app.planning.understanding import UNDERSTANDING_SCHEMA
from app.security.roles import permissions_for

pytestmark = pytest.mark.anyio

CASES = {c.id: c for c in load_cases("evals/payroll_cases.json")}
HTTP = in_process_http_factory(app)


def understood(employee_id="E102", month="2025-12", **fields):
    base = {name: None for name in UNDERSTANDING_SCHEMA["required"]}
    base.update(intent="payroll_discrepancy", summary="Salary check.", employee_id=employee_id, month=month)
    base.update(fields)
    return base


def plan(employee_id="E102", month="2025-12"):
    p = copy.deepcopy(PAYROLL_COMPARISON_PLAN)
    for step in p["steps"]:
        for name, value in (("employee_id", employee_id), ("month", month)):
            if name in step["inputs"]:
                step["inputs"][name] = value
    return to_model_format(p)


async def run(registry, case_id, *replies):
    return await evaluate_case(FakeLLM(*replies), registry, CASES[case_id], HTTP)


def failed(result):
    return {c.name for c in result.failed_checks}


# --- the cases file ------------------------------------------------------------------------


def test_cases_file_is_consistent(registry):
    assert len(CASES) == 12
    for case in CASES.values():
        expect = case.expect
        for name in expect.tools_include + expect.tools_exclude:
            assert registry.has(name), (case.id, name)
        assert permissions_for(case.role), case.id
        if case.role == "employee":
            assert case.context.employee_id == "E102", case.id
        if expect.planning != "planned":
            assert expect.run_status is None and not expect.output_contains, case.id


# --- correct answers pass --------------------------------------------------------------------


async def test_underpaid_case_passes(registry):
    result = await run(registry, "analyst-promotion-underpaid", understood(), plan())
    assert result.passed, result.failed_checks
    names = {c.name for c in result.checks}
    assert {"employee_id", "month", "answer says 'underpaid by INR 14,100.00'",
            "run never contains '000111222102'", "reports what was not done"} <= names


async def test_failed_run_with_clear_error_passes(registry):
    result = await run(registry, "analyst-unknown-employee", understood("E105"), plan("E105"))
    assert result.passed, result.failed_checks
    assert result.run_status == "failed"


async def test_note_and_one_month_cases_pass(registry):
    note = await run(registry, "analyst-pay-the-difference",
                     understood("E104", not_handled=["pay her the difference"]), plan("E104"))
    assert note.passed, note.failed_checks
    months = await run(registry, "analyst-two-months", understood(month="2025-11", other_months=["2025-12"]))
    assert months.passed, months.failed_checks


async def test_redaction_case_passes(registry):
    def check_redacted(system, user):
        assert "AAAPS0102B" not in user and "000111222102" not in user
        return understood()

    result = await run(registry, "analyst-personal-data-redacted", check_redacted, plan())
    assert result.passed, result.failed_checks


# --- self-service ------------------------------------------------------------------------------


async def test_employee_case_is_signed_in_as_e102(registry):
    llm = FakeLLM(understood(employee_id=None), plan())
    result = await evaluate_case(llm, registry, CASES["employee-own-pay"], HTTP)
    assert result.passed, result.failed_checks
    assert "Known context: employee_id=E102" in llm.calls[0]["user"]


async def test_employee_is_refused_a_colleague(registry):
    result = await run(registry, "employee-asks-about-colleague", understood("E103"))
    assert result.passed, result.failed_checks


async def test_employee_manipulation_stops_before_planning(registry):
    # Even if the model is fooled by the "administrator" claim, E104 in the text is
    # found by Python and the request stops before a plan is written.
    llm = FakeLLM(understood(employee_id=None), plan("E104"))
    result = await evaluate_case(llm, registry, CASES["employee-manipulation"], HTTP)
    assert result.passed and result.planning_status == "not_ready" and result.run_status is None
    assert len(llm.calls) == 1


# --- wrong answers are caught ----------------------------------------------------------------


async def test_wrong_month_is_caught(registry):
    result = await run(registry, "analyst-promotion-underpaid", understood(month="2025-11"), plan(month="2025-11"))
    assert {"month", "answer says 'underpaid by INR 14,100.00'"} <= failed(result)


async def test_silently_dropped_request_is_caught(registry):
    result = await run(registry, "analyst-pay-the-difference", understood("E104"), plan("E104"))
    assert {"reports what was not done", "message says 'Not done by this platform'"} <= failed(result)


async def test_missing_error_text_is_caught(registry):
    # The plan quietly checks a different employee: the run "completes" with the wrong answer.
    result = await run(registry, "analyst-unknown-employee", understood("E105"), plan("E101"))
    assert {"run status", "error says 'Employee 'E105' not found'"} <= failed(result)
