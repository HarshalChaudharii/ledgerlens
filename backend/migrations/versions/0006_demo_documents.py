"""Demo documents, background jobs and extractions (M7.1, ADR-0012).

- ``document``: a stored PDF (bytes on disk under their SHA-256), unique per workspace and hash.
- ``job``: one slow operation. A partial unique index allows at most one queued or running job
  per kind and target, so a second submission cannot start duplicate (or duplicate paid) work.
- ``extraction``: one extractor run: the untrusted raw output, the schema-checked invoice, the
  §5 validation, field locations, usage and cost, and the invoice it was accepted as.

Every table carries ``workspace_id``, and its references are composite foreign keys on
``(id, workspace_id)``, so nothing can point into another workspace.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _created_at() -> sa.Column[object]:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _workspace(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["workspace_id"],
        ["workspace.id"],
        name=op.f(f"fk_{table}_workspace_id_workspace"),
        ondelete="CASCADE",
    )


def upgrade() -> None:
    op.create_table(
        "document",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("filename", sa.String(length=500), nullable=False),
        sa.Column("media_type", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("pages", sa.Integer(), nullable=False),
        sa.Column("page_sizes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("origin", sa.String(length=16), nullable=False),
        _created_at(),
        sa.CheckConstraint(
            "origin IN ('upload', 'sample', 'rendered')", name=op.f("ck_document_origin_known")
        ),
        sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name=op.f("ck_document_sha256_hex")),
        sa.CheckConstraint("size_bytes > 0", name=op.f("ck_document_size_positive")),
        sa.CheckConstraint("pages >= 1", name=op.f("ck_document_pages_positive")),
        _workspace("document"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document")),
        sa.UniqueConstraint("id", "workspace_id", name=op.f("uq_document_id_workspace_id")),
        sa.UniqueConstraint("workspace_id", "sha256", name=op.f("uq_document_workspace_id_sha256")),
    )
    op.create_index(op.f("ix_document_workspace_id"), "document", ["workspace_id"])

    op.create_table(
        "job",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("target_id", sa.Integer(), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_detail", sa.String(length=500), nullable=True),
        sa.Column("cost_usd", sa.Numeric(precision=18, scale=10), nullable=False),
        sa.Column("result_id", sa.Integer(), nullable=True),
        _created_at(),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("kind IN ('extraction')", name=op.f("ck_job_kind_known")),
        sa.CheckConstraint("mode IN ('rules', 'recorded', 'live')", name=op.f("ck_job_mode_known")),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'interrupted')",
            name=op.f("ck_job_status_known"),
        ),
        sa.CheckConstraint("attempt >= 1", name=op.f("ck_job_attempt_positive")),
        sa.CheckConstraint("cost_usd >= 0", name=op.f("ck_job_cost_non_negative")),
        sa.CheckConstraint(
            "(status = 'succeeded') = (result_id IS NOT NULL)",
            name=op.f("ck_job_result_iff_succeeded"),
        ),
        sa.CheckConstraint(
            "(status IN ('failed', 'interrupted')) = (error_code IS NOT NULL)",
            name=op.f("ck_job_error_iff_unsuccessful"),
        ),
        sa.ForeignKeyConstraint(
            ["target_id", "workspace_id"],
            ["document.id", "document.workspace_id"],
            name=op.f("fk_job_target_id_document"),
            ondelete="CASCADE",
        ),
        _workspace("job"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job")),
    )
    op.create_index(op.f("ix_job_workspace_id"), "job", ["workspace_id"])
    op.create_index(
        "uq_job_active_target",
        "job",
        ["kind", "target_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )

    op.create_table(
        "extraction",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("extractor", sa.String(length=500), nullable=False),
        sa.Column("prompt_version", sa.String(length=500), nullable=False),
        sa.Column("text_source", sa.String(length=16), nullable=True),
        sa.Column("request_sha256", sa.String(length=64), nullable=False),
        sa.Column("raw_output", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("normalisation", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("invoice", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("validation", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("locations", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("cost_usd", sa.Numeric(precision=18, scale=10), nullable=False),
        sa.Column("recorded_from", sa.String(length=500), nullable=True),
        sa.Column("invoice_id", sa.Integer(), nullable=True),
        sa.Column("edited_fields", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        _created_at(),
        sa.CheckConstraint(
            "mode IN ('rules', 'recorded', 'live')", name=op.f("ck_extraction_mode_known")
        ),
        sa.CheckConstraint(
            "input_tokens >= 0 AND output_tokens >= 0",
            name=op.f("ck_extraction_tokens_non_negative"),
        ),
        sa.CheckConstraint("cost_usd >= 0", name=op.f("ck_extraction_cost_non_negative")),
        sa.ForeignKeyConstraint(
            ["document_id", "workspace_id"],
            ["document.id", "document.workspace_id"],
            name=op.f("fk_extraction_document_id_document"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["invoice_id", "workspace_id"],
            ["invoice.id", "invoice.workspace_id"],
            name=op.f("fk_extraction_invoice_id_invoice"),
            ondelete="SET NULL (invoice_id)",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["job.id"], name=op.f("fk_extraction_job_id_job"), ondelete="CASCADE"
        ),
        _workspace("extraction"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_extraction")),
        sa.UniqueConstraint("invoice_id", name=op.f("uq_extraction_invoice_id")),
        sa.UniqueConstraint("job_id", name=op.f("uq_extraction_job_id")),
    )
    op.create_index(op.f("ix_extraction_workspace_id"), "extraction", ["workspace_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_extraction_workspace_id"), table_name="extraction")
    op.drop_table("extraction")
    op.drop_index(
        "uq_job_active_target",
        table_name="job",
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )
    op.drop_index(op.f("ix_job_workspace_id"), table_name="job")
    op.drop_table("job")
    op.drop_index(op.f("ix_document_workspace_id"), table_name="document")
    op.drop_table("document")
