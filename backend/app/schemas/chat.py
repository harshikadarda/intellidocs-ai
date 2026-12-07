"""Pydantic schemas for RAG chat requests, citations, usage, and responses."""

from datetime import datetime
from typing import List, Optional
import uuid

from pydantic import BaseModel, Field, field_validator


class SourceCitationSchema(BaseModel):
    """Grounded citation referencing an actual retrieved document chunk."""

    document_id: uuid.UUID
    filename: str
    page_number: Optional[int] = None
    chunk_id: str
    relevant_excerpt: str


class TokenUsageSchema(BaseModel):
    """Token accounting and estimated cost returned when LLM generation runs."""

    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    estimated_cost_usd: Optional[float] = None


class ChatRequest(BaseModel):
    """Request payload for POST /api/chat."""

    question: str = Field(min_length=1, max_length=2000)
    conversation_id: Optional[uuid.UUID] = None
    document_ids: List[uuid.UUID] = Field(default_factory=list)
    top_k: Optional[int] = Field(default=None, ge=1, le=50)
    similarity_threshold: Optional[float] = Field(default=None, ge=0.0, le=1.0)

    @field_validator("question")
    @classmethod
    def validate_non_empty_question(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("question must not be empty or whitespace only")
        return cleaned


class ChatResponse(BaseModel):
    """Structured RAG answer response with grounded source citations."""

    conversation_id: uuid.UUID
    user_message_id: uuid.UUID
    assistant_message_id: uuid.UUID
    question: str
    answer: str
    citations: List[SourceCitationSchema]
    has_sufficient_context: bool
    retrieved_chunk_count: int
    model: Optional[str] = None
    usage: Optional[TokenUsageSchema] = None
    created_at: datetime
