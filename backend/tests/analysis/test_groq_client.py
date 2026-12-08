"""Tests for D4's Groq client. No network and no API key needed:
HTTP is replaced by httpx.MockTransport, and sleeping is captured, not waited."""

import asyncio
import json

import httpx
import pytest

from app.analysis import (
    DisabledLLM,
    GroqClient,
    GroqSettings,
    LLMAuthError,
    LLMBadResponse,
    LLMError,
    LLMRateLimited,
    LLMTimeout,
    LLMUnavailable,
    MockLLM,
    build_llm,
)

KEY = "gsk_TEST_SECRET_KEY_123"


def ok_body(text="Short gap note.", model="test-model"):
    return {
        "model": model,
        "choices": [{"message": {"role": "assistant", "content": text}}],
        "usage": {"prompt_tokens": 12, "completion_tokens": 7},
    }


def settings(**overrides) -> GroqSettings:
    base = dict(api_key=KEY, mode="live", model="test-model")
    base.update(overrides)
    return GroqSettings(**base)


def make_client(handler, **overrides):
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    client = GroqClient(
        settings(**overrides),
        transport=httpx.MockTransport(handler),
        sleep=fake_sleep,
        random_fn=lambda: 1.0,  # no jitter reduction -> predictable delays
    )
    return client, sleeps


def run(coro):
    return asyncio.run(coro)


# --- Success ---------------------------------------------------------------
def test_success_returns_text_usage_and_sends_correct_request():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=ok_body())

    client, sleeps = make_client(handler)
    result = run(client.complete("SYSTEM", "USER"))

    assert result.text == "Short gap note."
    assert result.model == "test-model"
    assert (result.prompt_tokens, result.completion_tokens) == (12, 7)
    assert result.mock is False
    assert seen["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert seen["auth"] == f"Bearer {KEY}"
    assert seen["body"]["model"] == "test-model"
    assert seen["body"]["max_tokens"] == 300
    assert seen["body"]["temperature"] == 0.2
    assert [m["role"] for m in seen["body"]["messages"]] == ["system", "user"]
    assert sleeps == [] and client.requests_made == 1


# --- Retries ---------------------------------------------------------------
def test_429_with_retry_after_waits_then_succeeds():
    replies = iter([httpx.Response(429, headers={"retry-after": "3"}), httpx.Response(200, json=ok_body())])
    client, sleeps = make_client(lambda r: next(replies))
    assert run(client.complete("s", "u")).text == "Short gap note."
    assert sleeps == [3.0] and client.requests_made == 2


def test_retry_after_is_capped():
    replies = iter([httpx.Response(429, headers={"retry-after": "600"}), httpx.Response(200, json=ok_body())])
    client, sleeps = make_client(lambda r: next(replies), max_retry_wait_seconds=8.0)
    run(client.complete("s", "u"))
    assert sleeps == [8.0]


def test_429_exhausts_retries_and_raises_rate_limited():
    client, sleeps = make_client(lambda r: httpx.Response(429), max_retries=2)
    with pytest.raises(LLMRateLimited):
        run(client.complete("s", "u"))
    assert client.requests_made == 3  # 1 try + 2 retries
    assert sleeps == [0.5, 1.0]  # exponential backoff, jitter factor = 1.0


def test_server_error_is_retried_then_succeeds():
    replies = iter([httpx.Response(503), httpx.Response(200, json=ok_body())])
    client, sleeps = make_client(lambda r: next(replies))
    assert run(client.complete("s", "u")).text
    assert len(sleeps) == 1


def test_persistent_server_error_raises_unavailable():
    client, _ = make_client(lambda r: httpx.Response(500), max_retries=1)
    with pytest.raises(LLMUnavailable):
        run(client.complete("s", "u"))
    assert client.requests_made == 2


def test_timeout_is_retried_then_raises_timeout():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    client, _ = make_client(handler, max_retries=1)
    with pytest.raises(LLMTimeout):
        run(client.complete("s", "u"))
    assert client.requests_made == 2


def test_network_error_raises_unavailable():
    def handler(request):
        raise httpx.ConnectError("down", request=request)

    client, _ = make_client(handler, max_retries=0)
    with pytest.raises(LLMUnavailable):
        run(client.complete("s", "u"))


# --- Errors that must NOT be retried ---------------------------------------
@pytest.mark.parametrize("status", [401, 403])
def test_auth_errors_are_not_retried_and_never_leak_the_key(status):
    client, sleeps = make_client(lambda r: httpx.Response(status, json={"error": {"message": KEY}}))
    with pytest.raises(LLMAuthError) as info:
        run(client.complete("s", "u"))
    assert KEY not in str(info.value)
    assert client.requests_made == 1 and sleeps == []


def test_bad_request_such_as_retired_model_is_not_retried_and_is_explained():
    body = {"error": {"message": "The model `old-model` has been decommissioned."}}
    client, _ = make_client(lambda r: httpx.Response(400, json=body))
    with pytest.raises(LLMBadResponse) as info:
        run(client.complete("s", "u"))
    assert "decommissioned" in str(info.value)
    assert client.requests_made == 1


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json=ok_body(text="   ")),
        httpx.Response(200, json={"choices": [{"message": {"content": None}}]}),
    ],
)
def test_unusable_200_replies_raise_bad_response(response):
    client, _ = make_client(lambda r: response)
    with pytest.raises(LLMBadResponse):
        run(client.complete("s", "u"))


# --- Request cap -----------------------------------------------------------
def test_request_cap_stops_further_calls_without_touching_the_network():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json=ok_body())

    client, _ = make_client(handler, max_requests_per_run=2)
    run(client.complete("s", "u"))
    run(client.complete("s", "u"))
    with pytest.raises(LLMUnavailable, match="cap"):
        run(client.complete("s", "u"))
    assert len(calls) == 2


def test_every_failure_is_catchable_as_llmerror():
    for exc in (LLMUnavailable, LLMAuthError, LLMRateLimited, LLMTimeout, LLMBadResponse):
        assert issubclass(exc, LLMError)


# --- Settings --------------------------------------------------------------
def test_settings_default_to_off_without_a_key_and_live_with_one():
    assert GroqSettings.from_env({}).mode == "off"
    assert GroqSettings.from_env({"GROQ_API_KEY": KEY}).mode == "live"


def test_explicit_mode_wins_and_values_are_read():
    s = GroqSettings.from_env(
        {"GROQ_API_KEY": KEY, "AI_MODE": "MOCK", "GROQ_MODEL": "m1", "GROQ_TIMEOUT_SECONDS": "9",
         "GROQ_MAX_RETRIES": "1", "GROQ_MAX_REQUESTS_PER_RUN": "6", "GROQ_BASE_URL": "https://x.test/v1/"}
    )
    assert (s.mode, s.model, s.timeout_seconds, s.max_retries, s.max_requests_per_run) == ("mock", "m1", 9.0, 1, 6)
    assert s.base_url == "https://x.test/v1"


def test_settings_repr_never_shows_the_key():
    assert KEY not in repr(settings())


@pytest.mark.parametrize(
    "env",
    [{"AI_MODE": "turbo"}, {"GROQ_TIMEOUT_SECONDS": "abc"}, {"GROQ_TIMEOUT_SECONDS": "0"},
     {"GROQ_MAX_RETRIES": "99"}, {"GROQ_MAX_REQUESTS_PER_RUN": "0"}, {"GROQ_MAX_OUTPUT_TOKENS": "99999"}],
)
def test_bad_settings_fail_loudly(env):
    with pytest.raises(ValueError):
        GroqSettings.from_env(env)


def test_client_refuses_to_start_without_a_key():
    with pytest.raises(LLMUnavailable):
        GroqClient(GroqSettings(api_key=None, mode="live"))


# --- build_llm / Mock / Disabled ------------------------------------------
def test_build_llm_picks_the_right_implementation():
    assert isinstance(build_llm(GroqSettings(mode="mock")), MockLLM)
    assert isinstance(build_llm(GroqSettings(mode="off")), DisabledLLM)
    assert isinstance(build_llm(GroqSettings(mode="live", api_key=None)), DisabledLLM)
    assert isinstance(build_llm(settings()), GroqClient)


def test_disabled_llm_raises_unavailable_with_reason():
    with pytest.raises(LLMUnavailable, match="turned off"):
        run(build_llm(GroqSettings(mode="off")).complete("s", "u"))


def test_mock_llm_is_deterministic_offline_and_records_calls():
    mock = MockLLM()
    first = run(mock.complete("sys", "some evidence"))
    second = run(mock.complete("sys", "some evidence"))
    assert first.text == second.text and first.mock is True and first.model == "mock"
    assert mock.calls == [("sys", "some evidence")] * 2


def test_mock_llm_can_replay_scripted_replies_and_simulate_failure():
    scripted = MockLLM(["one", "two"])
    assert [run(scripted.complete("s", "u")).text for _ in range(3)] == ["one", "two", "two"]
    failing = MockLLM(fail_with=LLMRateLimited("simulated"))
    with pytest.raises(LLMRateLimited):
        run(failing.complete("s", "u"))