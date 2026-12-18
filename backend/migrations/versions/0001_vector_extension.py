"""Enable pgvector (ADR-0003). The Docker init script covers only fresh volumes.

The downgrade keeps the extension: Alembic does not own it (ADR-0008).

Revision ID: 0001
Revises:
Create Date: 2026-12-15
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")


def downgrade() -> None:
    # Deliberately a no-op: pgvector may have been provisioned outside Alembic (the Docker init
    # script), so this migration does not own the extension and must not drop it (ADR-0008).
    pass
