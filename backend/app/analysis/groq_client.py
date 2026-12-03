"""Groq LLM client for D4's AI narrative (Groq's OpenAI-compatible API).

Design rules
------------
* The AI is optional. Every failure is an ``LLMError`` subclass, so the caller
  can catch one exception type and fall back to the template narrative.
* Three modes (env ``AI_MODE``): ``live`` (real Groq), ``mock`` (offline,
  deterministic, used by tests and demos) and ``off`` (AI disabled).
  If ``AI_MODE`` is unset it is ``live`` when ``GROQ_API_KEY`` is set, else ``off``.
* Bounded: request timeout, capped retries, capped waiting, and a per-client
  request cap so one research run can never hammer the free-tier rate limit.
* The API key is read only from the environment, hidden from ``repr()``, and is
  never written to logs or error messages. Prompts are never logged either.
* Uses ``httpx`` (already a backend dependency), so no new package is needed.

Environment variables
---------------------
GROQ_API_KEY, AI_MODE, GROQ_MODEL, GROQ_BASE_URL, GROQ_TIMEOUT_SECONDS,
GROQ_MAX_RETRIES, GROQ_MAX_REQUESTS_PER_RUN, GROQ_MAX_OUTPUT_TOKENS.
"""

from __future__ import annotations

import asyncio
import os
import random
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Literal, Protocol

import httpx

AIMode = Literal["live", "mock", "off"]

# Free-tier model lineups change often. Verify at https://console.groq.com/docs/models
# and override with the GROQ_MODEL environment variable instead of editing code.
DEFAULT_MODEL = "llama-3.3-70b-versatile"
DEFAULT_BASE_URL = "https://api.groq.com/openai/v1"
_MODES = {"live", "mock", "off"}


# --- Errors ---------------------------------------------------------------
class LLMError(Exception):
    """Base class. Callers catch this and use the template fallback."""


class LLMUnavailable(LLMError):
    """AI is off, not configured, over its request cap, or the server is down."""


class LLMAuthError(LLMError):
    """The API key was rejected (HTTP 401/403). Not retried."""


class LLMRateLimited(LLMError):
    """Rate limit (HTTP 429) still in force after the allowed retries."""


class LLMTimeout(LLMError):
    """The request timed out on every allowed attempt."""


class LLMBadResponse(LLMError):
    """The request was rejected (e.g. retired model) or the reply was unusable."""


# --- Settings -------------------------------------------------------------
@dataclass(frozen=True)
class GroqSettings:
    api_key: str | None = field(default=None, repr=False)  # never shown in repr
    mode: AIMode = "off"
    model: str = DEFAULT_MODEL
    base_url: str = DEFAULT_BASE_URL
    timeout_seconds: float = 15.0
    max_retries: int = 2
    max_requests_per_run: int = 4
    max_output_tokens: int = 300
    temperature: float = 0.2
    max_retry_wait_seconds: float = 8.0

    def __post_init__(self) -> None:
        if self.mode not in _MODES:
            raise ValueError(f"AI_MODE must be one of {sorted(_MODES)}, got {self.mode!r}.")
        if not 0 < self.timeout_seconds <= 120:
            raise ValueError("GROQ_TIMEOUT_SECONDS must be between 0 and 120.")
        if not 0 <= self.max_retries <= 5:
            raise ValueError("GROQ_MAX_RETRIES must be between 0 and 5.")
        if not 1 <= self.max_requests_per_run <= 50:
            raise ValueError("GROQ_MAX_REQUESTS_PER_RUN must be between 1 and 50.")
        if not 1 <= self.max_output_tokens <= 2000:
            raise ValueError("GROQ_MAX_OUTPUT_TOKENS must be between 1 and 2000.")
        if not self.model.strip():
            raise ValueError("GROQ_MODEL must not be empty.")

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> GroqSettings:
        env = os.environ if environ is None else environ
        key = (env.get("GROQ_API_KEY") or "").strip() or None
        mode = (env.get("AI_MODE") or "").strip().lower() or ("live" if key else "off")
        return cls(
            api_key=key,
            mode=mode,  # type: ignore[arg-type]  # validated in __post_init__
            model=(env.get("GROQ_MODEL") or DEFAULT_MODEL).strip(),
            base_url=(env.get("GROQ_BASE_URL") or DEFAULT_BASE_URL).strip().rstrip("/"),
            timeout_seconds=_number(env, "GROQ_TIMEOUT_SECONDS", 15.0, float),
            max_retries=_number(env, "GROQ_MAX_RETRIES", 2, int),
            max_requests_per_run=_number(env, "GROQ_MAX_REQUESTS_PER_RUN", 4, int),
            max_output_tokens=_number(env, "GROQ_MAX_OUTPUT_TOKENS", 300, int),
        )


def _number(env: Mapping[str, str], name: str, default, cast):
    raw = (env.get(name) or "").strip()
    if not raw:
        return default
    try:
        return cast(raw)
    except ValueError:
        raise ValueError(f"{name} must be a number, got {raw!r}.") from None


# --- Public interface -----------------------------------------------------
@dataclass(frozen=True)
class LLMResult:
    text: str
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    latency_ms: int = 0
    mock: bool = False


class NarrativeLLM(Protocol):
    async def complete(self, system: str, user: str) -> LLMResult: ...


class DisabledLLM:
    """Used when AI is off or not configured. Always raises ``LLMUnavailable``."""

    def __init__(self, reason: str = "AI is disabled.") -> None:
        self.reason = reason

    async def complete(self, system: str, user: str) -> LLMResult:
        raise LLMUnavailable(self.reason)


class MockLLM:
    """Offline stand-in: no network, no key. Deterministic and inspectable."""

    def __init__(
        self,
        responses: list[str] | None = None,
        *,
        fail_with: LLMError | None = None,
    ) -> None:
        self._responses = list(responses) if responses else None
        self._fail_with = fail_with
        self.calls: list[tuple[str, str]] = []

    async def complete(self, system: str, user: str) -> LLMResult:
        self.calls.append((system, user))
        if self._fail_with is not None:
            raise self._fail_with
        if self._responses:
            text = self._responses[min(len(self.calls), len(self._responses)) - 1]
        else:
            text = f"[mock narrative] Summary based on {len(user)} characters of validated evidence."
        return LLMResult(text=text, model="mock", latency_ms=0, mock=True)


class GroqClient:
    """Async client for Groq's chat-completions endpoint."""

    def __init__(
        self,
        settings: GroqSettings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        random_fn: Callable[[], float] = random.random,
    ) -> None:
        if not settings.api_key:
            raise LLMUnavailable("GROQ_API_KEY is not set.")
        self._settings = settings
        self._transport = transport
        self._sleep = sleep
        self._random = random_fn
        self._requests_made = 0
        self._http: httpx.AsyncClient | None = None

    @property
    def requests_made(self) -> int:
        return self._requests_made

    def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            s = self._settings
            self._http = httpx.AsyncClient(
                base_url=s.base_url,
                headers={"Authorization": f"Bearer {s.api_key}"},
                timeout=httpx.Timeout(s.timeout_seconds),
                transport=self._transport,
            )
        return self._http

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    async def __aenter__(self) -> GroqClient:
        return self

    async def __aexit__(self, *exc_info) -> None:
        await self.aclose()

    async def complete(self, system: str, user: str) -> LLMResult:
        s = self._settings
        payload = {
            "model": s.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": s.temperature,
            "max_tokens": s.max_output_tokens,
        }
        started = time.monotonic()
        last_error: LLMError | None = None

        for attempt in range(s.max_retries + 1):
            if self._requests_made >= s.max_requests_per_run:
                raise LLMUnavailable("Per-run AI request cap reached.")
            self._requests_made += 1

            retry_after: float | None = None
            try:
                response = await self._client().post("/chat/completions", json=payload)
            except httpx.TimeoutException:
                last_error, retryable = LLMTimeout("Groq request timed out."), True
            except httpx.TransportError:
                last_error, retryable = LLMUnavailable("Network error contacting Groq."), True
            else:
                if response.status_code == 200:
                    return self._parse(response, started)
                last_error, retryable, retry_after = _classify_error(response)

            if not retryable or attempt == s.max_retries:
                raise last_error
            await self._sleep(self._delay(attempt, retry_after))

        raise last_error or LLMUnavailable("Groq request failed.")  # pragma: no cover

    def _delay(self, attempt: int, retry_after: float | None) -> float:
        cap = self._settings.max_retry_wait_seconds
        if retry_after is not None:
            return min(retry_after, cap)
        backoff = min(cap, 0.5 * (2**attempt))
        return backoff * (0.5 + 0.5 * self._random())  # jitter

    def _parse(self, response: httpx.Response, started: float) -> LLMResult:
        try:
            data = response.json()
            text = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise LLMBadResponse("Groq returned an unexpected response shape.") from None
        if not isinstance(text, str) or not text.strip():
            raise LLMBadResponse("Groq returned an empty reply.")
        usage = data.get("usage") if isinstance(data, dict) else None
        usage = usage if isinstance(usage, dict) else {}
        return LLMResult(
            text=text.strip(),
            model=str(data.get("model") or self._settings.model),
            prompt_tokens=_as_int(usage.get("prompt_tokens")),
            completion_tokens=_as_int(usage.get("completion_tokens")),
            latency_ms=int((time.monotonic() - started) * 1000),
        )


def _as_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _api_message(response: httpx.Response) -> str:
    """Short, safe error text from Groq's JSON body (never headers or the key)."""
    try:
        message = response.json()["error"]["message"]
        return message[:200] if isinstance(message, str) else ""
    except (ValueError, KeyError, TypeError):
        return ""


def _classify_error(response: httpx.Response) -> tuple[LLMError, bool, float | None]:
    """Return (error, retryable, retry_after_seconds)."""
    status = response.status_code
    if status in (401, 403):
        return LLMAuthError("Groq rejected the API key."), False, None
    if status == 429:
        retry_after: float | None = None
        try:
            parsed = float(response.headers.get("retry-after", ""))
            retry_after = parsed if parsed >= 0 else None
        except ValueError:
            pass
        return LLMRateLimited("Groq rate limit reached."), True, retry_after
    if status >= 500:
        return LLMUnavailable(f"Groq server error ({status})."), True, None
    detail = _api_message(response)
    suffix = f": {detail}" if detail else "."
    return LLMBadResponse(f"Groq rejected the request ({status}){suffix}"), False, None


def build_llm(
    settings: GroqSettings | None = None,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> NarrativeLLM:
    """Pick the right client for the configured mode. Never raises for a missing key."""
    s = settings or GroqSettings.from_env()
    if s.mode == "mock":
        return MockLLM()
    if s.mode == "off":
        return DisabledLLM("AI is turned off (AI_MODE=off or no GROQ_API_KEY).")
    if not s.api_key:
        return DisabledLLM("AI_MODE=live but GROQ_API_KEY is not set.")
    return GroqClient(s, transport=transport)