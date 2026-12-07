"""Filling in $step.output references and checking conditions at run time.

The validator already proved that every reference points at a real step
and (where it could tell) a real field. Here we look the values up in the
actual outputs. Anything unexpected raises ReferenceResolutionError,
which fails the step instead of guessing.
"""

import json
from typing import Any

from app.planning.models import REFERENCE_PATTERN, Condition


class ReferenceResolutionError(Exception):
    pass


def lookup(outputs: dict[str, Any], step_id: str, path: tuple[str, ...]) -> Any:
    """Follow a path such as ("structure", "grade") into a step's output."""
    if step_id not in outputs:
        raise ReferenceResolutionError(f"Step '{step_id}' has no output (it did not succeed)")
    value: Any = outputs[step_id]
    walked = f"${step_id}.output"
    for part in path:
        walked += f".{part}"
        if isinstance(value, dict) and part in value:
            value = value[part]
        elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        else:
            raise ReferenceResolutionError(f"{walked} does not exist in the output")
    return value


def _as_text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value)


def resolve(value: Any, outputs: dict[str, Any]) -> Any:
    """Replace every reference inside `value` with the real data."""
    if isinstance(value, dict):
        return {key: resolve(item, outputs) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve(item, outputs) for item in value]
    if not isinstance(value, str):
        return value

    whole = REFERENCE_PATTERN.fullmatch(value)
    if whole:  # keep the original type: object, number, true/false
        return lookup(outputs, whole.group(1), _path(whole.group(2)))

    # References inside longer text become text.
    return REFERENCE_PATTERN.sub(
        lambda m: _as_text(lookup(outputs, m.group(1), _path(m.group(2)))), value
    )


def condition_holds(condition: Condition, outputs: dict[str, Any]) -> bool:
    actual = resolve(condition.ref, outputs)
    # In Python True == 1, so compare booleans strictly: `eligible equals 1` must not pass.
    same = (isinstance(actual, bool) == isinstance(condition.value, bool)) and actual == condition.value
    return same if condition.operator == "equals" else not same


def _path(raw: str) -> tuple[str, ...]:
    return tuple(part for part in raw.split(".") if part)
