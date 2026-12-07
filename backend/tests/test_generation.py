"""Unit and opt-in integration tests for OpenAIResponsesLLMService."""

from dataclasses import dataclass
import os
from typing import Any, List

import httpx
from openai import APIError, APITimeoutError, AuthenticationError, RateLimitError
import pytest

from app.core.config import Settings, get_settings
from app.services.llm_service import (
    LLMAuthenticationError,
    LLMConfigurationError,
    LLMInvalidResponseError,
    LLMServiceError,
    OpenAIResponsesLLMService,
)


@dataclass
class _FakeUsage:
    input_tokens: int
    output_tokens: int
    total_tokens: int


@dataclass
class _FakeResponse:
    output_text: str
    model: str = "gpt-4o-mini"
    usage: _FakeUsage | None = None
    output: List[Any] | None = None


class _MockResponsesAPI:
    def __init__(self, handler) -> None:
        self._handler = handler
        self.calls: List[dict[str, Any]] = []

    def create(self, **kwargs: Any):
        self.calls.append(kwargs)
        return self._handler(kwargs, len(self.calls))


class _MockOpenAIClient:
    def __init__(self, handler) -> None:
        self.responses = _MockResponsesAPI(handler)


def _settings(**overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "app_env": "test",
        "openai_api_key": "sk-test-mock-key",
        "openai_model": "gpt-4o-mini",
        "openai_timeout": 15,
        "openai_max_retries": 2,
        "max_output_tokens": 500,
        "llm_temperature": 0.1,
        "openai_input_cost_per_1m_tokens": 0.15,
        "openai_output_cost_per_1m_tokens": 0.60,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def test_responses_api_success_tracks_usage_and_cost() -> None:
    """Successful Responses API call returns answer, model, usage, and cost estimate."""
    client = _MockOpenAIClient(
        lambda _kw, _call: _FakeResponse(
            output_text="Employees get 20 days of annual leave [HR_Policy.pdf, p. 1].",
            model="gpt-4o-mini",
            usage=_FakeUsage(input_tokens=1000, output_tokens=100, total_tokens=1100),
        )
    )
    svc = OpenAIResponsesLLMService(settings=_settings(), client=client)

    result = svc.generate_answer("System rules", "User question")
    assert "20 days of annual leave" in result.answer
    assert result.model == "gpt-4o-mini"
    assert result.input_tokens == 1000
    assert result.output_tokens == 100
    assert result.total_tokens == 1100
    assert result.estimated_cost_usd == pytest.approx(0.00021)
    assert client.responses.calls[0]["instructions"] == "System rules"
    assert client.responses.calls[0]["temperature"] == 0.1


def test_missing_api_key_raises_llm_configuration_error() -> None:
    """Missing OPENAI_API_KEY raises LLMConfigurationError without fake answers."""
    svc = OpenAIResponsesLLMService(settings=_settings(openai_api_key=""))
    with pytest.raises(LLMConfigurationError):
        svc.generate_answer("System", "User")


def test_rate_limit_and_timeout_retries() -> None:
    """Transient RateLimitError and APITimeoutError are retried before failing or succeeding."""
    req = httpx.Request("POST", "https://api.openai.com/v1/responses")
    resp_429 = httpx.Response(429, request=req)
    sleeps: List[float] = []

    def handler(_kw, call_num):
        if call_num == 1:
            raise APITimeoutError(request=req)
        if call_num == 2:
            raise RateLimitError("transient rate limit", response=resp_429, body=None)
        return _FakeResponse(output_text="Recovered answer")

    client = _MockOpenAIClient(handler)
    svc = OpenAIResponsesLLMService(
        settings=_settings(openai_max_retries=2),
        client=client,
        sleep_fn=sleeps.append,
    )
    res = svc.generate_answer("Sys", "Input")
    assert res.answer == "Recovered answer"
    assert len(client.responses.calls) == 3
    assert sleeps == [1.0, 2.0]

    # Exhausted timeout raises LLMServiceError
    timeout_client = _MockOpenAIClient(
        lambda *_: (_ for _ in ()).throw(APITimeoutError(request=req))
    )
    svc_timeout = OpenAIResponsesLLMService(
        settings=_settings(openai_max_retries=1),
        client=timeout_client,
        sleep_fn=lambda _s: None,
    )
    with pytest.raises(LLMServiceError, match="APITimeoutError"):
        svc_timeout.generate_answer("Sys", "Input")


def test_auth_error_invalid_response_and_api_failure() -> None:
    """AuthenticationError, empty output_text, and APIError map to clear exceptions."""
    req = httpx.Request("POST", "https://api.openai.com/v1/responses")
    resp_401 = httpx.Response(401, request=req)

    auth_client = _MockOpenAIClient(
        lambda *_: (_ for _ in ()).throw(
            AuthenticationError("bad key", response=resp_401, body=None)
        )
    )
    with pytest.raises(LLMAuthenticationError):
        OpenAIResponsesLLMService(settings=_settings(), client=auth_client).generate_answer(
            "Sys", "Input"
        )

    empty_client = _MockOpenAIClient(lambda *_: _FakeResponse(output_text="   "))
    with pytest.raises(LLMInvalidResponseError):
        OpenAIResponsesLLMService(settings=_settings(), client=empty_client).generate_answer(
            "Sys", "Input"
        )

    api_err_client = _MockOpenAIClient(
        lambda *_: (_ for _ in ()).throw(APIError("server error", request=req, body=None))
    )
    with pytest.raises(LLMServiceError):
        OpenAIResponsesLLMService(settings=_settings(), client=api_err_client).generate_answer(
            "Sys", "Input"
        )


@pytest.mark.skipif(
    os.getenv("RUN_LIVE_OPENAI_TESTS") != "1" or not get_settings().openai_configured,
    reason="Opt-in live OpenAI Responses API test requires RUN_LIVE_OPENAI_TESTS=1 and OPENAI_API_KEY",
)
def test_live_openai_responses_api_integration() -> None:
    """Optional real OpenAI Responses API integration test."""
    svc = OpenAIResponsesLLMService(settings=get_settings())
    result = svc.generate_answer(
        "Answer briefly using only the context.",
        "Context: Annual leave is 20 days.\nQuestion: How many days of annual leave?",
    )
    assert "20" in result.answer


def test_gemini_llm_service_success_retry_and_auth_error() -> None:
    """GeminiLLMService generates answers with usage, retries 429, and rejects 403."""
    from app.services.llm_service import GeminiLLMService

    missing = GeminiLLMService(settings=_settings(ai_provider="gemini", gemini_api_key=""))
    with pytest.raises(LLMConfigurationError):
        missing.generate_answer("Sys", "User")

    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, json={"error": {"message": "rate limit"}})
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": "Annual leave is 20 days [HR.pdf, p. 1]."}]}}
                ],
                "usageMetadata": {
                    "promptTokenCount": 50,
                    "candidatesTokenCount": 12,
                    "totalTokenCount": 62,
                },
            },
        )

    svc = GeminiLLMService(
        settings=_settings(ai_provider="gemini", gemini_api_key="AIzaMockKey"),
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep_fn=lambda _s: None,
    )
    res = svc.generate_answer("System rules", "How many leave days?")
    assert "20 days" in res.answer
    assert res.total_tokens == 62
    assert calls == 2

    bad_auth = GeminiLLMService(
        settings=_settings(ai_provider="gemini", gemini_api_key="bad"),
        http_client=httpx.Client(
            transport=httpx.MockTransport(lambda _r: httpx.Response(403, text="Forbidden"))
        ),
    )
    with pytest.raises(LLMAuthenticationError):
        bad_auth.generate_answer("Sys", "User")
