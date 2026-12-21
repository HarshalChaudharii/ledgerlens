"""Keep review snapshots tied to the recommendation and retain them until workspace deletion.

Revision ID: 0010
Revises: 0009
"""

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | None = None
depends_on: str | None = None

FK = "fk_review_recommendation_id_recommendation"
UNIQUE = "uq_recommendation_id_final_label"

# Cascades run after the parent row has been removed. Check the actual parent instead
# of trigger depth, which also counts unrelated triggers. Protect the run itself so
# deleting a run or its invoice cannot silently erase a recommendation's history.
GUARD = """
CREATE FUNCTION ledgerlens_retain_review_history() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'TRUNCATE' THEN
        -- Allow resetting empty tables and their sequences in a fresh test database.
        IF TG_TABLE_NAME = 'review' AND NOT EXISTS (SELECT 1 FROM review)
            THEN RETURN NULL; END IF;
        IF TG_TABLE_NAME = 'recommendation' AND NOT EXISTS (SELECT 1 FROM recommendation)
            THEN RETURN NULL; END IF;
    ELSIF TG_TABLE_NAME = 'review' THEN
        IF NOT EXISTS (SELECT 1 FROM recommendation WHERE id = OLD.recommendation_id)
            THEN RETURN OLD; END IF;
    ELSIF TG_TABLE_NAME = 'recommendation' THEN
        IF NOT EXISTS (
            SELECT 1 FROM investigation_run r JOIN workspace w ON w.id = r.workspace_id
            WHERE r.id = OLD.run_id
        ) THEN RETURN OLD; END IF;
    ELSE
        IF NOT EXISTS (SELECT 1 FROM workspace WHERE id = OLD.workspace_id)
            OR NOT EXISTS (SELECT 1 FROM recommendation WHERE run_id = OLD.id)
            THEN RETURN OLD; END IF;
    END IF;
    RAISE EXCEPTION 'review history is retained until workspace deletion'
        USING ERRCODE = 'restrict_violation';
END
$$
"""


def upgrade() -> None:
    # Check all existing rows as well. Never guess or rewrite a historical label.
    op.create_unique_constraint(UNIQUE, "recommendation", ["id", "final_label"])
    op.drop_constraint(FK, "review", type_="foreignkey")
    op.create_foreign_key(
        FK,
        "review",
        "recommendation",
        ["recommendation_id", "reviewed_label"],
        ["id", "final_label"],
        ondelete="CASCADE",
    )
    op.execute(GUARD)
    for table in ("investigation_run", "recommendation", "review"):
        op.execute(
            f"CREATE TRIGGER {table}_retain_history BEFORE DELETE ON {table}"
            " FOR EACH ROW EXECUTE FUNCTION ledgerlens_retain_review_history()"
        )
    for table in ("recommendation", "review"):
        op.execute(
            f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table}"
            " FOR EACH STATEMENT EXECUTE FUNCTION ledgerlens_retain_review_history()"
        )


def downgrade() -> None:
    for table in ("recommendation", "review"):
        op.execute(f"DROP TRIGGER {table}_no_truncate ON {table}")
    for table in ("investigation_run", "recommendation", "review"):
        op.execute(f"DROP TRIGGER {table}_retain_history ON {table}")
    op.execute("DROP FUNCTION ledgerlens_retain_review_history()")
    op.drop_constraint(FK, "review", type_="foreignkey")
    op.create_foreign_key(
        FK, "review", "recommendation", ["recommendation_id"], ["id"], ondelete="CASCADE"
    )
    op.drop_constraint(UNIQUE, "recommendation", type_="unique")
