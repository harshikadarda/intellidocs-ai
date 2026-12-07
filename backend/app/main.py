"""FastAPI application entry point for IntelliDocs AI."""

from contextlib import asynccontextmanager
from datetime import datetime, timezone
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.api.auth import router as auth_router
from app.api.chat import router as chat_router
from app.api.conversations import router as conversations_router
from app.api.documents import router as documents_router
from app.api.evaluation import router as evaluation_router
from app.api.retrieval import router as retrieval_router
from app.core.config import Settings, get_settings
from app.database.session import check_database_connection

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)


class HealthChecks(BaseModel):
    """Non-sensitive component readiness indicators."""

    api: str
    config: str
    database: str
    ai_provider: str
    ai_configured: bool
    openai_configured: bool
    storage_backend: str
    vector_store_backend: str


class HealthResponse(BaseModel):
    """Structured response schema for GET /health."""

    status: str
    service: str
    version: str
    environment: str
    phase: str
    timestamp: str
    max_upload_size_mb: int
    checks: HealthChecks


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Validate configuration on startup."""
    get_settings()
    yield


def create_app(settings: Settings | None = None) -> FastAPI:
    """Construct and configure the FastAPI application instance."""
    active_settings = settings or get_settings()

    application = FastAPI(
        title=active_settings.app_name,
        version=active_settings.app_version,
        description="IntelliDocs AI — Your Documents. One Intelligent Assistant.",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=active_settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(auth_router)
    application.include_router(documents_router)
    application.include_router(retrieval_router)
    application.include_router(chat_router)
    application.include_router(conversations_router)
    application.include_router(evaluation_router)

    @application.get("/health", response_model=HealthResponse, tags=["system"])
    def health_check() -> HealthResponse:
        """Return backend health status and safe runtime configuration state."""
        return HealthResponse(
            status="ok",
            service=active_settings.app_name,
            version=active_settings.app_version,
            environment=active_settings.app_env,
            phase="phase-5-rag",
            timestamp=datetime.now(timezone.utc).isoformat(),
            max_upload_size_mb=active_settings.max_upload_size_mb,
            checks=HealthChecks(
                api="ok",
                config="ok",
                database=check_database_connection(),
                ai_provider=active_settings.ai_provider,
                ai_configured=active_settings.ai_configured,
                openai_configured=active_settings.openai_configured,
                storage_backend=active_settings.storage_backend,
                vector_store_backend=active_settings.vector_store_backend,
            ),
        )

    return application


app = create_app()
