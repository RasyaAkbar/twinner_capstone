"""Skema API DSS kondisi saat ini: layar Rekomendasi › Kondisi saat ini (UC-07)."""

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field

from app.modules.dss.baseline.diagnosis import ProblemKind
from app.modules.dss.baseline.models import ReviewStatus
from app.modules.evaluasi.schemas import KpiEvaluationItem
from app.modules.simulasi.snapshot_schemas import DataSource

CRITERIA_DESCRIPTION = (
    "Nilai 0..1 per kriteria: role_match, available_capacity, current_work, kpi_effect; "
    "kosong berarti tidak berlaku (Tanpa tindakan)"
)


class ReviewSummary(BaseModel):
    """Status dan kemajuan satu review."""

    review_id: int
    snapshot_id: int = Field(description="Baseline snapshot yang didiagnosis")
    status: ReviewStatus = Field(
        description="pending, running, done, failed (lihat `error`), atau cancelled (digantikan "
        "review yang lebih baru)"
    )
    start_date: date | None = Field(description="Tanggal mulai simulasi baseline")
    end_date: date | None = Field(description="Hari kerja terakhir baseline")
    total_problems: int = Field(description="Masalah yang diberi kandidat")
    omitted_problems: int = Field(description="Masalah lain yang tidak diberi kandidat (batas)")
    total_candidates: int = Field(description="Kandidat yang disimulasikan di semua masalah")
    completed_candidates: int
    no_action_needed: bool | None = Field(
        description="Baseline tidak punya keterlambatan proyek maupun beban berlebih"
    )
    replication: dict[str, int] | None = Field(
        description="runs dan seed replikasi Monte Carlo kandidat teratas; kosong = deterministik"
    )
    error: str | None
    created_by: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    duration_ms: int | None


class CandidateSummary(BaseModel):
    candidate_id: int
    position: int = Field(description="Urutan kandidat; Tanpa tindakan di posisi 0")
    rank: int | None = Field(description="Peringkat di masalahnya; kosong bila dikecualikan/gagal")
    status: str = Field(description="done, failed, atau excluded")
    resource_id: str | None = Field(description="Anggota yang mengambil task")
    from_resource_id: str | None = Field(description="Pemilik task sebelum dialihkan")
    label: str
    is_current: bool = Field(description="Tanpa tindakan (baseline apa adanya)")
    score: float | None = Field(description="Skor total 0..1")
    criteria: dict[str, float | None] = Field(description=CRITERIA_DESCRIPTION)
    resolved: bool | None = Field(description="Masalah hilang bila kandidat ini dijalankan")
    extra_days: int | None = Field(
        description="Keterlambatan proyek: hari kerja yang masih perlu ditambahkan ke target"
    )
    improves_problem: bool = Field(
        description="Masalahnya membaik dibandingkan Tanpa tindakan; syarat untuk disarankan"
    )
    worsens_problem: bool = Field(
        description="Masalahnya lebih buruk dari Tanpa tindakan; selalu di bawah Tanpa tindakan"
    )
    reason: str
    error: str | None = Field(description="Alasan dikecualikan atau pesan kegagalan")
    replicated: bool = Field(description="Mendapat replikasi Monte Carlo")


class ProblemRead(BaseModel):
    problem_id: int
    position: int = Field(description="Urutan diagnosis: proyek terlambat, lalu beban berlebih")
    kind: ProblemKind
    subject_id: str = Field(description="project_id atau resource_id")
    label: str
    severity: float
    summary: str
    facts: dict[str, Any]
    task_ids: list[str] = Field(description="Task di balik masalah")
    start_date: date
    end_date: date
    extra_days: int | None = Field(
        description="Hari kerja yang perlu ditambahkan ke target bila tidak ada tindakan"
    )
    no_lever: str | None = Field(description="Alasan tidak ada tindakan yang dapat dicoba")
    truncated: bool
    omitted_candidates: int
    no_suitable_candidate: bool | None = Field(
        description="Tidak ada kandidat yang lebih baik dari Tanpa tindakan"
    )
    recommended_candidate_id: int | None = Field(
        description="Kandidat teratas bila lebih baik dari Tanpa tindakan"
    )
    candidates: list[CandidateSummary] = Field(
        description="Kandidat yang dinilai menurut peringkat, lalu yang dikecualikan atau gagal"
    )


class ReviewRead(ReviewSummary):
    """Isi layar Rekomendasi kondisi saat ini."""

    data_source: DataSource = Field(description="Asal data baseline: synthetic atau puti")
    current_snapshot_id: int
    is_stale: bool = Field(description="Review ini untuk snapshot yang bukan snapshot terbaru")
    weights: dict[str, float] = Field(description="Bobot kriteria yang dipakai penilaian")
    problems: list[ProblemRead] = Field(description="Kosong selama pending/running")


class CandidateRead(CandidateSummary):
    """Rincian satu kandidat: fakta kriteria dan perbandingan KPI lengkap."""

    problem_id: int
    review_id: int
    actions: list[dict[str, Any]] = Field(description="Pengalihan task di atas baseline")
    criteria_facts: dict[str, dict[str, Any]] = Field(
        description="Fakta mentah setiap kriteria, dasar kalimat alasan"
    )
    vs_baseline: list[KpiEvaluationItem] = Field(description="KPI kandidat terhadap baseline")
    replication: dict[str, int] | None = Field(description="runs dan seed replikasi Monte Carlo")
    duration_ms: int
