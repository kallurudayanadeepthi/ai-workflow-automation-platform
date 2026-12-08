"""Building blocks for registered tools.

A *tool* is one business action the platform is allowed to perform,
such as "look up an order" or "calculate expected salary". Each tool
is an async Python function with:

* a typed input  (a Pydantic model)  -> becomes its input JSON Schema
* a typed output (a Pydantic model)  -> becomes its output JSON Schema
* metadata: description, domain, permission, risk level, idempotency

The @tool decorator reads the function's type hints and wraps it in a
ToolSpec. The workflow engine never calls the function directly: it
calls ToolSpec.run(), which validates the input before the function
runs and the output after it returns.
"""

import inspect
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal, get_type_hints

import httpx
from pydantic import BaseModel, ValidationError

RiskLevel = Literal["low", "medium", "high"]
Domain = Literal["customer_support", "hr_payroll"]

TOOL_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{2,63}$")


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class ToolError(Exception):
    """Base class for anything that goes wrong while running a tool.

    `retryable` tells the engine whether trying again could help:
    a timeout or a 503 might succeed next time; a 404 never will.
    """

    def __init__(self, message: str, *, retryable: bool = False, tool_name: str | None = None):
        super().__init__(message)
        self.message = message
        self.retryable = retryable
        self.tool_name = tool_name

    def __str__(self) -> str:
        prefix = f"[{self.tool_name}] " if self.tool_name else ""
        return f"{prefix}{self.message}"


class ToolInputError(ToolError):
    """The input did not match the tool's input schema. Never retryable."""


class ToolExecutionError(ToolError):
    """The tool ran but failed (API error, no matching record, ...)."""


class UnknownToolError(KeyError):
    """A plan referred to a tool that is not in the registry."""


# ---------------------------------------------------------------------------
# Runtime context
# ---------------------------------------------------------------------------


@dataclass
class ToolContext:
    """What a tool receives besides its input.

    http:  client for the enterprise APIs. Tests swap in a client that
           talks to the app in-process, so no server needs to be running.
    today: injected rather than read from the clock inside tools, so
           date-based rules (like the replacement window) are testable.
    run_id / step_id: which workflow step is running. Tools that move
           money use them to build an idempotency key.
    """

    http: httpx.AsyncClient
    today: date = field(default_factory=date.today)
    run_id: str | None = None
    step_id: str | None = None

    @property
    def idempotency_key(self) -> str:
        """Same run + same step = same key, however many times the step is retried."""
        if not (self.run_id and self.step_id):
            raise ToolExecutionError(
                "This tool must run inside a workflow (no run/step ID for an idempotency key)"
            )
        return f"{self.run_id}:{self.step_id}"


ToolHandler = Callable[[Any, ToolContext], Awaitable[Any]]


# ---------------------------------------------------------------------------
# Tool specification
# ---------------------------------------------------------------------------


class ToolDescription(BaseModel):
    """The public, JSON-friendly view of a tool (what the planner and UI see)."""

    name: str
    description: str
    domain: Domain
    permission: str
    risk_level: RiskLevel
    idempotent: bool
    trusted_inputs: dict[str, str]
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    domain: Domain
    permission: str
    risk_level: RiskLevel
    idempotent: bool
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    handler: ToolHandler
    # input name -> tool whose output it must come from (see tool() below)
    trusted_inputs: dict[str, str] = field(default_factory=dict)

    async def run(self, raw_input: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
        """Validate input, call the handler, validate output, return plain JSON data."""
        try:
            args = self.input_model.model_validate(raw_input)
        except ValidationError as exc:
            raise ToolInputError(_summarize(exc), tool_name=self.name) from exc

        try:
            result = await self.handler(args, ctx)
        except ToolError as exc:
            exc.tool_name = self.name
            raise
        except Exception as exc:  # a bug inside the tool itself
            raise ToolExecutionError(
                f"Unexpected error: {exc}", retryable=False, tool_name=self.name
            ) from exc

        output = (
            result
            if isinstance(result, self.output_model)
            else self.output_model.model_validate(result)
        )
        # mode="json" turns Decimal and date into strings, so the result can be
        # stored in the database and passed to the next step unchanged.
        return output.model_dump(mode="json")

    def describe(self) -> ToolDescription:
        return ToolDescription(
            name=self.name,
            description=self.description,
            domain=self.domain,
            permission=self.permission,
            risk_level=self.risk_level,
            idempotent=self.idempotent,
            trusted_inputs=dict(self.trusted_inputs),
            input_schema=self.input_model.model_json_schema(),
            output_schema=self.output_model.model_json_schema(),
        )


def _summarize(exc: ValidationError) -> str:
    """Short, readable version of a Pydantic error, e.g. "order_id: String should match pattern"."""
    parts = []
    for err in exc.errors():
        location = ".".join(str(p) for p in err["loc"]) or "input"
        parts.append(f"{location}: {err['msg']}")
    return "Invalid input: " + "; ".join(parts)


def tool(
    *,
    name: str,
    description: str,
    domain: Domain,
    permission: str,
    risk_level: RiskLevel,
    idempotent: bool,
    trusted_inputs: dict[str, str] | None = None,
) -> Callable[[ToolHandler], ToolSpec]:
    """Turn an async function into a ToolSpec.

    The function must look like:
        async def my_tool(args: SomeInputModel, ctx: ToolContext) -> SomeOutputModel
    Mistakes (wrong name format, missing type hints, not async) fail at
    import time, so a broken tool can never reach the registry.

    trusted_inputs: {"proposal": "calculate_refund_amount"} means the plan
    must fill `proposal` with the whole output of a calculate_refund_amount
    step. A value written directly into the plan (for example an amount
    an LLM made up) is rejected by the validator.
    """

    def decorator(func: ToolHandler) -> ToolSpec:
        if not TOOL_NAME_PATTERN.match(name):
            raise ValueError(f"Tool name '{name}' must be snake_case, 3-64 characters")
        if not inspect.iscoroutinefunction(func):
            raise TypeError(f"Tool '{name}' must be defined with 'async def'")

        hints = get_type_hints(func)
        params = list(inspect.signature(func).parameters)
        input_model = hints.get(params[0]) if params else None
        output_model = hints.get("return")
        for label, model in (("input", input_model), ("output", output_model)):
            if not (isinstance(model, type) and issubclass(model, BaseModel)):
                raise TypeError(f"Tool '{name}' needs a Pydantic model as its {label} type hint")

        for input_name in trusted_inputs or {}:
            if input_name not in input_model.model_fields:
                raise TypeError(f"Tool '{name}': trusted input '{input_name}' is not an input field")

        return ToolSpec(
            name=name,
            description=description,
            domain=domain,
            permission=permission,
            risk_level=risk_level,
            idempotent=idempotent,
            input_model=input_model,
            output_model=output_model,
            handler=func,
            trusted_inputs=dict(trusted_inputs or {}),
        )

    return decorator
