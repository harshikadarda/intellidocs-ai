"""Automated tests for Phase 3 document upload, extraction, chunking, and security."""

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
from app.services.chunker import chunk_pages, count_tokens
from app.services.document_extractor import PageContent
from app.services.text_cleaner import clean_extracted_text
from app.services.vector_store import ChromaVectorStore


class _DeterministicMockEmbeddingService:
    """Mock embedding provider for isolated Phase 3/4 upload tests."""

    def embed_text(self, text: str) -> list[float]:
        return self.embed_texts([text])[0]

    def embed_query(self, query: str) -> list[float]:
        return self.embed_text(query)

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            lowered = text.lower()
            vectors.append(
                [
                    1.0 if "leave" in lowered else 0.1,
                    1.0 if "coverage" in lowered or "policy" in lowered else 0.2,
                    float(max(len(text) % 7, 1)) / 10.0,
                ]
            )
        return vectors


def build_valid_pdf(page_texts: list[str]) -> bytes:
    """Build a minimal, valid PDF 1.4 byte payload with real extractable page text."""
    objects: list[bytes] = []

    # Object 1: Catalog, Object 2: Pages (kids filled after pages are known)
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(b"")  # placeholder for Pages
    # Object 3: Standard Helvetica font
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    page_obj_nums: list[int] = []
    for text in page_texts:
        page_obj_num = len(objects) + 1
        content_obj_num = page_obj_num + 1
        page_obj_nums.append(page_obj_num)

        page_dict = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_obj_num} 0 R >>"
        ).encode("ascii")
        objects.append(page_dict)

        escaped = (
            text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        )
        stream_body = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")
        stream_obj = (
            f"<< /Length {len(stream_body)} >>\nstream\n".encode("ascii")
            + stream_body
            + b"\nendstream"
        )
        objects.append(stream_obj)

    kids = " ".join(f"{num} 0 R" for num in page_obj_nums)
    objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_obj_nums)} >>".encode(
        "ascii"
    )

    buffer = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for idx, obj_bytes in enumerate(objects, start=1):
        offsets.append(len(buffer))
        buffer.extend(f"{idx} 0 obj\n".encode("ascii"))
        buffer.extend(obj_bytes)
        buffer.extend(b"\nendobj\n")

    xref_offset = len(buffer)
    buffer.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    buffer.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        buffer.extend(f"{offset:010d} 00000 n \n".encode("ascii"))

    buffer.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(buffer)


@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    """Create isolated settings using temporary upload/chunk storage directories."""
    return Settings(
        app_env="test",
        database_url="postgresql://postgres:password@localhost:5432/intellidocs_test",
        jwt_secret_key="test-only-jwt-secret-key-at-least-32-bytes",
        jwt_algorithm="HS256",
        access_token_expire_minutes=30,
        max_upload_size_mb=1,
        upload_directory=str(tmp_path / "uploads"),
        chunks_directory=str(tmp_path / "chunks"),
        chroma_persist_directory=str(tmp_path / "chroma"),
        chroma_collection_name="test_documents_chunks",
        chunk_size_tokens=500,
        chunk_overlap_tokens=100,
        openai_api_key="",
    )


@pytest.fixture()
def db_session() -> Session:
    """Create an isolated in-memory SQLite DB with foreign keys enabled."""
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture()
def client(db_session: Session, test_settings: Settings) -> TestClient:
    """Create FastAPI TestClient wired to isolated DB, temp ChromaDB, and mocked embeddings."""
    app = create_app(test_settings)
    vector_store = ChromaVectorStore.from_settings(test_settings)
    embedding_service = _DeterministicMockEmbeddingService()

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_vector_store] = lambda: vector_store
    app.dependency_overrides[get_embedding_service] = lambda: embedding_service
    return TestClient(app)


def register_and_login(
    client: TestClient,
    name: str,
    email: str,
    password: str = "StrongPass123!",
) -> dict[str, str]:
    """Helper to register a user and return Authorization headers."""
    reg = client.post(
        "/api/auth/register",
        json={"name": name, "email": email, "password": password},
    )
    assert reg.status_code == 201
    login = client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
    )
    assert login.status_code == 200
    token = login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_valid_pdf_upload_and_page_extraction(
    client: TestClient,
    test_settings: Settings,
) -> None:
    """Uploading a multi-page PDF extracts 1-based pages and preserves metadata."""
    headers = register_and_login(client, "Alice", "alice@example.com")
    pdf_bytes = build_valid_pdf(
        [
            "Page one introduces the annual leave policy of 20 paid days.",
            "Page two covers parental leave and sick leave carryover rules.",
        ]
    )

    res = client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": ("HR_Policy.pdf", pdf_bytes, "application/pdf")},
    )
    assert res.status_code == 201
    payload = res.json()
    assert payload["filename"] == "HR_Policy.pdf"
    assert payload["file_type"] == "pdf"
    assert payload["status"] == "completed"
    assert payload["chunk_count"] == 2
    assert payload["duplicate"] is False
    assert "uploads" not in res.text
    assert "chunks" not in res.text

    detail = client.get(f"/api/documents/{payload['id']}", headers=headers)
    assert detail.status_code == 200
    chunks = detail.json()["chunks"]
    assert len(chunks) == 2
    assert chunks[0]["page_number"] == 1
    assert "annual leave policy" in chunks[0]["text"]
    assert chunks[1]["page_number"] == 2
    assert "parental leave" in chunks[1]["text"]

    stored_file = (
        Path(test_settings.upload_directory)
        / detail.json()["chunks"][0]["chunk_id"].split(":")[0]
    )
    assert not stored_file.exists()  # stored under user_id/document_id.pdf


def test_valid_txt_upload_encoding_and_cleaning(client: TestClient) -> None:
    """Uploading UTF-8 and cp1252 TXT files cleans whitespace while keeping paragraphs."""
    headers = register_and_login(client, "Bob", "bob@example.com")
    txt_bytes = (
        "Section 1:   Overview\r\n\r\n\r\n"
        "Employees receive    health coverage.\t\t\r\n"
        "Section 2:   Schedule"
    ).encode("utf-8")

    res = client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": ("Handbook.txt", txt_bytes, "text/plain")},
    )
    assert res.status_code == 201
    doc_id = res.json()["id"]

    detail = client.get(f"/api/documents/{doc_id}", headers=headers)
    assert detail.status_code == 200
    text = detail.json()["chunks"][0]["text"]
    assert "Section 1: Overview\n\nEmployees receive health coverage.\nSection 2: Schedule" == text

    # Also test Windows-1252 encoded TXT file
    cp1252_bytes = "Caf\xe9 policy \u2013 updated rules.".encode("cp1252")
    res2 = client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": ("Legacy.txt", cp1252_bytes, "text/plain")},
    )
    assert res2.status_code == 201
    detail2 = client.get(f"/api/documents/{res2.json()['id']}", headers=headers)
    assert "Café policy" in detail2.json()["chunks"][0]["text"]


def test_invalid_file_types_and_fake_pdf_rejected(client: TestClient) -> None:
    """Unsupported extensions, binary TXT, and non-PDF content with .pdf extension fail."""
    headers = register_and_login(client, "Cara", "cara@example.com")

    exe_res = client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": ("malware.exe", b"MZbinary", "application/octet-stream")},
    )
    assert exe_res.status_code == 400

    fake_pdf = client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": ("fake.pdf", b"Not actually a PDF header", "application/pdf")},
    )
    assert fake_pdf.status_code == 400

    binary_txt = client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": ("binary.txt", b"hello\x00world", "text/plain")},
    )
    assert binary_txt.status_code == 400


def test_oversized_file_rejected(client: TestClient) -> None:
    """Files larger than MAX_UPLOAD_SIZE_MB (1 MB in test settings) return 413."""
    headers = register_and_login(client, "Dan", "dan@example.com")
    oversized = b"A" * (1024 * 1024 + 10)

    res = client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": ("large.txt", oversized, "text/plain")},
    )
    assert res.status_code == 413


def test_empty_and_corrupted_files_handled_gracefully(
    client: TestClient,
    db_session: Session,
) -> None:
    """0-byte files return 400; whitespace-only, scanned/empty PDFs, and corrupted PDFs fail cleanly."""
    headers = register_and_login(client, "Eve", "eve@example.com")

    zero_byte = client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": ("empty.txt", b"", "text/plain")},
    )
    assert zero_byte.status_code == 400

    whitespace_txt = client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": ("blank.txt", b"   \n\t\n  ", "text/plain")},
    )
    assert whitespace_txt.status_code == 422

    corrupted_pdf = client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": ("broken.pdf", b"%PDF-1.4\n%%%corrupted_xref_data", "application/pdf")},
    )
    assert corrupted_pdf.status_code == 422

    blank_pdf = client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": ("scanned.pdf", build_valid_pdf([""]), "application/pdf")},
    )
    assert blank_pdf.status_code == 422

    failed_docs = db_session.scalars(
        select(Document).where(Document.status == "failed")
    ).all()
    assert len(failed_docs) == 3


def test_chunk_size_overlap_and_metadata_preservation() -> None:
    """Chunker respects token size/overlap and preserves traceability metadata."""
    doc_id = uuid.uuid4()
    user_id = uuid.uuid4()
    words = [f"word{i}" for i in range(90)]
    pages = [PageContent(page_number=3, text=" ".join(words))]

    chunks = chunk_pages(
        pages=pages,
        document_id=doc_id,
        user_id=user_id,
        filename="Guide.pdf",
        chunk_size_tokens=30,
        chunk_overlap_tokens=10,
    )

    assert len(chunks) >= 3
    for idx, chunk in enumerate(chunks):
        assert chunk.document_id == doc_id
        assert chunk.user_id == user_id
        assert chunk.filename == "Guide.pdf"
        assert chunk.page_number == 3
        assert chunk.chunk_index == idx
        assert chunk.chunk_id == f"{doc_id}:p3:c{idx}"
        assert 0 < chunk.token_count <= 30
        assert count_tokens(chunk.text) <= 30

    # Verify token overlap exists between consecutive chunks
    first_tail = set(chunks[0].text.split()[-6:])
    second_head = set(chunks[1].text.split()[:12])
    assert len(first_tail & second_head) > 0


def test_duplicate_upload_handling_per_user(
    client: TestClient,
    db_session: Session,
) -> None:
    """Same user uploading identical file returns existing doc; other users stay isolated."""
    alice_headers = register_and_login(client, "Alice", "alice2@example.com")
    bob_headers = register_and_login(client, "Bob", "bob2@example.com")
    content = b"Company security policy version 1.0."

    first = client.post(
        "/api/documents/upload",
        headers=alice_headers,
        files={"file": ("Security.txt", content, "text/plain")},
    )
    assert first.status_code == 201
    assert first.json()["duplicate"] is False

    second = client.post(
        "/api/documents/upload",
        headers=alice_headers,
        files={"file": ("Security_Copy.txt", content, "text/plain")},
    )
    assert second.status_code == 200
    assert second.json()["duplicate"] is True
    assert second.json()["id"] == first.json()["id"]

    # Different user uploading the same content gets their own independent document
    bob_upload = client.post(
        "/api/documents/upload",
        headers=bob_headers,
        files={"file": ("Security.txt", content, "text/plain")},
    )
    assert bob_upload.status_code == 201
    assert bob_upload.json()["duplicate"] is False
    assert bob_upload.json()["id"] != first.json()["id"]

    all_docs = db_session.scalars(select(Document)).all()
    assert len(all_docs) == 2


def test_listing_deletion_and_cross_user_isolation(
    client: TestClient,
    test_settings: Settings,
) -> None:
    """Users only see/delete their own documents and stored files are cleaned up on delete."""
    alice_headers = register_and_login(client, "Alice", "alice3@example.com")
    bob_headers = register_and_login(client, "Bob", "bob3@example.com")

    upload = client.post(
        "/api/documents/upload",
        headers=alice_headers,
        files={"file": ("../../etc/passwd_notes.txt", b"Safe note content.", "text/plain")},
    )
    assert upload.status_code == 201
    doc_id = upload.json()["id"]
    assert upload.json()["filename"] == "passwd_notes.txt"

    # Bob cannot see Alice's document in list, detail, or delete
    bob_list = client.get("/api/documents", headers=bob_headers)
    assert bob_list.status_code == 200
    assert bob_list.json()["total"] == 0

    assert client.get(f"/api/documents/{doc_id}", headers=bob_headers).status_code == 404
    assert client.delete(f"/api/documents/{doc_id}", headers=bob_headers).status_code == 404

    # Alice still sees her document
    alice_list = client.get("/api/documents", headers=alice_headers)
    assert alice_list.json()["total"] == 1

    # Verify files were written inside configured upload & chunk dirs
    upload_files = list(Path(test_settings.upload_directory).rglob("*.txt"))
    chunk_files = list(Path(test_settings.chunks_directory).rglob("*.json"))
    assert len(upload_files) == 1
    assert len(chunk_files) == 1

    # Alice deletes her document -> DB record and local files are removed
    delete_res = client.delete(f"/api/documents/{doc_id}", headers=alice_headers)
    assert delete_res.status_code == 200
    assert delete_res.json()["deleted"] is True
    assert client.get(f"/api/documents/{doc_id}", headers=alice_headers).status_code == 404
    assert list(Path(test_settings.upload_directory).rglob("*.txt")) == []
    assert list(Path(test_settings.chunks_directory).rglob("*.json")) == []


def test_unauthorized_document_requests_rejected(client: TestClient) -> None:
    """All document endpoints require a valid Bearer JWT."""
    random_id = uuid.uuid4()
    assert (
        client.post(
            "/api/documents/upload",
            files={"file": ("doc.txt", b"hello", "text/plain")},
        ).status_code
        == 401
    )
    assert client.get("/api/documents").status_code == 401
    assert client.get(f"/api/documents/{random_id}").status_code == 401
    assert client.delete(f"/api/documents/{random_id}").status_code == 401


def test_text_cleaner_preserves_meaningful_content() -> None:
    """Text cleaner removes malformed control chars while preserving paragraphs."""
    raw = "Title\x00\x07\r\n\r\n\r\nFirst   paragraph.\n\nSecond\t\tparagraph."
    cleaned = clean_extracted_text(raw)
    assert cleaned == "Title\n\nFirst paragraph.\n\nSecond paragraph."
