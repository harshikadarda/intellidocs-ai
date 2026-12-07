"""Admin-protected evaluation execution and results retrieval endpoints."""

import json
import logging
from pathlib import Path
import sys
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.config import ROOT_DIR, Settings, get_settings
from app.core.dependencies import require_admin_user
from app.models.user import User
from app.schemas.evaluation import (
    EvaluationResultsResponse,
    EvaluationRunRequest,
    EvaluationRunResponse,
)

if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from evaluation.config import DEFAULT_RESULTS_DIR, EvaluationConfig  # noqa: E402
from evaluation.evaluate import run_evaluation  # noqa: E402

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/evaluation", tags=["evaluation"])


def get_evaluation_results_dir() -> Path:
    """Provide the directory where evaluation JSON/CSV reports are persisted."""
    return DEFAULT_RESULTS_DIR


def _read_json_if_exists(path: Path) -> Optional[Dict[str, Any]]:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Failed reading evaluation artifact '%s': %s", path.name, type(exc).__name__)
        return None


@router.post("/run", response_model=EvaluationRunResponse)
def run_rag_evaluation(
    payload: EvaluationRunRequest,
    admin_user: User = Depends(require_admin_user),
    settings: Settings = Depends(get_settings),
    results_dir: Path = Depends(get_evaluation_results_dir),
) -> EvaluationRunResponse:
    """Execute the RAG evaluation suite against the repository sample corpus."""
    if payload.mode == "live" and not settings.ai_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                f"Live evaluation requested, but active provider '{settings.ai_provider}' "
                "lacks configured API credentials."
            ),
        )

    cfg = EvaluationConfig.from_settings(
        settings=settings,
        top_k=payload.top_k,
        similarity_threshold=payload.similarity_threshold,
        max_questions=payload.max_questions,
        mode=payload.mode,
        use_llm_judge=payload.use_llm_judge,
        results_dir=results_dir,
        chroma_persist_dir=results_dir / ".chroma_eval_api",
    )

    logger.info(
        "Evaluation run triggered: admin_user_id=%s mode=%s max_questions=%d",
        admin_user.id,
        payload.mode,
        payload.max_questions,
    )

    try:
        summary = run_evaluation(config=cfg, settings=settings)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        logger.error("Evaluation run failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Evaluation run failed due to an unexpected internal error.",
        ) from exc

    return EvaluationRunResponse(
        status="completed" if not summary.get("failed_questions") else "completed_with_errors",
        triggered_by_user_id=admin_user.id,
        summary=summary,
    )


@router.get("/results", response_model=EvaluationResultsResponse)
def get_rag_evaluation_results(
    _admin_user: User = Depends(require_admin_user),
    results_dir: Path = Depends(get_evaluation_results_dir),
) -> EvaluationResultsResponse:
    """Return latest stored evaluation reports without exposing private user data."""
    summary = _read_json_if_exists(results_dir / "evaluation_summary.json")
    if summary is None:
        return EvaluationResultsResponse(
            available=False,
            message="No evaluation results have been generated yet.",
        )

    return EvaluationResultsResponse(
        available=True,
        message="Evaluation results loaded successfully.",
        summary=summary,
        retrieval_metrics=_read_json_if_exists(results_dir / "retrieval_metrics.json"),
        answer_metrics=_read_json_if_exists(results_dir / "answer_metrics.json"),
        citation_metrics=_read_json_if_exists(results_dir / "citation_metrics.json"),
        performance_metrics=_read_json_if_exists(results_dir / "performance_metrics.json"),
    )
