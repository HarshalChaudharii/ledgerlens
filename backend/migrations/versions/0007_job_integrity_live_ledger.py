"""Job and extraction integrity, and a live budget ledger that survives deletion (M7.1 review).

- ``live_charge``: one row per live job, with **no foreign keys**, so deleting a workspace (which
  cascades to its documents and jobs) never gives back money already spent or reserved. The
  live budget is the sum of ``amount_usd``. Existing live jobs are copied in.
- ``job.reserved_usd``: a live job's upper-bound reservation, kept next to its charged cost so an
  overrun is visible. Existing rows take their current ``cost_usd``.
- ``extraction`` -> ``job`` becomes a composite foreign key on ``(job_id, workspace_id,
  document_id, mode)``: an extraction belongs to the job that produced it, in the same workspace,
  for the same document and mode.
- ``job.result_id`` -> ``extraction`` on ``(result_id, id)``: a job's result is its own
  extraction, never another job's.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

USD = sa.Numeric(precision=18, scale=10)


def upgrade() -> None:
    op.create_table(
        "live_charge",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=False),
        sa.Column("reserved_usd", USD, nullable=False),
        sa.Column("amount_usd", USD, nullable=False),
        sa.Column("basis", sa.String(length=16), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "basis IN ('reserved', 'usage', 'not_billed', 'unknown')",
            name=op.f("ck_live_charge_basis_known"),
        ),
        sa.CheckConstraint(
            "reserved_usd >= 0 AND amount_usd >= 0",
            name=op.f("ck_live_charge_amounts_non_negative"),
        ),
        sa.CheckConstraint(
            "(basis = 'reserved') = (settled_at IS NULL)",
            name=op.f("ck_live_charge_settled_iff_final"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_live_charge")),
        sa.UniqueConstraint("job_id", name=op.f("uq_live_charge_job_id")),
    )

    op.add_column(
        "job", sa.Column("reserved_usd", USD, server_default=sa.text("0"), nullable=False)
    )
    op.execute("UPDATE job SET reserved_usd = cost_usd WHERE mode = 'live'")
    op.create_check_constraint(op.f("ck_job_reserved_non_negative"), "job", "reserved_usd >= 0")
    # Live jobs from before the ledger: an active one is still a reservation; a finished one is
    # copied at its charged cost (how it was charged was not recorded, so: unknown).
    op.execute(
        "INSERT INTO live_charge (job_id, reserved_usd, amount_usd, basis, settled_at) "
        "SELECT id, cost_usd, cost_usd, "
        "CASE WHEN status IN ('queued', 'running') THEN 'reserved' ELSE 'unknown' END, "
        "CASE WHEN status IN ('queued', 'running') THEN NULL ELSE coalesce(finished_at, now()) "
        "END FROM job WHERE mode = 'live'"
    )

    op.create_unique_constraint(
        op.f("uq_job_id_workspace_id_target_id_mode"),
        "job",
        ["id", "workspace_id", "target_id", "mode"],
    )
    op.create_unique_constraint(op.f("uq_extraction_id_job_id"), "extraction", ["id", "job_id"])
    op.drop_constraint(op.f("fk_extraction_job_id_job"), "extraction", type_="foreignkey")
    op.create_foreign_key(
        op.f("fk_extraction_job_id_job"),
        "extraction",
        "job",
        ["job_id", "workspace_id", "document_id", "mode"],
        ["id", "workspace_id", "target_id", "mode"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        op.f("fk_job_result_id_extraction"),
        "job",
        "extraction",
        ["result_id", "id"],
        ["id", "job_id"],
    )


def downgrade() -> None:
    op.drop_constraint(op.f("fk_job_result_id_extraction"), "job", type_="foreignkey")
    op.drop_constraint(op.f("fk_extraction_job_id_job"), "extraction", type_="foreignkey")
    op.create_foreign_key(
        op.f("fk_extraction_job_id_job"),
        "extraction",
        "job",
        ["job_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.drop_constraint(op.f("uq_extraction_id_job_id"), "extraction", type_="unique")
    op.drop_constraint(op.f("uq_job_id_workspace_id_target_id_mode"), "job", type_="unique")
    op.drop_constraint(op.f("ck_job_reserved_non_negative"), "job", type_="check")
    op.drop_column("job", "reserved_usd")
    op.drop_table("live_charge")
