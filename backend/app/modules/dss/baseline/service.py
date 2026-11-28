"""Isi API DSS kondisi saat ini: review terakhir, rincian kandidat, jalankan ulang."""

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.modules.dss.baseline import store
from app.modules.dss.baseline.job import ReviewScheduler
from app.modules.dss.baseline.models import (
    DssBaselineCandidate,
    DssBaselineProblem,
    DssBaselineReview,
)
from app.modules.dss.baseline.schemas import (
    CandidateRead,
    CandidateSummary,
    ProblemRead,
    ReviewRead,
    ReviewSummary,
)
from app.modules.dss.sweep_job import job_sessions
from app.modules.simulasi import snapshot_service
from app.modules.simulasi.snapshot_models import BaselineSnapshot

logger = logging.getLogger(__name__)


class NoSnapshotError(Exception):
    message = "Belum ada baseline snapshot; impor snapshot lebih dulu"


class NoReviewError(Exception):
    message = "Belum ada rekomendasi kondisi saat ini; jalankan lewat POST /baseline-dss"


class ReviewRunningError(Exception):
    message = "Review kondisi saat ini masih berjalan"


class CandidateNotFoundError(Exception):
    def __init__(self, candidate_id: int) -> None:
        super().__init__(f"Kandidat {candidate_id} tidak ada")
        self.message = str(self)


def review_read(db: Session) -> ReviewRead:
    current = _current_snapshot(db)
    review = store.latest_review(db)
    if review is None:
        raise NoReviewError
    snapshot = db.get(BaselineSnapshot, review.snapshot_id)
    assert snapshot is not None  # review terhapus bersama snapshot-nya
    problems = list(
        db.scalars(
            select(DssBaselineProblem)
            .where(DssBaselineProblem.review_id == review.review_id)
            .order_by(DssBaselineProblem.position)
        )
    )
    by_problem: dict[int, list[DssBaselineCandidate]] = {p.problem_id: [] for p in problems}
    if problems:
        rows = db.scalars(
            select(DssBaselineCandidate)
            .where(DssBaselineCandidate.problem_id.in_(by_problem))
            .order_by(
                DssBaselineCandidate.rank.is_(None),
                DssBaselineCandidate.rank,
                DssBaselineCandidate.position,
            )
        )
        for row in rows:
            by_problem[row.problem_id].append(row)
    return ReviewRead(
        **_summary(review).model_dump(),
        data_source=snapshot.data_source,
        current_snapshot_id=current,
        is_stale=review.snapshot_id != current,
        weights=review.weights,
        problems=[_problem(problem, by_problem[problem.problem_id]) for problem in problems],
    )


def candidate_read(db: Session, candidate_id: int) -> CandidateRead:
    row = db.get(DssBaselineCandidate, candidate_id)
    problem = db.get(DssBaselineProblem, row.problem_id) if row is not None else None
    if row is None or problem is None:
        raise CandidateNotFoundError(candidate_id)
    return CandidateRead(
        **_candidate_fields(row),
        problem_id=row.problem_id,
        review_id=problem.review_id,
        actions=row.actions,
        criteria_facts={key: value.get("facts", {}) for key, value in row.criteria.items()},
        vs_baseline=row.vs_baseline,
        replication=row.replication,
        duration_ms=row.duration_ms,
    )


def restart(db: Session, username: str | None, scheduler: ReviewScheduler) -> ReviewSummary:
    """Review baru untuk snapshot terbaru, misalnya setelah review sebelumnya gagal."""
    current = _current_snapshot(db)
    previous = store.latest_review(db)
    if previous is not None and previous.status in store.ACTIVE:
        raise ReviewRunningError
    review = store.start_review(db, current, username)
    scheduler.submit(review.review_id, job_sessions(db))
    db.refresh(review)
    return _summary(review)


def start_after_import(
    db: Session, scheduler: ReviewScheduler, snapshot_id: int, username: str | None
) -> int | None:
    """Review untuk snapshot yang baru diimpor; kegagalannya tidak menggagalkan impor."""
    try:
        review = store.start_review(db, snapshot_id, username)
    except SQLAlchemyError:
        logger.warning(
            "Review DSS untuk snapshot %s tidak dapat dibuat", snapshot_id, exc_info=True
        )
        db.rollback()
        return None
    scheduler.submit(review.review_id, job_sessions(db))
    return review.review_id


def _current_snapshot(db: Session) -> int:
    current = snapshot_service.current_snapshot_id(db)
    if current is None:
        raise NoSnapshotError
    return current


def _summary(review: DssBaselineReview) -> ReviewSummary:
    return ReviewSummary(
        review_id=review.review_id,
        snapshot_id=review.snapshot_id,
        status=review.status,
        start_date=review.start_date,
        end_date=review.end_date,
        total_problems=review.total_problems,
        omitted_problems=review.omitted_problems,
        total_candidates=review.total_candidates,
        completed_candidates=review.completed_candidates,
        no_action_needed=review.no_action_needed,
        replication=review.replication,
        error=review.error,
        created_by=review.created_by,
        created_at=review.created_at,
        started_at=review.started_at,
        finished_at=review.finished_at,
        duration_ms=review.duration_ms,
    )


def _problem(problem: DssBaselineProblem, rows: list[DssBaselineCandidate]) -> ProblemRead:
    top = next((row for row in rows if row.rank == 1), None)
    recommended = (
        top.candidate_id
        if top is not None and not top.is_current and problem.no_suitable_candidate is False
        else None
    )
    return ProblemRead(
        problem_id=problem.problem_id,
        position=problem.position,
        kind=problem.kind,
        subject_id=problem.subject_id,
        label=problem.label,
        severity=problem.severity,
        summary=problem.summary,
        facts=problem.facts,
        task_ids=problem.task_ids,
        start_date=problem.start_date,
        end_date=problem.end_date,
        extra_days=problem.extra_days,
        no_lever=problem.no_lever,
        truncated=problem.omitted_candidates > 0,
        omitted_candidates=problem.omitted_candidates,
        no_suitable_candidate=problem.no_suitable_candidate,
        recommended_candidate_id=recommended,
        candidates=[CandidateSummary(**_candidate_fields(row)) for row in rows],
    )


def _candidate_fields(row: DssBaselineCandidate) -> dict[str, Any]:
    effect = row.criteria.get("kpi_effect", {}).get("facts", {})
    return {
        "candidate_id": row.candidate_id,
        "position": row.position,
        "rank": row.rank,
        "status": row.status,
        "resource_id": row.resource_id,
        "from_resource_id": row.from_resource_id,
        "label": row.label,
        "is_current": row.is_current,
        "score": row.score,
        "criteria": {key: value.get("score") for key, value in row.criteria.items()},
        "resolved": effect.get("resolved"),
        "extra_days": effect.get("extra_days"),
        "improves_problem": bool(effect.get("improves_problem", False)),
        "worsens_problem": bool(effect.get("worsens_problem", False)),
        "reason": row.reason,
        "error": row.error,
        "replicated": row.replication is not None,
    }
