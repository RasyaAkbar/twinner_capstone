"""Job latar belakang review DSS kondisi saat ini.

Review dibuat `pending` setelah impor baseline snapshot berhasil (`simulasi.router`) atau lewat
`POST /baseline-dss`, lalu diserahkan ke penjadwal review sehingga respons tidak menunggu.
Job (`run_review_job`):

1. Melewati review yang tidak lagi `pending`, dan membatalkan (`cancelled`) review yang sudah
   digantikan review lebih baru.
2. `running`: mendiagnosis snapshot (`diagnose`), menyusun kandidat setiap masalah
   (`build_candidates`), mensimulasikannya (`run_review`) sambil memperbarui
   `completed_candidates` dan `updated_at` per kandidat, menilai (`rank_review`) dengan bobot
   tersimpan, mereplikasi kandidat teratas setiap masalah bila diminta, lalu menyusun alasannya.
3. `done` dengan masalah dan kandidatnya; `failed` dengan pesannya; `cancelled` bila digantikan
   di tengah jalan.

Penjadwalnya terpisah dari penjadwal sweep DSS per skenario (antrean sendiri), dengan batas
yang sama, DSS_MAX_CONCURRENT_SWEEPS job sekaligus per proses.
"""

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol

from sqlalchemy import func
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.modules.dss.baseline import store
from app.modules.dss.baseline.candidates import build_candidates
from app.modules.dss.baseline.diagnosis import diagnose
from app.modules.dss.baseline.models import DssBaselineReview, ReviewStatus
from app.modules.dss.baseline.reasons import explain
from app.modules.dss.baseline.runner import (
    TOP_REPLICATED,
    replicate,
    run_review,
    total_candidates,
)
from app.modules.dss.baseline.scoring import rank_review
from app.modules.dss.sweep_scoring import ScoringWeights
from app.modules.simulasi import snapshot_service
from app.modules.simulasi.sim_replication import DEFAULT_SEED

logger = logging.getLogger(__name__)


class ReviewScheduler(Protocol):
    def submit(self, review_id: int, sessions: sessionmaker) -> None: ...


class ThreadReviewScheduler:
    """Menjalankan review di thread latar belakang, paling banyak `workers` sekaligus."""

    def __init__(self, workers: int) -> None:
        self.workers = workers
        self._executor: ThreadPoolExecutor | None = None
        self._lock = threading.Lock()

    def submit(self, review_id: int, sessions: sessionmaker) -> None:
        with self._lock:
            if self._executor is None:
                self._executor = ThreadPoolExecutor(
                    max_workers=self.workers, thread_name_prefix="dss-baseline"
                )
        self._executor.submit(run_review_job, review_id, sessions)


class InlineReviewScheduler:
    """Menjalankan review langsung di dalam permintaan (tes)."""

    def submit(self, review_id: int, sessions: sessionmaker) -> None:
        run_review_job(review_id, sessions)


class NoReviewScheduler:
    """Tidak menjalankan apa pun; review tetap `pending` (tes yang tidak memeriksa DSS)."""

    def submit(self, review_id: int, sessions: sessionmaker) -> None:
        return None


_default: ThreadReviewScheduler | None = None
_default_lock = threading.Lock()


def get_review_scheduler() -> ReviewScheduler:
    """Dependency FastAPI; tes menggantinya dengan `InlineReviewScheduler` atau
    `NoReviewScheduler`."""
    global _default
    with _default_lock:
        if _default is None:
            _default = ThreadReviewScheduler(get_settings().dss_max_concurrent_sweeps)
    return _default


class _Cancelled(Exception):
    pass


def run_review_job(
    review_id: int, sessions: sessionmaker, settings: Settings | None = None
) -> None:
    settings = settings or get_settings()
    began = time.perf_counter()
    with sessions() as db:
        review = db.get(DssBaselineReview, review_id)
        if review is None or review.status != ReviewStatus.PENDING:
            return
        if store.superseded(db, review):
            _finish(db, review, ReviewStatus.CANCELLED, store.SUPERSEDED, began)
            return
        review.status = ReviewStatus.RUNNING.value
        review.started_at = func.now()
        review.updated_at = func.now()
        db.commit()
        try:
            _run(db, review, settings)
        except _Cancelled:
            db.rollback()
            _finish(db, review, ReviewStatus.CANCELLED, store.SUPERSEDED, began)
        except Exception as exc:
            logger.exception("Review DSS baseline %s gagal", review_id)
            db.rollback()
            _finish(db, review, ReviewStatus.FAILED, str(exc) or repr(exc), began)
        else:
            _finish(db, review, ReviewStatus.DONE, None, began)


def _run(db: Session, review: DssBaselineReview, settings: Settings) -> None:
    snapshot = snapshot_service.load_snapshot(db, review.snapshot_id)
    diagnosis = diagnose(snapshot, max_problems=settings.dss_baseline_max_problems)
    sets = build_candidates(diagnosis, max_candidates=settings.dss_max_candidates)
    review.start_date = diagnosis.baseline.start_date
    review.end_date = diagnosis.until
    review.total_problems = len(diagnosis.problems)
    review.omitted_problems = diagnosis.omitted
    review.no_action_needed = diagnosis.no_action_needed
    review.total_candidates = total_candidates(sets)
    review.updated_at = func.now()
    db.commit()

    def progress(done: int, total: int) -> None:
        if store.superseded(db, review):
            raise _Cancelled
        review.completed_candidates = done
        review.updated_at = func.now()
        db.commit()

    replication = review.replication or {}
    result = run_review(
        diagnosis,
        sets,
        runs=replication.get("runs"),
        seed=replication.get("seed", DEFAULT_SEED),
        progress=progress,
    )
    rankings = rank_review(result, ScoringWeights(**review.weights))
    replicate(result, [run for ranking in rankings for run in ranking.top(TOP_REPLICATED)])
    reasons = explain(result, rankings)
    if store.superseded(db, review):
        raise _Cancelled
    store.save_results(db, review, result, rankings, reasons)


def _finish(
    db: Session, review: DssBaselineReview, status: ReviewStatus, error: str | None, began: float
) -> None:
    review.status = status.value
    review.error = error
    review.finished_at = func.now()
    review.updated_at = func.now()
    review.duration_ms = round((time.perf_counter() - began) * 1000)
    db.commit()
