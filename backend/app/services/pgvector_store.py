"""Supabase PostgreSQL pgvector implementation of the VectorStore abstraction."""

import logging
import math
import re
from typing import Any, List, Optional, Sequence
import uuid

from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.services.chunker import DocumentChunk
from app.services.vector_store import VectorSearchMatch, VectorStore, VectorStoreError

logger = logging.getLogger(__name__)

_SAFE_TABLE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _format_pgvector_literal(embedding: Sequence[float]) -> str:
    """Serialize a float sequence into pgvector literal syntax '[x,y,...]'."""
    if not embedding:
        raise VectorStoreError("Embedding vector must not be empty.")
    parts: List[str] = []
    for val in embedding:
        fval = float(val)
        if not math.isfinite(fval):
            raise VectorStoreError("Embedding contains NaN or Inf values.")
        parts.append(f"{fval:.10g}")
    return "[" + ",".join(parts) + "]"


class PgVectorStore(VectorStore):
    """Persistent Supabase PostgreSQL pgvector vector store implementing VectorStore."""

    distance_metric = "cosine"

    def __init__(
        self,
        engine: Engine,
        table_name: str = "document_vectors",
    ) -> None:
        if not _SAFE_TABLE_RE.match(table_name):
            raise VectorStoreError(f"Unsafe pgvector table name '{table_name}'.")
        self._engine = engine
        self._table = table_name

    def add_chunks(
        self,
        chunks: Sequence[DocumentChunk],
        embeddings: Sequence[Sequence[float]],
    ) -> int:
        """Upsert chunk embeddings and ownership metadata into PostgreSQL pgvector."""
        if not chunks:
            raise VectorStoreError("Cannot insert empty chunks sequence.")
        if len(chunks) != len(embeddings):
            raise VectorStoreError(
                f"Chunk count ({len(chunks)}) does not match embedding count ({len(embeddings)})."
            )

        rows = []
        for chunk, embedding in zip(chunks, embeddings):
            if not chunk.chunk_id or not chunk.text.strip():
                raise VectorStoreError("Chunk must have non-empty chunk_id and text.")
            rows.append(
                {
                    "chunk_id": str(chunk.chunk_id),
                    "document_id": str(chunk.document_id),
                    "user_id": str(chunk.user_id),
                    "filename": chunk.filename,
                    "page_number": int(chunk.page_number),
                    "chunk_index": int(chunk.chunk_index),
                    "token_count": int(chunk.token_count),
                    "text": chunk.text,
                    "embedding": _format_pgvector_literal(embedding),
                }
            )

        sql = text(
            f"""
            INSERT INTO {self._table} (
                chunk_id, document_id, user_id, filename,
                page_number, chunk_index, token_count, text, embedding
            ) VALUES (
                :chunk_id, CAST(:document_id AS uuid), CAST(:user_id AS uuid), :filename,
                :page_number, :chunk_index, :token_count, :text, CAST(:embedding AS vector)
            )
            ON CONFLICT (chunk_id) DO UPDATE SET
                document_id = EXCLUDED.document_id,
                user_id = EXCLUDED.user_id,
                filename = EXCLUDED.filename,
                page_number = EXCLUDED.page_number,
                chunk_index = EXCLUDED.chunk_index,
                token_count = EXCLUDED.token_count,
                text = EXCLUDED.text,
                embedding = EXCLUDED.embedding
            """
        )

        try:
            with self._engine.begin() as conn:
                conn.execute(sql, rows)
            return len(rows)
        except SQLAlchemyError as exc:
            logger.error("PgVectorStore upsert failed: %s", type(exc).__name__)
            raise VectorStoreError(
                f"Failed to insert vectors into pgvector: {exc}"
            ) from exc

    def search_similar(
        self,
        query_embedding: Sequence[float],
        user_id: uuid.UUID,
        document_ids: Optional[Sequence[uuid.UUID]] = None,
        top_k: int = 5,
    ) -> List[VectorSearchMatch]:
        """Run user-isolated cosine similarity search in Supabase pgvector."""
        if top_k < 1:
            raise VectorStoreError("top_k must be >= 1.")

        qvec = _format_pgvector_literal(query_embedding)
        params: dict[str, Any] = {
            "qvec": qvec,
            "user_id": str(user_id),
            "top_k": int(top_k),
        }

        doc_filter_sql = ""
        if document_ids:
            unique_docs = [str(doc_id) for doc_id in dict.fromkeys(document_ids)]
            placeholders = ", ".join(f"CAST(:doc_{idx} AS uuid)" for idx in range(len(unique_docs)))
            for idx, doc_str in enumerate(unique_docs):
                params[f"doc_{idx}"] = doc_str
            doc_filter_sql = f"AND document_id IN ({placeholders})"

        sql = text(
            f"""
            SELECT
                chunk_id,
                document_id,
                user_id,
                filename,
                page_number,
                chunk_index,
                text,
                (embedding <=> CAST(:qvec AS vector)) AS distance
            FROM {self._table}
            WHERE user_id = CAST(:user_id AS uuid)
            {doc_filter_sql}
            ORDER BY distance ASC
            LIMIT :top_k
            """
        )

        try:
            with self._engine.connect() as conn:
                rows = conn.execute(sql, params).mappings().all()
        except SQLAlchemyError as exc:
            logger.error("PgVectorStore search failed: %s", type(exc).__name__)
            raise VectorStoreError(f"pgvector similarity search failed: {exc}") from exc

        matches: List[VectorSearchMatch] = []
        for row in rows:
            dist = float(row["distance"])
            matches.append(
                VectorSearchMatch(
                    chunk_id=str(row["chunk_id"]),
                    document_id=uuid.UUID(str(row["document_id"])),
                    user_id=uuid.UUID(str(row["user_id"])),
                    filename=str(row["filename"]),
                    page_number=int(row["page_number"]),
                    chunk_index=int(row["chunk_index"]),
                    text=str(row["text"]),
                    distance=dist,
                    similarity=1.0 - dist,
                )
            )
        return matches

    def get_document_vector_ids(
        self,
        document_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> List[str]:
        """Return stored chunk_ids scoped to both document_id and user_id."""
        sql = text(
            f"""
            SELECT chunk_id
            FROM {self._table}
            WHERE document_id = CAST(:doc_id AS uuid)
              AND user_id = CAST(:user_id AS uuid)
            ORDER BY chunk_index ASC
            """
        )
        try:
            with self._engine.connect() as conn:
                rows = conn.execute(
                    sql, {"doc_id": str(document_id), "user_id": str(user_id)}
                ).all()
            return [str(r[0]) for r in rows]
        except SQLAlchemyError as exc:
            raise VectorStoreError(f"Failed to query pgvector IDs: {exc}") from exc

    def delete_document_vectors(
        self,
        document_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> int:
        """Delete only vectors matching both document_id and user_id."""
        sql = text(
            f"""
            DELETE FROM {self._table}
            WHERE document_id = CAST(:doc_id AS uuid)
              AND user_id = CAST(:user_id AS uuid)
            """
        )
        try:
            with self._engine.begin() as conn:
                result = conn.execute(
                    sql, {"doc_id": str(document_id), "user_id": str(user_id)}
                )
            return int(result.rowcount or 0)
        except SQLAlchemyError as exc:
            raise VectorStoreError(f"Failed to delete pgvector document vectors: {exc}") from exc

    def delete_user_vectors(self, user_id: uuid.UUID) -> int:
        """Delete all stored vectors owned by user_id."""
        sql = text(
            f"""
            DELETE FROM {self._table}
            WHERE user_id = CAST(:user_id AS uuid)
            """
        )
        try:
            with self._engine.begin() as conn:
                result = conn.execute(sql, {"user_id": str(user_id)})
            return int(result.rowcount or 0)
        except SQLAlchemyError as exc:
            raise VectorStoreError(f"Failed to delete pgvector user vectors: {exc}") from exc

    def get_collection_stats(
        self,
        user_id: Optional[uuid.UUID] = None,
    ) -> dict[str, Any]:
        """Return vector count scoped to user_id when provided."""
        try:
            with self._engine.connect() as conn:
                if user_id is not None:
                    count = conn.execute(
                        text(
                            f"SELECT COUNT(*) FROM {self._table} WHERE user_id = CAST(:uid AS uuid)"
                        ),
                        {"uid": str(user_id)},
                    ).scalar_one()
                else:
                    count = conn.execute(
                        text(f"SELECT COUNT(*) FROM {self._table}")
                    ).scalar_one()
        except SQLAlchemyError as exc:
            raise VectorStoreError(f"Failed to read pgvector stats: {exc}") from exc

        return {
            "collection_name": self._table,
            "distance_metric": self.distance_metric,
            "vector_count": int(count),
        }
