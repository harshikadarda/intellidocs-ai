"""Pydantic request and response schemas for Phase 8 evaluation endpoints."""

from typing import Any, Dict, Literal, Optional
import uuid

from pydantic import BaseModel, Field


class EvaluationRunRequest(BaseModel):
    """Bounded request options for triggering an evaluation run."""

    mode: Literal["deterministic", "auto", "live"] = "deterministic"
    top_k: int = Field(default=5, ge=1, le=20)
    similarity_threshold: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    max_questions: int = Field(default=55, ge=1, le=100)
    use_llm_judge: bool = False


class EvaluationRunResponse(BaseModel):
    """Structured response returned after executing an evaluation run."""

    status: str
    triggered_by_user_id: uuid.UUID
    summary: Dict[str, Any]


class EvaluationResultsResponse(BaseModel):
    """Structured response returning stored Phase 8 evaluation metrics."""

    available: bool
    message: str
    summary: Optional[Dict[str, Any]] = None
    retrieval_metrics: Optional[Dict[str, Any]] = None
    answer_metrics: Optional[Dict[str, Any]] = None
    citation_metrics: Optional[Dict[str, Any]] = None
    performance_metrics: Optional[Dict[str, Any]] = None
