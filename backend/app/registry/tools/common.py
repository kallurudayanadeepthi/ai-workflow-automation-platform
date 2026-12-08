"""Helpers shared by all tools: safe ID types, one way to call enterprise
APIs, and the eligibility-check format used by the support tools."""

from typing import Annotated, Any, Literal

import httpx
from pydantic import BaseModel, Field

from ..base import ToolContext, ToolExecutionError

# IDs are inserted into API URLs, and later the LLM supplies them.
# Allowing only letters, digits and dashes blocks values such as
# "../admin" or "ORD-1?x=y" from changing which URL is called.
SafeId = Annotated[str, Field(pattern=r"^[A-Za-z0-9-]{1,32}$")]
Month = Annotated[str, Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$", examples=["2025-12"])]

# Why a customer wants a refund or replacement. "other" covers anything a
# policy does not list (not arrived yet, wrong colour, ...): it is accepted
# so the request can be answered, and the policy check then says no.
CustomerReason = Literal["damaged_on_arrival", "defective", "changed_mind", "other"]

REASON_WORDS = {
    "damaged_on_arrival": "arrived damaged",
    "defective": "is defective",
    "changed_mind": "is no longer wanted",
    "other": "is being returned for another reason",
}


class Check(BaseModel):
    """One policy check: `detail` is for staff, `customer_message` is what the customer is told if it fails."""

    check: str
    passed: bool
    detail: str
    customer_message: str


def explain(kind: str, order_id: str, product: str, checks: list[Check]) -> str:
    """A short, plain-language decision the customer can be sent as-is."""
    failed = [c.customer_message for c in checks if not c.passed]
    if not failed:
        return f"Your order {order_id} ({product}) qualifies for a {kind} under our policy."
    return f"We cannot offer a {kind} for order {order_id} ({product}). " + " ".join(failed)


def allowed_reasons_text(reasons: list[str]) -> str:
    words = [REASON_WORDS.get(r, r) for r in reasons]
    joined = ", ".join(words[:-1]) + (" or " if len(words) > 1 else "") + words[-1] if words else "no reasons"
    return f"This is only possible when the item {joined}."


async def call_api(
    ctx: ToolContext,
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    json: dict[str, Any] | None = None,
) -> Any:
    """Call an enterprise API and turn failures into ToolExecutionError.

    Failures are sorted into retryable (network problems, 5xx: the other
    system may recover) and not retryable (4xx: asking again gives the
    same answer). The engine uses this to decide whether to retry.
    """
    try:
        response = await ctx.http.request(method, path, params=params, json=json)
    except httpx.TimeoutException as exc:
        raise ToolExecutionError(f"Timed out calling {path}", retryable=True) from exc
    except httpx.TransportError as exc:
        raise ToolExecutionError(f"Could not reach {path}: {exc}", retryable=True) from exc

    if response.status_code >= 500:
        raise ToolExecutionError(
            f"{path} returned server error {response.status_code}", retryable=True
        )
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail", response.text)
        except ValueError:
            detail = response.text
        raise ToolExecutionError(f"{detail} (HTTP {response.status_code})", retryable=False)
    return response.json()
