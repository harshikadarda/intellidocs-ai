"""Coordinates embedding generation and ChromaDB persistence for document chunks."""

import logging
from typing import Sequence
import uuid

from app.services.chunker import DocumentChunk
from app.services.embedding_service import EmbeddingProvider
from app.services.vector_store import VectorStore, VectorStoreError

logger = logging.getLogger(__name__)


class VectorSyncError(RuntimeError):
    """Raised when embedding generation or ChromaDB vector synchronization fails."""


def index_document_chunks(
    chunks: Sequence[DocumentChunk],
    document_id: uuid.UUID,
    user_id: uuid.UUID,
    embedding_service: EmbeddingProvider,
    vector_store: VectorStore,
) -> int:
    """Embed validated chunks in batches and store them safely in the vector store.

    When re-indexing an existing document:
    1. Existing vector IDs are inspected first (not deleted upfront).
    2. New embeddings are generated and upserted.
    3. Inserted vector count is verified.
    4. Any obsolete chunk IDs from a previous version are pruned only after
       replacement vectors are confirmed stored.
    """
    if not chunks:
        raise VectorSyncError("Cannot index a document with zero chunks.")

    for chunk in chunks:
        if chunk.document_id != document_id or chunk.user_id != user_id:
            raise VectorSyncError("Chunk ownership metadata does not match target document.")
        if not chunk.text.strip():
            raise VectorSyncError(f"Chunk '{chunk.chunk_id}' has empty text.")

    existing_ids = set(
        vector_store.get_document_vector_ids(document_id=document_id, user_id=user_id)
    )

    texts = [chunk.text for chunk in chunks]
    embeddings = embedding_service.embed_texts(texts)
    if len(embeddings) != len(chunks):
        raise VectorSyncError(
            f"Embedding count mismatch: expected {len(chunks)}, got {len(embeddings)}."
        )

    inserted = vector_store.add_chunks(chunks=chunks, embeddings=embeddings)
    if inserted != len(chunks):
        raise VectorSyncError(
            f"Vector insertion count mismatch: expected {len(chunks)}, inserted {inserted}."
        )

    new_ids = {chunk.chunk_id for chunk in chunks}
    stored_ids = set(
        vector_store.get_document_vector_ids(document_id=document_id, user_id=user_id)
    )
    if not new_ids.issubset(stored_ids):
        raise VectorSyncError(
            "Vector store verification failed: not all expected chunk IDs are persisted."
        )

    stale_ids = sorted(existing_ids - new_ids)
    if stale_ids:
        logger.info(
            "Pruning %d obsolete chunk vectors after successful replacement for document_id=%s",
            len(stale_ids),
            document_id,
        )
        # Only Chroma collection delete is needed when chunk count shrinks on reprocess
        collection = getattr(vector_store, "_collection", None)
        if collection is not None:
            try:
                collection.delete(ids=stale_ids)
            except Exception as exc:
                logger.warning(
                    "Failed pruning stale chunk IDs for document_id=%s: %s",
                    document_id,
                    type(exc).__name__,
                )

    return len(new_ids)


def remove_document_vectors(
    document_id: uuid.UUID,
    user_id: uuid.UUID,
    vector_store: VectorStore,
) -> int:
    """Remove all vectors for a user's document, raising VectorStoreError on failure."""
    deleted_count = vector_store.delete_document_vectors(
        document_id=document_id,
        user_id=user_id,
    )
    remaining_ids = vector_store.get_document_vector_ids(
        document_id=document_id,
        user_id=user_id,
    )
    if remaining_ids:
        raise VectorStoreError(
            f"Vector cleanup verification failed; {len(remaining_ids)} vectors still remain."
        )
    return deleted_count
