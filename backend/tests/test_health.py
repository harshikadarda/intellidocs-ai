"""Phase 1 & 2 system health and CORS foundation tests."""

from fastapi.testclient import TestClient

from app.core.config import Settings
import app.main as main_module
from app.main import create_app


def test_health_endpoint_returns_ok(monkeypatch) -> None:
    """Verify GET /health returns 200 and expected structured payload."""
    monkeypatch.setattr(main_module, "check_database_connection", lambda: "unavailable")
    test_settings = Settings(app_env="test", openai_api_key="")
    client = TestClient(create_app(test_settings))

    response = client.get("/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "IntelliDocs AI"
    assert payload["environment"] == "test"
    assert payload["phase"] == "phase-5-rag"
    assert payload["checks"]["api"] == "ok"
    assert payload["checks"]["config"] == "ok"
    assert payload["checks"]["database"] == "unavailable"
    assert payload["checks"]["openai_configured"] is False


def test_health_endpoint_does_not_expose_secrets(monkeypatch) -> None:
    """Ensure API keys and JWT secrets are never leaked by /health."""
    monkeypatch.setattr(main_module, "check_database_connection", lambda: "ok")
    test_settings = Settings(
        app_env="test",
        openai_api_key="sk-secret-value",
        jwt_secret_key="super-secret-jwt",
    )
    client = TestClient(create_app(test_settings))

    response = client.get("/health")
    raw_body = response.text

    assert response.status_code == 200
    assert response.json()["checks"]["database"] == "ok"
    assert response.json()["checks"]["openai_configured"] is True
    assert "sk-secret-value" not in raw_body
    assert "super-secret-jwt" not in raw_body


def test_cors_allows_configured_frontend_origin() -> None:
    """Verify CORS headers allow the React Vite dev server origin."""
    test_settings = Settings(
        app_env="test",
        cors_origins="http://localhost:5173",
    )
    client = TestClient(create_app(test_settings))

    response = client.options(
        "/health",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"
