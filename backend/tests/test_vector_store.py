"""Tests for ChromaVectorStore initialization, persistence, search, and deletion."""

from pathlib import Path
import uuid

from app.services.chunker import DocumentChunk
from app.services.vector_store import ChromaVectorStore


def _make_chunk(
    doc_id: uuid.UUID,
    user_id: uuid.UUID,
    filename: str,
    page: int,
    idx: int,
    text: str,
) -> DocumentChunk:
    return DocumentChunk(
        chunk_id=f"{doc_id}:p{page}:c{idx}",
        document_id=doc_id,
        user_id=user_id,
        filename=filename,
        page_number=page,
        chunk_index=idx,
        token_count=len(text.split()),
        text=text,
    )


def test_collection_init_upsert_duplicate_safety_and_persistence(tmp_path: Path) -> None:
    """ChromaVectorStore persists vectors across reloads and handles duplicate upserts."""
    chroma_dir = tmp_path / "chroma_persist"
    store = ChromaVectorStore(
        persist_directory=chroma_dir,
        collection_name="intellidocs_chunks",
    )

    user_id = uuid.uuid4()
    doc_id = uuid.uuid4()
    c1 = _make_chunk(doc_id, user_id, "HR.pdf", 1, 0, "Annual leave is 20 days.")
    c2 = _make_chunk(doc_id, user_id, "HR.pdf", 2, 1, "Sick leave is 10 days.")

    inserted = store.add_chunks(
        chunks=[c1, c2],
        embeddings=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
    )
    assert inserted == 2

    # Duplicate-safe upsert with updated text must not create duplicate records
    c1_updated = _make_chunk(doc_id, user_id, "HR.pdf", 1, 0, "Annual leave is 22 days.")
    store.add_chunks(chunks=[c1_updated], embeddings=[[1.0, 0.0, 0.0]])

    # Re-open a fresh PersistentClient instance from the same directory
    reloaded = ChromaVectorStore(
        persist_directory=chroma_dir,
        collection_name="intellidocs_chunks",
    )
    stats = reloaded.get_collection_stats(user_id=user_id)
    assert stats["collection_name"] == "intellidocs_chunks"
    assert stats["distance_metric"] == "cosine"
    assert stats["user_chunk_count"] == 2
    assert stats["user_document_count"] == 1

    matches = reloaded.search_similar(
        query_embedding=[0.98, 0.02, 0.0],
        user_id=user_id,
        top_k=5,
    )
    assert len(matches) == 2
    assert matches[0].chunk_id == c1.chunk_id
    assert matches[0].text == "Annual leave is 22 days."
    assert matches[0].page_number == 1
    assert matches[0].filename == "HR.pdf"
    assert matches[0].distance < matches[1].distance
    assert matches[0].similarity > matches[1].similarity


def test_delete_document_and_user_vectors(tmp_path: Path) -> None:
    """delete_document_vectors and delete_user_vectors only remove targeted vectors."""
    store = ChromaVectorStore(persist_directory=tmp_path / "chroma")
    user_id = uuid.uuid4()
    doc_a = uuid.uuid4()
    doc_b = uuid.uuid4()

    chunks = [
        _make_chunk(doc_a, user_id, "A.pdf", 1, 0, "Doc A text"),
        _make_chunk(doc_b, user_id, "B.pdf", 1, 0, "Doc B text"),
    ]
    store.add_chunks(chunks, [[1.0, 0.0], [0.0, 1.0]])

    deleted_a = store.delete_document_vectors(document_id=doc_a, user_id=user_id)
    assert deleted_a == 1
    assert store.get_document_vector_ids(doc_a, user_id) == []
    assert len(store.get_document_vector_ids(doc_b, user_id)) == 1

    deleted_user = store.delete_user_vectors(user_id=user_id)
    assert deleted_user == 1
    assert store.get_collection_stats(user_id=user_id)["user_chunk_count"] == 0
