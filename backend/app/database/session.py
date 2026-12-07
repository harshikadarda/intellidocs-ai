"""PostgreSQL database engine, session factory, and FastAPI session dependency."""

from collections.abc import Generator

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings


def create_db_engine(settings: Settings | None = None) -> Engine:
    """Create SQLAlchemy engine configured for local or Supabase PostgreSQL."""
    active_settings = settings or get_settings()
    url = active_settings.sqlalchemy_database_url
    connect_args: dict = {}
    if url.startswith("postgresql"):
        connect_args["connect_timeout"] = 5
        # Disable client prepared statements for Supabase PgBouncer transaction pooler compatibility
        connect_args["prepare_threshold"] = None
        if active_settings.db_ssl_mode and "sslmode=" not in url.lower():
            connect_args["sslmode"] = active_settings.db_ssl_mode
        elif (
            "supabase.co" in url.lower() or "pooler.supabase.com" in url.lower()
        ) and "sslmode=" not in url.lower():
            connect_args["sslmode"] = "require"

    return create_engine(
        url,
        pool_pre_ping=True,
        pool_recycle=300,
        connect_args=connect_args,
        future=True,
    )


engine = create_db_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db() -> Generator[Session, None, None]:
    """Yield a scoped database session and ensure it closes after the request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_database_connection(db_engine: Engine | None = None) -> str:
    """Verify PostgreSQL connectivity without exposing connection credentials."""
    target_engine = db_engine or engine
    try:
        with target_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return "ok"
    except SQLAlchemyError:
        return "unavailable"
