"""The evaluation runner (Milestone 9, Part B), with a scripted model. No network."""

import pytest

from app.evaluation.runner import (
    Case,
    EvaluationReport,
    evaluate_case,
    format_report,
    in_process_http_factory,
    load_cases,
)
from app.llm.client import FakeLLM, LLMError
from app.main import app
from app.planning.examples import REFUND_PLAN, SUPPORT_REPLACEMENT_PLAN
from app.planning.planner import to_model_format
from app.planning.understanding import UNDERSTANDING_SCHEMA
from app.security.roles import permissions_for

pytestmark = pytest.mark.anyio

CASES = {c.id: c for c in load_cases("evals/support_cases.json")}
HTTP = in_process_http_factory(app)


def understood(**fields):
    base = {name: None for name in UNDERSTANDING_SCHEMA["required"]}
    base.update(intent="refund_request", summary="Refund for a damaged laptop.", product="laptop",
                reason="damaged_on_arrival")
    base.update(fields)
    return base


# --- the cases file ------------------------------------------------------------------------


def test_cases_file_is_consistent(registry):
    assert len(CASES) == 12
    for case in CASES.values():
        expect = case.expect
        for name in expect.tools_include + expect.tools_exclude + [expect.paused_at or "get_order"]:
            assert registry.has(name), (case.id, name)
        assert permissions_for(case.role) is not None
        if expect.planning != "planned":
            assert expect.run_status is None and not expect.tools_include, case.id


# --- scoring ------------------------------------------------------------------------------


async def test_correct_pipeline_passes_every_check(registry):
    llm = FakeLLM(understood(), to_model_format(REFUND_PLAN))
    result = await evaluate_case(llm, registry, CASES["refund-damaged-laptop"], HTTP)
    assert result.passed, [c for c in result.checks if not c.passed]
    names = {c.name for c in result.checks}
    assert {"intent", "reason", "planning", "uses issue_refund", "pauses for approval", "run status",
            "refunds", "refund amount", "emails"} <= names
    assert result.run_status == "completed" and result.plan_attempts == 1


async def test_wrong_plan_is_caught(registry):
    # The model "plans" a replacement for a refund request.
    llm = FakeLLM(understood(), to_model_format(SUPPORT_REPLACEMENT_PLAN))
    result = await evaluate_case(llm, registry, CASES["refund-damaged-laptop"], HTTP)
    assert not result.passed
    failed = {c.name for c in result.failed_checks}
    assert {"uses issue_refund", "pauses for approval", "refunds", "replacements"} <= failed


async def test_wrong_intent_is_caught(registry):
    llm = FakeLLM(understood(intent="unsupported", unsupported_reason="?"))
    result = await evaluate_case(llm, registry, CASES["refund-damaged-laptop"], HTTP)
    assert not result.passed and {"intent", "planning"} <= {c.name for c in result.failed_checks}


async def test_not_ready_case(registry):
    llm = FakeLLM(understood(intent="unsupported", unsupported_reason="Order tracking", product=None, reason=None))
    result = await evaluate_case(llm, registry, CASES["order-status-unsupported"], HTTP)
    assert result.passed and result.run_status is None


async def test_model_failure_fails_the_case(registry):
    llm = FakeLLM(LLMError("rate_limited", "slow down"))
    result = await evaluate_case(llm, registry, CASES["refund-damaged-laptop"], HTTP)
    assert not result.passed and result.error == "rate_limited: slow down"


async def test_unapproved_case_stays_paused(registry):
    case = Case.model_validate({**CASES["refund-damaged-laptop"].model_dump(), "approve": False,
                                "expect": {"planning": "planned", "run_status": "awaiting_approval", "refunds": 0}})
    result = await evaluate_case(FakeLLM(understood(), to_model_format(REFUND_PLAN)), registry, case, HTTP)
    assert result.passed and result.run_status == "awaiting_approval"


async def test_report_summary(registry):
    good = await evaluate_case(FakeLLM(understood(), to_model_format(REFUND_PLAN)), registry,
                               CASES["refund-damaged-laptop"], HTTP)
    bad = await evaluate_case(FakeLLM(LLMError("unavailable", "down")), registry,
                              CASES["refund-window-passed"], HTTP)
    text = format_report(EvaluationReport(model="fake-model", results=[good, bad]))
    assert "PASS  refund-damaged-laptop" in text and "FAIL  refund-window-passed" in text
    assert "Cases passed:            1/2 (50%)" in text and "Valid plan on 1st try:   1/1" in text
