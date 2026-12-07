"""End-to-end RAG orchestration service connecting retrieval, prompting, LLM, and persistence."""

from dataclasses import dataclass
from datetime import datetime
import logging
from typing import Dict, List, Optional, Sequence
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.document import Document
from app.models.user import User
from app.services.citation_service import (
    INSUFFICIENT_CONTEXT_ANSWER,
    SourceCitation,
    format_citations,
    validate_rag_answer,
)
from app.services.context_builder import build_context
from app.services.conversation_service import (
    get_owned_conversation,
    get_recent_history,
    persist_chat_exchange,
)
from app.services.embedding_service import EmbeddingProvider
from app.services.llm_service import (
    LLMAuthenticationError,
    LLMConfigurationError,
    LLMInvalidResponseError,
    LLMProvider,
    LLMServiceError,
)
from app.services.prompt_builder import build_rag_prompt
from app.services.retrieval_service import retrieve_relevant_chunks
from app.services.vector_store import VectorStore

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RagChatResult:
    """Complete verified output of a single RAG chat turn."""

    conversation_id: uuid.UUID
    user_message_id: uuid.UUID
    assistant_message_id: uuid.UUID
    question: str
    answer: str
    citations: List[SourceCitation]
    has_sufficient_context: bool
    retrieved_chunk_count: int
    model: Optional[str]
    input_tokens: Optional[int]
    output_tokens: Optional[int]
    total_tokens: Optional[int]
    estimated_cost_usd: Optional[float]
    created_at: datetime


def _load_document_file_types(
    db: Session,
    user_id: uuid.UUID,
    document_ids: Sequence[uuid.UUID],
) -> Dict[uuid.UUID, str]:
    """Fetch file_type ('pdf' or 'txt') from PostgreSQL for retrieved documents."""
    if not document_ids:
        return {}
    rows = db.execute(
        select(Document.id, Document.file_type).where(
            Document.id.in_(list(set(document_ids))),
            Document.user_id == user_id,
        )
    ).all()
    return {row[0]: row[1] for row in rows}


def run_rag_chat(
    db: Session,
    user: User,
    question: str,
    embedding_service: EmbeddingProvider,
    vector_store: VectorStore,
    llm_service: LLMProvider,
    settings: Settings,
    conversation_id: Optional[uuid.UUID] = None,
    document_ids: Optional[Sequence[uuid.UUID]] = None,
    top_k: Optional[int] = None,
    similarity_threshold: Optional[float] = None,
) -> RagChatResult:
    """Execute the full authenticated RAG pipeline and persist the exchange atomically."""
    cleaned_question = question.strip() if isinstance(question, str) else ""
    if not cleaned_question:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Question must not be empty.",
        )

    existing_conversation = None
    history = []
    if conversation_id is not None:
        existing_conversation = get_owned_conversation(
            db=db,
            user=user,
            conversation_id=conversation_id,
        )
        history = get_recent_history(
            db=db,
            conversation_id=existing_conversation.id,
            limit=settings.max_conversation_history_messages,
        )

    # Retrieve top-K chunks strictly filtered by user_id and validated document_ids
    retrieval = retrieve_relevant_chunks(
        db=db,
        user=user,
        query=cleaned_question,
        embedding_service=embedding_service,
        vector_store=vector_store,
        settings=settings,
        document_ids=document_ids,
        top_k=top_k,
        similarity_threshold=similarity_threshold,
    )

    doc_file_types = _load_document_file_types(
        db=db,
        user_id=user.id,
        document_ids=[match.document_id for match in retrieval.matches],
    )

    built_context = build_context(
        matches=retrieval.matches,
        max_context_tokens=settings.max_context_tokens,
        document_file_types=doc_file_types,
    )

    # Guard: never invent answers or call the LLM when no relevant chunks exist
    if not built_context.included_matches:
        logger.info(
            "RAG empty retrieval fallback triggered: user_id=%s",
            user.id,
        )
        answer_text = INSUFFICIENT_CONTEXT_ANSWER
        citations: List[SourceCitation] = []
        has_sufficient = False
        model_name: Optional[str] = None
        in_tokens = out_tokens = tot_tokens = None
        est_cost = None
    else:
        prompt = build_rag_prompt(
            question=cleaned_question,
            context_text=built_context.context_text,
            conversation_history=history,
        )

        try:
            generation = llm_service.generate_answer(
                system_instructions=prompt.system_instructions,
                user_input=prompt.user_input,
            )
        except LLMConfigurationError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc
        except (LLMAuthenticationError, LLMServiceError, LLMInvalidResponseError) as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=str(exc),
            ) from exc

        formatted_citations = format_citations(
            matches=built_context.included_matches,
            document_file_types=doc_file_types,
        )
        try:
            answer_text, has_sufficient = validate_rag_answer(
                answer=generation.answer,
                retrieved_matches=built_context.included_matches,
                citations=formatted_citations,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=str(exc),
            ) from exc

        citations = formatted_citations
        model_name = generation.model
        in_tokens = generation.input_tokens
        out_tokens = generation.output_tokens
        tot_tokens = generation.total_tokens
        est_cost = generation.estimated_cost_usd

    sources_payload = [
        {
            "document_id": str(c.document_id),
            "filename": c.filename,
            "page_number": c.page_number,
            "chunk_id": c.chunk_id,
            "relevant_excerpt": c.relevant_excerpt,
        }
        for c in citations
    ]

    conv, user_msg, assistant_msg = persist_chat_exchange(
        db=db,
        user=user,
        question=cleaned_question,
        answer=answer_text,
        sources_json=sources_payload,
        conversation=existing_conversation,
    )

    return RagChatResult(
        conversation_id=conv.id,
        user_message_id=user_msg.id,
        assistant_message_id=assistant_msg.id,
        question=cleaned_question,
        answer=answer_text,
        citations=citations,
        has_sufficient_context=has_sufficient,
        retrieved_chunk_count=len(built_context.included_matches),
        model=model_name,
        input_tokens=in_tokens,
        output_tokens=out_tokens,
        total_tokens=tot_tokens,
        estimated_cost_usd=est_cost,
        created_at=assistant_msg.created_at,
    )
