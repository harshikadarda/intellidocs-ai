"""Persistent ChromaDB vector store abstraction and implementation.

Distance metric convention:
- The ChromaDB collection is configured with ``hnsw:space = "cosine"``.
- ChromaDB returns cosine distance = ``1.0 - cosine_similarity`` (range [0.0, 2.0]).
- Lower distance indicates higher semantic similarity (0.0 = identical vectors).
- This module exposes both raw ``distance`` and derived ``similarity = 1.0 - distance``.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
import logging
from pathlib import Path
import sys
import types
from typing import Any, List, Optional, Sequence
import uuid

from app.core.config import ROOT_DIR, Settings
from app.services.chunker import DocumentChunk

logger = logging.getLogger(__name__)


def _import_chromadb():
    """Import ChromaDB safely on Windows systems where unused OTLP cygrpc is blocked."""
    try:
        import grpc  # noqa: F401
    except (ImportError, OSError):
        otlp_mod = "opentelemetry.exporter.otlp.proto.grpc.trace_exporter"
        if otlp_mod not in sys.modules:
            stub = types.ModuleType(otlp_mod)

            class _NoOpOTLPSpanExporter:
                def __init__(self, *_args: Any, **_kwargs: Any) -> None:
                    pass

            stub.OTLPSpanExporter = _NoOpOTLPSpanExporter  # type: ignore[attr-defined]
            sys.modules[otlp_mod] = stub

    import chromadb
    from chromadb.config import Settings as ChromaSettings

    return chromadb, ChromaSettings


class VectorStoreError(RuntimeError):
    """Raised when a vector storage operation fails."""


@dataclass(frozen=True)
class VectorSearchMatch:
    """Single semantic search match returned by the vector store."""

    chunk_id: str
    document_id: uuid.UUID
    user_id: uuid.UUID
    filename: str
    page_number: int
    chunk_index: int
    text: str
    distance: float
    similarity: float


class VectorStore(ABC):
    """Storage abstraction enabling future pgvector or external vector DB backends."""

    distance_metric: str = "cosine"

    @abstractmethod
    def add_chunks(
        self,
        chunks: Sequence[DocumentChunk],
        embeddings: Sequence[Sequence[float]],
    ) -> int:
        """Persist document chunks with embeddings and traceability metadata."""

    @abstractmethod
    def search_similar(
        self,
        query_embedding: Sequence[float],
        user_id: uuid.UUID,
        document_ids: Optional[Sequence[uuid.UUID]] = None,
        top_k: int = 5,
    ) -> List[VectorSearchMatch]:
        """Search vectors strictly filtered by user ownership."""

    @abstractmethod
    def get_document_vector_ids(
        self,
        document_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> List[str]:
        """Return all stored vector IDs owned by user_id for document_id."""

    @abstractmethod
    def delete_document_vectors(
        self,
        document_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> int:
        """Delete only vectors matching both document_id and user_id."""

    @abstractmethod
    def delete_user_vectors(self, user_id: uuid.UUID) -> int:
        """Delete all vectors belonging to user_id."""

    @abstractmethod
    def get_collection_stats(
        self,
        user_id: Optional[uuid.UUID] = None,
    ) -> dict[str, Any]:
        """Return safe collection statistics scoped to user_id when provided."""


def _resolve_persist_dir(configured_dir: str) -> Path:
    path = Path(configured_dir)
    if path.is_absolute():
        return path.resolve()
    return (ROOT_DIR / path).resolve()


class ChromaVectorStore(VectorStore):
    """Persistent local ChromaDB vector store backed by cosine HNSW indexing."""

    distance_metric = "cosine"

    def __init__(
        self,
        persist_directory: Path | str,
        collection_name: str = "intellidocs_chunks",
    ) -> None:
        chromadb, ChromaSettings = _import_chromadb()

        self._persist_directory = _resolve_persist_dir(str(persist_directory))
        self._persist_directory.mkdir(parents=True, exist_ok=True)
        self._collection_name = collection_name

        try:
            self._client = chromadb.PersistentClient(
                path=str(self._persist_directory),
                settings=ChromaSettings(anonymized_telemetry=False),
            )
            self._collection = self._client.get_or_create_collection(
                name=self._collection_name,
                metadata={"hnsw:space": "cosine"},
            )
        except Exception as exc:
            logger.error(
                "Failed to initialize ChromaDB collection '%s': %s",
                self._collection_name,
                type(exc).__name__,
            )
            raise VectorStoreError(
                f"Failed to initialize ChromaDB storage: {exc}"
            ) from exc

    @classmethod
    def from_settings(cls, settings: Settings) -> "ChromaVectorStore":
        """Construct a ChromaVectorStore from application Settings."""
        return cls(
            persist_directory=settings.chroma_persist_directory,
            collection_name=settings.chroma_collection_name,
        )

    @staticmethod
    def _validate_chunk_metadata(chunk: DocumentChunk) -> dict[str, Any]:
        if not chunk.chunk_id or not chunk.text.strip():
            raise VectorStoreError("Chunk must have non-empty chunk_id and text.")
        if not chunk.filename.strip():
            raise VectorStoreError("Chunk metadata must include filename.")
        if chunk.page_number < 1:
            raise VectorStoreError("Chunk metadata page_number must be >= 1.")
        if chunk.chunk_index < 0:
            raise VectorStoreError("Chunk metadata chunk_index must be >= 0.")

        return {
            "chunk_id": str(chunk.chunk_id),
            "document_id": str(chunk.document_id),
            "user_id": str(chunk.user_id),
            "filename": str(chunk.filename),
            "page_number": int(chunk.page_number),
            "chunk_index": int(chunk.chunk_index),
        }

    def add_chunks(
        self,
        chunks: Sequence[DocumentChunk],
        embeddings: Sequence[Sequence[float]],
    ) -> int:
        if len(chunks) == 0:
            raise VectorStoreError("Cannot insert zero chunks into vector store.")
        if len(chunks) != len(embeddings):
            raise VectorStoreError(
                f"Chunk count ({len(chunks)}) does not match embedding count ({len(embeddings)})."
            )

        ids: List[str] = []
        documents: List[str] = []
        metadatas: List[dict[str, Any]] = []
        vectors: List[List[float]] = []

        seen_ids: set[str] = set()
        for chunk, embedding in zip(chunks, embeddings):
            if chunk.chunk_id in seen_ids:
                raise VectorStoreError(f"Duplicate chunk_id '{chunk.chunk_id}' in batch.")
            seen_ids.add(chunk.chunk_id)

            metadata = self._validate_chunk_metadata(chunk)
            vec = [float(x) for x in embedding]
            if not vec:
                raise VectorStoreError("Cannot insert empty embedding vector.")

            ids.append(chunk.chunk_id)
            documents.append(chunk.text)
            metadatas.append(metadata)
            vectors.append(vec)

        try:
            # Upsert guarantees duplicate-safe idempotent insertion by stable chunk_id
            self._collection.upsert(
                ids=ids,
                embeddings=vectors,
                documents=documents,
                metadatas=metadatas,
            )
            logger.info(
                "Vector insertion succeeded: collection=%s count=%d document_id=%s",
                self._collection_name,
                len(ids),
                metadatas[0]["document_id"],
            )
            return len(ids)
        except Exception as exc:
            logger.error(
                "Vector insertion failed: collection=%s error=%s",
                self._collection_name,
                type(exc).__name__,
            )
            raise VectorStoreError(f"Failed to insert vectors into ChromaDB: {exc}") from exc

    def search_similar(
        self,
        query_embedding: Sequence[float],
        user_id: uuid.UUID,
        document_ids: Optional[Sequence[uuid.UUID]] = None,
        top_k: int = 5,
    ) -> List[VectorSearchMatch]:
        if top_k < 1:
            raise VectorStoreError("top_k must be at least 1.")
        if not query_embedding:
            raise VectorStoreError("query_embedding cannot be empty.")

        total_count = self._collection.count()
        if total_count == 0:
            return []

        where_filter: dict[str, Any]
        if document_ids:
            doc_id_strs = [str(doc_id) for doc_id in document_ids]
            where_filter = {
                "$and": [
                    {"user_id": str(user_id)},
                    {"document_id": {"$in": doc_id_strs}},
                ]
            }
        else:
            where_filter = {"user_id": str(user_id)}

        # Count matching records first to avoid Chroma HNSW n_results > filtered count issues
        try:
            matching_records = self._collection.get(
                where=where_filter,
                include=[],
            )
            matching_count = len(matching_records.get("ids") or [])
            if matching_count == 0:
                return []

            n_results = min(top_k, matching_count)
            raw = self._collection.query(
                query_embeddings=[[float(x) for x in query_embedding]],
                n_results=n_results,
                where=where_filter,
                include=["documents", "metadatas", "distances"],
            )
        except Exception as exc:
            logger.error(
                "Vector similarity search failed: user_id=%s error=%s",
                user_id,
                type(exc).__name__,
            )
            raise VectorStoreError(f"Vector similarity search failed: {exc}") from exc

        ids_list = (raw.get("ids") or [[]])[0]
        docs_list = (raw.get("documents") or [[]])[0]
        metas_list = (raw.get("metadatas") or [[]])[0]
        dists_list = (raw.get("distances") or [[]])[0]

        matches: List[VectorSearchMatch] = []
        for chunk_id, text, meta, distance in zip(
            ids_list, docs_list, metas_list, dists_list
        ):
            if not meta or meta.get("user_id") != str(user_id):
                # Defense-in-depth ownership verification
                continue
            dist_val = float(distance)
            similarity_val = 1.0 - dist_val
            matches.append(
                VectorSearchMatch(
                    chunk_id=str(meta.get("chunk_id", chunk_id)),
                    document_id=uuid.UUID(str(meta["document_id"])),
                    user_id=uuid.UUID(str(meta["user_id"])),
                    filename=str(meta["filename"]),
                    page_number=int(meta["page_number"]),
                    chunk_index=int(meta["chunk_index"]),
                    text=str(text),
                    distance=dist_val,
                    similarity=similarity_val,
                )
            )

        matches.sort(key=lambda item: item.distance)
        return matches

    def get_document_vector_ids(
        self,
        document_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> List[str]:
        try:
            result = self._collection.get(
                where={
                    "$and": [
                        {"document_id": str(document_id)},
                        {"user_id": str(user_id)},
                    ]
                },
                include=[],
            )
            return list(result.get("ids") or [])
        except Exception as exc:
            raise VectorStoreError(
                f"Failed to query vector IDs for document {document_id}: {exc}"
            ) from exc

    def delete_document_vectors(
        self,
        document_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> int:
        try:
            ids = self.get_document_vector_ids(document_id=document_id, user_id=user_id)
            if not ids:
                logger.info(
                    "No vectors found to delete for document_id=%s user_id=%s",
                    document_id,
                    user_id,
                )
                return 0

            self._collection.delete(ids=ids)
            logger.info(
                "Deleted %d vectors for document_id=%s user_id=%s",
                len(ids),
                document_id,
                user_id,
            )
            return len(ids)
        except VectorStoreError:
            raise
        except Exception as exc:
            logger.error(
                "Failed deleting document vectors: document_id=%s user_id=%s error=%s",
                document_id,
                user_id,
                type(exc).__name__,
            )
            raise VectorStoreError(
                f"Failed to delete vectors for document {document_id}: {exc}"
            ) from exc

    def delete_user_vectors(self, user_id: uuid.UUID) -> int:
        try:
            result = self._collection.get(
                where={"user_id": str(user_id)},
                include=[],
            )
            ids = list(result.get("ids") or [])
            if not ids:
                return 0
            self._collection.delete(ids=ids)
            logger.info("Deleted %d vectors for user_id=%s", len(ids), user_id)
            return len(ids)
        except Exception as exc:
            logger.error(
                "Failed deleting user vectors: user_id=%s error=%s",
                user_id,
                type(exc).__name__,
            )
            raise VectorStoreError(
                f"Failed to delete vectors for user {user_id}: {exc}"
            ) from exc

    def get_collection_stats(
        self,
        user_id: Optional[uuid.UUID] = None,
    ) -> dict[str, Any]:
        try:
            if user_id is None:
                return {
                    "collection_name": self._collection_name,
                    "distance_metric": self.distance_metric,
                    "total_chunks": self._collection.count(),
                }

            user_records = self._collection.get(
                where={"user_id": str(user_id)},
                include=["metadatas"],
            )
            metadatas = user_records.get("metadatas") or []
            doc_ids = {
                str(meta["document_id"])
                for meta in metadatas
                if meta and "document_id" in meta
            }
            return {
                "collection_name": self._collection_name,
                "distance_metric": self.distance_metric,
                "user_chunk_count": len(user_records.get("ids") or []),
                "user_document_count": len(doc_ids),
            }
        except Exception as exc:
            raise VectorStoreError(f"Failed to read vector collection stats: {exc}") from exc
