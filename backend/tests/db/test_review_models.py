"""M7.4 review table in the database (`pnpm run check:db`).

Every CHECK constraint of ``review`` rejects a bad row; recommendations and reviews are
immutable (the database refuses any UPDATE, whatever the client); deleting a workspace still
removes its runs, recommendations and reviews."""

from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import Engine, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ledgerlens.db.models import ExceptionRecord, Recommendation, Review, Workspace
from tests.db.test_investigation_models import _graph

pytestmark = pytest.mark.postgres


def _review(recommendation: Recommendation, **fields: Any) -> Review:
    values: dict[str, Any] = {
        "recommendation_id": recommendation.id,
        "reviewed_label": "approve",
        "decision": "accept",
        "override_label": None,
        "reason": None,
        "reviewer_name": "Asha",
        **fields,
    }
    return Review(**values)


OVERRIDE = {"decision": "override", "override_label": "reject_duplicate", "reason": "Same PO"}
BAD_ROWS: list[tuple[str, dict[str, Any]]] = [
    ("ck_review_decision_known", {"decision": "approve"}),
    ("ck_review_reviewed_label_known", {"reviewed_label": "pay"}),
    ("ck_review_override_label_known", {**OVERRIDE, "override_label": "abstain"}),
    ("ck_review_label_iff_override", {**OVERRIDE, "override_label": None}),
    ("ck_review_label_iff_override", {"override_label": "reject_duplicate"}),  # with accept
    ("ck_review_override_has_reason", {**OVERRIDE, "reason": None}),
    ("ck_review_override_has_reason", {**OVERRIDE, "reason": "  "}),
    ("ck_review_override_changes_label", {**OVERRIDE, "override_label": "approve"}),
    ("ck_review_reviewer_named", {"reviewer_name": " "}),
]
REVIEW_TESTED = {name for name, _ in BAD_ROWS}


def test_every_review_constraint_rejects_a_bad_row(migrated_engine: Engine) -> None:
    with Session(migrated_engine) as session, session.begin():
        _, recommendation, _ = _graph(session)
        session.add_all([_review(recommendation), _review(recommendation, **OVERRIDE)])
        session.flush()  # the good rows: an accept, and an override with its reason
        for constraint, fields in BAD_ROWS:
            savepoint = session.begin_nested()
            session.add(_review(recommendation, **fields))
            with pytest.raises(IntegrityError, match=constraint):
                session.flush()
            savepoint.rollback()


def _raw(sql: str) -> Callable[[Session], None]:
    def run(session: Session) -> None:
        session.execute(text(sql))

    return run


@pytest.mark.parametrize(
    "update",
    [
        _raw("UPDATE recommendation SET final_label = 'reject_duplicate'"),
        _raw("UPDATE recommendation SET evidence = '[]'::jsonb, record = '{}'::jsonb"),
        _raw("UPDATE review SET reviewer_name = 'Someone else'"),
        _raw("UPDATE review SET decision = 'override', override_label = 'reject_duplicate'"),
    ],
)
def test_recommendations_and_reviews_cannot_be_rewritten(
    migrated_engine: Engine, update: Callable[[Session], None]
) -> None:
    with Session(migrated_engine) as session, session.begin():
        _, recommendation, _ = _graph(session)
        session.add(_review(recommendation))
        session.flush()
        with pytest.raises(IntegrityError, match="immutable once written"):
            update(session)


def test_deleting_the_workspace_removes_its_reviews(migrated_engine: Engine) -> None:
    with Session(migrated_engine) as session, session.begin():
        run, recommendation, _ = _graph(session)
        session.add(_review(recommendation))
        session.flush()
        session.delete(session.get_one(Workspace, run.workspace_id))
        session.flush()
        assert session.scalar(select(func.count()).select_from(Review)) == 0
        assert session.scalar(select(func.count()).select_from(Recommendation)) == 0


def test_snapshot_must_be_the_actual_reviewable_label(migrated_engine: Engine) -> None:
    with Session(migrated_engine) as session, session.begin():
        _, recommendation, _ = _graph(session)
        # Use a separate exception to keep the run/exception pair unique.
        extra = ExceptionRecord(
            invoice_id=recommendation.run.invoice_id, scenario="quantity_discrepancy", evidence={}
        )
        session.add(extra)
        session.flush()
        hidden = Recommendation(
            run_id=recommendation.run_id,
            exception_id=extra.id,
            position=2,
            exception_key="superseded",
            superseded=True,
            final_label=None,
            record={},
            evidence=[],
        )
        session.add(hidden)
        session.flush()
        for invalid in (
            _review(recommendation, reviewed_label="reject_duplicate"),
            _review(hidden),
        ):
            with (
                pytest.raises(IntegrityError, match="fk_review_recommendation_id_recommendation"),
                session.begin_nested(),
            ):
                session.add(invalid)
                session.flush()


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM review",
        "DELETE FROM recommendation",
        "DELETE FROM investigation_run",
        "DELETE FROM exception",
        "TRUNCATE review",
        "TRUNCATE recommendation CASCADE",
    ],
)
def test_history_survives_individual_deletes(migrated_engine: Engine, sql: str) -> None:
    with Session(migrated_engine) as session, session.begin():
        _, rec, _ = _graph(session)
        session.add(_review(rec))
        session.flush()
        with (
            pytest.raises(IntegrityError, match="retained until workspace deletion"),
            session.begin_nested(),
        ):
            session.execute(text(sql))
        assert session.scalar(select(func.count()).select_from(Review)) == 1
        assert session.scalar(select(func.count()).select_from(Recommendation)) == 1
