"""Isolated unit and API tests for Phase 2 authentication, security, and ORM models."""

from datetime import timedelta
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.database.base import Base
from app.database.session import get_db
from app.main import create_app
from app.models import Conversation, Document, Message, User


@pytest.fixture()
def test_settings() -> Settings:
    """Provide deterministic test settings without touching external services."""
    return Settings(
        app_env="test",
        database_url="postgresql://postgres:password@localhost:5432/intellidocs_test",
        jwt_secret_key="test-only-jwt-secret-key-at-least-32-bytes",
        jwt_algorithm="HS256",
        access_token_expire_minutes=30,
        openai_api_key="",
    )


@pytest.fixture()
def db_session() -> Session:
    """Create an isolated in-memory SQLite session with foreign keys enabled."""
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
    """Create a FastAPI TestClient wired to the isolated test DB session."""
    app = create_app(test_settings)

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: test_settings
    return TestClient(app)


def test_register_user_hashes_password_with_argon2id(
    client: TestClient,
    db_session: Session,
) -> None:
    """POST /api/auth/register creates user, normalizes email, and hashes with Argon2id."""
    response = client.post(
        "/api/auth/register",
        json={
            "name": "  Ada Lovelace  ",
            "email": "Ada@Example.COM",
            "password": "StrongPassword123!",
        },
    )

    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "Ada Lovelace"
    assert data["email"] == "ada@example.com"
    assert "hashed_password" not in data
    assert "password" not in data
    uuid.UUID(data["id"])  # Valid UUID string

    stored_user = db_session.scalar(select(User).where(User.email == "ada@example.com"))
    assert stored_user is not None
    assert stored_user.hashed_password.startswith("$argon2id$")
    assert stored_user.hashed_password != "StrongPassword123!"


def test_register_duplicate_email_returns_409(client: TestClient) -> None:
    """Duplicate email registration (case-insensitive) is rejected with 409."""
    payload = {
        "name": "Ada Lovelace",
        "email": "ada@example.com",
        "password": "StrongPassword123!",
    }
    first = client.post("/api/auth/register", json=payload)
    assert first.status_code == 201

    second = client.post(
        "/api/auth/register",
        json={**payload, "email": "ADA@example.com"},
    )
    assert second.status_code == 409


def test_register_short_password_returns_422(client: TestClient) -> None:
    """Passwords under 8 characters fail request validation."""
    response = client.post(
        "/api/auth/register",
        json={
            "name": "Ada",
            "email": "ada@example.com",
            "password": "short",
        },
    )
    assert response.status_code == 422


def test_login_and_access_protected_me_route(client: TestClient) -> None:
    """POST /api/auth/login returns JWT accepted by GET /api/auth/me."""
    client.post(
        "/api/auth/register",
        json={
            "name": "Grace Hopper",
            "email": "grace@example.com",
            "password": "CompilerPassword99!",
        },
    )

    login_response = client.post(
        "/api/auth/login",
        json={
            "email": "GRACE@example.com",
            "password": "CompilerPassword99!",
        },
    )
    assert login_response.status_code == 200
    token_data = login_response.json()
    assert token_data["token_type"] == "bearer"
    assert token_data["expires_in"] == 1800
    assert token_data["user"]["email"] == "grace@example.com"

    me_response = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {token_data['access_token']}"},
    )
    assert me_response.status_code == 200
    me_data = me_response.json()
    assert me_data["email"] == "grace@example.com"
    assert me_data["name"] == "Grace Hopper"


def test_login_wrong_password_returns_401(client: TestClient) -> None:
    """Incorrect password returns 401 Unauthorized."""
    client.post(
        "/api/auth/register",
        json={
            "name": "Alan Turing",
            "email": "alan@example.com",
            "password": "EnigmaPassword123!",
        },
    )

    response = client.post(
        "/api/auth/login",
        json={"email": "alan@example.com", "password": "WrongPassword!"},
    )
    assert response.status_code == 401


def test_me_requires_valid_bearer_token(
    client: TestClient,
    db_session: Session,
    test_settings: Settings,
) -> None:
    """Protected /api/auth/me rejects missing, tampered, and expired JWTs."""
    # Missing token
    assert client.get("/api/auth/me").status_code == 401

    # Tampered token
    assert (
        client.get(
            "/api/auth/me",
            headers={"Authorization": "Bearer invalid.jwt.token"},
        ).status_code
        == 401
    )

    # Expired token for a real user
    reg = client.post(
        "/api/auth/register",
        json={
            "name": "Expired User",
            "email": "expired@example.com",
            "password": "ValidPassword123!",
        },
    )
    user_id = uuid.UUID(reg.json()["id"])
    expired_token = create_access_token(
        user_id=user_id,
        email="expired@example.com",
        settings=test_settings,
        expires_delta=timedelta(minutes=-5),
    )
    expired_res = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert expired_res.status_code == 401
    assert db_session.get(User, user_id) is not None


def test_user_cascade_deletes_owned_records(db_session: Session) -> None:
    """Deleting a User cascades cleanly to Documents, Conversations, and Messages."""
    user = User(
        name="Cascade User",
        email="cascade@example.com",
        hashed_password="$argon2id$dummyhashvalue",
    )
    db_session.add(user)
    db_session.flush()

    doc = Document(
        user_id=user.id,
        filename="HR_Policy.pdf",
        file_type="pdf",
        file_hash="a" * 64,
        file_size=1024,
        status="processed",
        chunk_count=3,
    )
    conv = Conversation(user_id=user.id, title="Leave Policy")
    db_session.add_all([doc, conv])
    db_session.flush()

    msg = Message(
        conversation_id=conv.id,
        role="user",
        content="What is the annual leave policy?",
        sources_json=None,
    )
    db_session.add(msg)
    db_session.commit()

    db_session.delete(user)
    db_session.commit()

    assert db_session.scalar(select(Document)) is None
    assert db_session.scalar(select(Conversation)) is None
    assert db_session.scalar(select(Message)) is None
