"""The plan format.

A plan is a goal plus a list of steps. Each step names ONE registered
tool and gives its inputs. A plan is pure data: it contains no code,
so it can be checked completely before anything runs.

Referring to earlier results
----------------------------
An input value may point at the output of an earlier step:

    "$s1.output"              the whole output of step s1
    "$s1.output.order_id"     one field of it
    "$s3.output.structure.grade"   a nested field

If the whole string is a reference, the step receives the original value
(object, number, true/false...). If a reference sits inside longer text,
it is replaced by its text form:

    "Replacement $s4.output.replacement_id is on its way."
"""

import re
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.registry.base import Domain, RiskLevel

STEP_ID_PATTERN = r"^[a-z][a-z0-9_]{0,31}$"

# $<step id>.output followed by zero or more .field parts
REFERENCE_PATTERN = re.compile(r"\$([a-z][a-z0-9_]{0,31})\.output((?:\.[A-Za-z0-9_]+)*)")

MAX_STEPS = 15


class Condition(BaseModel):
    """Run the step only if a value from an earlier step matches.

    Deliberately tiny: a reference, an operator and a constant. There is no
    expression language, so a plan can never smuggle in executable logic.
    """

    ref: str = Field(description="Reference to an earlier output, e.g. $s3.output.eligible")
    operator: Literal["equals", "not_equals"] = "equals"
    value: bool | int | float | str | None


class PlanStep(BaseModel):
    id: str = Field(pattern=STEP_ID_PATTERN, description="Short unique ID, e.g. s1")
    tool: str = Field(description="Name of a registered tool")
    purpose: str = Field(default="", max_length=200, description="One line, shown to users")
    inputs: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list)
    condition: Condition | None = None
    requires_approval: bool = Field(
        default=False,
        description="The planner may ask for approval. High-risk tools always require it.",
    )


class Plan(BaseModel):
    goal: str = Field(min_length=3, max_length=300)
    domain: Domain
    steps: list[PlanStep] = Field(min_length=1, max_length=MAX_STEPS)


# --- validated plan ----------------------------------------------------------


class ValidatedStep(PlanStep):
    risk_level: RiskLevel
    permission: str
    idempotent: bool
    approval_reason: str | None = None


class ValidatedPlan(BaseModel):
    """A plan that passed every check, enriched with what the engine needs."""

    goal: str
    domain: Domain
    role: str
    steps: list[ValidatedStep]
    stages: list[list[str]] = Field(
        description="Steps grouped by wave: steps in the same wave can run in parallel"
    )


class ValidationIssue(BaseModel):
    code: str
    message: str
    step_id: str | None = None


class PlanValidationResult(BaseModel):
    valid: bool
    errors: list[ValidationIssue] = Field(default_factory=list)
    plan: ValidatedPlan | None = None


# --- reference helpers (shared with the engine) -------------------------------


@dataclass(frozen=True)
class Reference:
    step_id: str
    path: tuple[str, ...]
    text: str  # the original "$s1.output.x" text


def find_references(value: Any) -> list[Reference]:
    """Every $step.output reference anywhere inside a value (strings, lists, dicts)."""
    found: list[Reference] = []
    if isinstance(value, str):
        for match in REFERENCE_PATTERN.finditer(value):
            path = tuple(p for p in match.group(2).split(".") if p)
            found.append(Reference(match.group(1), path, match.group(0)))
    elif isinstance(value, dict):
        for item in value.values():
            found.extend(find_references(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(find_references(item))
    return found


def is_whole_reference(value: Any) -> bool:
    """True when the string is exactly one reference and nothing else."""
    return isinstance(value, str) and REFERENCE_PATTERN.fullmatch(value) is not None
