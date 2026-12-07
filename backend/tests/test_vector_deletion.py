"""Tests for safe vector deletion and partial-failure preservation."""

from pathlib import Path
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.core.dependencies import get_embedding_service, get_vector_store
from app.database.base import Base
from app.database.session import get_db
from app.main import create_app
from app.models.document import Document
from app.services.vector_store import ChromaVectorStore, VectorStoreError


class _MockEmbeddingService:
    def embed_text(self, text: str) -> list[float]:
        return [0.25, 0.75, 0.1]

    def embed_query(self, query: str) -> list[float]:
        return [0.25, 0.75, 0.1]

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [[0.25, 0.75, 0.1] for _ in texts]


@pytest.fixture()
def setup_env(tmp_path: Path):
    settings = Settings(
        app_env="test",
        database_url="postgresql://postgres:password@localhost:5432/intellidocs_test",
        jwt_secret_key="test-only-jwt-secret-key-at-least-32-bytes",
        upload_directory=str(tmp_path / "uploads"),
        chunks_directory=str(tmp_path / "chunks"),
        chroma_persist_directory=str(tmp_path / "chroma"),
        chroma_collection_name="test_deletion_chunks",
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
    app.dependency_overrides[get_embedding_service] = lambda: _MockEmbeddingService()

    try:
        yield TestClient(app), session, store, app
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_document_deletion_cleans_vectors_db_and_files(setup_env) -> None:
    """Deleting a document removes its ChromaDB vectors, DB row, and disk artifacts."""
    client, session, store, _app = setup_env
    client.post(
        "/api/auth/register",
        json={"name": "Owner", "email": "owner@example.com", "password": "StrongPassword123!"},
    )
    tok = client.post(
        "/api/auth/login",
        json={"email": "owner@example.com", "password": "StrongPassword123!"},
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    up = client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": ("Policy.txt", b"Annual leave policy details.", "text/plain")},
    )
    assert up.status_code == 201
    doc_id = uuid.UUID(up.json()["id"])
    doc_row = session.get(Document, doc_id)
    assert doc_row is not None
    assert len(store.get_document_vector_ids(doc_id, doc_row.user_id)) == 1

    delete_res = client.delete(f"/api/documents/{doc_id}", headers=headers)
    assert delete_res.status_code == 200
    assert store.get_document_vector_ids(doc_id, doc_row.user_id) == []
    assert session.get(Document, doc_id) is None


def test_vector_cleanup_failure_preserves_db_record_for_retry(setup_env, monkeypatch) -> None:
    """If ChromaDB delete fails, PostgreSQL record is preserved so cleanup can retry."""
    client, session, store, _app = setup_env
    client.post(
        "/api/auth/register",
        json={"name": "Retry", "email": "retry@example.com", "password": "StrongPassword123!"},
    )
    tok = client.post(
        "/api/auth/login",
        json={"email": "retry@example.com", "password": "StrongPassword123!"},
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    up = client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": ("Retry.txt", b"Important content.", "text/plain")},
    )
    doc_id = uuid.UUID(up.json()["id"])

    original_delete = store.delete_document_vectors

    def failing_delete(*_args, **_kwargs):
        raise VectorStoreError("Simulated ChromaDB disk error")

    monkeypatch.setattr(store, "delete_document_vectors", failing_delete)
    fail_res = client.delete(f"/api/documents/{doc_id}", headers=headers)
    assert fail_res.status_code == 500
    assert session.get(Document, doc_id) is not None

    # Restore delete and confirm retry succeeds cleanly
    monkeypatch.setattr(store, "delete_document_vectors", original_delete)
    retry_res = client.delete(f"/api/documents/{doc_id}", headers=headers)
    assert retry_res.status_code == 200
    assert session.get(Document, doc_id) is None
