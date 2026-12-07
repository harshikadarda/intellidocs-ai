"""Integration tests connecting Phase 3 chunking to Phase 4 embedding & ChromaDB sync."""

from pathlib import Path
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.core.dependencies import get_embedding_service, get_vector_store
from app.database.base import Base
from app.database.session import get_db
from app.main import create_app
from app.models.document import Document
from app.services.chunker import DocumentChunk
from app.services.embedding_service import OpenAIEmbeddingService
from app.services.vector_store import ChromaVectorStore
from app.services.vector_sync_service import index_document_chunks
from tests.test_documents import build_valid_pdf


class _MockBatchEmbeddingService:
    def embed_text(self, text: str) -> list[float]:
        return self.embed_texts([text])[0]

    def embed_query(self, query: str) -> list[float]:
        return self.embed_text(query)

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [
            [
                1.0 if "page one" in t.lower() else 0.1,
                1.0 if "page two" in t.lower() else 0.1,
                0.5,
            ]
            for t in texts
        ]


@pytest.fixture()
def test_env(tmp_path: Path):
    settings = Settings(
        app_env="test",
        database_url="postgresql://postgres:password@localhost:5432/intellidocs_test",
        jwt_secret_key="test-only-jwt-secret-key-at-least-32-bytes",
        upload_directory=str(tmp_path / "uploads"),
        chunks_directory=str(tmp_path / "chunks"),
        chroma_persist_directory=str(tmp_path / "chroma"),
        chroma_collection_name="test_sync_chunks",
        openai_api_key="",
    )
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def enable_fk(dbapi_conn, _rec) -> None:
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = SessionLocal()
    store = ChromaVectorStore.from_settings(settings)
    app = create_app(settings)
    app.dependency_overrides[get_db] = lambda: (yield session)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_vector_store] = lambda: store

    try:
        yield app, session, store, settings
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def _auth_headers(client: TestClient, email: str) -> dict[str, str]:
    client.post(
        "/api/auth/register",
        json={"name": "Sync User", "email": email, "password": "StrongPassword123!"},
    )
    tok = client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPassword123!"},
    ).json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}


def test_multipage_pdf_chunks_indexed_with_accurate_metadata(test_env) -> None:
    """Phase 3 multi-page PDF upload embeds chunks and stores metadata in ChromaDB."""
    app, _session, store, _settings = test_env
    app.dependency_overrides[get_embedding_service] = lambda: _MockBatchEmbeddingService()
    client = TestClient(app)
    headers = _auth_headers(client, "pdfsync@example.com")

    pdf_bytes = build_valid_pdf(
        [
            "Page one describes employee annual leave.",
            "Page two covers remote work reimbursement.",
        ]
    )
    up = client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": ("Handbook.pdf", pdf_bytes, "application/pdf")},
    )
    assert up.status_code == 201
    doc_data = up.json()
    assert doc_data["status"] == "completed"
    assert doc_data["chunk_count"] == 2

    search = client.post(
        "/api/retrieval/search",
        headers=headers,
        json={"query": "page two reimbursement", "top_k": 2},
    )
    assert search.status_code == 200
    results = search.json()["results"]
    assert len(results) == 2
    assert results[0]["filename"] == "Handbook.pdf"
    assert results[0]["page_number"] == 2
    assert results[0]["chunk_index"] == 1
    assert store.get_collection_stats()["total_chunks"] == 2


def test_upload_fails_safely_when_openai_key_missing(test_env) -> None:
    """Document must not be marked completed if embedding generation is unconfigured."""
    app, session, store, settings = test_env
    app.dependency_overrides[get_embedding_service] = lambda: OpenAIEmbeddingService(settings)
    client = TestClient(app)
    headers = _auth_headers(client, "nokey@example.com")

    res = client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": ("NoKey.txt", b"Real text waiting for embedding.", "text/plain")},
    )
    assert res.status_code == 503
    doc = session.scalar(select(Document).where(Document.filename == "NoKey.txt"))
    assert doc is not None
    assert doc.status == "failed"
    assert doc.chunk_count == 0
    assert store.get_collection_stats()["total_chunks"] == 0


def test_reprocessing_avoids_duplicates_and_prunes_stale_chunks(tmp_path: Path) -> None:
    """Re-indexing updates chunks cleanly without duplicate or orphaned vectors."""
    store = ChromaVectorStore(persist_directory=tmp_path / "chroma")
    embedder = _MockBatchEmbeddingService()
    doc_id = uuid.uuid4()
    user_id = uuid.uuid4()

    v1_chunks = [
        DocumentChunk(f"{doc_id}:p1:c0", doc_id, user_id, "Doc.txt", 1, 0, 4, "Page one v1"),
        DocumentChunk(f"{doc_id}:p1:c1", doc_id, user_id, "Doc.txt", 1, 1, 4, "Page two v1"),
    ]
    assert index_document_chunks(v1_chunks, doc_id, user_id, embedder, store) == 2

    # Reprocess with fewer chunks -> stale c1 should be pruned after replacement verified
    v2_chunks = [
        DocumentChunk(f"{doc_id}:p1:c0", doc_id, user_id, "Doc.txt", 1, 0, 4, "Page one v2"),
    ]
    assert index_document_chunks(v2_chunks, doc_id, user_id, embedder, store) == 1

    remaining_ids = store.get_document_vector_ids(doc_id, user_id)
    assert remaining_ids == [f"{doc_id}:p1:c0"]
    matches = store.search_similar([1.0, 0.1, 0.5], user_id=user_id, top_k=5)
    assert len(matches) == 1
    assert matches[0].text == "Page one v2"
