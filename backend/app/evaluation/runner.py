"""Evaluate the whole request pipeline against cases with known right answers.

For each case:  understand -> plan -> validate -> run (in memory) -> approve
if it pauses -> compare what happened with what the case expects.

The engine runs against fresh mock data for every case, in this process,
so an evaluation never touches the PostgreSQL demo database.

Used by scripts/evaluate.py (real model) and tests/test_evaluation.py
(scripted model, to test the scoring itself).
"""

import json
import time
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from app.engine.graph import WorkflowEngine
from app.engine.models import ApprovalDecision, WorkflowRun
from app.llm.client import LLM, LLMError
from app.mock_enterprise.data_store import get_store, reset_store
from app.planning.planner import plan_request
from app.planning.understanding import RequestContext, understand_request
from app.registry.registry import ToolRegistry
from app.security.roles import SELF_SCOPED_ROLES


class Expectation(BaseModel):
    """What should happen. Leave a field out to not check it."""

    intent: str | None = None
    reason: str | None = None
    employee_id: str | None = None
    month: str | None = None
    redacted: list[str] | None = Field(default=None, description="Kinds of personal data removed (exact set)")
    missing: list[str] | None = Field(default=None, description="Each must appear in missing_information")
    planning: Literal["planned", "not_ready", "invalid"]
    message_contains: list[str] = Field(default=[], description="Each must appear in the planning message")
    not_handled: bool | None = Field(default=None, description="Whether parts of the request are reported as not done")
    tools_include: list[str] = []
    tools_exclude: list[str] = []
    paused_at: str | None = Field(default=None, description="Tool the run pauses at for approval")
    run_status: str | None = Field(default=None, description="Final status, after approving if it paused")
    refunds: int | None = None
    refund_amount: str | None = None
    replacements: int | None = None
    emails: int | None = None
    email_contains: list[str] = []
    output_contains: list[str] = Field(default=[], description="Each must appear in the last step's output")
    error_contains: list[str] = Field(default=[], description="Each must appear in a failed step's error")
    run_excludes: list[str] = Field(default=[], description="Must appear nowhere in the run, e.g. a bank account")


class Case(BaseModel):
    id: str
    description: str
    text: str
    context: RequestContext = Field(default_factory=RequestContext)
    role: str = Field(default="support_agent", description="For 'employee', context.employee_id is who is signed in")
    approve: bool = Field(default=True, description="Approve the run if it pauses (as a supervisor would)")
    expect: Expectation


class CheckResult(BaseModel):
    name: str
    passed: bool
    detail: str = ""


class CaseResult(BaseModel):
    case_id: str
    passed: bool
    checks: list[CheckResult]
    error: str | None = None
    intent: str | None = None
    planning_status: str | None = None
    plan_attempts: int = 0
    duration_ms: int = 0
    tokens: int = 0
    run_status: str | None = None

    @property
    def failed_checks(self) -> list[CheckResult]:
        return [c for c in self.checks if not c.passed]


class EvaluationReport(BaseModel):
    model: str
    results: list[CaseResult]

    @property
    def passed(self) -> int:
        return sum(r.passed for r in self.results)

    @property
    def first_attempt_plans(self) -> tuple[int, int]:
        planned = [r for r in self.results if r.planning_status == "planned"]
        return sum(r.plan_attempts == 1 for r in planned), len(planned)


def load_cases(path: str | Path) -> list[Case]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return [Case.model_validate(item) for item in data["cases"]]


async def evaluate_case(
    llm: LLM, registry: ToolRegistry, case: Case, http_factory
) -> CaseResult:
    reset_store()
    checks: list[CheckResult] = []
    expect = case.expect

    def check(name: str, passed: bool, detail: str = "") -> None:
        checks.append(CheckResult(name=name, passed=bool(passed), detail=detail))

    started = time.perf_counter()
    result = CaseResult(case_id=case.id, passed=False, checks=[])
    engine = WorkflowEngine(registry, http_factory, retry_base_delay=0)
    try:
        context, subject = case.context, None
        if case.role in SELF_SCOPED_ROLES:  # as the API does: only the signed-in employee's own records
            subject = {"employee_id": case.context.employee_id or "-"}
            context = RequestContext(**subject)
        understanding = await understand_request(llm, case.text, context=context)
        planning = await plan_request(llm, registry, understanding, role=case.role, subject=subject)
    except LLMError as exc:
        result.error = f"{exc.code}: {exc.message}"
        await engine.aclose()
        return result

    traces = [understanding.trace] + [a.trace for a in planning.attempts]
    result.intent = understanding.intent
    result.planning_status = planning.status
    result.plan_attempts = len(planning.attempts)
    result.tokens = sum((t.prompt_tokens or 0) + (t.completion_tokens or 0) for t in traces if t)

    if expect.intent:
        check("intent", understanding.intent == expect.intent, f"got {understanding.intent}")
    if expect.reason:
        check("reason", understanding.details.reason == expect.reason, f"got {understanding.details.reason}")
    for name in ("employee_id", "month"):
        wanted = getattr(expect, name)
        if wanted:
            got = getattr(understanding.details, name)
            check(name, got == wanted, f"got {got}")
    if expect.redacted is not None:
        check("redacted", sorted(understanding.redacted) == sorted(expect.redacted), f"got {understanding.redacted}")
    for item in expect.missing or []:
        check(f"missing {item}", any(item in m for m in understanding.missing_information),
              f"missing: {understanding.missing_information}")
    check("planning", planning.status == expect.planning, f"got {planning.status}: {planning.message}")
    for text in expect.message_contains:
        check(f"message says '{text}'", text.lower() in planning.message.lower(), planning.message)
    if expect.not_handled is not None:
        check("reports what was not done", bool(understanding.not_handled) == expect.not_handled,
              f"not_handled: {understanding.not_handled}")

    if planning.status == "planned":
        plan = planning.validation.plan
        tools = [s.tool for s in plan.steps]
        for name in expect.tools_include:
            check(f"uses {name}", name in tools, f"plan: {tools}")
        for name in expect.tools_exclude:
            check(f"avoids {name}", name not in tools, f"plan: {tools}")

        run = await engine.start(plan)
        paused = next((s.tool for s in run.steps if s.status == "awaiting_approval"), None)
        if expect.paused_at:
            check("pauses for approval", paused == expect.paused_at, f"paused at {paused}")
        run = await _approve_all(engine, run) if case.approve else run
        result.run_status = run.status
        _check_outcome(check, expect, run)

    result.duration_ms = round((time.perf_counter() - started) * 1000)
    result.checks = checks  # pydantic copied the list when result was created
    result.passed = all(c.passed for c in checks) and result.error is None
    await engine.aclose()
    return result


async def _approve_all(engine: WorkflowEngine, run: WorkflowRun) -> WorkflowRun:
    for _ in range(5):  # a run pauses once per approval-needing step
        pending = await engine.pending_approval(run.run_id)
        if pending is None:
            break
        run = await engine.resume(run.run_id, ApprovalDecision(
            step_id=pending.step_id, decision="approved", decided_by="evaluator", comment="Evaluation",
        ))
    return run


def _check_outcome(check, expect: Expectation, run: WorkflowRun) -> None:
    store = get_store()
    if expect.run_status:
        failures = [f"{s.step_id}: {s.error}" for s in run.steps if s.error]
        check("run status", run.status == expect.run_status, f"got {run.status} {failures}")
    if expect.refunds is not None:
        check("refunds", len(store.refunds) == expect.refunds, f"got {len(store.refunds)}")
    if expect.refund_amount is not None:
        amounts = [str(r.amount) for r in store.refunds.values()]
        check("refund amount", amounts == [expect.refund_amount], f"got {amounts}")
    if expect.replacements is not None:
        check("replacements", len(store.replacements) == expect.replacements, f"got {len(store.replacements)}")
    messages = [n.message for n in store.notifications]
    if expect.emails is not None:
        check("emails", len(messages) == expect.emails, f"got {len(messages)}")
    for text in expect.email_contains:
        check(f"email says '{text}'", any(text.lower() in m.lower() for m in messages), f"emails: {messages}")
    last = json.dumps(run.steps[-1].output, default=str) if run.steps and run.steps[-1].output else ""
    for text in expect.output_contains:
        check(f"answer says '{text}'", text.lower() in last.lower(), f"output: {last[:300]}")
    errors = [s.error for s in run.steps if s.error]
    for text in expect.error_contains:
        check(f"error says '{text}'", any(text.lower() in e.lower() for e in errors), f"errors: {errors}")
    everything = run.model_dump_json()
    for text in expect.run_excludes:
        check(f"run never contains '{text}'", text not in everything)


def in_process_http_factory(app) -> Any:
    def factory() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")

    return factory


def format_report(report: EvaluationReport) -> str:
    lines = [f"Model: {report.model}", ""]
    width = max(len(r.case_id) for r in report.results)
    for r in report.results:
        mark = "PASS" if r.passed else "FAIL"
        lines.append(
            f"{mark}  {r.case_id:<{width}}  intent={r.intent or '-':<20} planning={r.planning_status or '-':<9} "
            f"attempts={r.plan_attempts}  run={r.run_status or '-':<17} {r.duration_ms / 1000:5.1f}s  {r.tokens} tokens"
        )
        if r.error:
            lines.append(f"      error: {r.error}")
        for c in r.failed_checks:
            lines.append(f"      x {c.name}: {c.detail[:200]}")
    total = len(report.results)
    first, planned = report.first_attempt_plans
    durations = [r.duration_ms for r in report.results]
    lines += [
        "",
        f"Cases passed:            {report.passed}/{total} ({100 * report.passed / total:.0f}%)",
        f"Valid plan on 1st try:   {first}/{planned}",
        f"Average time per case:   {sum(durations) / total / 1000:.1f}s (includes running the workflow)",
        f"Tokens used:             {sum(r.tokens for r in report.results)}",
    ]
    return "\n".join(lines)
