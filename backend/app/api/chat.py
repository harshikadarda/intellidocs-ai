"""Protected RAG chat API endpoint."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.dependencies import (
    get_current_user,
    get_embedding_service,
    get_llm_service,
    get_vector_store,
)
from app.database.session import get_db
from app.models.user import User
from app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    SourceCitationSchema,
    TokenUsageSchema,
)
from app.services.embedding_service import EmbeddingProvider
from app.services.llm_service import LLMProvider
from app.services.rag_service import run_rag_chat
from app.services.vector_store import VectorStore

router = APIRouter(prefix="/api/chat", tags=["chat"])


@router.post("", response_model=ChatResponse)
def chat_with_documents(
    payload: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    embedding_service: EmbeddingProvider = Depends(get_embedding_service),
    vector_store: VectorStore = Depends(get_vector_store),
    llm_service: LLMProvider = Depends(get_llm_service),
) -> ChatResponse:
    """Answer a user question grounded in retrieved document context with citations."""
    result = run_rag_chat(
        db=db,
        user=current_user,
        question=payload.question,
        embedding_service=embedding_service,
        vector_store=vector_store,
        llm_service=llm_service,
        settings=settings,
        conversation_id=payload.conversation_id,
        document_ids=payload.document_ids or None,
        top_k=payload.top_k,
        similarity_threshold=payload.similarity_threshold,
    )

    usage_schema = None
    if result.model is not None:
        usage_schema = TokenUsageSchema(
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            total_tokens=result.total_tokens,
            estimated_cost_usd=result.estimated_cost_usd,
        )

    return ChatResponse(
        conversation_id=result.conversation_id,
        user_message_id=result.user_message_id,
        assistant_message_id=result.assistant_message_id,
        question=result.question,
        answer=result.answer,
        citations=[
            SourceCitationSchema(
                document_id=c.document_id,
                filename=c.filename,
                page_number=c.page_number,
                chunk_id=c.chunk_id,
                relevant_excerpt=c.relevant_excerpt,
            )
            for c in result.citations
        ],
        has_sufficient_context=result.has_sufficient_context,
        retrieved_chunk_count=result.retrieved_chunk_count,
        model=result.model,
        usage=usage_schema,
        created_at=result.created_at,
    )
