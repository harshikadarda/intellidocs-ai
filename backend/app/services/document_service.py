"""Document ingestion, storage, vector sync, status tracking, and ownership service."""

import json
import logging
from pathlib import Path
from typing import List, Tuple
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.document import Document
from app.models.user import User
from app.schemas.documents import ChunkSummary
from app.services.chunker import DocumentChunk, chunk_pages
from app.services.document_extractor import (
    DocumentExtractionError,
    extract_pdf_pages,
    extract_txt_pages,
)
from app.services.embedding_service import (
    EmbeddingConfigurationError,
    EmbeddingProvider,
    EmbeddingServiceError,
    EmbeddingValidationError,
)
from app.services.storage_service import (
    StorageConfigurationError,
    StorageProvider,
    StorageServiceError,
    build_storage_provider,
)
from app.services.vector_store import VectorStore, VectorStoreError
from app.services.vector_sync_service import (
    VectorSyncError,
    index_document_chunks,
    remove_document_vectors,
)
from app.utils.file_validation import FileValidationError, validate_upload_file

logger = logging.getLogger(__name__)


def _safe_cleanup_artifacts(
    storage: StorageProvider,
    user_id: uuid.UUID,
    document_id: uuid.UUID,
    extension: str,
) -> None:
    """Best-effort artifact removal without masking primary errors."""
    try:
        storage.delete_document_artifacts(
            user_id=user_id,
            document_id=document_id,
            extension=extension,
        )
    except Exception:
        logger.warning(
            "Best-effort storage cleanup skipped/incomplete for document_id=%s",
            document_id,
        )


def _mark_document_failed(db: Session, document_id: uuid.UUID) -> None:
    """Record failed ingestion status safely in PostgreSQL."""
    db.rollback()
    failed_doc = db.get(Document, document_id)
    if failed_doc is not None:
        failed_doc.status = "failed"
        failed_doc.chunk_count = 0
        db.commit()


def ingest_uploaded_document(
    db: Session,
    user: User,
    raw_filename: str | None,
    file_bytes: bytes,
    settings: Settings,
    embedding_service: EmbeddingProvider,
    vector_store: VectorStore,
    storage_provider: StorageProvider | None = None,
) -> Tuple[Document, bool, str]:
    """Validate, store, extract, chunk, embed, and index a PDF or TXT document."""
    try:
        validated = validate_upload_file(
            raw_filename=raw_filename,
            content=file_bytes,
            max_upload_size_mb=settings.max_upload_size_mb,
        )
    except FileValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    # Enforce per-user duplicate detection via SHA-256 content hash
    existing_doc = db.scalar(
        select(Document)
        .where(
            Document.user_id == user.id,
            Document.file_hash == validated.file_hash,
            Document.status == "completed",
        )
        .order_by(Document.created_at.desc())
    )
    if existing_doc is not None:
        return (
            existing_doc,
            True,
            "Duplicate document detected (matching SHA-256 hash); returning existing document.",
        )

    document_id = uuid.uuid4()
    storage = storage_provider or build_storage_provider(settings)

    doc = Document(
        id=document_id,
        user_id=user.id,
        filename=validated.safe_filename,
        file_type=validated.file_type,
        file_hash=validated.file_hash,
        file_size=validated.file_size,
        status="pending",
        chunk_count=0,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)

    try:
        storage.save_document_file(
            user_id=user.id,
            document_id=doc.id,
            extension=validated.file_type,
            content=validated.content,
        )

        doc.status = "processing"
        db.commit()

        if validated.file_type == "pdf":
            pages = extract_pdf_pages(validated.content)
        else:
            pages = extract_txt_pages(validated.content)

        chunks: List[DocumentChunk] = chunk_pages(
            pages=pages,
            document_id=doc.id,
            user_id=user.id,
            filename=doc.filename,
            chunk_size_tokens=settings.chunk_size_tokens,
            chunk_overlap_tokens=settings.chunk_overlap_tokens,
        )

        if not chunks:
            raise DocumentExtractionError(
                "Document produced no non-empty text chunks after cleaning."
            )

        storage.save_document_chunks(
            user_id=user.id,
            document_id=doc.id,
            chunks_json=json.dumps(
                [c.to_dict() for c in chunks], ensure_ascii=False, indent=2
            ),
        )

        # Generate embeddings and store vectors before marking completed
        indexed_count = index_document_chunks(
            chunks=chunks,
            document_id=doc.id,
            user_id=user.id,
            embedding_service=embedding_service,
            vector_store=vector_store,
        )

        doc.status = "completed"
        doc.chunk_count = indexed_count
        db.commit()
        db.refresh(doc)
        return (
            doc,
            False,
            "Document uploaded, extracted, chunked, and indexed successfully.",
        )

    except DocumentExtractionError as exc:
        _mark_document_failed(db, document_id)
        _safe_cleanup_artifacts(storage, user.id, document_id, validated.file_type)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except StorageConfigurationError as exc:
        _mark_document_failed(db, document_id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except StorageServiceError as exc:
        _mark_document_failed(db, document_id)
        _safe_cleanup_artifacts(storage, user.id, document_id, validated.file_type)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
    except EmbeddingConfigurationError as exc:
        _mark_document_failed(db, document_id)
        _safe_cleanup_artifacts(storage, user.id, document_id, validated.file_type)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except EmbeddingValidationError as exc:
        _mark_document_failed(db, document_id)
        _safe_cleanup_artifacts(storage, user.id, document_id, validated.file_type)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except EmbeddingServiceError as exc:
        _mark_document_failed(db, document_id)
        _safe_cleanup_artifacts(storage, user.id, document_id, validated.file_type)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
    except (VectorStoreError, VectorSyncError) as exc:
        _mark_document_failed(db, document_id)
        try:
            vector_store.delete_document_vectors(document_id=document_id, user_id=user.id)
        except Exception:
            logger.warning("Cleanup after failed vector sync did not complete for %s", document_id)
        _safe_cleanup_artifacts(storage, user.id, document_id, validated.file_type)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        _mark_document_failed(db, document_id)
        _safe_cleanup_artifacts(storage, user.id, document_id, validated.file_type)
        logger.exception("Unexpected error processing document %s", document_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred while processing the document.",
        ) from exc


def list_user_documents(db: Session, user: User) -> List[Document]:
    """Return all documents owned by the authenticated user, newest first."""
    return list(
        db.scalars(
            select(Document)
            .where(Document.user_id == user.id)
            .order_by(Document.created_at.desc())
        ).all()
    )


def get_owned_document(
    db: Session,
    user: User,
    document_id: uuid.UUID,
) -> Document:
    """Fetch a document strictly scoped to the authenticated owner."""
    doc = db.scalar(
        select(Document).where(
            Document.id == document_id,
            Document.user_id == user.id,
        )
    )
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )
    return doc


def load_document_chunks(
    doc: Document,
    settings: Settings,
    storage_provider: StorageProvider | None = None,
) -> List[ChunkSummary]:
    """Load persisted chunk summaries for a document without exposing storage paths."""
    storage = storage_provider or build_storage_provider(settings)
    try:
        raw_text = storage.load_document_chunks(
            user_id=doc.user_id,
            document_id=doc.id,
        )
    except (StorageConfigurationError, StorageServiceError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    if raw_text is None:
        return []

    raw_chunks = json.loads(raw_text)
    return [
        ChunkSummary(
            chunk_id=item["chunk_id"],
            page_number=item["page_number"],
            chunk_index=item["chunk_index"],
            token_count=item["token_count"],
            text=item["text"],
        )
        for item in raw_chunks
    ]


def delete_owned_document(
    db: Session,
    user: User,
    document_id: uuid.UUID,
    settings: Settings,
    vector_store: VectorStore,
    storage_provider: StorageProvider | None = None,
) -> None:
    """Delete a user-owned document's vectors, PostgreSQL record, and stored artifacts."""
    doc = get_owned_document(db=db, user=user, document_id=document_id)
    storage = storage_provider or build_storage_provider(settings)

    # Delete vectors first so if vector store fails, the DB record remains intact for retry
    try:
        remove_document_vectors(
            document_id=doc.id,
            user_id=user.id,
            vector_store=vector_store,
        )
    except VectorStoreError as exc:
        logger.error(
            "Aborting DB deletion because vector cleanup failed for document_id=%s user_id=%s",
            doc.id,
            user.id,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=(
                "Failed to remove document vectors from vector store; "
                "document record preserved for safe retry."
            ),
        ) from exc

    try:
        storage.delete_document_artifacts(
            user_id=user.id,
            document_id=doc.id,
            extension=doc.file_type,
        )
    except (StorageConfigurationError, StorageServiceError) as exc:
        logger.error(
            "Aborting DB deletion because artifact storage cleanup failed for document_id=%s",
            doc.id,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    db.delete(doc)
    db.commit()
