"""Semantic retrieval service enforcing user ownership and similarity filtering."""

from dataclasses import dataclass
import logging
from typing import List, Optional, Sequence
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.document import Document
from app.models.user import User
from app.services.embedding_service import (
    EmbeddingConfigurationError,
    EmbeddingProvider,
    EmbeddingServiceError,
    EmbeddingValidationError,
)
from app.services.vector_store import VectorSearchMatch, VectorStore, VectorStoreError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RetrievalResult:
    """Validated retrieval output returned to API callers and future RAG stages."""

    matches: List[VectorSearchMatch]
    distance_metric: str
    similarity_threshold: Optional[float]


def retrieve_relevant_chunks(
    db: Session,
    user: User,
    query: str,
    embedding_service: EmbeddingProvider,
    vector_store: VectorStore,
    settings: Settings,
    document_ids: Optional[Sequence[uuid.UUID]] = None,
    top_k: Optional[int] = None,
    similarity_threshold: Optional[float] = None,
) -> RetrievalResult:
    """Embed query and retrieve top-K chunks strictly scoped to the authenticated user."""
    cleaned_query = query.strip() if isinstance(query, str) else ""
    if not cleaned_query:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Query must be a non-empty string.",
        )

    effective_top_k = top_k if top_k is not None else settings.default_top_k
    if effective_top_k < 1 or effective_top_k > 50:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="top_k must be between 1 and 50.",
        )

    effective_threshold = (
        similarity_threshold
        if similarity_threshold is not None
        else settings.similarity_threshold
    )
    if effective_threshold is not None and (
        effective_threshold < 0.0 or effective_threshold > 1.0
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="similarity_threshold must be between 0.0 and 1.0.",
        )

    selected_doc_ids: Optional[List[uuid.UUID]] = None
    if document_ids:
        # Deduplicate while preserving order
        selected_doc_ids = list(dict.fromkeys(document_ids))
        owned_docs = list(
            db.scalars(
                select(Document.id).where(
                    Document.id.in_(selected_doc_ids),
                    Document.user_id == user.id,
                )
            ).all()
        )
        if len(owned_docs) != len(selected_doc_ids):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="One or more selected documents were not found.",
            )

    logger.info(
        "Retrieval request started: user_id=%s selected_docs=%d top_k=%d",
        user.id,
        len(selected_doc_ids) if selected_doc_ids else 0,
        effective_top_k,
    )

    try:
        query_embedding = embedding_service.embed_query(cleaned_query)
    except EmbeddingConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except EmbeddingValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except EmbeddingServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    try:
        raw_matches = vector_store.search_similar(
            query_embedding=query_embedding,
            user_id=user.id,
            document_ids=selected_doc_ids,
            top_k=effective_top_k,
        )
    except VectorStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc

    filtered_matches = [
        match
        for match in raw_matches
        if effective_threshold is None or match.similarity >= effective_threshold
    ]

    logger.info(
        "Retrieval request completed: user_id=%s returned=%d",
        user.id,
        len(filtered_matches),
    )

    return RetrievalResult(
        matches=filtered_matches,
        distance_metric=vector_store.distance_metric,
        similarity_threshold=effective_threshold,
    )
