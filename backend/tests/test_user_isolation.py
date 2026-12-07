"""Security tests enforcing strict cross-user vector and document isolation."""

from pathlib import Path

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
from app.services.vector_store import ChromaVectorStore


class _SharedTopicEmbeddingService:
    def embed_text(self, text: str) -> list[float]:
        return [1.0, 0.0, 0.0]

    def embed_query(self, query: str) -> list[float]:
        return [1.0, 0.0, 0.0]

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0, 0.0] for _ in texts]


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    settings = Settings(
        app_env="test",
        database_url="postgresql://postgres:password@localhost:5432/intellidocs_test",
        jwt_secret_key="test-only-jwt-secret-key-at-least-32-bytes",
        upload_directory=str(tmp_path / "uploads"),
        chunks_directory=str(tmp_path / "chunks"),
        chroma_persist_directory=str(tmp_path / "chroma"),
        chroma_collection_name="test_isolation_chunks",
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
    app.dependency_overrides[get_embedding_service] = lambda: _SharedTopicEmbeddingService()

    try:
        yield TestClient(app)
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def _register_login(client: TestClient, name: str, email: str) -> dict[str, str]:
    client.post(
        "/api/auth/register",
        json={"name": name, "email": email, "password": "StrongPassword123!"},
    )
    tok = client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPassword123!"},
    ).json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}


def test_cross_user_vector_isolation_and_auth_enforcement(client: TestClient) -> None:
    """User A cannot search, select, stats-inspect, or delete User B's vectors."""
    # Unauthenticated calls must be rejected
    assert client.post("/api/retrieval/search", json={"query": "secret"}).status_code == 401
    assert client.get("/api/retrieval/stats").status_code == 401

    alice = _register_login(client, "Alice", "alice_iso@example.com")
    bob = _register_login(client, "Bob", "bob_iso@example.com")

    bob_doc = client.post(
        "/api/documents/upload",
        headers=bob,
        files={"file": ("BobSecret.txt", b"Bob confidential salary details.", "text/plain")},
    )
    assert bob_doc.status_code == 201
    bob_doc_id = bob_doc.json()["id"]

    # Alice searches globally -> gets 0 results even though embeddings are identical
    alice_search = client.post(
        "/api/retrieval/search",
        headers=alice,
        json={"query": "confidential salary", "top_k": 5},
    )
    assert alice_search.status_code == 200
    assert alice_search.json()["total_results"] == 0

    # Alice explicitly tries to select Bob's document_id -> 404
    alice_targeted = client.post(
        "/api/retrieval/search",
        headers=alice,
        json={"query": "salary", "document_ids": [bob_doc_id]},
    )
    assert alice_targeted.status_code == 404

    # Alice tries to delete Bob's document -> 404
    assert client.delete(f"/api/documents/{bob_doc_id}", headers=alice).status_code == 404

    # Alice's stats show 0 chunks/docs; Bob's stats show 1 chunk/doc and Bob can retrieve
    assert client.get("/api/retrieval/stats", headers=alice).json()["user_chunk_count"] == 0
    assert client.get("/api/retrieval/stats", headers=bob).json()["user_chunk_count"] == 1

    bob_search = client.post(
        "/api/retrieval/search",
        headers=bob,
        json={"query": "salary", "top_k": 5},
    )
    assert bob_search.json()["total_results"] == 1
    assert bob_search.json()["results"][0]["filename"] == "BobSecret.txt"
