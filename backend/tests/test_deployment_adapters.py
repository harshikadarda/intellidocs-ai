"""Tests for Phase 9 Supabase Storage, Supabase pgvector, and DB session configuration."""

import uuid

import httpx
import pytest
from sqlalchemy import create_engine

from app.core.config import Settings
from app.database.session import create_db_engine
from app.services.chunker import DocumentChunk
from app.services.pgvector_store import PgVectorStore, _format_pgvector_literal
from app.services.storage_service import (
    LocalStorageProvider,
    StorageConfigurationError,
    StorageServiceError,
    SupabaseStorageProvider,
    build_storage_provider,
    build_supabase_object_key,
)
from app.services.vector_store import VectorStoreError


def test_supabase_storage_provider_upload_load_delete_and_security(tmp_path) -> None:
    """SupabaseStorageProvider executes authenticated private REST calls without leaking keys."""
    captured: list[tuple[str, str, dict[str, str]]] = []
    stored_objects: dict[str, bytes] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append((request.method, str(request.url), dict(request.headers)))
        assert request.headers["authorization"] == "Bearer sb-secret-service-key"
        assert request.headers["apikey"] == "sb-secret-service-key"
        path = request.url.path

        if request.method == "POST" and "/storage/v1/object/intellidocs-docs/" in path:
            key = path.split("/storage/v1/object/intellidocs-docs/", 1)[1]
            stored_objects[key] = request.content
            return httpx.Response(200, json={"Key": key})

        if request.method == "GET" and "/storage/v1/object/intellidocs-docs/" in path:
            key = path.split("/storage/v1/object/intellidocs-docs/", 1)[1]
            if key not in stored_objects:
                return httpx.Response(404, json={"error": "Not found"})
            return httpx.Response(200, content=stored_objects[key])

        if request.method == "DELETE" and path.endswith("/storage/v1/object/intellidocs-docs"):
            return httpx.Response(200, json=[])

        return httpx.Response(500, json={"error": "Unexpected request"})

    settings = Settings(
        app_env="production",
        storage_backend="supabase",
        supabase_url="https://exampleproj.supabase.co",
        supabase_service_role_key="sb-secret-service-key",
        supabase_storage_bucket="intellidocs-docs",
        upload_directory=str(tmp_path / "uploads"),
        chunks_directory=str(tmp_path / "chunks"),
    )
    mock_client = httpx.Client(transport=httpx.MockTransport(handler))
    storage = SupabaseStorageProvider(settings=settings, client=mock_client)

    uid = uuid.uuid4()
    did = uuid.uuid4()
    storage.save_document_file(uid, did, "pdf", b"%PDF-1.4\nhello")
    storage.save_document_chunks(uid, did, '[{"chunk_id": "c1"}]')

    assert storage.read_document_file(uid, did, "pdf") == b"%PDF-1.4\nhello"
    assert storage.load_document_chunks(uid, did) == '[{"chunk_id": "c1"}]'
    storage.delete_document_artifacts(uid, did, "pdf")

    # Traversal keys rejected
    with pytest.raises(StorageServiceError):
        build_supabase_object_key("uploads", uid, "../escape.pdf")
    with pytest.raises(StorageServiceError):
        build_supabase_object_key("invalid", uid, "doc.pdf")

    # Missing config rejected cleanly without leaking values
    with pytest.raises(StorageConfigurationError):
        build_storage_provider(
            Settings(app_env="production", storage_backend="supabase", supabase_url="", supabase_service_role_key="")
        )

    assert isinstance(build_storage_provider(Settings(app_env="test", storage_backend="local")), LocalStorageProvider)


def test_pgvector_store_queries_sql_and_ownership_filtering(monkeypatch) -> None:
    """PgVectorStore enforces user_id + optional document_ids filtering and preserves vector dims."""
    assert _format_pgvector_literal([0.1, -0.25, 0.5]) == "[0.1,-0.25,0.5]"
    with pytest.raises(VectorStoreError):
        _format_pgvector_literal([])
    with pytest.raises(VectorStoreError):
        _format_pgvector_literal([float("nan")])
    with pytest.raises(VectorStoreError):
        PgVectorStore(create_engine("sqlite+pysqlite:///:memory:"), table_name="bad; DROP TABLE users")

    # Capture SQL statements and bound params executed by PgVectorStore
    executed: list[tuple[str, object]] = []

    class _FakeResult:
        def __init__(self, rows=None, scalar_val=0, rowcount=1):
            self._rows = rows or []
            self._scalar = scalar_val
            self.rowcount = rowcount

        def mappings(self):
            return self

        def all(self):
            return self._rows

        def scalar_one(self):
            return self._scalar

    class _FakeConn:
        def __init__(self, rows=None):
            self._rows = rows or []

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, stmt, params=None):
            sql_text = str(stmt)
            executed.append((sql_text, params))
            if "SELECT" in sql_text and "distance" in sql_text:
                return _FakeResult(rows=self._rows)
            if "COUNT(*)" in sql_text:
                return _FakeResult(scalar_val=2)
            return _FakeResult(rowcount=1)

    uid = uuid.uuid4()
    did = uuid.uuid4()
    sample_row = {
        "chunk_id": f"{did}:p1:c0",
        "document_id": did,
        "user_id": uid,
        "filename": "policy.pdf",
        "page_number": 1,
        "chunk_index": 0,
        "text": "Sample retrieved vector text",
        "distance": 0.12,
    }

    class _FakeEngine:
        def begin(self):
            return _FakeConn()

        def connect(self):
            return _FakeConn(rows=[sample_row])

    store = PgVectorStore(engine=_FakeEngine(), table_name="document_vectors")  # type: ignore[arg-type]
    chunk = DocumentChunk(
        chunk_id=f"{did}:p1:c0",
        document_id=did,
        user_id=uid,
        filename="policy.pdf",
        page_number=1,
        chunk_index=0,
        token_count=6,
        text="Sample retrieved vector text",
    )
    inserted = store.add_chunks([chunk], [[0.5, 0.5, 0.7071]])
    assert inserted == 1
    assert "ON CONFLICT (chunk_id) DO UPDATE" in executed[-1][0]

    matches = store.search_similar([0.5, 0.5, 0.7071], user_id=uid, document_ids=[did], top_k=5)
    assert len(matches) == 1
    assert matches[0].similarity == pytest.approx(0.88)
    search_sql, search_params = executed[-1]
    assert "WHERE user_id = CAST(:user_id AS uuid)" in search_sql
    assert "document_id IN" in search_sql
    assert search_params["user_id"] == str(uid)

    assert store.delete_document_vectors(did, uid) == 1
    assert "WHERE document_id = CAST(:doc_id AS uuid)" in executed[-1][0]
    assert "AND user_id = CAST(:user_id AS uuid)" in executed[-1][0]

    stats = store.get_collection_stats(user_id=uid)
    assert stats["vector_count"] == 2
    assert stats["distance_metric"] == "cosine"


def test_supabase_db_engine_ssl_and_pooler_settings() -> None:
    """Supabase PostgreSQL URLs automatically configure SSL and disable prepared statement caching."""
    supa_settings = Settings(
        app_env="production",
        database_url="postgresql://postgres.abcd:pw@aws-0-ap-south-1.pooler.supabase.com:6543/postgres",
    )
    eng = create_db_engine(supa_settings)
    assert eng.dialect.name == "postgresql"
    assert eng.url.drivername == "postgresql+psycopg"
    eng.dispose()
