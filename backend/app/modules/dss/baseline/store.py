"""Penyimpanan review DSS kondisi saat ini untuk job latar belakang dan API.

- `start_review` membuat review `pending` untuk satu baseline snapshot; job menjalankannya.
- Hanya review terbaru yang dibaca. Review yang lebih lama digantikan: job-nya berhenti pada
  kandidat berikutnya dan statusnya `cancelled`. Review baru dibuat setelah setiap impor
  snapshot, jadi review terbaru hampir selalu untuk snapshot terbaru.
- Review `pending` atau `running` yang `updated_at`-nya lebih tua dari DSS_SWEEP_STALE_MINUTES
  dianggap terhenti dan ditutup `failed` saat dibaca, sama dengan sweep DSS per skenario.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.modules.dss.baseline.models import (
    DssBaselineCandidate,
    DssBaselineProblem,
    DssBaselineReview,
    ReviewStatus,
)
from app.modules.dss.baseline.runner import CandidateStatus, ReviewRun
from app.modules.dss.baseline.scoring import ProblemRanking
from app.modules.dss.sweep_service import weights_from
from app.modules.simulasi.sim_replication import DEFAULT_SEED

ACTIVE = (ReviewStatus.PENDING.value, ReviewStatus.RUNNING.value)
SUPERSEDED = "Digantikan review yang lebih baru"


def start_review(
    db: Session, snapshot_id: int, username: str | None, settings: Settings | None = None
) -> DssBaselineReview:
    """Review `pending` baru untuk snapshot `snapshot_id`; job-nya dijadwalkan pemanggil."""
    settings = settings or get_settings()
    runs = settings.dss_baseline_replications
    review = DssBaselineReview(
        snapshot_id=snapshot_id,
        weights=weights_from(settings).as_json(),
        replication={"runs": runs, "seed": DEFAULT_SEED} if runs else None,
        created_by=username,
    )
    db.add(review)
    db.commit()
    db.refresh(review)
    return review


def latest_review(db: Session) -> DssBaselineReview | None:
    """Review terbaru; yang terhenti ditutup `failed` lebih dulu."""
    review = db.scalar(
        select(DssBaselineReview).order_by(DssBaselineReview.review_id.desc()).limit(1)
    )
    if review is not None:
        close_if_stale(db, review)
    return review


def close_if_stale(
    db: Session, review: DssBaselineReview, settings: Settings | None = None
) -> bool:
    minutes = (settings or get_settings()).dss_sweep_stale_minutes
    if review.status not in ACTIVE:
        return False
    if review.updated_at >= datetime.now(UTC) - timedelta(minutes=minutes):
        return False
    review.status = ReviewStatus.FAILED.value
    review.error = (
        f"Terhenti tanpa kemajuan lebih dari {minutes} menit (proses mati?); jalankan ulang"
    )
    review.finished_at = func.now()
    review.updated_at = func.now()
    db.commit()
    db.refresh(review)
    return True


def superseded(db: Session, review: DssBaselineReview) -> bool:
    newer = db.scalar(
        select(DssBaselineReview.review_id)
        .where(DssBaselineReview.review_id > review.review_id)
        .limit(1)
    )
    return newer is not None


def save_results(
    db: Session,
    review: DssBaselineReview,
    result: ReviewRun,
    rankings: list[ProblemRanking],
    reasons: list[list[str]],
) -> None:
    """Simpan setiap masalah dan kandidatnya (urutan `result.problems`)."""
    for position, (problem_run, ranking, texts) in enumerate(
        zip(result.problems, rankings, reasons, strict=True)
    ):
        problem = problem_run.candidates.problem
        row = DssBaselineProblem(
            review_id=review.review_id,
            position=position,
            kind=problem.kind.value,
            subject_id=problem.subject_id,
            label=problem.label[:300],
            severity=problem.severity,
            summary=problem.summary,
            facts=problem.facts,
            task_ids=list(problem.task_ids),
            start_date=problem.start,
            end_date=problem.end,
            extra_days=problem.extra_days,
            no_lever=problem_run.candidates.no_lever,
            omitted_candidates=problem_run.candidates.omitted,
            no_suitable_candidate=ranking.no_suitable_candidate,
        )
        db.add(row)
        db.flush()
        scored = {id(candidate.result): candidate for candidate in ranking.candidates}
        for index, (run, reason) in enumerate(zip(problem_run.results, texts, strict=True)):
            candidate = run.candidate
            rated = scored.get(id(run))
            db.add(
                DssBaselineCandidate(
                    problem_id=row.problem_id,
                    position=index,
                    rank=rated.rank if rated else None,
                    status=run.status.value,
                    resource_id=candidate.value,
                    from_resource_id=candidate.from_resource_id,
                    label=candidate.label[:300],
                    is_current=candidate.is_current,
                    actions=[action.as_json() for action in candidate.actions],
                    error=run.error if run.status != CandidateStatus.DONE else None,
                    score=rated.score if rated else None,
                    criteria=(
                        {
                            criterion.value: {"score": value.score, "facts": value.facts}
                            for criterion, value in rated.criteria.items()
                        }
                        if rated
                        else {}
                    ),
                    vs_baseline=[item.model_dump(mode="json") for item in run.vs_baseline],
                    reason=reason,
                    replication=(
                        {"runs": run.replication.runs, "seed": run.replication.seed}
                        if run.replication
                        else None
                    ),
                    duration_ms=run.duration_ms,
                )
            )
    review.completed_candidates = review.total_candidates
