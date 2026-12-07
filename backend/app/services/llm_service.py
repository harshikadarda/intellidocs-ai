"""OpenAI Responses API integration with retry, timeout, usage, and cost tracking."""

from dataclasses import dataclass
import logging
import time
from typing import Any, Callable, Optional, Protocol

import httpx
from openai import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AuthenticationError,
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


class LLMConfigurationError(RuntimeError):
    """Raised when OPENAI_API_KEY or model settings are missing."""


class LLMAuthenticationError(RuntimeError):
    """Raised when OpenAI rejects authentication credentials."""


class LLMInvalidResponseError(RuntimeError):
    """Raised when the LLM returns an empty or malformed response."""


class LLMServiceError(RuntimeError):
    """Raised when LLM answer generation fails."""


@dataclass(frozen=True)
class LLMGenerationResult:
    """Generated answer text paired with model, token usage, and estimated cost."""

    answer: str
    model: str
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    estimated_cost_usd: Optional[float] = None


class LLMProvider(Protocol):
    """Provider abstraction allowing future alternative LLM backends."""

    def generate_answer(
        self,
        system_instructions: str,
        user_input: str,
    ) -> LLMGenerationResult:
        """Generate a grounded answer from system instructions and user input."""


def _is_quota_error(exc: Exception) -> bool:
    err_code = getattr(exc, "code", None)
    err_body = getattr(exc, "body", None)
    if not err_code and isinstance(err_body, dict):
        nested = err_body.get("error")
        if isinstance(nested, dict):
            err_code = nested.get("code")
        if not err_code:
            err_code = err_body.get("code")
    err_msg = str(exc).lower()
    return err_code in {"insufficient_quota", "credit_balance_exhausted"} or (
        "insufficient_quota" in err_msg
    )


def _extract_output_text(response: Any) -> str:
    """Extract text safely from an OpenAI Responses API response object."""
    text = getattr(response, "output_text", None)
    if isinstance(text, str) and text.strip():
        return text.strip()

    # Fallback traversal for Responses output blocks
    output_items = getattr(response, "output", None)
    if isinstance(output_items, list):
        parts: list[str] = []
        for item in output_items:
            contents = getattr(item, "content", None)
            if isinstance(contents, list):
                for block in contents:
                    block_text = getattr(block, "text", None)
                    if isinstance(block_text, str) and block_text.strip():
                        parts.append(block_text.strip())
        if parts:
            return "\n".join(parts).strip()

    return ""


class OpenAIResponsesLLMService:
    """Answer generator built on the official OpenAI Responses API."""

    def __init__(
        self,
        settings: Settings,
        client: Any | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._settings = settings
        self._model = settings.openai_model
        self._timeout = settings.openai_timeout
        self._max_retries = settings.openai_max_retries
        self._max_output_tokens = settings.max_output_tokens
        self._temperature = settings.llm_temperature
        self._sleep_fn = sleep_fn
        self._injected_client = client

    def _get_client(self) -> Any:
        if self._injected_client is not None:
            return self._injected_client

        api_key = self._settings.openai_api_key.strip()
        if not api_key:
            logger.error("LLM generation requested without configured OPENAI_API_KEY.")
            raise LLMConfigurationError(
                "OPENAI_API_KEY is not configured. Set a valid OpenAI API key in .env "
                "to generate answers."
            )

        self._injected_client = OpenAI(
            api_key=api_key,
            timeout=self._timeout,
            max_retries=0,
        )
        return self._injected_client

    def _estimate_cost(
        self,
        input_tokens: Optional[int],
        output_tokens: Optional[int],
    ) -> Optional[float]:
        if input_tokens is None and output_tokens is None:
            return None
        in_cost = (
            (input_tokens or 0) / 1_000_000.0
        ) * self._settings.openai_input_cost_per_1m_tokens
        out_cost = (
            (output_tokens or 0) / 1_000_000.0
        ) * self._settings.openai_output_cost_per_1m_tokens
        return round(in_cost + out_cost, 8)

    def generate_answer(
        self,
        system_instructions: str,
        user_input: str,
    ) -> LLMGenerationResult:
        """Call OpenAI Responses API with retry handling and usage/cost tracking."""
        if not system_instructions.strip() or not user_input.strip():
            raise ValueError("system_instructions and user_input must be non-empty.")

        client = self._get_client()
        attempts = self._max_retries + 1

        logger.info("LLM generation started: model=%s", self._model)
        last_exc: Exception | None = None

        for attempt in range(1, attempts + 1):
            try:
                response = client.responses.create(
                    model=self._model,
                    instructions=system_instructions,
                    input=user_input,
                    temperature=self._temperature,
                    max_output_tokens=self._max_output_tokens,
                )
                answer_text = _extract_output_text(response)
                if not answer_text:
                    raise LLMInvalidResponseError(
                        "OpenAI Responses API returned an empty or invalid response."
                    )

                usage = getattr(response, "usage", None)
                input_tokens = getattr(usage, "input_tokens", None) if usage else None
                output_tokens = getattr(usage, "output_tokens", None) if usage else None
                total_tokens = getattr(usage, "total_tokens", None) if usage else None
                cost = self._estimate_cost(input_tokens, output_tokens)

                logger.info(
                    "LLM generation completed: model=%s total_tokens=%s",
                    self._model,
                    total_tokens,
                )
                return LLMGenerationResult(
                    answer=answer_text,
                    model=str(getattr(response, "model", self._model) or self._model),
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    total_tokens=total_tokens,
                    estimated_cost_usd=cost,
                )

            except LLMInvalidResponseError:
                raise
            except AuthenticationError as exc:
                logger.error("OpenAI authentication failed during answer generation.")
                raise LLMAuthenticationError(
                    "OpenAI authentication failed. Check your OPENAI_API_KEY."
                ) from exc
            except _TRANSIENT_ERRORS as exc:
                last_exc = exc
                if _is_quota_error(exc):
                    logger.error("OpenAI API quota exceeded during answer generation.")
                    raise LLMServiceError(
                        "OpenAI API quota exceeded (insufficient_quota). "
                        "Check your billing and credits at platform.openai.com."
                    ) from exc

                logger.warning(
                    "Transient LLM API failure (attempt=%d/%d): %s",
                    attempt,
                    attempts,
                    type(exc).__name__,
                )
                if attempt < attempts:
                    self._sleep_fn(min(2.0 ** (attempt - 1), 8.0))
                    continue
            except APIError as exc:
                logger.error("Non-retryable OpenAI Responses API error: %s", type(exc).__name__)
                raise LLMServiceError(f"OpenAI Responses API error: {exc}") from exc
            except Exception as exc:
                logger.error("Unexpected LLM generation failure: %s", type(exc).__name__)
                raise LLMServiceError(
                    f"Unexpected error during answer generation: {exc}"
                ) from exc

        logger.error("LLM generation exhausted retries: attempts=%d", attempts)
        raise LLMServiceError(
            f"OpenAI Responses API failed after {attempts} attempts "
            f"({type(last_exc).__name__ if last_exc else 'UnknownError'})."
        ) from last_exc


class GeminiLLMService:
    """Answer generator built on Google Gemini generateContent REST API."""

    _BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.Client | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._settings = settings
        self._model = settings.gemini_model
        self._timeout = settings.openai_timeout
        self._max_retries = settings.openai_max_retries
        self._max_output_tokens = settings.max_output_tokens
        self._temperature = settings.llm_temperature
        self._sleep_fn = sleep_fn
        self._injected_http_client = http_client

    def _get_api_key(self) -> str:
        api_key = self._settings.gemini_api_key.strip()
        if not api_key:
            logger.error("Gemini generation requested without configured GEMINI_API_KEY.")
            raise LLMConfigurationError(
                "GEMINI_API_KEY is not configured. Set a valid Gemini API key in .env "
                "or switch AI_PROVIDER=openai."
            )
        return api_key

    def generate_answer(
        self,
        system_instructions: str,
        user_input: str,
    ) -> LLMGenerationResult:
        """Call Gemini generateContent API with system_instruction and retry handling."""
        if not system_instructions.strip() or not user_input.strip():
            raise ValueError("system_instructions and user_input must be non-empty.")

        api_key = self._get_api_key()
        model_path = (
            self._model if self._model.startswith("models/") else f"models/{self._model}"
        )
        url = f"{self._BASE_URL}/{model_path}:generateContent"
        payload = {
            "system_instruction": {"parts": [{"text": system_instructions}]},
            "contents": [{"role": "user", "parts": [{"text": user_input}]}],
            "generationConfig": {
                "temperature": self._temperature,
                "maxOutputTokens": self._max_output_tokens,
            },
        }
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        }

        attempts = self._max_retries + 1
        logger.info("Gemini LLM generation started: model=%s", self._model)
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

                if response.status_code in {401, 403}:
                    raise LLMAuthenticationError(
                        "Gemini authentication failed. Check your GEMINI_API_KEY."
                    )

                if response.status_code in {429, 500, 502, 503, 504}:
                    logger.warning(
                        "Transient Gemini generation HTTP %d (attempt=%d/%d)",
                        response.status_code,
                        attempt,
                        attempts,
                    )
                    if attempt < attempts:
                        self._sleep_fn(min(2.0 ** (attempt - 1), 8.0))
                        continue
                    raise LLMServiceError(
                        f"Gemini API failed with HTTP {response.status_code} "
                        f"after {attempts} attempts."
                    )

                if response.status_code >= 400:
                    raise LLMServiceError(
                        f"Gemini API error (HTTP {response.status_code}): {response.text[:300]}"
                    )

                data = response.json()
                candidates = data.get("candidates") or []
                parts = (
                    candidates[0].get("content", {}).get("parts", [])
                    if candidates and isinstance(candidates[0], dict)
                    else []
                )
                answer_text = "\n".join(
                    part["text"].strip()
                    for part in parts
                    if isinstance(part, dict)
                    and isinstance(part.get("text"), str)
                    and part["text"].strip()
                ).strip()

                if not answer_text:
                    raise LLMInvalidResponseError(
                        "Gemini API returned an empty or invalid response."
                    )

                usage_meta = data.get("usageMetadata") or {}
                in_tokens = usage_meta.get("promptTokenCount")
                out_tokens = usage_meta.get("candidatesTokenCount")
                tot_tokens = usage_meta.get("totalTokenCount")

                logger.info(
                    "Gemini LLM generation completed: model=%s total_tokens=%s",
                    self._model,
                    tot_tokens,
                )
                return LLMGenerationResult(
                    answer=answer_text,
                    model=self._model,
                    input_tokens=in_tokens,
                    output_tokens=out_tokens,
                    total_tokens=tot_tokens,
                    estimated_cost_usd=0.0 if tot_tokens is not None else None,
                )

            except (LLMAuthenticationError, LLMInvalidResponseError, LLMServiceError):
                raise
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last_exc = exc
                logger.warning(
                    "Transient Gemini network failure (attempt=%d/%d): %s",
                    attempt,
                    attempts,
                    type(exc).__name__,
                )
                if attempt < attempts:
                    self._sleep_fn(min(2.0 ** (attempt - 1), 8.0))
                    continue
            except Exception as exc:
                raise LLMServiceError(
                    f"Unexpected error during Gemini generation: {exc}"
                ) from exc

        raise LLMServiceError(
            f"Gemini API failed after {attempts} attempts "
            f"({type(last_exc).__name__ if last_exc else 'UnknownError'})."
        ) from last_exc
