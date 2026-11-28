"""Endpoint DSS kondisi saat ini: layar Rekomendasi › Kondisi saat ini (UC-07).

Izin sama dengan DSS per skenario (`baseline:read`). Review dimulai otomatis setelah impor
baseline snapshot; `POST /baseline-dss` menjalankannya ulang untuk snapshot terbaru.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.modules.auth.dependencies import require_permission
from app.modules.auth.models import AppUser
from app.modules.dss.baseline import service
from app.modules.dss.baseline.job import ReviewScheduler, get_review_scheduler
from app.modules.dss.baseline.schemas import CandidateRead, ReviewRead, ReviewSummary
from app.modules.simulasi.scenario_router import SCENARIO_PERMISSION

router = APIRouter(prefix="/baseline-dss", tags=["DSS kondisi saat ini"])

Db = Annotated[Session, Depends(get_db)]
Reader = [Depends(require_permission(SCENARIO_PERMISSION))]
Runner = Annotated[AppUser, Depends(require_permission(SCENARIO_PERMISSION))]
Scheduler = Annotated[ReviewScheduler, Depends(get_review_scheduler)]
CandidateId = Annotated[int, Path(ge=1)]

NOT_FOUND = {
    status.HTTP_404_NOT_FOUND: {
        "description": "Belum ada baseline snapshot (`detail.type = no_snapshot`) atau belum ada "
        "review (`detail.type = no_review`)"
    }
}
RUNNING = {status.HTTP_409_CONFLICT: {"description": "Review masih berjalan"}}


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, service.NoSnapshotError):
        return HTTPException(
            status.HTTP_404_NOT_FOUND, detail={"msg": exc.message, "type": "no_snapshot"}
        )
    if isinstance(exc, service.NoReviewError):
        return HTTPException(
            status.HTTP_404_NOT_FOUND, detail={"msg": exc.message, "type": "no_review"}
        )
    if isinstance(exc, service.CandidateNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, detail=exc.message)
    if isinstance(exc, service.ReviewRunningError):
        return HTTPException(
            status.HTTP_409_CONFLICT, detail={"msg": exc.message, "type": "review_running"}
        )
    raise exc


@router.get(
    "",
    dependencies=Reader,
    response_model=ReviewRead,
    responses=NOT_FOUND,
    summary="Review terakhir: masalah baseline dan kandidat tindakan per masalah",
)
def get_review(db: Db) -> ReviewRead:
    """Selama `pending`/`running`, `problems` kosong dan `completed_candidates` menunjukkan
    kemajuan. `is_stale` true bila review ini untuk snapshot yang lebih lama."""
    try:
        return service.review_read(db)
    except (service.NoSnapshotError, service.NoReviewError) as exc:
        raise _http(exc) from exc


@router.get(
    "/candidates/{candidate_id}",
    dependencies=Reader,
    response_model=CandidateRead,
    responses={status.HTTP_404_NOT_FOUND: {"description": "Kandidat tidak ada"}},
    summary="Rincian satu kandidat: fakta kriteria dan perbandingan KPI lengkap",
)
def get_candidate(db: Db, candidate_id: CandidateId) -> CandidateRead:
    try:
        return service.candidate_read(db, candidate_id)
    except service.CandidateNotFoundError as exc:
        raise _http(exc) from exc


@router.post(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=ReviewSummary,
    responses=NOT_FOUND | RUNNING,
    summary="Jalankan ulang review untuk baseline snapshot terbaru",
)
def restart_review(db: Db, user: Runner, scheduler: Scheduler) -> ReviewSummary:
    try:
        return service.restart(db, user.username, scheduler)
    except (service.NoSnapshotError, service.ReviewRunningError) as exc:
        raise _http(exc) from exc
