from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.modules.auth.dependencies import require_permission
from app.modules.auth.models import AppUser
from app.modules.auth.permissions import Perm
from app.modules.dss.baseline import service as dss_baseline
from app.modules.dss.baseline.job import ReviewScheduler, get_review_scheduler
from app.modules.simulasi import snapshot_service as service
from app.modules.simulasi.scenario_router import router as scenario_router
from app.modules.simulasi.simulation_router import router as simulation_router
from app.modules.simulasi.snapshot_schemas import (
    BaselineSnapshotData,
    SnapshotFromDatabaseRequest,
    SnapshotImportRequest,
    SnapshotImportResult,
    SnapshotSummary,
)

router = APIRouter(prefix="/simulasi", tags=["Simulasi"])

Db = Annotated[Session, Depends(get_db)]
# Impor baseline = pekerjaan impor data (Administrator Data). Membaca baseline = pengambil
# keputusan UC-01 (Kaur/Asman, System Analyst), sama dengan izin halaman baseline.
Importer = Annotated[AppUser, Depends(require_permission(Perm.IMPORT_RUN))]
SNAPSHOT_READ = [Depends(require_permission(Perm.BASELINE_READ))]
NOT_FOUND = {status.HTTP_404_NOT_FOUND: {"description": "Snapshot tidak ada"}}


def _not_found(exc: service.SnapshotNotFoundError) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, detail=exc.message)


@router.post(
    "/baseline-snapshots/import",
    response_model=SnapshotImportResult,
    summary="Impor 11 CSV final sources sebagai baseline snapshot baru (periksa dulu dengan "
    "dry_run)",
)
def import_baseline_snapshot(
    db: Db,
    user: Importer,
    payload: SnapshotImportRequest,
    scheduler: Annotated[ReviewScheduler, Depends(get_review_scheduler)],
) -> SnapshotImportResult:
    """Kesebelas berkas diperiksa lebih dulu. Bila ada satu kesalahan, tidak ada yang disimpan
    dan `errors` berisi kesalahan per berkas dan baris. Impor yang berhasil selalu membuat
    snapshot baru yang menjadi snapshot terbaru; snapshot lama tidak diubah.

    Setelah impor yang disimpan, review DSS kondisi saat ini dimulai di latar belakang
    (`dss_review_id`); hasilnya di `GET /baseline-dss`."""
    result = service.import_snapshot(db, payload, imported_by=user.username)
    if result.applied and result.snapshot is not None:
        result.dss_review_id = dss_baseline.start_after_import(
            db, scheduler, result.snapshot.snapshot_id, user.username
        )
    return result


@router.post(
    "/baseline-snapshots/import-from-db",
    response_model=SnapshotImportResult,
    summary="Bekukan final sources D-01 s.d. D-11 di basis data bersama sebagai baseline "
    "snapshot baru (periksa dulu dengan dry_run)",
)
def import_baseline_snapshot_from_database(
    db: Db,
    user: Importer,
    payload: SnapshotFromDatabaseRequest,
    scheduler: Annotated[ReviewScheduler, Depends(get_review_scheduler)],
) -> SnapshotImportResult:
    """Sama dengan impor CSV, tetapi isinya dibaca langsung dari tabel J&C di schema `public`.
    Pemeriksaan, snapshot baru, dan review DSS setelahnya sama persis."""
    result = service.import_snapshot_from_database(db, payload, imported_by=user.username)
    if result.applied and result.snapshot is not None:
        result.dss_review_id = dss_baseline.start_after_import(
            db, scheduler, result.snapshot.snapshot_id, user.username
        )
    return result


@router.get(
    "/baseline-snapshots",
    dependencies=SNAPSHOT_READ,
    response_model=list[SnapshotSummary],
    summary="Daftar baseline snapshot, terbaru lebih dulu",
)
def list_baseline_snapshots(
    db: Db, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[SnapshotSummary]:
    return service.list_snapshots(db, limit)


@router.get(
    "/baseline-snapshots/current",
    dependencies=SNAPSHOT_READ,
    response_model=BaselineSnapshotData,
    responses=NOT_FOUND,
    summary="Snapshot terbaru lengkap: proyek, task, dependency, penugasan, kapasitas, "
    "ketidakhadiran, hari libur",
)
def get_current_baseline_snapshot(db: Db) -> BaselineSnapshotData:
    try:
        return service.load_snapshot(db)
    except service.SnapshotNotFoundError as exc:
        raise _not_found(exc) from exc


@router.get(
    "/baseline-snapshots/{snapshot_id}",
    dependencies=SNAPSHOT_READ,
    response_model=BaselineSnapshotData,
    responses=NOT_FOUND,
    summary="Satu baseline snapshot lengkap",
)
def get_baseline_snapshot(db: Db, snapshot_id: Annotated[int, Path(ge=1)]) -> BaselineSnapshotData:
    try:
        return service.load_snapshot(db, snapshot_id)
    except service.SnapshotNotFoundError as exc:
        raise _not_found(exc) from exc


# Scenario Manager (SCRUM-22): /simulasi/scenarios/...
router.include_router(scenario_router)
# Menjalankan simulasi dan hasilnya (SCRUM-28, SCRUM-29): /simulasi/scenarios/{id}/run, /result
router.include_router(simulation_router)
