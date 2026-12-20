"""Workspaces: every supplier, PO revision, goods receipt, invoice and match outcome belongs to one
(M7.1, ADR-0012).

- ``workspace``: one row per loaded demo case.
- ``workspace_id`` (NOT NULL, ``ON DELETE CASCADE``) on supplier, purchase_order, goods_receipt,
  invoice and match_outcome. Child rows (lines, authorizations, exceptions) belong to their parent.
- The global uniques become per-workspace: ``supplier.tax_id``, ``(po_number, revision)``,
  ``grn_number``, ``invoice.source_document_id`` and ``invoice.ingest_seq``.
- References between workspace rows become composite foreign keys on ``(id, workspace_id)``, so
  the database refuses a PO, invoice or outcome that points into another workspace.

Rows that exist before this migration are kept: they are moved into one workspace with no demo
case ("Data from before workspaces"). Downgrading drops the column; it fails, and changes
nothing, if two workspaces hold values that the global uniques would then refuse.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCOPED = ("supplier", "purchase_order", "goods_receipt", "invoice", "match_outcome")
LEGACY_TITLE = "Data from before workspaces"

# (table, columns, referred table, ondelete): the old single-column foreign keys they replace
# have the same names, because the naming convention uses the first column only.
COMPOSITE_FKS = (
    ("purchase_order", "supplier_id", "supplier", None),
    ("invoice", "supplier_id", "supplier", None),
    ("match_outcome", "invoice_id", "invoice", "CASCADE"),
    ("match_outcome", "purchase_order_id", "purchase_order", None),
    ("match_outcome", "supplier_candidate_id", "supplier", None),
)
OLD_UNIQUES = (
    ("supplier", ("tax_id",)),
    ("purchase_order", ("po_number", "revision")),
    ("goods_receipt", ("grn_number",)),
    ("invoice", ("source_document_id",)),
    ("invoice", ("ingest_seq",)),
)
TARGETS = ("supplier", "purchase_order", "invoice")  # referred to by (id, workspace_id)


def _uq(table: str, columns: Sequence[str]) -> str:
    return f"uq_{table}_{'_'.join(columns)}"


def upgrade() -> None:
    op.create_table(
        "workspace",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("demo_case_id", sa.String(length=500), nullable=True),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=True),
        sa.Column("subject_ingest_seq", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workspace")),
    )
    for table in SCOPED:
        op.add_column(table, sa.Column("workspace_id", sa.Integer(), nullable=True))

    connection = op.get_bind()
    existing = any(
        connection.execute(sa.select(sa.exists().select_from(sa.table(table)))).scalar()
        for table in SCOPED
    )
    if existing:
        workspace = sa.table("workspace", sa.column("id"), sa.column("title"))
        legacy = connection.execute(
            workspace.insert().values(title=LEGACY_TITLE).returning(workspace.c.id)
        ).scalar_one()
        for table in SCOPED:
            connection.execute(
                sa.table(table, sa.column("workspace_id")).update().values(workspace_id=legacy)
            )

    for table in SCOPED:
        op.alter_column(table, "workspace_id", nullable=False)
        op.create_foreign_key(
            op.f(f"fk_{table}_workspace_id_workspace"),
            table,
            "workspace",
            ["workspace_id"],
            ["id"],
            ondelete="CASCADE",
        )
        op.create_index(op.f(f"ix_{table}_workspace_id"), table, ["workspace_id"])

    for table, columns in OLD_UNIQUES:
        op.drop_constraint(op.f(_uq(table, columns)), table, type_="unique")
        op.create_unique_constraint(
            op.f(_uq(table, ("workspace_id", *columns))), table, ["workspace_id", *columns]
        )
    for table in TARGETS:
        op.create_unique_constraint(
            op.f(_uq(table, ("id", "workspace_id"))), table, ["id", "workspace_id"]
        )
    for table, column, referred, ondelete in COMPOSITE_FKS:
        name = op.f(f"fk_{table}_{column}_{referred}")
        op.drop_constraint(name, table, type_="foreignkey")
        op.create_foreign_key(
            name,
            table,
            referred,
            [column, "workspace_id"],
            ["id", "workspace_id"],
            ondelete=ondelete,
        )


def downgrade() -> None:
    for table, column, referred, ondelete in COMPOSITE_FKS:
        name = op.f(f"fk_{table}_{column}_{referred}")
        op.drop_constraint(name, table, type_="foreignkey")
        op.create_foreign_key(name, table, referred, [column], ["id"], ondelete=ondelete)
    for table in TARGETS:
        op.drop_constraint(op.f(_uq(table, ("id", "workspace_id"))), table, type_="unique")
    for table, columns in OLD_UNIQUES:
        op.drop_constraint(op.f(_uq(table, ("workspace_id", *columns))), table, type_="unique")
        op.create_unique_constraint(op.f(_uq(table, columns)), table, list(columns))
    for table in SCOPED:
        op.drop_index(op.f(f"ix_{table}_workspace_id"), table_name=table)
        op.drop_constraint(op.f(f"fk_{table}_workspace_id_workspace"), table, type_="foreignkey")
        op.drop_column(table, "workspace_id")
    op.drop_table("workspace")
