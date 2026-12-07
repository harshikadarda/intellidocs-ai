"""FastAPI authentication, embedding, and vector store dependencies."""

from functools import lru_cache
import uuid

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import InvalidTokenError, decode_access_token
from app.database.session import engine as db_engine
from app.database.session import get_db
from app.models.user import User
from app.services.embedding_service import (
    EmbeddingProvider,
    GeminiEmbeddingService,
    OpenAIEmbeddingService,
)
from app.services.llm_service import (
    GeminiLLMService,
    LLMProvider,
    OpenAIResponsesLLMService,
)
from app.services.pgvector_store import PgVectorStore
from app.services.storage_service import StorageProvider, build_storage_provider
from app.services.vector_store import ChromaVectorStore, VectorStore

bearer_scheme = HTTPBearer(auto_error=False)


def _unauthorized(detail: str = "Could not validate credentials") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> User:
    """Resolve and return the authenticated User from a Bearer JWT token."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized("Authentication credentials were not provided")

    try:
        payload = decode_access_token(credentials.credentials, settings=settings)
        subject = payload.get("sub")
        if not subject:
            raise _unauthorized("Token missing subject claim")
        user_id = uuid.UUID(str(subject))
    except (InvalidTokenError, ValueError):
        raise _unauthorized("Invalid or expired authentication token")

    user = db.get(User, user_id)
    if user is None:
        raise _unauthorized("User account no longer exists")

    return user


def require_admin_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """Ensure the authenticated user holds administrator privileges."""
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator privileges are required for evaluation operations.",
        )
    return current_user


def get_embedding_service(
    settings: Settings = Depends(get_settings),
) -> EmbeddingProvider:
    """Provide the configured embedding service (OpenAI default or Gemini)."""
    if settings.ai_provider == "gemini":
        return GeminiEmbeddingService(settings=settings)
    return OpenAIEmbeddingService(settings=settings)


@lru_cache(maxsize=4)
def _cached_chroma_store(persist_directory: str, collection_name: str) -> ChromaVectorStore:
    """Reuse initialized ChromaDB PersistentClient instances across requests."""
    return ChromaVectorStore(
        persist_directory=persist_directory,
        collection_name=collection_name,
    )


def get_vector_store(
    settings: Settings = Depends(get_settings),
) -> VectorStore:
    """Provide ChromaDB (local/dev) or Supabase pgvector (production) vector store."""
    if settings.vector_store_backend == "pgvector":
        return PgVectorStore(
            engine=db_engine,
            table_name=settings.pgvector_table_name,
        )
    return _cached_chroma_store(
        persist_directory=settings.chroma_persist_directory,
        collection_name=settings.chroma_collection_name,
    )


def get_storage_provider(
    settings: Settings = Depends(get_settings),
) -> StorageProvider:
    """Provide Local filesystem (dev/test) or private Supabase Storage backend."""
    return build_storage_provider(settings=settings)


def get_llm_service(
    settings: Settings = Depends(get_settings),
) -> LLMProvider:
    """Provide the configured LLM generation service (OpenAI default or Gemini)."""
    if settings.ai_provider == "gemini":
        return GeminiLLMService(settings=settings)
    return OpenAIResponsesLLMService(settings=settings)
