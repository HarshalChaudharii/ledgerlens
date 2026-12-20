"""Investigations in the demo: workspace contracts, runs, recommendations (M7.3, ADR-0012).

- ``contract_version.workspace_id`` and ``supplier_id``: a demo workspace's contracts, owned by
  one of its suppliers. Both stay NULL for the evaluation corpus (M4, M5), which is indexed in a
  rolled-back transaction; existing rows are kept that way. The business key becomes
  ``(workspace_id, contract_id, version)``, NULLs not distinct, so the evaluation corpus keeps
  its old uniqueness.
- ``workspace.source_ids``: the case's own record ids by table and database id, so a demo
  investigation cites the same evidence ids as the evaluation. Workspaces from before this
  migration have none (NULL), and their recordings cannot be replayed.
- ``investigation_run``: one configuration over one invoice, which is its own background job.
- ``recommendation``: one per exception and run, with the raw output, claim checks, final
  label, trace and the evidence the run could cite.
- ``live_charge.run_id``: the live budget also counts live investigations. A charge belongs to
  exactly one extraction job or investigation run, and has no foreign key to either.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

USD = sa.Numeric(precision=18, scale=10)
SHORT = sa.String(length=500)  # models.SHORT: extraction.schema.TEXT_MAX_LENGTH
LABELS = (
    "approve",
    "hold_for_credit_note",
    "hold_pending_receipt",
    "reject_duplicate",
    "escalate_missing_authorization",
    "request_po_amendment",
    "abstain",
)


def _one_of(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    op.add_column("workspace", sa.Column("source_ids", postgresql.JSONB(), nullable=True))

    op.add_column("contract_version", sa.Column("workspace_id", sa.Integer(), nullable=True))
    op.add_column("contract_version", sa.Column("supplier_id", sa.Integer(), nullable=True))
    op.create_index(op.f("ix_contract_version_workspace_id"), "contract_version", ["workspace_id"])
    op.create_foreign_key(
        op.f("fk_contract_version_workspace_id_workspace"),
        "contract_version",
        "workspace",
        ["workspace_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        op.f("fk_contract_version_supplier_id_supplier"),
        "contract_version",
        "supplier",
        ["supplier_id", "workspace_id"],
        ["id", "workspace_id"],
    )
    op.create_check_constraint(
        op.f("ck_contract_version_supplier_iff_workspace"),
        "contract_version",
        "(workspace_id IS NULL) = (supplier_id IS NULL)",
    )
    op.drop_constraint(
        op.f("uq_contract_version_contract_id_version"), "contract_version", type_="unique"
    )
    op.create_unique_constraint(
        op.f("uq_contract_version_workspace_id_contract_id_version"),
        "contract_version",
        ["workspace_id", "contract_id", "version"],
        postgresql_nulls_not_distinct=True,
    )

    op.create_table(
        "investigation_run",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.Column("invoice_id", sa.Integer(), nullable=False),
        sa.Column("config", sa.String(length=1), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("protocol", SHORT, nullable=False),
        sa.Column("model", SHORT, nullable=True),
        sa.Column("embedder", SHORT, nullable=False),
        sa.Column("recorded_from", SHORT, nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_detail", sa.Text(), nullable=True),
        sa.Column("reserved_usd", USD, nullable=False),
        sa.Column("cost_usd", USD, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            _one_of("config", ("A", "B", "C")), name=op.f("ck_investigation_run_config_known")
        ),
        sa.CheckConstraint(
            _one_of("mode", ("rules", "recorded", "live")),
            name=op.f("ck_investigation_run_mode_known"),
        ),
        sa.CheckConstraint(
            _one_of("status", ("queued", "running", "succeeded", "failed", "interrupted")),
            name=op.f("ck_investigation_run_status_known"),
        ),
        sa.CheckConstraint(
            "(config = 'A') = (mode = 'rules')", name=op.f("ck_investigation_run_rules_iff_a")
        ),
        sa.CheckConstraint("attempt >= 1", name=op.f("ck_investigation_run_attempt_positive")),
        sa.CheckConstraint(
            "reserved_usd >= 0 AND cost_usd >= 0",
            name=op.f("ck_investigation_run_usd_non_negative"),
        ),
        sa.CheckConstraint(
            "(status IN ('failed', 'interrupted')) = (error_code IS NOT NULL)",
            name=op.f("ck_investigation_run_error_iff_unsuccessful"),
        ),
        sa.ForeignKeyConstraint(
            ["invoice_id", "workspace_id"],
            ["invoice.id", "invoice.workspace_id"],
            name=op.f("fk_investigation_run_invoice_id_invoice"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspace.id"],
            name=op.f("fk_investigation_run_workspace_id_workspace"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_investigation_run")),
    )
    op.create_index(
        op.f("ix_investigation_run_workspace_id"), "investigation_run", ["workspace_id"]
    )
    op.create_index(op.f("ix_investigation_run_invoice_id"), "investigation_run", ["invoice_id"])
    op.create_index(
        "uq_investigation_run_active",
        "investigation_run",
        ["invoice_id", "config"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )

    op.create_table(
        "recommendation",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("exception_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("exception_key", SHORT, nullable=False),
        sa.Column("final_label", sa.String(length=40), nullable=True),
        sa.Column("superseded", sa.Boolean(), nullable=False),
        sa.Column("record", postgresql.JSONB(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(), nullable=False),
        sa.Column("recorded", postgresql.JSONB(), nullable=True),
        sa.CheckConstraint(
            _one_of("final_label", LABELS), name=op.f("ck_recommendation_final_label_known")
        ),
        sa.CheckConstraint(
            "superseded = (final_label IS NULL)",
            name=op.f("ck_recommendation_label_unless_superseded"),
        ),
        sa.CheckConstraint("position >= 1", name=op.f("ck_recommendation_position_positive")),
        sa.ForeignKeyConstraint(
            ["exception_id"],
            ["exception.id"],
            name=op.f("fk_recommendation_exception_id_exception"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["investigation_run.id"],
            name=op.f("fk_recommendation_run_id_investigation_run"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recommendation")),
        sa.UniqueConstraint(
            "run_id", "exception_id", name=op.f("uq_recommendation_run_id_exception_id")
        ),
        sa.UniqueConstraint("run_id", "position", name=op.f("uq_recommendation_run_id_position")),
    )
    op.create_index(op.f("ix_recommendation_exception_id"), "recommendation", ["exception_id"])

    op.add_column("live_charge", sa.Column("run_id", sa.Integer(), nullable=True))
    op.alter_column("live_charge", "job_id", existing_type=sa.Integer(), nullable=True)
    op.create_unique_constraint(op.f("uq_live_charge_run_id"), "live_charge", ["run_id"])
    op.create_check_constraint(
        op.f("ck_live_charge_one_owner"), "live_charge", "(job_id IS NULL) <> (run_id IS NULL)"
    )


def downgrade() -> None:
    # Fails, and changes nothing, if a live investigation was ever charged: the ledger keeps it.
    op.drop_constraint(op.f("ck_live_charge_one_owner"), "live_charge", type_="check")
    op.drop_constraint(op.f("uq_live_charge_run_id"), "live_charge", type_="unique")
    op.alter_column("live_charge", "job_id", existing_type=sa.Integer(), nullable=False)
    op.drop_column("live_charge", "run_id")

    op.drop_index(op.f("ix_recommendation_exception_id"), table_name="recommendation")
    op.drop_table("recommendation")
    op.drop_index("uq_investigation_run_active", table_name="investigation_run")
    op.drop_index(op.f("ix_investigation_run_invoice_id"), table_name="investigation_run")
    op.drop_index(op.f("ix_investigation_run_workspace_id"), table_name="investigation_run")
    op.drop_table("investigation_run")

    op.execute("DELETE FROM contract_version WHERE workspace_id IS NOT NULL")
    op.drop_constraint(
        op.f("uq_contract_version_workspace_id_contract_id_version"),
        "contract_version",
        type_="unique",
    )
    op.create_unique_constraint(
        op.f("uq_contract_version_contract_id_version"),
        "contract_version",
        ["contract_id", "version"],
    )
    op.drop_constraint(
        op.f("ck_contract_version_supplier_iff_workspace"), "contract_version", type_="check"
    )
    op.drop_constraint(
        op.f("fk_contract_version_supplier_id_supplier"), "contract_version", type_="foreignkey"
    )
    op.drop_constraint(
        op.f("fk_contract_version_workspace_id_workspace"), "contract_version", type_="foreignkey"
    )
    op.drop_index(op.f("ix_contract_version_workspace_id"), table_name="contract_version")
    op.drop_column("contract_version", "supplier_id")
    op.drop_column("contract_version", "workspace_id")
    op.drop_column("workspace", "source_ids")
