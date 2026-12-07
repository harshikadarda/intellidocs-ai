"""Tests for semantic retrieval service and /api/retrieval endpoints."""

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
from app.services.embedding_service import (
    EmbeddingConfigurationError,
    EmbeddingServiceError,
)
from app.services.vector_store import ChromaVectorStore


class _TopicMockEmbeddingService:
    """Deterministic topic-aligned 3D embeddings for retrieval testing."""

    def embed_text(self, text: str) -> list[float]:
        return self.embed_texts([text])[0]

    def embed_query(self, query: str) -> list[float]:
        return self.embed_text(query)

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            t = text.lower()
            vectors.append(
                [
                    1.0 if ("leave" in t or "vacation" in t) else 0.05,
                    1.0 if ("security" in t or "password" in t) else 0.05,
                    1.0 if ("onboarding" in t or "laptop" in t) else 0.05,
                ]
            )
        return vectors


@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    return Settings(
        app_env="test",
        database_url="postgresql://postgres:password@localhost:5432/intellidocs_test",
        jwt_secret_key="test-only-jwt-secret-key-at-least-32-bytes",
        upload_directory=str(tmp_path / "uploads"),
        chunks_directory=str(tmp_path / "chunks"),
        chroma_persist_directory=str(tmp_path / "chroma"),
        chroma_collection_name="test_retrieval_chunks",
        default_top_k=5,
        similarity_threshold=None,
    )


@pytest.fixture()
def db_session() -> Session:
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
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture()
def app_with_store(db_session: Session, test_settings: Settings):
    app = create_app(test_settings)
    vector_store = ChromaVectorStore.from_settings(test_settings)
    embedding_service = _TopicMockEmbeddingService()

    def override_db():
        yield db_session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_vector_store] = lambda: vector_store
    app.dependency_overrides[get_embedding_service] = lambda: embedding_service
    return app, vector_store


def _auth_headers(client: TestClient, email: str) -> dict[str, str]:
    client.post(
        "/api/auth/register",
        json={"name": "Tester", "email": email, "password": "StrongPassword123!"},
    )
    tok = client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPassword123!"},
    ).json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}


def test_retrieval_search_top_k_document_filter_and_threshold(app_with_store) -> None:
    """Verify query embedding, top_k, document filtering, similarity threshold, and stats."""
    app, _store = app_with_store
    client = TestClient(app)
    headers = _auth_headers(client, "searcher@example.com")

    # Empty collection returns empty results cleanly
    empty_res = client.post(
        "/api/retrieval/search",
        headers=headers,
        json={"query": "annual leave", "top_k": 5},
    )
    assert empty_res.status_code == 200
    assert empty_res.json() == {
        "results": [],
        "total_results": 0,
        "distance_metric": "cosine",
    }

    up1 = client.post(
        "/api/documents/upload",
        headers=headers,
        files={
            "file": (
                "HR_Policy.txt",
                b"Employees receive 20 days of annual leave each year.",
                "text/plain",
            )
        },
    )
    assert up1.status_code == 201
    doc1_id = up1.json()["id"]

    up2 = client.post(
        "/api/documents/upload",
        headers=headers,
        files={
            "file": (
                "Security.txt",
                b"Password rotation and security policy guidelines.",
                "text/plain",
            )
        },
    )
    assert up2.status_code == 201
    doc2_id = up2.json()["id"]

    # Search without document filter ranks HR_Policy first for "annual leave"
    search_all = client.post(
        "/api/retrieval/search",
        headers=headers,
        json={"query": "annual leave", "top_k": 1},
    )
    assert search_all.status_code == 200
    body = search_all.json()
    assert body["total_results"] == 1
    assert body["results"][0]["document_id"] == doc1_id
    assert body["results"][0]["filename"] == "HR_Policy.txt"
    assert body["results"][0]["page_number"] == 1
    assert "annual leave" in body["results"][0]["text"].lower()

    # Filter specifically to Security.txt
    search_doc2 = client.post(
        "/api/retrieval/search",
        headers=headers,
        json={"query": "annual leave", "document_ids": [doc2_id], "top_k": 5},
    )
    assert search_doc2.status_code == 200
    assert search_doc2.json()["total_results"] == 1
    assert search_doc2.json()["results"][0]["document_id"] == doc2_id

    # High similarity threshold excludes unrelated Security.txt chunk for "annual leave"
    threshold_res = client.post(
        "/api/retrieval/search",
        headers=headers,
        json={"query": "annual leave", "top_k": 5, "similarity_threshold": 0.9},
    )
    assert threshold_res.status_code == 200
    assert threshold_res.json()["total_results"] == 1
    assert threshold_res.json()["results"][0]["document_id"] == doc1_id

    # User-scoped stats
    stats = client.get("/api/retrieval/stats", headers=headers)
    assert stats.status_code == 200
    assert stats.json()["user_document_count"] == 2
    assert stats.json()["user_chunk_count"] == 2


def test_retrieval_invalid_document_and_embedding_errors(app_with_store) -> None:
    """Nonexistent document_id returns 404; embedding config/API failures return 503/502."""
    app, _store = app_with_store
    client = TestClient(app)
    headers = _auth_headers(client, "errors@example.com")

    missing_doc_res = client.post(
        "/api/retrieval/search",
        headers=headers,
        json={"query": "policy", "document_ids": [str(uuid.uuid4())]},
    )
    assert missing_doc_res.status_code == 404

    class _MissingKeySvc:
        def embed_text(self, text: str):
            raise EmbeddingConfigurationError("Missing key")

        def embed_texts(self, texts):
            raise EmbeddingConfigurationError("Missing key")

        def embed_query(self, query: str):
            raise EmbeddingConfigurationError("Missing key")

    app.dependency_overrides[get_embedding_service] = lambda: _MissingKeySvc()
    assert (
        client.post(
            "/api/retrieval/search",
            headers=headers,
            json={"query": "policy"},
        ).status_code
        == 503
    )

    class _UpstreamFailSvc:
        def embed_text(self, text: str):
            raise EmbeddingServiceError("API error")

        def embed_texts(self, texts):
            raise EmbeddingServiceError("API error")

        def embed_query(self, query: str):
            raise EmbeddingServiceError("API error")

    app.dependency_overrides[get_embedding_service] = lambda: _UpstreamFailSvc()
    assert (
        client.post(
            "/api/retrieval/search",
            headers=headers,
            json={"query": "policy"},
        ).status_code
        == 502
    )
