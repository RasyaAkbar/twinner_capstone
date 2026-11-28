"""twinner.dss_baseline_review, dss_baseline_problem, dss_baseline_candidate: DSS kondisi saat ini

Satu baris `dss_baseline_review` per review DSS atas satu baseline snapshot (status, kemajuan,
bobot penilaian), satu baris `dss_baseline_problem` per masalah yang ditemukan diagnosis
(keterlambatan proyek, beban berlebih anggota), dan satu baris `dss_baseline_candidate` per
kandidat tindakan masalah itu (pengalihan task, skor per kriteria, perbandingan KPI, alasan).
Review terhapus bersama snapshot-nya, masalah bersama review-nya, kandidat bersama masalahnya.

Tanpa foreign key ke schema `public` dan tanpa GRANT, sama seperti 0021 s.d. 0025.

Revision ID: 0026
Revises: 0025
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0026"
down_revision: Union[str, Sequence[str], None] = "0025"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SCHEMA = "twinner"
JSON = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.create_table(
        "dss_baseline_review",
        sa.Column("review_id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("snapshot_id", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="pending", nullable=False),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("total_problems", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("omitted_problems", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("total_candidates", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "completed_candidates", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("no_action_needed", sa.Boolean(), nullable=True),
        sa.Column("weights", JSON, nullable=False),
        sa.Column("replication", JSON, nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(length=100), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'done', 'failed', 'cancelled')",
            name=op.f("ck_dss_baseline_review_status_valid"),
        ),
        sa.CheckConstraint(
            "total_problems >= 0", name=op.f("ck_dss_baseline_review_total_problems_min")
        ),
        sa.CheckConstraint(
            "omitted_problems >= 0", name=op.f("ck_dss_baseline_review_omitted_problems_min")
        ),
        sa.CheckConstraint(
            "total_candidates >= 0", name=op.f("ck_dss_baseline_review_total_candidates_min")
        ),
        sa.CheckConstraint(
            "completed_candidates >= 0 AND completed_candidates <= total_candidates",
            name=op.f("ck_dss_baseline_review_completed_candidates_range"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(weights) = 'object'",
            name=op.f("ck_dss_baseline_review_weights_is_object"),
        ),
        sa.CheckConstraint(
            "replication IS NULL OR jsonb_typeof(replication) = 'object'",
            name=op.f("ck_dss_baseline_review_replication_is_object"),
        ),
        sa.CheckConstraint(
            "duration_ms IS NULL OR duration_ms >= 0",
            name=op.f("ck_dss_baseline_review_duration_ms_min"),
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id"],
            [f"{SCHEMA}.baseline_snapshot.snapshot_id"],
            name=op.f("fk_dss_baseline_review_snapshot_id_baseline_snapshot"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("review_id", name=op.f("pk_dss_baseline_review")),
        schema=SCHEMA,
    )
    op.create_table(
        "dss_baseline_problem",
        sa.Column("problem_id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("review_id", sa.BigInteger(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("subject_id", sa.String(length=40), nullable=False),
        sa.Column("label", sa.String(length=300), nullable=False),
        sa.Column("severity", sa.Float(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("facts", JSON, nullable=False),
        sa.Column("task_ids", JSON, nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("extra_days", sa.Integer(), nullable=True),
        sa.Column("no_lever", sa.Text(), nullable=True),
        sa.Column("omitted_candidates", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("no_suitable_candidate", sa.Boolean(), nullable=True),
        sa.CheckConstraint(
            "kind IN ('project_delay', 'member_overload')",
            name=op.f("ck_dss_baseline_problem_kind_valid"),
        ),
        sa.CheckConstraint("position >= 0", name=op.f("ck_dss_baseline_problem_position_min")),
        sa.CheckConstraint(
            "omitted_candidates >= 0",
            name=op.f("ck_dss_baseline_problem_omitted_candidates_min"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(facts) = 'object'", name=op.f("ck_dss_baseline_problem_facts_is_object")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(task_ids) = 'array'",
            name=op.f("ck_dss_baseline_problem_task_ids_is_array"),
        ),
        sa.ForeignKeyConstraint(
            ["review_id"],
            [f"{SCHEMA}.dss_baseline_review.review_id"],
            name=op.f("fk_dss_baseline_problem_review_id_dss_baseline_review"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("problem_id", name=op.f("pk_dss_baseline_problem")),
        sa.UniqueConstraint(
            "review_id", "position", name=op.f("uq_dss_baseline_problem_review_id_position")
        ),
        schema=SCHEMA,
    )
    op.create_table(
        "dss_baseline_candidate",
        sa.Column("candidate_id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("problem_id", sa.BigInteger(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("resource_id", sa.String(length=40), nullable=True),
        sa.Column("from_resource_id", sa.String(length=40), nullable=True),
        sa.Column("label", sa.String(length=300), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.Column("actions", JSON, nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("criteria", JSON, nullable=False),
        sa.Column("vs_baseline", JSON, nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("replication", JSON, nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "status IN ('done', 'failed', 'excluded')",
            name=op.f("ck_dss_baseline_candidate_status_valid"),
        ),
        sa.CheckConstraint("position >= 0", name=op.f("ck_dss_baseline_candidate_position_min")),
        sa.CheckConstraint(
            "rank IS NULL OR rank >= 1", name=op.f("ck_dss_baseline_candidate_rank_min")
        ),
        sa.CheckConstraint(
            "score IS NULL OR (score >= 0 AND score <= 1)",
            name=op.f("ck_dss_baseline_candidate_score_range"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(actions) = 'array'",
            name=op.f("ck_dss_baseline_candidate_actions_is_array"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(criteria) = 'object'",
            name=op.f("ck_dss_baseline_candidate_criteria_is_object"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(vs_baseline) = 'array'",
            name=op.f("ck_dss_baseline_candidate_vs_baseline_is_array"),
        ),
        sa.CheckConstraint(
            "replication IS NULL OR jsonb_typeof(replication) = 'object'",
            name=op.f("ck_dss_baseline_candidate_replication_is_object"),
        ),
        sa.CheckConstraint(
            "duration_ms >= 0", name=op.f("ck_dss_baseline_candidate_duration_ms_min")
        ),
        sa.ForeignKeyConstraint(
            ["problem_id"],
            [f"{SCHEMA}.dss_baseline_problem.problem_id"],
            name=op.f("fk_dss_baseline_candidate_problem_id_dss_baseline_problem"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("candidate_id", name=op.f("pk_dss_baseline_candidate")),
        sa.UniqueConstraint(
            "problem_id", "position", name=op.f("uq_dss_baseline_candidate_problem_id_position")
        ),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_table("dss_baseline_candidate", schema=SCHEMA)
    op.drop_table("dss_baseline_problem", schema=SCHEMA)
    op.drop_table("dss_baseline_review", schema=SCHEMA)
