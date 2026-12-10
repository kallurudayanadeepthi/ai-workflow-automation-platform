"""The plan validator: nothing runs until a plan passes every check here.

Checks, in order:
  1. Format         the JSON matches the Plan model
  2. Step IDs       every step ID is unique
  3. Tools          every tool is registered and belongs to the plan's domain
  4. Permissions    the user's role holds each tool's permission
  5. Inputs         no unknown inputs, no missing required inputs,
                    literal values match the tool's input schema,
                    trusted inputs come from the tool they must come from
  6. Dependencies   depends_on names real steps, no step depends on itself
  7. References     $sX.output... points at a step this step depends on,
                    and at a field that step's tool really returns
  8. Cycles         steps cannot wait on each other in a loop
  9. Approval       high-risk tools are forced to require human approval

All problems are collected and returned together rather than stopping
at the first one. In Milestone 8 the list goes back to the LLM so it can
correct its plan in one attempt.
"""

import types
from typing import Annotated, Any, Union, get_args, get_origin

from pydantic import BaseModel, TypeAdapter, ValidationError

from app.registry.base import ToolSpec
from app.registry.registry import ToolRegistry
from app.security.roles import ROLE_PERMISSIONS, permissions_for

from .models import (
    Plan,
    PlanStep,
    PlanValidationResult,
    Reference,
    ValidatedPlan,
    ValidatedStep,
    ValidationIssue,
    find_references,
    is_whole_reference,
)


def validate_plan(
    raw_plan: dict[str, Any] | Plan,
    *,
    registry: ToolRegistry,
    role: str,
    subject: dict[str, str] | None = None,
) -> PlanValidationResult:
    """Check a plan for a role. `subject` (self-service users only) limits which
    record the plan may touch, e.g. {"employee_id": "E102"}."""
    issues: list[ValidationIssue] = []

    def fail(code: str, message: str, step_id: str | None = None) -> None:
        issues.append(ValidationIssue(code=code, message=message, step_id=step_id))

    # 1. Format ---------------------------------------------------------------
    try:
        plan = raw_plan if isinstance(raw_plan, Plan) else Plan.model_validate(raw_plan)
    except ValidationError as exc:
        for err in exc.errors():
            where = ".".join(str(p) for p in err["loc"]) or "plan"
            fail("invalid_plan_format", f"{where}: {err['msg']}")
        return PlanValidationResult(valid=False, errors=issues)

    if role not in ROLE_PERMISSIONS:
        fail("unknown_role", f"Role '{role}' is not recognised")
        return PlanValidationResult(valid=False, errors=issues)
    allowed = permissions_for(role)

    # 2. Unique step IDs --------------------------------------------------------
    steps_by_id: dict[str, PlanStep] = {}
    for step in plan.steps:
        if step.id in steps_by_id:
            fail("duplicate_step_id", f"Step ID '{step.id}' is used more than once", step.id)
        steps_by_id[step.id] = step

    # 3-5. Tools, permissions, inputs ------------------------------------------------
    specs: dict[str, ToolSpec] = {}
    for step in plan.steps:
        if not registry.has(step.tool):
            fail("unknown_tool", f"'{step.tool}' is not a registered tool", step.id)
            continue
        spec = registry.get(step.tool)
        specs[step.id] = spec

        if spec.domain != plan.domain:
            fail(
                "domain_mismatch",
                f"'{spec.name}' belongs to {spec.domain}, but the plan is for {plan.domain}",
                step.id,
            )
        if spec.permission not in allowed:
            fail(
                "permission_denied",
                f"Role '{role}' lacks permission '{spec.permission}' needed by '{spec.name}'",
                step.id,
            )
        _check_inputs(step, spec, fail)
        _check_trusted_inputs(step, spec, steps_by_id, fail)
        _check_subject(step, subject, fail)

    # 6. Dependencies -------------------------------------------------------------
    for step in plan.steps:
        for dep in step.depends_on:
            if dep == step.id:
                fail("self_dependency", f"Step '{step.id}' depends on itself", step.id)
            elif dep not in steps_by_id:
                fail("unknown_dependency", f"Depends on unknown step '{dep}'", step.id)

    # 8 (before 7, because reference checks need a loop-free graph). Cycles ------
    stages = _stages(plan.steps, steps_by_id)
    if stages is None:
        fail("dependency_cycle", "Steps depend on each other in a loop, so none could start")

    # 7. References ---------------------------------------------------------------
    if stages is not None:
        ancestors = _ancestors(plan.steps, steps_by_id)
        for step in plan.steps:
            refs = find_references(step.inputs)
            if step.condition is not None:
                cond_refs = find_references(step.condition.ref)
                if len(cond_refs) != 1 or cond_refs[0].text != step.condition.ref:
                    fail(
                        "invalid_condition",
                        f"Condition ref '{step.condition.ref}' must be one $step.output reference",
                        step.id,
                    )
                refs += cond_refs
            for ref in refs:
                _check_reference(step, ref, steps_by_id, ancestors, specs, fail)

    if issues:
        return PlanValidationResult(valid=False, errors=issues)

    # 9. Approval -----------------------------------------------------------------
    validated_steps = []
    for step in plan.steps:
        spec = specs[step.id]
        reason = None
        if spec.risk_level == "high":
            reason = f"'{spec.name}' is a high-risk action; human approval is mandatory"
        elif step.requires_approval:
            reason = "Approval requested by the plan"
        validated_steps.append(
            ValidatedStep(
                **step.model_dump(exclude={"requires_approval"}),
                requires_approval=reason is not None,
                approval_reason=reason,
                risk_level=spec.risk_level,
                permission=spec.permission,
                idempotent=spec.idempotent,
            )
        )

    return PlanValidationResult(
        valid=True,
        plan=ValidatedPlan(
            goal=plan.goal,
            domain=plan.domain,
            role=role,
            steps=validated_steps,
            stages=stages or [],
        ),
    )


# --- helpers --------------------------------------------------------------------


def _check_subject(step: PlanStep, subject: dict[str, str] | None, fail) -> None:
    """Self-service: inputs such as employee_id must be the user's own, written out.

    A reference ("$s1.output.employee_id") is refused too: it could point at
    anyone, and a literal value is all a self-service plan ever needs.
    """
    for name, allowed in (subject or {}).items():
        if name in step.inputs and step.inputs[name] != allowed:
            fail(
                "outside_scope",
                f"Input '{name}' must be {allowed}: you can only act on your own records "
                f"(got {step.inputs[name]!r})",
                step.id,
            )


def _check_inputs(step: PlanStep, spec: ToolSpec, fail) -> None:
    fields = spec.input_model.model_fields

    for name in step.inputs:
        if name not in fields:
            fail(
                "unknown_input",
                f"'{spec.name}' has no input named '{name}' (expected: {', '.join(fields)})",
                step.id,
            )

    for name, field in fields.items():
        if name not in step.inputs:
            if field.is_required():
                fail("missing_input", f"'{spec.name}' needs input '{name}'", step.id)
            continue

        value = step.inputs[name]
        if find_references(value):
            continue  # only known at run time; ToolSpec.run validates it then

        adapter = TypeAdapter(
            Annotated[field.annotation, *field.metadata] if field.metadata else field.annotation
        )
        try:
            adapter.validate_python(value)
        except ValidationError as exc:
            fail(
                "invalid_input",
                f"Input '{name}' for '{spec.name}': {exc.errors()[0]['msg']}",
                step.id,
            )


def _check_trusted_inputs(step: PlanStep, spec: ToolSpec, steps_by_id, fail) -> None:
    """Inputs such as a refund proposal must be the whole output of a specific tool.

    This stops a plan (and so an LLM) from writing its own refund amount:
    the money figure can only come from the deterministic calculation step.
    """
    for name, source_tool in spec.trusted_inputs.items():
        if name not in step.inputs:
            continue  # reported as missing_input
        value = step.inputs[name]
        refs = find_references(value) if is_whole_reference(value) else []
        source = steps_by_id.get(refs[0].step_id) if refs else None
        if not refs or refs[0].path or (source is not None and source.tool != source_tool):
            fail(
                "untrusted_input",
                f"Input '{name}' of '{spec.name}' must be the whole output of a "
                f"'{source_tool}' step, e.g. \"$s4.output\"",
                step.id,
            )


def _check_reference(step, ref: Reference, steps_by_id, ancestors, specs, fail) -> None:
    if ref.step_id not in steps_by_id:
        fail("invalid_reference", f"{ref.text} refers to unknown step '{ref.step_id}'", step.id)
        return
    if ref.step_id not in ancestors[step.id]:
        fail(
            "missing_dependency",
            f"{ref.text} uses step '{ref.step_id}', so '{ref.step_id}' must be in depends_on",
            step.id,
        )
        return
    source = specs.get(ref.step_id)
    if source is not None and not _path_exists(source.output_model, ref.path):
        fail(
            "invalid_reference",
            f"{ref.text}: '{source.name}' output has no field '{'.'.join(ref.path)}'",
            step.id,
        )


def _stages(steps: list[PlanStep], steps_by_id: dict[str, PlanStep]) -> list[list[str]] | None:
    """Group steps into waves (Kahn's algorithm). None means there is a cycle.

    Wave 1 = steps with no dependencies; wave 2 = steps that only need wave 1;
    and so on. Steps in the same wave do not need each other, so they can run
    in parallel.
    """
    waiting = {
        s.id: {d for d in s.depends_on if d in steps_by_id and d != s.id} for s in steps
    }
    done: set[str] = set()
    stages: list[list[str]] = []
    while waiting:
        ready = [sid for sid, deps in waiting.items() if deps <= done]
        if not ready:
            return None
        stages.append(ready)
        done.update(ready)
        for sid in ready:
            del waiting[sid]
    return stages


def _ancestors(steps: list[PlanStep], steps_by_id: dict[str, PlanStep]) -> dict[str, set[str]]:
    """For each step, every step it waits on directly or indirectly."""
    memo: dict[str, set[str]] = {}

    def visit(sid: str) -> set[str]:
        if sid not in memo:
            result: set[str] = set()
            for dep in steps_by_id[sid].depends_on:
                if dep in steps_by_id and dep != sid:
                    result |= {dep} | visit(dep)
            memo[sid] = result
        return memo[sid]

    return {s.id: visit(s.id) for s in steps}


def _path_exists(model: Any, path: tuple[str, ...]) -> bool:
    """Does `model` have the nested field `path`? Unknown shapes (lists, dicts) are allowed."""
    current = model
    for part in path:
        current = _unwrap_optional(current)
        if not (isinstance(current, type) and issubclass(current, BaseModel)):
            return True  # cannot look inside lists/dicts statically; checked at run time
        if part in current.model_fields:
            current = current.model_fields[part].annotation
        elif part in current.model_computed_fields:
            current = current.model_computed_fields[part].return_type
        else:
            return False
    return True


def _unwrap_optional(annotation: Any) -> Any:
    """Turn `X | None` into `X`."""
    if get_origin(annotation) in (Union, types.UnionType):
        args = [a for a in get_args(annotation) if a is not type(None)]
        if len(args) == 1:
            return args[0]
    return annotation
