"""Helpers shared by all tools: safe ID types and one way to call enterprise APIs."""

from typing import Annotated, Any

import httpx
from pydantic import Field

from ..base import ToolContext, ToolExecutionError

# IDs are inserted into API URLs, and later the LLM supplies them.
# Allowing only letters, digits and dashes blocks values such as
# "../admin" or "ORD-1?x=y" from changing which URL is called.
SafeId = Annotated[str, Field(pattern=r"^[A-Za-z0-9-]{1,32}$")]
Month = Annotated[str, Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$", examples=["2025-12"])]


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
