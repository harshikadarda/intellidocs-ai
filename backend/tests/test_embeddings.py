"""Unit and opt-in integration tests for OpenAIEmbeddingService."""

from dataclasses import dataclass
import os
from typing import Any, List

import httpx
from openai import APIError, RateLimitError
import pytest

from app.core.config import Settings, get_settings
from app.services.embedding_service import (
    EmbeddingConfigurationError,
    EmbeddingServiceError,
    EmbeddingValidationError,
    OpenAIEmbeddingService,
)


@dataclass
class _FakeEmbeddingItem:
    index: int
    embedding: List[float]


@dataclass
class _FakeEmbeddingResponse:
    data: List[_FakeEmbeddingItem]


class _MockEmbeddingsAPI:
    def __init__(self, handler) -> None:
        self._handler = handler
        self.calls: List[dict[str, Any]] = []

    def create(self, *, model: str, input: List[str]):
        self.calls.append({"model": model, "input": list(input)})
        return self._handler(model, input, len(self.calls))


class _MockOpenAIClient:
    def __init__(self, handler) -> None:
        self.embeddings = _MockEmbeddingsAPI(handler)


def _base_settings(**overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "app_env": "test",
        "openai_api_key": "sk-test-mock-key",
        "openai_embedding_model": "text-embedding-3-small",
        "openai_timeout": 10,
        "openai_max_retries": 2,
        "embedding_batch_size": 2,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def test_single_text_and_query_embedding() -> None:
    """embed_text and embed_query return validated float vectors."""
    client = _MockOpenAIClient(
        lambda _model, items, _call: _FakeEmbeddingResponse(
            data=[_FakeEmbeddingItem(index=0, embedding=[0.1, 0.2, 0.3]) for _ in items]
        )
    )
    service = OpenAIEmbeddingService(settings=_base_settings(), client=client)

    vec = service.embed_text("Annual leave policy")
    qvec = service.embed_query("What is annual leave?")

    assert vec == [0.1, 0.2, 0.3]
    assert qvec == [0.1, 0.2, 0.3]
    assert client.embeddings.calls[0]["model"] == "text-embedding-3-small"


def test_batch_embedding_preserves_order_and_deduplicates() -> None:
    """embed_texts batches requests, preserves original order, and avoids duplicates."""
    def handler(_model, batch_inputs, _call):
        # Return out of order by index to verify index-based sorting
        items = [
            _FakeEmbeddingItem(
                index=idx,
                embedding=[float(len(text)), float(idx + 1)],
            )
            for idx, text in enumerate(batch_inputs)
        ]
        items.reverse()
        return _FakeEmbeddingResponse(data=items)

    client = _MockOpenAIClient(handler)
    service = OpenAIEmbeddingService(
        settings=_base_settings(embedding_batch_size=2),
        client=client,
    )

    inputs = ["alpha", "beta-two", "alpha", "gamma-three"]
    vectors = service.embed_texts(inputs)

    assert len(vectors) == 4
    # "alpha" deduplicated -> 3 unique texts across batch size 2 => 2 API calls
    assert len(client.embeddings.calls) == 2
    assert vectors[0] == vectors[2]
    assert vectors[0][0] == float(len("alpha"))
    assert vectors[1][0] == float(len("beta-two"))
    assert vectors[3][0] == float(len("gamma-three"))


def test_empty_and_invalid_inputs_rejected() -> None:
    """Empty strings, empty lists, and non-string inputs raise EmbeddingValidationError."""
    client = _MockOpenAIClient(lambda *_: _FakeEmbeddingResponse(data=[]))
    service = OpenAIEmbeddingService(settings=_base_settings(), client=client)

    with pytest.raises(EmbeddingValidationError):
        service.embed_text("   ")

    with pytest.raises(EmbeddingValidationError):
        service.embed_query("")

    with pytest.raises(EmbeddingValidationError):
        service.embed_texts([])

    with pytest.raises(EmbeddingValidationError):
        service.embed_texts(["valid", "   "])

    with pytest.raises(EmbeddingValidationError):
        service.embed_texts(["valid", 123])  # type: ignore[list-item]

    assert len(client.embeddings.calls) == 0


def test_missing_api_key_raises_configuration_error() -> None:
    """Missing OPENAI_API_KEY fails loudly instead of returning fake vectors."""
    service = OpenAIEmbeddingService(settings=_base_settings(openai_api_key=""))

    with pytest.raises(EmbeddingConfigurationError):
        service.embed_text("test text")


def test_transient_error_retries_and_succeeds() -> None:
    """Transient RateLimitError is retried and succeeds on a later attempt."""
    req = httpx.Request("POST", "https://api.openai.com/v1/embeddings")
    resp = httpx.Response(429, request=req)
    sleeps: List[float] = []

    def handler(_model, _inputs, call_num):
        if call_num < 3:
            raise RateLimitError("rate limited", response=resp, body=None)
        return _FakeEmbeddingResponse(data=[_FakeEmbeddingItem(index=0, embedding=[0.5, 0.5])])

    client = _MockOpenAIClient(handler)
    service = OpenAIEmbeddingService(
        settings=_base_settings(openai_max_retries=2),
        client=client,
        sleep_fn=sleeps.append,
    )

    vec = service.embed_text("retry works")
    assert vec == [0.5, 0.5]
    assert len(client.embeddings.calls) == 3
    assert sleeps == [1.0, 2.0]


def test_exhausted_retries_and_non_retryable_errors_raise() -> None:
    """Exhausted transient errors and non-retryable APIErrors raise EmbeddingServiceError."""
    req = httpx.Request("POST", "https://api.openai.com/v1/embeddings")
    resp_429 = httpx.Response(429, request=req)

    always_429 = _MockOpenAIClient(
        lambda *_: (_ for _ in ()).throw(
            RateLimitError("still limited", response=resp_429, body=None)
        )
    )
    service_retry = OpenAIEmbeddingService(
        settings=_base_settings(openai_max_retries=1),
        client=always_429,
        sleep_fn=lambda _s: None,
    )
    with pytest.raises(EmbeddingServiceError):
        service_retry.embed_text("will fail")
    assert len(always_429.embeddings.calls) == 2

    non_retryable = _MockOpenAIClient(
        lambda *_: (_ for _ in ()).throw(APIError("bad request", request=req, body=None))
    )
    service_err = OpenAIEmbeddingService(
        settings=_base_settings(openai_max_retries=2),
        client=non_retryable,
        sleep_fn=lambda _s: None,
    )
    with pytest.raises(EmbeddingServiceError):
        service_err.embed_text("bad input")
    assert len(non_retryable.embeddings.calls) == 1


def test_insufficient_quota_fails_fast_without_retries() -> None:
    """HTTP 429 insufficient_quota should fail immediately with a clear billing message."""
    req = httpx.Request("POST", "https://api.openai.com/v1/embeddings")
    resp_429 = httpx.Response(429, request=req)
    quota_err = RateLimitError(
        "You exceeded your current quota",
        response=resp_429,
        body={"error": {"code": "insufficient_quota", "message": "Quota exceeded"}},
    )
    quota_client = _MockOpenAIClient(lambda *_: (_ for _ in ()).throw(quota_err))
    svc = OpenAIEmbeddingService(
        settings=_base_settings(openai_max_retries=3),
        client=quota_client,
        sleep_fn=lambda _s: None,
    )
    with pytest.raises(EmbeddingServiceError, match="insufficient_quota"):
        svc.embed_text("hello")
    assert len(quota_client.embeddings.calls) == 1


def test_count_and_dimension_validation() -> None:
    """Count mismatches and inconsistent or invalid dimensions raise EmbeddingServiceError."""
    mismatch_count = _MockOpenAIClient(
        lambda *_: _FakeEmbeddingResponse(data=[_FakeEmbeddingItem(index=0, embedding=[0.1, 0.2])])
    )
    svc1 = OpenAIEmbeddingService(settings=_base_settings(), client=mismatch_count)
    with pytest.raises(EmbeddingServiceError, match="count mismatch"):
        svc1.embed_texts(["one", "two"])

    wrong_dim = _MockOpenAIClient(
        lambda *_: _FakeEmbeddingResponse(data=[_FakeEmbeddingItem(index=0, embedding=[0.1, 0.2])])
    )
    svc2 = OpenAIEmbeddingService(
        settings=_base_settings(),
        client=wrong_dim,
        expected_dimension=1536,
    )
    with pytest.raises(EmbeddingServiceError, match="dimension mismatch"):
        svc2.embed_text("hello")


@pytest.mark.skipif(
    os.getenv("RUN_LIVE_OPENAI_TESTS") != "1" or not get_settings().openai_configured,
    reason="Opt-in live OpenAI integration test requires RUN_LIVE_OPENAI_TESTS=1 and OPENAI_API_KEY",
)
def test_live_openai_embedding_integration() -> None:
    """Optional real OpenAI Embeddings API integration check."""
    service = OpenAIEmbeddingService(settings=get_settings(), expected_dimension=1536)
    vector = service.embed_text("IntelliDocs AI live embedding verification.")
    assert len(vector) == 1536


def test_gemini_embedding_service_batch_query_and_missing_key() -> None:
    """GeminiEmbeddingService batches document embeddings, embeds queries, and checks key."""
    from app.services.embedding_service import GeminiEmbeddingService

    missing_svc = GeminiEmbeddingService(
        settings=_base_settings(ai_provider="gemini", gemini_api_key="")
    )
    with pytest.raises(EmbeddingConfigurationError):
        missing_svc.embed_text("hello")

    captured_requests: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        body = json.loads(request.content.decode("utf-8"))
        captured_requests.append(body)
        reqs = body["requests"]
        return httpx.Response(
            200,
            json={
                "embeddings": [
                    {"values": [float(i + 1), 0.5, 0.25]} for i, _ in enumerate(reqs)
                ]
            },
        )

    mock_http = httpx.Client(transport=httpx.MockTransport(handler))
    svc = GeminiEmbeddingService(
        settings=_base_settings(
            ai_provider="gemini",
            gemini_api_key="AIzaMockKey",
            gemini_embedding_model="gemini-embedding-001",
            embedding_batch_size=2,
        ),
        http_client=mock_http,
    )

    vecs = svc.embed_texts(["doc a", "doc b", "doc a"])
    assert len(vecs) == 3
    assert vecs[0] == vecs[2]
    assert captured_requests[0]["requests"][0]["taskType"] == "RETRIEVAL_DOCUMENT"

    qvec = svc.embed_query("find leave policy")
    assert len(qvec) == 3
    assert captured_requests[-1]["requests"][0]["taskType"] == "RETRIEVAL_QUERY"
