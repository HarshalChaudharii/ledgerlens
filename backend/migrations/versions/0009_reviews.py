"""Simulated human review of recommendations (M7.4, PRODUCT-SPEC §9, ADR-0012).

- ``review``: one human decision on one recommendation: accept it, or override it with another
  label from the closed set and a reason, with a free-text reviewer name and a timestamp. It
  keeps the label it reviewed (``reviewed_label``), so each decision reads on its own. Reviews
  are append-only: the latest one is the current state, and earlier ones stay as history.
- Recommendations and reviews are **immutable** once written: a trigger refuses every UPDATE of
  either table, so a review can never rewrite the recommendation, its evidence or its
  validator outcome, and nobody can edit a review after the fact. Deleting a workspace still
  removes both (cascades are deletes, not updates).
- A review changes nothing else: no invoice disposition, no match outcome, no payment.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LABELS = (
    "approve",
    "hold_for_credit_note",
    "hold_pending_receipt",
    "reject_duplicate",
    "escalate_missing_authorization",
    "request_po_amendment",
    "abstain",
)
OVERRIDE_LABELS = tuple(label for label in LABELS if label != "abstain")


def _one_of(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


IMMUTABLE = """
CREATE FUNCTION ledgerlens_refuse_update() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% rows are immutable once written', TG_TABLE_NAME
        USING ERRCODE = 'restrict_violation';
END
$$
"""


def upgrade() -> None:
    op.create_table(
        "review",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("recommendation_id", sa.Integer(), nullable=False),
        sa.Column("reviewed_label", sa.String(length=40), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("override_label", sa.String(length=40), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("reviewer_name", sa.String(length=200), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            _one_of("decision", ("accept", "override")), name=op.f("ck_review_decision_known")
        ),
        sa.CheckConstraint(
            _one_of("reviewed_label", LABELS), name=op.f("ck_review_reviewed_label_known")
        ),
        sa.CheckConstraint(
            _one_of("override_label", OVERRIDE_LABELS), name=op.f("ck_review_override_label_known")
        ),
        sa.CheckConstraint(
            "(decision = 'override') = (override_label IS NOT NULL)",
            name=op.f("ck_review_label_iff_override"),
        ),
        sa.CheckConstraint(
            "decision <> 'override' OR btrim(coalesce(reason, '')) <> ''",
            name=op.f("ck_review_override_has_reason"),
        ),
        sa.CheckConstraint(
            "override_label IS DISTINCT FROM reviewed_label",
            name=op.f("ck_review_override_changes_label"),
        ),
        sa.CheckConstraint("btrim(reviewer_name) <> ''", name=op.f("ck_review_reviewer_named")),
        sa.ForeignKeyConstraint(
            ["recommendation_id"],
            ["recommendation.id"],
            name=op.f("fk_review_recommendation_id_recommendation"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review")),
    )
    op.create_index(op.f("ix_review_recommendation_id"), "review", ["recommendation_id"])
    op.execute(IMMUTABLE)
    for table in ("recommendation", "review"):
        op.execute(
            f"CREATE TRIGGER {table}_immutable BEFORE UPDATE ON {table}"
            " FOR EACH ROW EXECUTE FUNCTION ledgerlens_refuse_update()"
        )


def downgrade() -> None:
    for table in ("recommendation", "review"):
        op.execute(f"DROP TRIGGER {table}_immutable ON {table}")
    op.execute("DROP FUNCTION ledgerlens_refuse_update()")
    op.drop_index(op.f("ix_review_recommendation_id"), table_name="review")
    op.drop_table("review")
