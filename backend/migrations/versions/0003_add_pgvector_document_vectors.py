"""Create pgvector extension and document_vectors table for Supabase vector persistence.

Revision ID: 0003_add_pgvector_vectors
Revises: 0002_add_user_is_admin
Create Date: 2026-12-07 11:45:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0003_add_pgvector_vectors"
down_revision: Union[str, Sequence[str], None] = "0002_add_user_is_admin"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Enable pgvector and create persistent document_vectors table when pgvector is available."""
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    has_vector_ext = bind.execute(
        sa.text("SELECT 1 FROM pg_available_extensions WHERE name = 'vector'")
    ).scalar()
    if not has_vector_ext:
        return

    op.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector"))
    op.execute(
        sa.text(
            """
            CREATE TABLE IF NOT EXISTS document_vectors (
                chunk_id VARCHAR(128) PRIMARY KEY,
                document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                filename VARCHAR(255) NOT NULL,
                page_number INTEGER NOT NULL,
                chunk_index INTEGER NOT NULL,
                token_count INTEGER NOT NULL,
                text TEXT NOT NULL,
                embedding vector NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
    )
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS ix_document_vectors_user_id ON document_vectors (user_id)"
        )
    )
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS ix_document_vectors_user_doc ON document_vectors (user_id, document_id)"
        )
    )


def downgrade() -> None:
    """Drop document_vectors table on PostgreSQL."""
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute(sa.text("DROP TABLE IF EXISTS document_vectors"))
