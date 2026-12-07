"""Pydantic request and response schemas for semantic retrieval endpoints."""

from typing import List, Optional
import uuid

from pydantic import BaseModel, Field, field_validator


class RetrievalSearchRequest(BaseModel):
    """Payload for semantic similarity search over user-owned document chunks."""

    query: str = Field(min_length=1, max_length=2000)
    document_ids: List[uuid.UUID] = Field(default_factory=list)
    top_k: Optional[int] = Field(default=None, ge=1, le=50)
    similarity_threshold: Optional[float] = Field(default=None, ge=0.0, le=1.0)

    @field_validator("query")
    @classmethod
    def validate_non_empty_query(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("query must not be empty or whitespace only")
        return cleaned


class RetrievedChunkResponse(BaseModel):
    """Single retrieved chunk with traceability metadata and distance/similarity."""

    chunk_id: str
    document_id: uuid.UUID
    filename: str
    page_number: int
    chunk_index: int
    text: str
    distance: float
    similarity: float


class RetrievalSearchResponse(BaseModel):
    """Structured response returned by POST /api/retrieval/search."""

    results: List[RetrievedChunkResponse]
    total_results: int
    distance_metric: str = "cosine"


class RetrievalStatsResponse(BaseModel):
    """User-scoped vector store statistics."""

    collection_name: str
    distance_metric: str
    user_document_count: int
    user_chunk_count: int
