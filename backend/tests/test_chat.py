"""End-to-end API tests for /api/chat and /api/conversations with mocked OpenAI."""

from pathlib import Path
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.core.dependencies import (
    get_embedding_service,
    get_llm_service,
    get_vector_store,
)
from app.database.base import Base
from app.database.session import get_db
from app.main import create_app
from app.models.conversation import Conversation
from app.models.message import Message
from app.services.citation_service import INSUFFICIENT_CONTEXT_ANSWER
from app.services.llm_service import LLMGenerationResult, LLMServiceError
from app.services.vector_store import ChromaVectorStore
from tests.test_documents import build_valid_pdf


class _TopicMockEmbedder:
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
                    1.0 if ("remote" in t or "equipment" in t) else 0.05,
                    0.2,
                ]
            )
        return vectors


class _RecordingMockLLM:
    def __init__(self, fail: bool = False) -> None:
        self.calls: list[dict[str, str]] = []
        self.fail = fail

    def generate_answer(
        self,
        system_instructions: str,
        user_input: str,
    ) -> LLMGenerationResult:
        self.calls.append(
            {"system_instructions": system_instructions, "user_input": user_input}
        )
        if self.fail:
            raise LLMServiceError("Simulated OpenAI Responses failure")
        return LLMGenerationResult(
            answer="Annual leave is 20 paid days per year [HR_Policy.pdf, p. 1].",
            model="gpt-4o-mini",
            input_tokens=220,
            output_tokens=24,
            total_tokens=244,
            estimated_cost_usd=0.0000474,
        )


@pytest.fixture()
def chat_env(tmp_path: Path):
    settings = Settings(
        app_env="test",
        database_url="postgresql://postgres:password@localhost:5432/intellidocs_test",
        jwt_secret_key="test-only-jwt-secret-key-at-least-32-bytes",
        upload_directory=str(tmp_path / "uploads"),
        chunks_directory=str(tmp_path / "chunks"),
        chroma_persist_directory=str(tmp_path / "chroma"),
        chroma_collection_name="test_chat_chunks",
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
    llm = _RecordingMockLLM()

    app = create_app(settings)
    app.dependency_overrides[get_db] = lambda: (yield session)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_vector_store] = lambda: store
    app.dependency_overrides[get_embedding_service] = lambda: _TopicMockEmbedder()
    app.dependency_overrides[get_llm_service] = lambda: llm

    try:
        yield TestClient(app), session, llm, app
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def _login_headers(client: TestClient, email: str) -> dict[str, str]:
    client.post(
        "/api/auth/register",
        json={"name": "Chat User", "email": email, "password": "StrongPassword123!"},
    )
    tok = client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPassword123!"},
    ).json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}


def test_chat_new_and_existing_conversation_with_citations_and_persistence(chat_env) -> None:
    """POST /api/chat creates conversation, returns citations, persists history, and continues."""
    client, _session, llm, _app = chat_env
    headers = _login_headers(client, "chatter@example.com")

    pdf_bytes = build_valid_pdf(["Employees receive 20 paid days of annual leave."])
    up_pdf = client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": ("HR_Policy.pdf", pdf_bytes, "application/pdf")},
    )
    assert up_pdf.status_code == 201
    pdf_id = up_pdf.json()["id"]

    up_txt = client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": ("Remote_Notes.txt", b"Remote work equipment allowance is 500 USD.", "text/plain")},
    )
    assert up_txt.status_code == 201
    txt_id = up_txt.json()["id"]

    # Turn 1: New conversation filtered to PDF
    chat1 = client.post(
        "/api/chat",
        headers=headers,
        json={
            "question": "What is the annual leave policy?",
            "document_ids": [pdf_id],
        },
    )
    assert chat1.status_code == 200
    body1 = chat1.json()
    conv_id = body1["conversation_id"]
    assert body1["has_sufficient_context"] is True
    assert body1["retrieved_chunk_count"] == 1
    assert len(body1["citations"]) == 1
    assert body1["citations"][0]["document_id"] == pdf_id
    assert body1["citations"][0]["filename"] == "HR_Policy.pdf"
    assert body1["citations"][0]["page_number"] == 1
    assert "20 paid days" in body1["citations"][0]["relevant_excerpt"]
    assert body1["usage"]["total_tokens"] == 244

    # Turn 2: Continue existing conversation filtered to TXT (page_number must be null)
    chat2 = client.post(
        "/api/chat",
        headers=headers,
        json={
            "question": "What about remote work equipment?",
            "conversation_id": conv_id,
            "document_ids": [txt_id],
        },
    )
    assert chat2.status_code == 200
    body2 = chat2.json()
    assert body2["conversation_id"] == conv_id
    assert body2["citations"][0]["document_id"] == txt_id
    assert body2["citations"][0]["page_number"] is None
    assert "<CONVERSATION_HISTORY>" in llm.calls[1]["user_input"]

    # Conversation history & CRUD checks
    list_res = client.get("/api/conversations", headers=headers)
    assert list_res.status_code == 200
    assert list_res.json()["total"] == 1

    detail_res = client.get(f"/api/conversations/{conv_id}", headers=headers)
    assert detail_res.status_code == 200
    messages = detail_res.json()["messages"]
    assert len(messages) == 4
    assert messages[0]["role"] == "user"
    assert messages[1]["role"] == "assistant"
    assert len(messages[1]["sources"]) == 1
    assert messages[3]["sources"][0]["page_number"] is None

    del_res = client.delete(f"/api/conversations/{conv_id}", headers=headers)
    assert del_res.status_code == 200
    assert client.get(f"/api/conversations/{conv_id}", headers=headers).status_code == 404


def test_chat_empty_retrieval_returns_insufficient_without_calling_llm(chat_env) -> None:
    """When no chunks match, /api/chat does not call LLM or invent citations."""
    client, _session, llm, _app = chat_env
    headers = _login_headers(client, "empty@example.com")

    res = client.post(
        "/api/chat",
        headers=headers,
        json={"question": "What is the annual leave policy?"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["answer"] == INSUFFICIENT_CONTEXT_ANSWER
    assert data["citations"] == []
    assert data["has_sufficient_context"] is False
    assert data["retrieved_chunk_count"] == 0
    assert data["model"] is None
    assert len(llm.calls) == 0


def test_chat_generation_failure_leaves_no_partial_messages(chat_env) -> None:
    """If LLM generation fails, no incomplete user message or conversation is saved."""
    client, session, llm, _app = chat_env
    headers = _login_headers(client, "fail@example.com")

    client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": ("Policy.txt", b"Annual leave is 20 days.", "text/plain")},
    )

    llm.fail = True
    res = client.post(
        "/api/chat",
        headers=headers,
        json={"question": "What is the annual leave policy?"},
    )
    assert res.status_code == 502
    assert session.scalars(select(Conversation)).all() == []
    assert session.scalars(select(Message)).all() == []
