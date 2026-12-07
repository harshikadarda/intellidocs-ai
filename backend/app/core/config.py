"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import List, Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[3]
DEFAULT_ENV_FILE = ROOT_DIR / ".env"


class Settings(BaseSettings):
    """Typed, validated runtime configuration for IntelliDocs AI."""

    model_config = SettingsConfigDict(
        env_file=str(DEFAULT_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = Field(default="IntelliDocs AI")
    app_env: str = Field(default="development")
    app_version: str = Field(default="0.1.0")
    debug: bool = Field(default=True)

    # AI & LLM configuration
    ai_provider: str = Field(default="openai")
    openai_api_key: str = Field(default="")
    openai_model: str = Field(default="gpt-4o-mini")
    openai_embedding_model: str = Field(default="text-embedding-3-small")
    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-3.5-flash-lite")
    gemini_embedding_model: str = Field(default="gemini-embedding-001")
    openai_timeout: int = Field(default=30, ge=1, le=300)
    openai_max_retries: int = Field(default=3, ge=0, le=10)
    embedding_batch_size: int = Field(default=100, ge=1, le=2048)
    max_context_tokens: int = Field(default=3000, ge=200, le=32000)
    max_output_tokens: int = Field(default=800, ge=50, le=4096)
    llm_temperature: float = Field(default=0.1, ge=0.0, le=1.0)
    max_conversation_history_messages: int = Field(default=6, ge=0, le=20)
    openai_input_cost_per_1m_tokens: float = Field(default=0.15, ge=0.0)
    openai_output_cost_per_1m_tokens: float = Field(default=0.60, ge=0.0)

    # Database & Vector store
    database_url: str = Field(
        default="postgresql://postgres:password@localhost:5432/intellidocs"
    )
    db_ssl_mode: Optional[str] = Field(default=None)
    vector_store_backend: str = Field(default="chroma")
    pgvector_table_name: str = Field(default="document_vectors")
    chroma_persist_directory: str = Field(default="./storage/chroma")
    chroma_collection_name: str = Field(default="intellidocs_chunks")

    # Document File Storage ("local" or "supabase")
    storage_backend: str = Field(default="local")
    supabase_url: str = Field(default="")
    supabase_service_role_key: str = Field(default="")
    supabase_storage_bucket: str = Field(default="intellidocs-documents")
    supabase_storage_timeout: int = Field(default=30, ge=5, le=120)

    # Security
    jwt_secret_key: str = Field(default="change-this-secret")
    jwt_algorithm: str = Field(default="HS256")
    access_token_expire_minutes: int = Field(default=30, ge=1, le=1440)

    # Document processing & retrieval
    max_upload_size_mb: int = Field(default=20, ge=1, le=200)
    upload_directory: str = Field(default="./storage/uploads")
    chunks_directory: str = Field(default="./storage/chunks")
    chunk_size_tokens: int = Field(default=500, ge=50, le=4000)
    chunk_overlap_tokens: int = Field(default=100, ge=0, le=1000)
    default_top_k: int = Field(default=5, ge=1, le=50)
    similarity_threshold: Optional[float] = Field(default=None, ge=0.0, le=1.0)

    # Frontend & CORS
    frontend_url: str = Field(default="http://localhost:5173")
    landing_page_url: str = Field(default="http://localhost:8080")
    cors_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173,http://localhost:8080,http://127.0.0.1:8080"
    )

    @field_validator("ai_provider")
    @classmethod
    def validate_ai_provider(cls, value: str) -> str:
        allowed = {"openai", "gemini"}
        normalized = value.strip().lower()
        if normalized not in allowed:
            raise ValueError(f"AI_PROVIDER must be one of {sorted(allowed)}, got '{value}'")
        return normalized

    @field_validator("storage_backend")
    @classmethod
    def validate_storage_backend(cls, value: str) -> str:
        allowed = {"local", "supabase"}
        normalized = value.strip().lower()
        if normalized not in allowed:
            raise ValueError(f"STORAGE_BACKEND must be one of {sorted(allowed)}, got '{value}'")
        return normalized

    @field_validator("vector_store_backend")
    @classmethod
    def validate_vector_store_backend(cls, value: str) -> str:
        allowed = {"chroma", "pgvector"}
        normalized = value.strip().lower()
        if normalized not in allowed:
            raise ValueError(
                f"VECTOR_STORE_BACKEND must be one of {sorted(allowed)}, got '{value}'"
            )
        return normalized

    @field_validator("db_ssl_mode", mode="before")
    @classmethod
    def parse_optional_ssl_mode(cls, value):
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return str(value).strip()

    @field_validator("app_env")
    @classmethod
    def validate_app_env(cls, value: str) -> str:
        allowed = {"development", "test", "staging", "production"}
        normalized = value.strip().lower()
        if normalized not in allowed:
            raise ValueError(f"APP_ENV must be one of {sorted(allowed)}, got '{value}'")
        return normalized

    @field_validator("chunk_overlap_tokens")
    @classmethod
    def validate_overlap(cls, value: int, info) -> int:
        chunk_size = info.data.get("chunk_size_tokens", 500)
        if value >= chunk_size:
            raise ValueError("CHUNK_OVERLAP_TOKENS must be smaller than CHUNK_SIZE_TOKENS")
        return value

    @field_validator("similarity_threshold", mode="before")
    @classmethod
    def parse_optional_similarity_threshold(cls, value):
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return float(value)

    @property
    def sqlalchemy_database_url(self) -> str:
        """Normalize PostgreSQL URLs to use the installed psycopg v3 driver."""
        url = self.database_url.strip()
        if url.startswith("postgres://"):
            return "postgresql+psycopg://" + url[len("postgres://"):]
        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url[len("postgresql://"):]
        return url

    @property
    def cors_origin_list(self) -> List[str]:
        """Return parsed list of allowed CORS origins."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def openai_configured(self) -> bool:
        """Return whether an OpenAI API key has been provided."""
        return bool(self.openai_api_key.strip())

    @property
    def gemini_configured(self) -> bool:
        """Return whether a Gemini API key has been provided."""
        return bool(self.gemini_api_key.strip())

    @property
    def ai_configured(self) -> bool:
        """Return whether the currently selected AI_PROVIDER has credentials."""
        if self.ai_provider == "gemini":
            return self.gemini_configured
        return self.openai_configured

    @property
    def supabase_storage_configured(self) -> bool:
        """Return whether Supabase Storage URL and service role key are provided."""
        return bool(self.supabase_url.strip() and self.supabase_service_role_key.strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached validated Settings instance."""
    return Settings()
