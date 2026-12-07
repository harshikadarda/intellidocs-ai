"""Configuration and model pricing helpers for IntelliDocs AI Phase 8 evaluation."""

from dataclasses import dataclass, field
import os
from pathlib import Path
import sys
from typing import Dict, Optional, Tuple

EVAL_DIR = Path(__file__).resolve().parent
ROOT_DIR = EVAL_DIR.parent
BACKEND_DIR = ROOT_DIR / "backend"
SAMPLE_DOCUMENTS_DIR = EVAL_DIR / "sample_documents"
DEFAULT_QUESTIONS_PATH = EVAL_DIR / "questions.json"
DEFAULT_RESULTS_DIR = EVAL_DIR / "results"
DEFAULT_EVAL_CHROMA_DIR = EVAL_DIR / ".chroma_eval"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings, get_settings  # noqa: E402


@dataclass(frozen=True)
class ModelPricing:
    """USD cost per 1,000,000 tokens for a configured model."""

    input_per_1m_usd: float
    output_per_1m_usd: float
    source: str = "configured_estimate"


# Default configurable pricing table (USD per 1M tokens).
# Can be overridden via settings / environment variables or custom EvaluationConfig.
DEFAULT_MODEL_PRICING: Dict[str, ModelPricing] = {
    "gpt-4o-mini": ModelPricing(input_per_1m_usd=0.15, output_per_1m_usd=0.60),
    "gpt-4o": ModelPricing(input_per_1m_usd=2.50, output_per_1m_usd=10.00),
    "text-embedding-3-small": ModelPricing(input_per_1m_usd=0.02, output_per_1m_usd=0.0),
    "text-embedding-3-large": ModelPricing(input_per_1m_usd=0.13, output_per_1m_usd=0.0),
    "gemini-3.5-flash-lite": ModelPricing(input_per_1m_usd=0.075, output_per_1m_usd=0.30),
    "gemini-2.5-flash": ModelPricing(input_per_1m_usd=0.15, output_per_1m_usd=0.60),
    "gemini-embedding-001": ModelPricing(input_per_1m_usd=0.0, output_per_1m_usd=0.0, source="free_tier_or_unbilled_estimate"),
}


@dataclass(frozen=True)
class EvaluationConfig:
    """Runtime settings for running the IntelliDocs AI RAG evaluation pipeline."""

    top_k: int = 5
    similarity_threshold: Optional[float] = None
    max_questions: Optional[int] = None
    mode: str = "auto"  # "auto" | "live" | "deterministic"
    use_llm_judge: bool = False
    judge_model: Optional[str] = None
    questions_path: Path = DEFAULT_QUESTIONS_PATH
    sample_documents_dir: Path = SAMPLE_DOCUMENTS_DIR
    results_dir: Path = DEFAULT_RESULTS_DIR
    chroma_persist_dir: Path = DEFAULT_EVAL_CHROMA_DIR
    chroma_collection_name: str = "intellidocs_eval_phase8"
    pricing_table: Dict[str, ModelPricing] = field(
        default_factory=lambda: dict(DEFAULT_MODEL_PRICING)
    )

    @classmethod
    def from_settings(
        cls,
        settings: Optional[Settings] = None,
        *,
        top_k: Optional[int] = None,
        similarity_threshold: Optional[float] = None,
        max_questions: Optional[int] = None,
        mode: str = "auto",
        use_llm_judge: bool = False,
        judge_model: Optional[str] = None,
        results_dir: Optional[Path] = None,
        chroma_persist_dir: Optional[Path] = None,
    ) -> "EvaluationConfig":
        active = settings or get_settings()
        pricing = dict(DEFAULT_MODEL_PRICING)
        pricing[active.openai_model] = ModelPricing(
            input_per_1m_usd=active.openai_input_cost_per_1m_tokens,
            output_per_1m_usd=active.openai_output_cost_per_1m_tokens,
            source="settings_env",
        )
        # Allow optional env override for judge model
        resolved_judge = (
            judge_model
            or os.getenv("EVAL_JUDGE_MODEL", "").strip()
            or (active.gemini_model if active.ai_provider == "gemini" else active.openai_model)
        )
        return cls(
            top_k=top_k if top_k is not None else active.default_top_k,
            similarity_threshold=(
                similarity_threshold
                if similarity_threshold is not None
                else active.similarity_threshold
            ),
            max_questions=max_questions,
            mode=mode,
            use_llm_judge=use_llm_judge,
            judge_model=resolved_judge,
            results_dir=results_dir or DEFAULT_RESULTS_DIR,
            chroma_persist_dir=chroma_persist_dir or DEFAULT_EVAL_CHROMA_DIR,
            pricing_table=pricing,
        )


def estimate_generation_cost(
    model: Optional[str],
    input_tokens: Optional[int],
    output_tokens: Optional[int],
    pricing_table: Dict[str, ModelPricing],
) -> Tuple[Optional[float], str]:
    """Compute estimated USD cost cleanly distinguishing missing data from measured usage.

    Returns ``(estimated_cost_usd, usage_classification)`` where classification is one of:
    - ``"provider_reported_usage_estimated_cost"``
    - ``"missing_usage_data"``
    - ``"missing_pricing_config"``
    """
    if input_tokens is None and output_tokens is None:
        return None, "missing_usage_data"
    if not model or model not in pricing_table:
        return None, "missing_pricing_config"
    rate = pricing_table[model]
    in_cost = ((input_tokens or 0) / 1_000_000.0) * rate.input_per_1m_usd
    out_cost = ((output_tokens or 0) / 1_000_000.0) * rate.output_per_1m_usd
    return round(in_cost + out_cost, 8), "provider_reported_usage_estimated_cost"
