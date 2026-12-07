"""Protected semantic retrieval and user-scoped vector statistics endpoints."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.dependencies import (
    get_current_user,
    get_embedding_service,
    get_vector_store,
)
from app.database.session import get_db
from app.models.user import User
from app.schemas.retrieval import (
    RetrievalSearchRequest,
    RetrievalSearchResponse,
    RetrievalStatsResponse,
    RetrievedChunkResponse,
)
from app.services.embedding_service import EmbeddingProvider
from app.services.retrieval_service import retrieve_relevant_chunks
from app.services.vector_store import VectorStore

router = APIRouter(prefix="/api/retrieval", tags=["retrieval"])


@router.post("/search", response_model=RetrievalSearchResponse)
def search_documents(
    payload: RetrievalSearchRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    embedding_service: EmbeddingProvider = Depends(get_embedding_service),
    vector_store: VectorStore = Depends(get_vector_store),
) -> RetrievalSearchResponse:
    """Perform semantic similarity search across the current user's indexed chunks."""
    result = retrieve_relevant_chunks(
        db=db,
        user=current_user,
        query=payload.query,
        embedding_service=embedding_service,
        vector_store=vector_store,
        settings=settings,
        document_ids=payload.document_ids or None,
        top_k=payload.top_k,
        similarity_threshold=payload.similarity_threshold,
    )

    items = [
        RetrievedChunkResponse(
            chunk_id=match.chunk_id,
            document_id=match.document_id,
            filename=match.filename,
            page_number=match.page_number,
            chunk_index=match.chunk_index,
            text=match.text,
            distance=match.distance,
            similarity=match.similarity,
        )
        for match in result.matches
    ]
    return RetrievalSearchResponse(
        results=items,
        total_results=len(items),
        distance_metric=result.distance_metric,
    )


@router.get("/stats", response_model=RetrievalStatsResponse)
def get_retrieval_stats(
    current_user: User = Depends(get_current_user),
    vector_store: VectorStore = Depends(get_vector_store),
) -> RetrievalStatsResponse:
    """Return vector collection statistics strictly scoped to the current user."""
    stats = vector_store.get_collection_stats(user_id=current_user.id)
    return RetrievalStatsResponse(**stats)
