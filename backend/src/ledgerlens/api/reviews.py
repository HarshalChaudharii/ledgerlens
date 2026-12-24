"""Simulated human review of recommendations (M7.4, PRODUCT-SPEC §9).

- ``POST /recommendations/{id}/reviews`` records a decision: accept the recommendation, or
  override it with another label from the closed set and a reason, with the reviewer's name as
  free text (there is no login: ADR-0004). It is appended; nothing is ever edited.
- ``GET /recommendations/{id}/reviews``: its review history, newest first, and what a review may
  choose.
- ``GET /workspaces/{id}/review-queue``: the recommendations of each configuration's latest
  successful run, pending first.

A review has **no side effects**. It changes no invoice, match outcome, exception or
recommendation (the database refuses any update of a recommendation or a review), so the
original recommendation, its evidence and the validator's outcome stay exactly as produced.
Reviews feed the demo, never the evaluation metrics.
"""

from typing import cast

from fastapi import APIRouter, status
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from ledgerlens.api import schemas
from ledgerlens.api.invoices import RowId, _snapshot
from ledgerlens.api.problems import ApiProblem, responses
from ledgerlens.api.views import SessionDep
from ledgerlens.db import models

router = APIRouter(tags=["reviews"])

OVERRIDES: tuple[schemas.OverrideLabel, ...] = cast(
    tuple[schemas.OverrideLabel, ...], models.OVERRIDE_LABELS
)


@router.post(
    "/recommendations/{recommendation_id}/reviews",
    operation_id="recordReview",
    status_code=status.HTTP_201_CREATED,
    responses=responses("not_found", "not_reviewable", "validation_failed"),
)
def record(
    recommendation_id: RowId, body: schemas.RecordReview, session: SessionDep
) -> schemas.ReviewOut:
    """Append a review. It is a record of a human decision for the demo: it pays, posts or
    rejects nothing, and the recommendation it reviews is never changed."""
    with session.begin():
        workspace_id = session.scalar(  # the workspace first: the lock order of delete_workspace
            select(models.Workspace.id)
            .join(
                models.InvestigationRun, models.InvestigationRun.workspace_id == models.Workspace.id
            )
            .join(models.Recommendation, models.Recommendation.run_id == models.InvestigationRun.id)
            .where(models.Recommendation.id == recommendation_id)
            .with_for_update(read=True, of=models.Workspace)
        )
        # Serialize appends to the same recommendation before allocating review ids.
        rec = (
            session.get(models.Recommendation, recommendation_id, with_for_update=True)
            if workspace_id
            else None
        )
        if rec is None:
            raise ApiProblem("not_found", f"recommendation {recommendation_id} does not exist")
        why = _not_reviewable(rec)
        if why is not None:
            raise ApiProblem("not_reviewable", why)
        if body.override_label is not None and body.override_label == rec.final_label:
            raise ApiProblem(
                "validation_failed",
                "an override must choose another label; to agree, accept the recommendation",
            )
        review = models.Review(
            recommendation_id=rec.id,
            reviewed_label=rec.final_label,
            decision=body.decision,
            override_label=body.override_label,
            reason=body.reason,
            reviewer_name=body.reviewer_name,
        )
        session.add(review)
        session.flush()
        session.refresh(review)  # created_at, set by the database
        return review_out(review)


@router.get(
    "/recommendations/{recommendation_id}/reviews",
    operation_id="getReviews",
    responses=responses("not_found"),
)
def history(recommendation_id: RowId, session: SessionDep) -> schemas.ReviewHistory:
    _snapshot(session)
    rec = session.scalars(
        select(models.Recommendation)
        .where(models.Recommendation.id == recommendation_id)
        .options(selectinload(models.Recommendation.reviews))
    ).one_or_none()
    if rec is None:
        raise ApiProblem("not_found", f"recommendation {recommendation_id} does not exist")
    why = _not_reviewable(rec)
    return schemas.ReviewHistory(
        recommendation_id=rec.id,
        final_label=cast(schemas.Label | None, rec.final_label),
        reviewable=why is None,
        reason=why,
        allowed_overrides=[] if why else [label for label in OVERRIDES if label != rec.final_label],
        reviews=[review_out(r) for r in reversed(rec.reviews)],
    )


@router.get(
    "/workspaces/{workspace_id}/review-queue",
    operation_id="getReviewQueue",
    responses=responses("not_found"),
)
def queue(
    workspace_id: RowId, session: SessionDep, state: schemas.ReviewState = "all"
) -> schemas.ReviewQueue:
    """The recommendations of the latest successful run of each configuration on each invoice
    (superseded exceptions have none), pending ones first. Reviews of earlier runs stay in
    those recommendations' history."""
    _snapshot(session)
    if session.get(models.Workspace, workspace_id) is None:
        raise ApiProblem("not_found", f"workspace {workspace_id} does not exist")
    run = models.InvestigationRun
    latest = (
        select(func.max(run.id))
        .where(run.workspace_id == workspace_id, run.status == "succeeded")
        .group_by(run.invoice_id, run.config)
    )
    rows = session.execute(
        select(models.Recommendation, run, models.Invoice)
        .join(run, models.Recommendation.run_id == run.id)
        .join(models.Invoice, models.Invoice.id == run.invoice_id)
        .where(run.id.in_(latest), models.Recommendation.superseded.is_(False))
        .options(selectinload(models.Recommendation.reviews))
        .order_by(models.Invoice.id.desc(), run.config, models.Recommendation.position)
    ).all()
    items = [_item(rec, r, invoice) for rec, r, invoice in rows]
    pending = [i for i in items if i.review is None]
    reviewed = [i for i in items if i.review is not None]
    reviewed.sort(key=lambda i: (i.review.created_at, i.review.id) if i.review else 0, reverse=True)
    chosen = {"pending": pending, "reviewed": reviewed, "all": pending + reviewed}[state]
    return schemas.ReviewQueue(
        workspace_id=workspace_id,
        state=state,
        pending=len(pending),
        reviewed=len(reviewed),
        items=chosen,
    )


# --- helpers -------------------------------------------------------------------------------


def _not_reviewable(rec: models.Recommendation) -> str | None:
    if rec.superseded or rec.final_label is None:
        return "a superseded exception has no recommendation to review (§6.2)"
    return None


def review_out(review: models.Review) -> schemas.ReviewOut:
    return schemas.ReviewOut(
        id=review.id,
        recommendation_id=review.recommendation_id,
        reviewed_label=cast(schemas.Label, review.reviewed_label),
        decision=cast(schemas.ReviewDecision, review.decision),
        override_label=cast(schemas.OverrideLabel | None, review.override_label),
        reason=review.reason,
        reviewer_name=review.reviewer_name,
        created_at=review.created_at,
    )


def current_review(rec: models.Recommendation) -> schemas.ReviewOut | None:
    return review_out(rec.reviews[-1]) if rec.reviews else None


def _item(
    rec: models.Recommendation, run: models.InvestigationRun, invoice: models.Invoice
) -> schemas.QueueItem:
    record = rec.record
    return schemas.QueueItem(
        recommendation_id=rec.id,
        run_id=run.id,
        config=cast(schemas.Config, run.config),
        mode=cast(schemas.InvestigationMode, run.mode),
        model=run.model,
        invoice_id=invoice.id,
        invoice_number=invoice.invoice_number,
        supplier_name=invoice.supplier_name,
        exception_id=rec.exception_id,
        scenario=cast(schemas.Scenario, record["scenario"]),
        final_label=cast(schemas.Label, rec.final_label),
        raw_label=record["raw_label"],
        abstained=record["abstained"],
        finished_at=run.finished_at,
        review=current_review(rec),
        review_count=len(rec.reviews),
    )
