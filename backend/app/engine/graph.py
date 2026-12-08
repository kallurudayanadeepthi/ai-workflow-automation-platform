"""The workflow engine: ONE LangGraph graph that runs ANY validated plan.

The graph never mentions orders, payroll or any specific tool. It only
knows steps, dependencies, conditions and approvals. New tools and new
use cases need no change here.

    START -> schedule --(ready steps)--> run_step x N --+
                ^                         (in parallel)  |
                +----------------------------------------+
                |  (nothing left to run)
                v
              finish -> END

schedule  decides what can happen next: skips steps whose condition is
          false or whose upstream step was skipped, parks steps that need
          approval, and sends ready steps to run_step.
run_step  runs ONE step: fills in references, calls the tool through
          ToolSpec.run (which validates input and output), retries when
          that is safe, and records the outcome.
finish    sets the final run status.

LangGraph saves the state after every step (a "checkpoint"), keyed by
run ID, in PostgreSQL when it is configured. Milestone 7 uses checkpoints
to pause for approval and resume later. After each invocation the run's
latest state is also copied to the run store (workflow_runs and
audit_events), which is what the history API reads.
"""

import asyncio
import operator
import time
import uuid
from collections.abc import Callable
from datetime import date
from typing import Annotated, Any, TypedDict

import httpx
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from app.config import Settings
from app.db.store import InMemoryRunStore, RunStore
from app.planning.models import ValidatedPlan, ValidatedStep
from app.registry.base import ToolContext, ToolError, ToolExecutionError
from app.registry.registry import ToolRegistry

from .models import RunEvent, RunSummary, StepRun, WorkflowRun, now_iso
from .references import ReferenceResolutionError, condition_holds, resolve

HttpFactory = Callable[[], httpx.AsyncClient]


def _merge(current: dict, update: dict) -> dict:
    """Combine step records written by parallel run_step calls."""
    return {**current, **update}


class RunState(TypedDict):
    """What LangGraph stores for a run. Plain JSON data only."""

    run_id: str
    plan: dict[str, Any]
    # Annotated with a reducer: parallel updates are merged, not overwritten.
    steps: Annotated[dict[str, dict[str, Any]], _merge]
    events: Annotated[list[dict[str, Any]], operator.add]
    ready: list[str]
    status: str


class StepTask(TypedDict):
    """What `schedule` hands to one `run_step` call."""

    step: dict[str, Any]
    outputs: dict[str, Any]


def _event(type_: str, message: str, step_id: str | None = None) -> dict[str, Any]:
    return RunEvent(type=type_, message=message, step_id=step_id).model_dump()


def _outputs(steps: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return {sid: rec["output"] for sid, rec in steps.items() if rec["status"] == "succeeded"}


class WorkflowEngine:
    def __init__(
        self,
        registry: ToolRegistry,
        http_factory: HttpFactory,
        *,
        checkpointer: BaseCheckpointSaver | None = None,
        store: RunStore | None = None,
        max_attempts: int = 3,
        retry_base_delay: float = 0.5,
        step_timeout: float = 15.0,
        today: Callable[[], date] = date.today,
    ) -> None:
        self.registry = registry
        self.http_factory = http_factory
        self.checkpointer = checkpointer or InMemorySaver()
        self.store = store or InMemoryRunStore()
        self.max_attempts = max_attempts
        self.retry_base_delay = retry_base_delay
        self.step_timeout = step_timeout
        self.today = today
        self.graph = self._build_graph()
        # One shared HTTP client for every step. Creating a client is slow
        # (it loads TLS certificates, ~250 ms on Windows); reusing one also
        # reuses open connections, so each call takes a few milliseconds.
        self._http: httpx.AsyncClient | None = None

    def _client(self) -> httpx.AsyncClient:
        if self._http is None or self._http.is_closed:
            self._http = self.http_factory()
        return self._http

    async def aclose(self) -> None:
        """Close the shared HTTP client (called when the app shuts down)."""
        if self._http is not None:
            await self._http.aclose()

    # --- public API -------------------------------------------------------------

    async def start(self, plan: ValidatedPlan, run_id: str | None = None) -> WorkflowRun:
        """Run a validated plan until it completes, fails or needs approval."""
        run_id = run_id or f"run_{uuid.uuid4().hex[:12]}"
        initial: RunState = {
            "run_id": run_id,
            "plan": plan.model_dump(mode="json"),
            "steps": {
                s.id: StepRun(step_id=s.id, tool=s.tool, purpose=s.purpose).model_dump()
                for s in plan.steps
            },
            "events": [_event("run_started", f"Run started: {plan.goal}")],
            "ready": [],
            "status": "running",
        }
        await self.graph.ainvoke(initial, self._config(run_id))
        return await self._save(run_id)

    async def get(self, run_id: str) -> WorkflowRun | None:
        return await self.store.get(run_id)

    async def list_runs(self, **filters: Any) -> list[RunSummary]:
        return await self.store.list_runs(**filters)

    async def _save(self, run_id: str) -> WorkflowRun:
        """Copy the run's latest state from the checkpoint into the run store."""
        snapshot = await self.graph.aget_state(self._config(run_id))
        values = snapshot.values
        plan = values["plan"]
        events = values["events"]
        run = WorkflowRun(
            run_id=values["run_id"],
            status=values["status"],
            goal=plan["goal"],
            domain=plan["domain"],
            role=plan["role"],
            created_at=events[0]["at"],
            updated_at=events[-1]["at"],
            stages=plan["stages"],
            steps=[values["steps"][s["id"]] for s in plan["steps"]],
            events=events,
            plan=plan,
        )
        await self.store.save(run)
        return run

    # --- graph ----------------------------------------------------------------

    def _build_graph(self):
        graph = StateGraph(RunState)
        graph.add_node("schedule", self._schedule)
        graph.add_node("run_step", self._run_step)
        graph.add_node("finish", self._finish)

        graph.add_edge(START, "schedule")
        graph.add_conditional_edges("schedule", self._route, ["run_step", "finish"])
        graph.add_edge("run_step", "schedule")
        graph.add_edge("finish", END)
        return graph.compile(checkpointer=self.checkpointer)

    @staticmethod
    def _config(run_id: str) -> dict[str, Any]:
        # thread_id tells the checkpointer which run this state belongs to.
        # Each wave takes two graph steps, so allow plenty of headroom.
        return {"configurable": {"thread_id": run_id}, "recursion_limit": 100}

    # --- node: schedule -----------------------------------------------------------

    def _schedule(self, state: RunState) -> dict[str, Any]:
        plan = ValidatedPlan.model_validate(state["plan"])
        records = {sid: StepRun.model_validate(rec) for sid, rec in state["steps"].items()}
        outputs = _outputs(state["steps"])
        changed: dict[str, StepRun] = {}
        events: list[dict[str, Any]] = []
        ready: list[str] = []

        def record(step_id: str) -> StepRun:
            return changed.get(step_id) or records[step_id]

        def set_status(step_id: str, **fields: Any) -> None:
            changed[step_id] = record(step_id).model_copy(update=fields)

        # Repeat until nothing changes: skipping s4 can make s5 skippable in the same pass.
        progress = True
        while progress:
            progress = False
            failed = [sid for sid in records if record(sid).status == "failed"]

            for step in plan.steps:
                if record(step.id).status != "pending":
                    continue

                if failed:
                    reason = f"Run stopped because step {failed[0]} failed"
                    set_status(step.id, status="skipped", skip_reason=reason, finished_at=now_iso())
                    events.append(_event("step_skipped", reason, step.id))
                    progress = True
                    continue

                dep_status = {d: record(d).status for d in step.depends_on}
                skipped = [d for d, s in dep_status.items() if s == "skipped"]
                if skipped:
                    reason = f"Upstream step {skipped[0]} was skipped"
                    set_status(step.id, status="skipped", skip_reason=reason, finished_at=now_iso())
                    events.append(_event("step_skipped", reason, step.id))
                    progress = True
                    continue

                if any(s != "succeeded" for s in dep_status.values()):
                    continue  # still waiting for a dependency

                if step.condition is not None:
                    try:
                        holds = condition_holds(step.condition, outputs)
                    except ReferenceResolutionError as exc:
                        set_status(step.id, status="failed", error=str(exc), error_retryable=False,
                                   finished_at=now_iso())
                        events.append(_event("step_failed", f"Condition could not be checked: {exc}", step.id))
                        progress = True
                        break  # re-evaluate with the new failure
                    if not holds:
                        c = step.condition
                        reason = f"Condition not met: {c.ref} {c.operator} {c.value!r}"
                        set_status(step.id, status="skipped", skip_reason=reason, finished_at=now_iso())
                        events.append(_event("step_skipped", reason, step.id))
                        progress = True
                        continue

                if step.requires_approval:
                    set_status(step.id, status="awaiting_approval")
                    events.append(
                        _event("step_awaiting_approval", step.approval_reason or "Approval required", step.id)
                    )
                    progress = True
                    continue

                set_status(step.id, status="running")
                ready.append(step.id)
                progress = True

        return {
            "steps": {sid: rec.model_dump() for sid, rec in changed.items()},
            "events": events,
            "ready": ready,
        }

    def _route(self, state: RunState) -> list[Send] | str:
        if not state["ready"]:
            return "finish"
        steps_by_id = {s["id"]: s for s in state["plan"]["steps"]}
        outputs = _outputs(state["steps"])
        # One Send per ready step: LangGraph runs them concurrently.
        return [
            Send("run_step", StepTask(step=steps_by_id[sid], outputs=outputs))
            for sid in state["ready"]
        ]

    # --- node: run_step -----------------------------------------------------------

    async def _run_step(self, task: StepTask) -> dict[str, Any]:
        step = ValidatedStep.model_validate(task["step"])
        spec = self.registry.get(step.tool)
        rec = StepRun(step_id=step.id, tool=step.tool, purpose=step.purpose,
                      status="running", started_at=now_iso())
        events = [_event("step_started", f"Running {step.tool}", step.id)]
        clock = time.perf_counter()

        def done(**fields: Any) -> dict[str, Any]:
            for name, value in fields.items():
                setattr(rec, name, value)
            rec.finished_at = now_iso()
            rec.duration_ms = round((time.perf_counter() - clock) * 1000)
            return {"steps": {step.id: rec.model_dump()}, "events": events}

        try:
            rec.resolved_inputs = resolve(step.inputs, task["outputs"])
        except ReferenceResolutionError as exc:
            events.append(_event("step_failed", str(exc), step.id))
            return done(status="failed", error=str(exc), error_retryable=False)

        # Only retry tools that are safe to repeat (see ToolSpec.idempotent).
        allowed_attempts = self.max_attempts if spec.idempotent else 1

        for attempt in range(1, allowed_attempts + 1):
            rec.attempts = attempt
            try:
                ctx = ToolContext(http=self._client(), today=self.today())
                output = await asyncio.wait_for(
                    spec.run(rec.resolved_inputs, ctx), timeout=self.step_timeout
                )
            except Exception as exc:  # noqa: BLE001 - every failure must be recorded
                error = _as_tool_error(exc, self.step_timeout)
                if error.retryable and attempt < allowed_attempts:
                    delay = self.retry_base_delay * 2 ** (attempt - 1)
                    events.append(_event(
                        "step_retrying",
                        f"Attempt {attempt} failed ({error.message}); retrying in {delay:.1f}s",
                        step.id,
                    ))
                    await asyncio.sleep(delay)
                    continue

                message = error.message
                if error.retryable and not spec.idempotent:
                    message += " (not retried: repeating this action could duplicate it)"
                events.append(_event("step_failed", message, step.id))
                return done(status="failed", error=message, error_retryable=error.retryable)

            events.append(_event("step_succeeded", f"{step.tool} succeeded", step.id))
            return done(status="succeeded", output=output)

        raise AssertionError("unreachable")  # the loop always returns

    # --- node: finish -----------------------------------------------------------

    def _finish(self, state: RunState) -> dict[str, Any]:
        statuses = [rec["status"] for rec in state["steps"].values()]
        if "failed" in statuses:
            status = "failed"
        elif "awaiting_approval" in statuses or "pending" in statuses:
            status = "awaiting_approval"
        else:
            status = "completed"

        counts = {s: statuses.count(s) for s in sorted(set(statuses))}
        summary = ", ".join(f"{n} {s}" for s, n in counts.items())
        return {"status": status, "events": [_event("run_finished", f"Run {status}: {summary}")]}


def _as_tool_error(exc: Exception, timeout: float) -> ToolError:
    if isinstance(exc, ToolError):
        return exc
    if isinstance(exc, TimeoutError):
        return ToolExecutionError(f"Timed out after {timeout:g}s", retryable=True)
    return ToolExecutionError(f"Unexpected error: {exc}", retryable=False)


# --- building the engine for the app -------------------------------------------------


def build_engine(
    settings: Settings,
    registry: ToolRegistry,
    *,
    checkpointer: BaseCheckpointSaver,
    store: RunStore,
) -> WorkflowEngine:
    """Create the engine the API uses (called once, at app startup)."""

    def http_factory() -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=settings.enterprise_api_base_url, timeout=10.0)

    return WorkflowEngine(
        registry,
        http_factory,
        checkpointer=checkpointer,
        store=store,
        max_attempts=settings.max_attempts,
        retry_base_delay=settings.retry_base_delay_seconds,
        step_timeout=settings.step_timeout_seconds,
    )
