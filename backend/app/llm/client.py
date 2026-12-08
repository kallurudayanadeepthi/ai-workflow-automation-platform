"""Talk to a language model, getting back JSON that matches a schema.

    LLM          the protocol the rest of the app uses
    GroqClient   the real thing: Groq's OpenAI-compatible chat API
    FakeLLM      scripted answers, for tests (no network, no key)

"Structured outputs" (response_format json_schema, strict) make Groq
constrain the model so its reply always parses as JSON matching the
schema. We still validate the reply ourselves with Pydantic afterwards:
the model's output is input to our program, never trusted as-is.
"""

import asyncio
import json
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Protocol

import httpx
from pydantic import BaseModel

if TYPE_CHECKING:
    from app.config import Settings

# Requests that can succeed if tried again: rate limits and server-side errors.
RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}
MAX_RETRY_AFTER_SECONDS = 20.0  # wait at most this long when Groq says "try again in N s"


class LLMError(Exception):
    """The model could not give a usable answer.

    code: not_configured | rate_limited | unavailable | bad_request | bad_response
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


class LLMResponse(BaseModel):
    data: dict[str, Any]
    model: str
    attempts: int
    duration_ms: int
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class LLM(Protocol):
    model: str

    async def complete_json(
        self, *, system: str, user: str, schema_name: str, schema: dict[str, Any]
    ) -> LLMResponse: ...


class GroqClient:
    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str = "https://api.groq.com/openai/v1",
        timeout: float = 30.0,
        max_attempts: int = 3,
        retry_base_delay: float = 1.0,
        reasoning_effort: str | None = None,
        http: httpx.AsyncClient | None = None,
    ) -> None:
        self.api_key = api_key
        self.reasoning_effort = reasoning_effort or None
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_attempts = max_attempts
        self.retry_base_delay = retry_base_delay
        self._http = http

    @classmethod
    def from_settings(cls, settings: "Settings") -> "GroqClient":
        return cls(
            api_key=settings.groq_api_key,
            model=settings.groq_model,
            base_url=settings.groq_base_url,
            timeout=settings.llm_timeout_seconds,
            max_attempts=settings.llm_max_attempts,
            reasoning_effort=settings.llm_reasoning_effort,
        )

    def _client(self) -> httpx.AsyncClient:
        if self._http is None or self._http.is_closed:
            self._http = httpx.AsyncClient(timeout=self.timeout)
        return self._http

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.aclose()

    async def complete_json(
        self, *, system: str, user: str, schema_name: str, schema: dict[str, Any]
    ) -> LLMResponse:
        if not self.api_key:
            raise LLMError("not_configured", "GROQ_API_KEY is not set in backend/.env")

        payload = {
            "model": self.model,
            "temperature": 0,  # same request, same answer (as far as the model allows)
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": schema_name, "strict": True, "schema": schema},
            },
        }
        if self.reasoning_effort:
            payload["reasoning_effort"] = self.reasoning_effort
        started = time.perf_counter()
        last_error = LLMError("unavailable", "No attempt made")

        for attempt in range(1, self.max_attempts + 1):
            delay = self.retry_base_delay * 2 ** (attempt - 1)
            try:
                response = await self._client().post(
                    f"{self.base_url}/chat/completions",
                    json=payload,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    timeout=self.timeout,
                )
            except httpx.TimeoutException:
                last_error = LLMError("unavailable", f"The language model did not answer within {self.timeout:g}s")
            except httpx.HTTPError as exc:
                last_error = LLMError("unavailable", f"Could not reach the language model: {type(exc).__name__}")
            else:
                if response.status_code == 200:
                    return self._parse(response, attempt, started)
                if response.status_code in (401, 403):
                    raise LLMError("not_configured", "The Groq API key was refused; check GROQ_API_KEY")
                if response.status_code not in RETRYABLE_STATUS:
                    raise LLMError("bad_request", f"The language model rejected the request: {_error_text(response)}")
                code = "rate_limited" if response.status_code == 429 else "unavailable"
                last_error = LLMError(code, f"Language model error {response.status_code}: {_error_text(response)}")
                delay = max(delay, min(_retry_after(response), MAX_RETRY_AFTER_SECONDS))

            if attempt < self.max_attempts:
                await asyncio.sleep(delay)

        raise last_error

    def _parse(self, response: httpx.Response, attempts: int, started: float) -> LLMResponse:
        try:
            body = response.json()
            content = body["choices"][0]["message"]["content"]
            data = json.loads(content)
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMError("bad_response", f"The language model's reply was not valid JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise LLMError("bad_response", "The language model's reply was not a JSON object")
        usage = body.get("usage") or {}
        return LLMResponse(
            data=data,
            model=body.get("model", self.model),
            attempts=attempts,
            duration_ms=round((time.perf_counter() - started) * 1000),
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
        )


def _error_text(response: httpx.Response) -> str:
    try:
        return str(response.json()["error"]["message"])[:300]
    except (ValueError, KeyError, TypeError):
        return response.text[:300] or response.reason_phrase


def _retry_after(response: httpx.Response) -> float:
    try:
        return float(response.headers.get("retry-after", 0))
    except ValueError:
        return 0.0


# --- for tests --------------------------------------------------------------------------


Reply = dict[str, Any] | Exception | Callable[[str, str], dict[str, Any]]


class FakeLLM:
    """Returns scripted replies in order and records every call.

    A reply can be a dict (returned as the JSON answer), an exception
    (raised), or a function of (system, user) that builds the dict.
    """

    def __init__(self, *replies: Reply, model: str = "fake-model") -> None:
        self.model = model
        self.replies = list(replies)
        self.calls: list[dict[str, Any]] = []

    async def complete_json(self, *, system, user, schema_name, schema) -> LLMResponse:
        self.calls.append({"system": system, "user": user, "schema_name": schema_name, "schema": schema})
        if not self.replies:
            raise AssertionError("FakeLLM has no reply left for this call")
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        data = reply(system, user) if callable(reply) else reply
        return LLMResponse(data=data, model=self.model, attempts=1, duration_ms=0)
