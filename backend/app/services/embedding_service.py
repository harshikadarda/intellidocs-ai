"""Embedding generation service built on the OpenAI Embeddings API."""

from dataclasses import dataclass
import logging
import math
import time
from typing import Any, Callable, List, Protocol, Sequence

import httpx
from openai import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    InternalServerError,
    OpenAI,
    RateLimitError,
)

from app.core.config import Settings

logger = logging.getLogger(__name__)

_TRANSIENT_ERRORS = (
    APITimeoutError,
    APIConnectionError,
    RateLimitError,
    InternalServerError,
)


class EmbeddingConfigurationError(RuntimeError):
    """Raised when required OpenAI embedding credentials or settings are missing."""


class EmbeddingValidationError(ValueError):
    """Raised when embedding inputs or returned vectors fail validation."""


class EmbeddingServiceError(RuntimeError):
    """Raised when embedding generation fails after configured retries."""


class EmbeddingProvider(Protocol):
    """Abstraction allowing future alternative embedding providers."""

    def embed_text(self, text: str) -> List[float]:
        """Generate an embedding vector for a single document text."""

    def embed_texts(self, texts: Sequence[str]) -> List[List[float]]:
        """Generate embedding vectors for a sequence of texts preserving order."""

    def embed_query(self, query: str) -> List[float]:
        """Generate an embedding vector for a retrieval query."""


@dataclass(frozen=True)
class EmbeddingBatchMetrics:
    """Non-sensitive batch metrics for structured logging."""

    batch_number: int
    batch_size: int
    model: str


class OpenAIEmbeddingService:
    """Batch-capable OpenAI Embeddings API client with retry and validation."""

    def __init__(
        self,
        settings: Settings,
        client: Any | None = None,
        expected_dimension: int | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._settings = settings
        self._model = settings.openai_embedding_model
        self._batch_size = settings.embedding_batch_size
        self._timeout = settings.openai_timeout
        self._max_retries = settings.openai_max_retries
        self._expected_dimension = expected_dimension
        self._sleep_fn = sleep_fn
        self._injected_client = client

    def _get_client(self) -> Any:
        """Lazily initialize OpenAI SDK client only when credentials are present."""
        if self._injected_client is not None:
            return self._injected_client

        api_key = self._settings.openai_api_key.strip()
        if not api_key:
            logger.error("Embedding requested without configured OPENAI_API_KEY.")
            raise EmbeddingConfigurationError(
                "OPENAI_API_KEY is not configured. Set a valid OpenAI API key in .env "
                "to generate embeddings."
            )

        self._injected_client = OpenAI(
            api_key=api_key,
            timeout=self._timeout,
            max_retries=0,  # Explicit retry loop handles transient failures deterministically
        )
        return self._injected_client

    @staticmethod
    def _validate_single_text(text: str, label: str = "text") -> str:
        if not isinstance(text, str):
            raise EmbeddingValidationError(f"Expected {label} to be a string.")
        cleaned = text.strip()
        if not cleaned:
            raise EmbeddingValidationError(f"Cannot generate embedding for empty {label}.")
        return cleaned

    @staticmethod
    def _validate_vector(
        vector: Any,
        expected_dim: int | None,
    ) -> List[float]:
        if not isinstance(vector, Sequence) or isinstance(vector, (str, bytes)):
            raise EmbeddingServiceError("Embedding vector returned by API is not a sequence.")
        if len(vector) == 0:
            raise EmbeddingServiceError("Embedding vector returned by API is empty.")

        floats: List[float] = []
        for val in vector:
            if not isinstance(val, (int, float)) or isinstance(val, bool):
                raise EmbeddingServiceError("Embedding vector contains non-numeric values.")
            fval = float(val)
            if not math.isfinite(fval):
                raise EmbeddingServiceError("Embedding vector contains NaN or infinite values.")
            floats.append(fval)

        if expected_dim is not None and len(floats) != expected_dim:
            raise EmbeddingServiceError(
                f"Embedding dimension mismatch: expected {expected_dim}, got {len(floats)}."
            )
        return floats

    def _call_embeddings_with_retry(
        self,
        batch_texts: List[str],
        metrics: EmbeddingBatchMetrics,
    ) -> List[List[float]]:
        """Send one batch to OpenAI Embeddings API with exponential backoff retries."""
        client = self._get_client()
        attempts = self._max_retries + 1

        logger.info(
            "Embedding batch started: batch=%d size=%d model=%s",
            metrics.batch_number,
            metrics.batch_size,
            metrics.model,
        )

        last_exc: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                response = client.embeddings.create(
                    model=self._model,
                    input=batch_texts,
                )
                items = getattr(response, "data", None)
                if not isinstance(items, Sequence) or len(items) != len(batch_texts):
                    got = len(items) if isinstance(items, Sequence) else 0
                    raise EmbeddingServiceError(
                        f"Embedding count mismatch: sent {len(batch_texts)}, received {got}."
                    )

                sorted_items = sorted(items, key=lambda item: getattr(item, "index", 0))
                vectors: List[List[float]] = []
                active_dim = self._expected_dimension
                for item in sorted_items:
                    raw_vec = getattr(item, "embedding", None)
                    validated_vec = self._validate_vector(raw_vec, active_dim)
                    if active_dim is None:
                        active_dim = len(validated_vec)
                    vectors.append(validated_vec)

                logger.info(
                    "Embedding batch completed: batch=%d size=%d dim=%d",
                    metrics.batch_number,
                    len(vectors),
                    active_dim or 0,
                )
                return vectors

            except EmbeddingServiceError:
                raise
            except _TRANSIENT_ERRORS as exc:
                last_exc = exc
                err_code = getattr(exc, "code", None)
                err_body = getattr(exc, "body", None)
                if not err_code and isinstance(err_body, dict):
                    nested = err_body.get("error")
                    if isinstance(nested, dict):
                        err_code = nested.get("code")
                    if not err_code:
                        err_code = err_body.get("code")
                err_msg = str(exc)
                if err_code == "insufficient_quota" or "insufficient_quota" in err_msg.lower():
                    logger.error(
                        "OpenAI embedding quota exceeded (batch=%d): %s",
                        metrics.batch_number,
                        err_code or "insufficient_quota",
                    )
                    raise EmbeddingServiceError(
                        "OpenAI API quota exceeded (insufficient_quota). "
                        "Check your billing and credits at platform.openai.com."
                    ) from exc

                logger.warning(
                    "Transient embedding API failure (batch=%d attempt=%d/%d): %s",
                    metrics.batch_number,
                    attempt,
                    attempts,
                    type(exc).__name__,
                )
                if attempt < attempts:
                    self._sleep_fn(min(2.0 ** (attempt - 1), 8.0))
                    continue
            except APIError as exc:
                logger.error(
                    "Non-retryable OpenAI embedding API error (batch=%d): %s",
                    metrics.batch_number,
                    type(exc).__name__,
                )
                raise EmbeddingServiceError(
                    f"OpenAI embedding request failed: {exc}"
                ) from exc
            except Exception as exc:
                logger.error(
                    "Unexpected embedding failure (batch=%d): %s",
                    metrics.batch_number,
                    type(exc).__name__,
                )
                raise EmbeddingServiceError(
                    f"Unexpected error during embedding generation: {exc}"
                ) from exc

        logger.error(
            "Embedding batch exhausted retries: batch=%d attempts=%d",
            metrics.batch_number,
            attempts,
        )
        raise EmbeddingServiceError(
            f"OpenAI embedding request failed after {attempts} attempts "
            f"({type(last_exc).__name__ if last_exc else 'UnknownError'})."
        ) from last_exc

    def embed_texts(self, texts: Sequence[str]) -> List[List[float]]:
        """Generate embeddings for multiple texts in batches, preserving exact order."""
        if not isinstance(texts, Sequence) or isinstance(texts, (str, bytes)):
            raise EmbeddingValidationError("texts must be a sequence of strings.")
        if len(texts) == 0:
            raise EmbeddingValidationError("texts must contain at least one item.")

        normalized_inputs = [
            self._validate_single_text(item, label=f"texts[{idx}]")
            for idx, item in enumerate(texts)
        ]

        # Deduplicate identical texts within a call to avoid redundant API usage
        unique_texts: List[str] = []
        text_to_unique_idx: dict[str, int] = {}
        original_to_unique: List[int] = []
        for text in normalized_inputs:
            if text not in text_to_unique_idx:
                text_to_unique_idx[text] = len(unique_texts)
                unique_texts.append(text)
            original_to_unique.append(text_to_unique_idx[text])

        unique_vectors: List[List[float]] = []
        expected_dim = self._expected_dimension
        for batch_idx, start in enumerate(
            range(0, len(unique_texts), self._batch_size),
            start=1,
        ):
            batch = unique_texts[start : start + self._batch_size]
            batch_vectors = self._call_embeddings_with_retry(
                batch_texts=batch,
                metrics=EmbeddingBatchMetrics(
                    batch_number=batch_idx,
                    batch_size=len(batch),
                    model=self._model,
                ),
            )
            for vec in batch_vectors:
                if expected_dim is None:
                    expected_dim = len(vec)
                elif len(vec) != expected_dim:
                    raise EmbeddingServiceError(
                        f"Cross-batch embedding dimension mismatch: expected {expected_dim}, "
                        f"got {len(vec)}."
                    )
            unique_vectors.extend(batch_vectors)

        result = [unique_vectors[idx] for idx in original_to_unique]
        if len(result) != len(texts):
            raise EmbeddingServiceError("Final embedding count does not match input count.")
        return result

    def embed_text(self, text: str) -> List[float]:
        """Generate an embedding vector for a single document text."""
        validated = self._validate_single_text(text, label="text")
        return self.embed_texts([validated])[0]

    def embed_query(self, query: str) -> List[float]:
        """Generate an embedding vector for a user search query."""
        validated = self._validate_single_text(query, label="query")
        return self.embed_texts([validated])[0]


class GeminiEmbeddingService:
    """Batch-capable Google Gemini Embeddings API client with retry and validation."""

    _BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.Client | None = None,
        expected_dimension: int | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._settings = settings
        self._model = settings.gemini_embedding_model
        self._batch_size = min(settings.embedding_batch_size, 100)
        self._timeout = settings.openai_timeout
        self._max_retries = settings.openai_max_retries
        self._expected_dimension = expected_dimension
        self._sleep_fn = sleep_fn
        self._injected_http_client = http_client

    def _get_api_key(self) -> str:
        api_key = self._settings.gemini_api_key.strip()
        if not api_key:
            logger.error("Gemini embedding requested without configured GEMINI_API_KEY.")
            raise EmbeddingConfigurationError(
                "GEMINI_API_KEY is not configured. Set a valid Gemini API key in .env "
                "or switch AI_PROVIDER=openai."
            )
        return api_key

    def _call_batch_with_retry(
        self,
        batch_texts: List[str],
        task_type: str,
        batch_number: int,
    ) -> List[List[float]]:
        api_key = self._get_api_key()
        model_path = (
            self._model if self._model.startswith("models/") else f"models/{self._model}"
        )
        url = f"{self._BASE_URL}/{model_path}:batchEmbedContents"
        payload = {
            "requests": [
                {
                    "model": model_path,
                    "content": {"parts": [{"text": text}]},
                    "taskType": task_type,
                }
                for text in batch_texts
            ]
        }
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        }

        attempts = self._max_retries + 1
        logger.info(
            "Gemini embedding batch started: batch=%d size=%d model=%s",
            batch_number,
            len(batch_texts),
            self._model,
        )

        last_exc: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                if self._injected_http_client is not None:
                    response = self._injected_http_client.post(
                        url, json=payload, headers=headers, timeout=self._timeout
                    )
                else:
                    with httpx.Client(timeout=self._timeout) as client:
                        response = client.post(url, json=payload, headers=headers)

                if response.status_code in {429, 500, 502, 503, 504}:
                    logger.warning(
                        "Transient Gemini embedding HTTP %d (batch=%d attempt=%d/%d)",
                        response.status_code,
                        batch_number,
                        attempt,
                        attempts,
                    )
                    if attempt < attempts:
                        self._sleep_fn(min(2.0 ** (attempt - 1), 8.0))
                        continue
                    raise EmbeddingServiceError(
                        f"Gemini embedding request failed with HTTP {response.status_code} "
                        f"after {attempts} attempts."
                    )

                if response.status_code >= 400:
                    detail = response.text[:300]
                    raise EmbeddingServiceError(
                        f"Gemini embedding API error (HTTP {response.status_code}): {detail}"
                    )

                data = response.json()
                embeddings = data.get("embeddings")
                if not isinstance(embeddings, list) or len(embeddings) != len(batch_texts):
                    got = len(embeddings) if isinstance(embeddings, list) else 0
                    raise EmbeddingServiceError(
                        f"Gemini embedding count mismatch: sent {len(batch_texts)}, received {got}."
                    )

                vectors: List[List[float]] = []
                active_dim = self._expected_dimension
                for item in embeddings:
                    raw_vec = item.get("values") if isinstance(item, dict) else None
                    validated_vec = OpenAIEmbeddingService._validate_vector(raw_vec, active_dim)
                    if active_dim is None:
                        active_dim = len(validated_vec)
                    vectors.append(validated_vec)

                logger.info(
                    "Gemini embedding batch completed: batch=%d size=%d dim=%d",
                    batch_number,
                    len(vectors),
                    active_dim or 0,
                )
                return vectors

            except EmbeddingServiceError:
                raise
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last_exc = exc
                logger.warning(
                    "Transient Gemini embedding network error (batch=%d attempt=%d/%d): %s",
                    batch_number,
                    attempt,
                    attempts,
                    type(exc).__name__,
                )
                if attempt < attempts:
                    self._sleep_fn(min(2.0 ** (attempt - 1), 8.0))
                    continue
            except Exception as exc:
                raise EmbeddingServiceError(
                    f"Unexpected error during Gemini embedding generation: {exc}"
                ) from exc

        raise EmbeddingServiceError(
            f"Gemini embedding request failed after {attempts} attempts "
            f"({type(last_exc).__name__ if last_exc else 'UnknownError'})."
        ) from last_exc

    def _embed_sequence(self, texts: Sequence[str], task_type: str) -> List[List[float]]:
        if not isinstance(texts, Sequence) or isinstance(texts, (str, bytes)):
            raise EmbeddingValidationError("texts must be a sequence of strings.")
        if len(texts) == 0:
            raise EmbeddingValidationError("texts must contain at least one item.")

        normalized_inputs = [
            OpenAIEmbeddingService._validate_single_text(item, label=f"texts[{idx}]")
            for idx, item in enumerate(texts)
        ]

        unique_texts: List[str] = []
        text_to_unique_idx: dict[str, int] = {}
        original_to_unique: List[int] = []
        for text in normalized_inputs:
            if text not in text_to_unique_idx:
                text_to_unique_idx[text] = len(unique_texts)
                unique_texts.append(text)
            original_to_unique.append(text_to_unique_idx[text])

        unique_vectors: List[List[float]] = []
        expected_dim = self._expected_dimension
        for batch_idx, start in enumerate(
            range(0, len(unique_texts), self._batch_size),
            start=1,
        ):
            batch = unique_texts[start : start + self._batch_size]
            batch_vectors = self._call_batch_with_retry(
                batch_texts=batch,
                task_type=task_type,
                batch_number=batch_idx,
            )
            for vec in batch_vectors:
                if expected_dim is None:
                    expected_dim = len(vec)
                elif len(vec) != expected_dim:
                    raise EmbeddingServiceError(
                        f"Cross-batch embedding dimension mismatch: expected {expected_dim}, "
                        f"got {len(vec)}."
                    )
            unique_vectors.extend(batch_vectors)

        return [unique_vectors[idx] for idx in original_to_unique]

    def embed_texts(self, texts: Sequence[str]) -> List[List[float]]:
        """Generate document embeddings in batches using Gemini."""
        return self._embed_sequence(texts, task_type="RETRIEVAL_DOCUMENT")

    def embed_text(self, text: str) -> List[float]:
        """Generate a document embedding for a single string using Gemini."""
        validated = OpenAIEmbeddingService._validate_single_text(text, label="text")
        return self.embed_texts([validated])[0]

    def embed_query(self, query: str) -> List[float]:
        """Generate a retrieval query embedding using Gemini."""
        validated = OpenAIEmbeddingService._validate_single_text(query, label="query")
        return self._embed_sequence([validated], task_type="RETRIEVAL_QUERY")[0]
