"""Authorization, validation, and isolation tests for /api/evaluation endpoints."""

from pathlib import Path
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.evaluation import get_evaluation_results_dir
from app.core.config import Settings, get_settings
from app.core.security import hash_password
from app.database.base import Base
from app.database.session import get_db
from app.main import create_app
from app.models.user import User


@pytest.fixture()
def eval_api_env(tmp_path: Path):
    results_dir = tmp_path / "eval_results"
    results_dir.mkdir(parents=True, exist_ok=True)
    settings = Settings(
        app_env="test",
        database_url="postgresql://postgres:password@localhost:5432/intellidocs_test",
        jwt_secret_key="test-only-jwt-secret-key-at-least-32-bytes",
        chroma_persist_directory=str(tmp_path / "chroma"),
    )
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = SessionLocal()

    # Seed one regular user and one admin user
    regular_user = User(
        id=uuid.uuid4(),
        name="Regular User",
        email="regular@example.com",
        hashed_password=hash_password("StrongPassword123!"),
        is_admin=False,
    )
    admin_user = User(
        id=uuid.uuid4(),
        name="Admin User",
        email="admin@example.com",
        hashed_password=hash_password("StrongPassword123!"),
        is_admin=True,
    )
    session.add_all([regular_user, admin_user])
    session.commit()

    app = create_app(settings)
    app.dependency_overrides[get_db] = lambda: (yield session)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_evaluation_results_dir] = lambda: results_dir

    try:
        yield TestClient(app), results_dir
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def _login(client: TestClient, email: str) -> dict[str, str]:
    resp = client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPassword123!"},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_evaluation_endpoints_enforce_auth_and_admin_role(eval_api_env) -> None:
    """Unauthenticated gets 401; non-admin authenticated user gets 403."""
    client, _ = eval_api_env

    assert client.post("/api/evaluation/run", json={"mode": "deterministic"}).status_code == 401
    assert client.get("/api/evaluation/results").status_code == 401

    user_headers = _login(client, "regular@example.com")
    run_denied = client.post(
        "/api/evaluation/run",
        headers=user_headers,
        json={"mode": "deterministic"},
    )
    assert run_denied.status_code == 403

    res_denied = client.get("/api/evaluation/results", headers=user_headers)
    assert res_denied.status_code == 403


def test_admin_can_run_deterministic_evaluation_and_read_results(eval_api_env) -> None:
    """Admin can validate, trigger a bounded deterministic evaluation run, and read stored results."""
    client, results_dir = eval_api_env
    admin_headers = _login(client, "admin@example.com")

    # No results yet
    empty_res = client.get("/api/evaluation/results", headers=admin_headers)
    assert empty_res.status_code == 200
    assert empty_res.json()["available"] is False

    # Request validation rejects oversized top_k or max_questions
    bad_req = client.post(
        "/api/evaluation/run",
        headers=admin_headers,
        json={"mode": "deterministic", "top_k": 500, "max_questions": 5},
    )
    assert bad_req.status_code == 422

    # Missing live credentials returns 503 cleanly
    no_key_live = client.post(
        "/api/evaluation/run",
        headers=admin_headers,
        json={"mode": "live", "max_questions": 2},
    )
    assert no_key_live.status_code == 503

    # Valid bounded deterministic run
    run_ok = client.post(
        "/api/evaluation/run",
        headers=admin_headers,
        json={"mode": "deterministic", "top_k": 5, "max_questions": 4},
    )
    assert run_ok.status_code == 200
    body = run_ok.json()
    assert body["status"] == "completed"
    assert body["summary"]["questions_executed"] == 4
    assert (results_dir / "evaluation_summary.json").is_file()

    # Fetch stored results
    fetched = client.get("/api/evaluation/results", headers=admin_headers)
    assert fetched.status_code == 200
    fetched_json = fetched.json()
    assert fetched_json["available"] is True
    assert fetched_json["summary"]["questions_executed"] == 4
    assert fetched_json["retrieval_metrics"]["top_k"] == 5
