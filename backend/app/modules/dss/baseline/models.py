"""Hasil DSS kondisi saat ini, di schema `twinner` (migrasi 0026).

- `dss_baseline_review`: satu baris per review, yaitu satu kali DSS mendiagnosis satu baseline
  snapshot dan mencoba tindakan untuk setiap masalahnya. Statusnya sama dengan sweep DSS per
  skenario: `pending`, `running`, `done`, `failed`, `cancelled` (digantikan review yang lebih
  baru).
- `dss_baseline_problem`: satu baris per masalah yang ditemukan, urut `position` (urutan
  diagnosis), beserta faktanya dan penanda hasil penilaiannya.
- `dss_baseline_candidate`: satu baris per kandidat tindakan sebuah masalah; "Tanpa tindakan"
  di posisi 0. KPI kandidat terhadap baseline (`vs_baseline`) disimpan dalam bentuk
  `KpiEvaluationItem` modul Evaluasi.

Hanya review terbaru yang dibaca API; review lama tetap sebagai riwayat. Review terhapus
bersama snapshot-nya. DATA_CONTRACT bagian 4: tabel ini tidak punya foreign key ke schema
`public`.
"""

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.modules.dss.baseline.diagnosis import ProblemKind
from app.modules.dss.models import CANDIDATE_STATUSES, SweepStatus
from app.modules.simulasi.snapshot_models import SCHEMA

# Status review sama dengan status sweep DSS per skenario.
ReviewStatus = SweepStatus


def _one_of(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class DssBaselineReview(Base):
    __tablename__ = "dss_baseline_review"
    __table_args__ = (
        CheckConstraint(_one_of("status", tuple(ReviewStatus)), name="status_valid"),
        CheckConstraint("total_problems >= 0", name="total_problems_min"),
        CheckConstraint("omitted_problems >= 0", name="omitted_problems_min"),
        CheckConstraint("total_candidates >= 0", name="total_candidates_min"),
        CheckConstraint(
            "completed_candidates >= 0 AND completed_candidates <= total_candidates",
            name="completed_candidates_range",
        ),
        CheckConstraint("jsonb_typeof(weights) = 'object'", name="weights_is_object"),
        CheckConstraint(
            "replication IS NULL OR jsonb_typeof(replication) = 'object'",
            name="replication_is_object",
        ),
        CheckConstraint("duration_ms IS NULL OR duration_ms >= 0", name="duration_ms_min"),
        {"schema": SCHEMA},
    )

    review_id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey(f"{SCHEMA}.baseline_snapshot.snapshot_id", ondelete="CASCADE")
    )
    status: Mapped[str] = mapped_column(String(20), server_default=ReviewStatus.PENDING.value)
    # Tanggal mulai simulasi dan hari kerja terakhir baseline; diisi saat review berjalan.
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    total_problems: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    # Masalah yang ditemukan tetapi tidak diberi kandidat karena DSS_BASELINE_MAX_PROBLEMS.
    omitted_problems: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    # Kandidat yang disimulasikan di semua masalah (termasuk "Tanpa tindakan") dan yang selesai.
    total_candidates: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    completed_candidates: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    # Tidak ada masalah di baseline; diisi setelah diagnosis.
    no_action_needed: Mapped[bool | None] = mapped_column(Boolean)
    weights: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # {"runs": n, "seed": s} bila kandidat teratas direplikasi; kosong berarti deterministik.
    replication: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    error: Mapped[str | None] = mapped_column(Text)
    # Username, bukan foreign key ke app_user: tabel itu milik J&C (DATA_CONTRACT 7.2).
    created_by: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(Integer)


class DssBaselineProblem(Base):
    __tablename__ = "dss_baseline_problem"
    __table_args__ = (
        UniqueConstraint("review_id", "position"),
        CheckConstraint(_one_of("kind", tuple(ProblemKind)), name="kind_valid"),
        CheckConstraint("position >= 0", name="position_min"),
        CheckConstraint("omitted_candidates >= 0", name="omitted_candidates_min"),
        CheckConstraint("jsonb_typeof(facts) = 'object'", name="facts_is_object"),
        CheckConstraint("jsonb_typeof(task_ids) = 'array'", name="task_ids_is_array"),
        {"schema": SCHEMA},
    )

    problem_id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    review_id: Mapped[int] = mapped_column(
        ForeignKey(f"{SCHEMA}.dss_baseline_review.review_id", ondelete="CASCADE")
    )
    position: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(40))
    # project_id (keterlambatan) atau resource_id (beban berlebih).
    subject_id: Mapped[str] = mapped_column(String(40))
    label: Mapped[str] = mapped_column(String(300))
    severity: Mapped[float] = mapped_column(Float)
    summary: Mapped[str] = mapped_column(Text)
    facts: Mapped[dict[str, Any]] = mapped_column(JSONB)
    task_ids: Mapped[list[str]] = mapped_column(JSONB)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    # Hari kerja yang perlu ditambahkan ke target proyek (keterlambatan yang dapat diluncurkan).
    extra_days: Mapped[int | None] = mapped_column(Integer)
    no_lever: Mapped[str | None] = mapped_column(Text)
    omitted_candidates: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    no_suitable_candidate: Mapped[bool | None] = mapped_column(Boolean)


class DssBaselineCandidate(Base):
    __tablename__ = "dss_baseline_candidate"
    __table_args__ = (
        UniqueConstraint("problem_id", "position"),
        CheckConstraint(_one_of("status", CANDIDATE_STATUSES), name="status_valid"),
        CheckConstraint("position >= 0", name="position_min"),
        CheckConstraint("rank IS NULL OR rank >= 1", name="rank_min"),
        CheckConstraint("score IS NULL OR (score >= 0 AND score <= 1)", name="score_range"),
        CheckConstraint("jsonb_typeof(actions) = 'array'", name="actions_is_array"),
        CheckConstraint("jsonb_typeof(criteria) = 'object'", name="criteria_is_object"),
        CheckConstraint("jsonb_typeof(vs_baseline) = 'array'", name="vs_baseline_is_array"),
        CheckConstraint(
            "replication IS NULL OR jsonb_typeof(replication) = 'object'",
            name="replication_is_object",
        ),
        CheckConstraint("duration_ms >= 0", name="duration_ms_min"),
        {"schema": SCHEMA},
    )

    candidate_id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    problem_id: Mapped[int] = mapped_column(
        ForeignKey(f"{SCHEMA}.dss_baseline_problem.problem_id", ondelete="CASCADE")
    )
    position: Mapped[int] = mapped_column(Integer)
    rank: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20))
    # Anggota pengambil task; kosong untuk "Tanpa tindakan".
    resource_id: Mapped[str | None] = mapped_column(String(40))
    # Pemilik task sebelum dialihkan; kosong untuk task pool dan "Tanpa tindakan".
    from_resource_id: Mapped[str | None] = mapped_column(String(40))
    label: Mapped[str] = mapped_column(String(300))
    is_current: Mapped[bool] = mapped_column(Boolean)
    actions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    score: Mapped[float | None] = mapped_column(Float)
    # {kriteria: {"score": 0..1 atau null, "facts": {...}}}
    criteria: Mapped[dict[str, Any]] = mapped_column(JSONB)
    vs_baseline: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    reason: Mapped[str] = mapped_column(Text)
    replication: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    duration_ms: Mapped[int] = mapped_column(Integer)
