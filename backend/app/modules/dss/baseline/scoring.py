"""Penilaian dan peringkat kandidat setiap masalah baseline pada empat kriteria keputusan.

Kriteria, bobot (`ScoringWeights`, env DSS_WEIGHT_*), dan rumus kriteria 4 sama dengan DSS per
skenario (`dss.sweep_scoring`), supaya kedua mode dapat dibandingkan. Bedanya, acuan
setiap kandidat adalah baseline ("Tanpa tindakan"), bukan skenario pengguna. Setiap masalah
diberi peringkat sendiri, di antara kandidat masalah itu saja:

1. `role_match`: peran utama anggota sama dengan peran task yang dialihkan = 1, peran sekunder
   (cross-role capable) = 0.5, lainnya 0.
2. `available_capacity`: rata-rata bagian hari kerja anggota yang masih kosong di baseline,
   max(0, 1 - beban harian), sejak pengalihan sampai task yang dialihkan selesai.
3. `current_work`: dampak pada pekerjaan anggota itu sendiri dibandingkan baseline: perubahan
   minggu berbeban berlebih, perubahan RLI mingguan tertinggi, dan keterlambatan task miliknya
   (hari kerja), masing-masing dinormalisasi min-max di antara kandidat (dampak terkecil = 1)
   lalu dirata-rata.
4. `kpi_effect`: rata-rata dua bagian, masing-masing 0..1:
   - KPI portofolio: perbaikan setiap KPI terhadap baseline, `kpi_effect_scores` DSS per
     skenario (arah, toleransi, min-max per KPI di antara kandidat).
   - KPI masalahnya sendiri, dinormalisasi min-max di antara kandidat (terkecil = 1): Schedule
     Variance proyek itu untuk keterlambatan (tidak dapat diluncurkan = paling buruk), atau
     jumlah minggu berbeban berlebih anggota itu untuk beban berlebih.
   Bagian kedua perlu karena KPI portofolio dapat tidak berubah walau masalahnya teratasi,
   misalnya Schedule Variance portofolio adalah proyek paling terlambat saja.

"Tanpa tindakan" tidak punya anggota, jadi hanya dinilai pada kriteria 4. Total = rata-rata
berbobot kriteria yang berlaku. Bila total sama, `kpi_effect` yang lebih besar didahulukan,
lalu "Tanpa tindakan", sehingga DSS hanya mengusulkan tindakan yang benar-benar lebih baik.

Kandidat yang memperburuk masalahnya sendiri (`worsens_problem`: KPI masalah lebih buruk dari
baseline, misalnya proyek makin terlambat karena pengambil task sedang cuti) selalu diberi
peringkat di bawah "Tanpa tindakan", walau totalnya lebih besar karena kriteria anggotanya.
Tanpa aturan ini kecocokan peran dan kapasitas dapat menutupi tindakan yang merugikan.

- `no_suitable_candidate`: tidak ada kandidat yang memperbaiki masalahnya sendiri
  (`improves_problem`: KPI masalah lebih baik dari baseline) dan totalnya lebih besar dari
  "Tanpa tindakan". Kandidat yang hanya memperbaiki indikator lain tanpa menyentuh masalahnya
  tidak pernah disarankan, walau totalnya lebih besar.
- `resolved` (fakta kriteria 4): masalah hilang pada kandidat itu (proyek tidak lagi terlambat,
  atau anggota tidak lagi punya minggu berbeban berlebih).
- `extra_days` (keterlambatan proyek): hari kerja yang masih perlu ditambahkan ke target bila
  kandidat itu dijalankan; kosong bila proyek tidak dapat diluncurkan.

Modul ini tidak menyentuh basis data.
"""

from dataclasses import dataclass
from datetime import date
from typing import Any

from app.modules.dss.baseline.diagnosis import Problem, ProblemKind, overloaded_weeks
from app.modules.dss.baseline.runner import CandidateRun, ProblemRun, ReviewRun
from app.modules.dss.sweep_scoring import (
    DEFAULT_WEIGHTS,
    NOT_APPLICABLE,
    Criterion,
    CriterionValue,
    ScoringWeights,
    kpi_effect_scores,
)
from app.modules.simulasi.sim_calendar import EPS
from app.modules.simulasi.sim_engine import SideRun
from app.modules.simulasi.sim_kpi import signed_working_days
from app.modules.simulasi.sim_scheduler import TaskState
from app.modules.simulasi.sim_world import SimResource

WORK_COMPONENTS = ("overloaded_weeks", "peak_rli", "own_delay_days")
# Nilai KPI masalah untuk proyek yang tidak dapat diluncurkan: lebih buruk dari apa pun.
UNLAUNCHABLE = float("inf")


@dataclass
class ScoredCandidate:
    result: CandidateRun
    criteria: dict[Criterion, CriterionValue]
    score: float
    rank: int = 0

    @property
    def is_current(self) -> bool:
        return self.result.candidate.is_current

    @property
    def worsens_problem(self) -> bool:
        return bool(self.criteria[Criterion.KPI_EFFECT].facts.get("worsens_problem"))

    @property
    def improves_problem(self) -> bool:
        return bool(self.criteria[Criterion.KPI_EFFECT].facts.get("improves_problem"))


@dataclass
class ProblemRanking:
    problem_run: ProblemRun
    # Kandidat yang berhasil disimulasikan, terbaik lebih dulu.
    candidates: list[ScoredCandidate]
    weights: ScoringWeights
    no_suitable_candidate: bool

    @property
    def problem(self) -> Problem:
        return self.problem_run.candidates.problem

    @property
    def current(self) -> ScoredCandidate:
        return next(c for c in self.candidates if c.is_current)

    @property
    def recommended(self) -> ScoredCandidate | None:
        """Kandidat teratas bila lebih baik dari "Tanpa tindakan"."""
        if self.no_suitable_candidate:
            return None
        return next(c for c in self.candidates if not c.is_current)

    def top(self, n: int) -> list[CandidateRun]:
        return [c.result for c in self.candidates if not c.is_current][:n]


def rank_review(
    review: ReviewRun, weights: ScoringWeights = DEFAULT_WEIGHTS
) -> list[ProblemRanking]:
    """Satu peringkat per masalah, urutannya sama dengan `review.problems`."""
    return [rank_problem(review, problem_run, weights) for problem_run in review.problems]


def rank_problem(
    review: ReviewRun, problem_run: ProblemRun, weights: ScoringWeights = DEFAULT_WEIGHTS
) -> ProblemRanking:
    context = _Context(review, problem_run.candidates.problem)
    done = problem_run.done
    criteria: list[dict[Criterion, CriterionValue]] = []
    work: dict[int, dict[str, float]] = {}
    for i, result in enumerate(done):
        values = {
            Criterion.ROLE_MATCH: NOT_APPLICABLE,
            Criterion.AVAILABLE_CAPACITY: NOT_APPLICABLE,
            Criterion.CURRENT_WORK: NOT_APPLICABLE,
        }
        member = context.member(result)
        if member is not None:
            reference = context.reference(result)
            values[Criterion.ROLE_MATCH] = _role_match(context, result, member)
            values[Criterion.AVAILABLE_CAPACITY] = _available_capacity(
                context, result, member.resource_id, reference
            )
            work[i] = _work_effect(context, result, member.resource_id, reference)
        criteria.append(values)
    for i, value in _current_work_scores(work).items():
        criteria[i][Criterion.CURRENT_WORK] = value
    for i, value in enumerate(_kpi_effect(context, done)):
        criteria[i][Criterion.KPI_EFFECT] = value

    scored = [ScoredCandidate(r, c, _total(c, weights)) for r, c in zip(done, criteria)]
    order = sorted(
        range(len(scored)),
        key=lambda i: (
            scored[i].worsens_problem,
            -scored[i].score,
            -(scored[i].criteria[Criterion.KPI_EFFECT].score or 0.0),
            not scored[i].is_current,
            i,
        ),
    )
    ranked = [scored[i] for i in order]
    for position, candidate in enumerate(ranked, start=1):
        candidate.rank = position
    current = next(c for c in ranked if c.is_current)
    return ProblemRanking(
        problem_run=problem_run,
        candidates=ranked,
        weights=weights,
        no_suitable_candidate=not any(
            c.score > current.score + EPS for c in ranked if not c.is_current and c.improves_problem
        ),
    )


# --- konteks -----------------------------------------------------------------------------------


class _Context:
    def __init__(self, review: ReviewRun, problem: Problem) -> None:
        self.base = review.baseline
        self.problem = problem
        self.world = self.base.world
        self.days = self.base.calendar.days
        self.holidays = self.world.holidays
        self.threshold = self.base.config.overload_threshold

    def member(self, result: CandidateRun) -> SimResource | None:
        value = result.candidate.value
        return self.world.resources.get(value) if isinstance(value, str) else None

    def reference(self, result: CandidateRun) -> SideRun:
        """Baseline sampai hari terakhir pembanding kandidat."""
        assert result.until is not None
        return self.base.side(result.until)

    def required_roles(self, result: CandidateRun) -> set[str]:
        tasks = self.world.tasks
        return {
            tasks[task_id].required_role_id
            for task_id in result.candidate.task_ids
            if task_id in tasks
        }

    def period(self, result: CandidateRun) -> list[date]:
        """Hari kerja sejak pengalihan sampai task yang dialihkan selesai."""
        start = result.candidate.from_date
        if start is None:
            return []
        assert result.side is not None and result.until is not None
        schedule = result.side.schedule.tasks
        finishes = [
            schedule[task_id].finish if task_id in schedule else None
            for task_id in result.candidate.task_ids
        ]
        end = result.until if None in finishes else max(f for f in finishes if f is not None)
        return [day for day in self.days if start <= day <= end]

    def problem_value(self, side: SideRun) -> float:
        """KPI masalah: lebih kecil lebih baik."""
        if self.problem.kind == ProblemKind.PROJECT_DELAY:
            sv = side.kpis.project_sv.get(self.problem.subject_id)
            return UNLAUNCHABLE if sv is None else float(sv)
        return float(len(overloaded_weeks(side, self.problem.subject_id, self.threshold)))

    def problem_facts(self, side: SideRun) -> dict[str, Any]:
        value = self.problem_value(side)
        if self.problem.kind == ProblemKind.PROJECT_DELAY:
            launchable = value != UNLAUNCHABLE
            return {
                "metric": "schedule_variance",
                "after": value if launchable else None,
                "resolved": launchable and value <= 0,
                "extra_days": int(value)
                if launchable and value > 0
                else (0 if launchable else None),
            }
        return {"metric": "overloaded_weeks", "after": value, "resolved": value == 0}


# --- kriteria ----------------------------------------------------------------------------------


def _role_match(context: _Context, result: CandidateRun, member: SimResource) -> CriterionValue:
    roles = context.required_roles(result)
    if not roles:
        return NOT_APPLICABLE
    score, match = max(_role_level(member, role) for role in roles)
    return CriterionValue(round(score, 6), {"roles": sorted(roles), "match": match})


def _role_level(member: SimResource, role: str) -> tuple[float, str]:
    if member.primary_role_id == role:
        return 1.0, "primary"
    if member.cross_role_capable and role in member.secondary_role_ids:
        return 0.5, "secondary"
    return 0.0, "none"


def _available_capacity(
    context: _Context, result: CandidateRun, member: str, reference: SideRun
) -> CriterionValue:
    period = context.period(result)
    if not period:
        return NOT_APPLICABLE
    loads = {day.day: day for day in reference.loads.get(member, [])}
    free: list[float] = []
    for day in period:
        load = loads.get(day)
        if load is not None:
            free.append(max(0.0, 1.0 - load.load) if load.load is not None else 0.0)
            continue
        capacity = reference.calendar.day(member, day)
        free.append(
            max(0.0, 1.0 - capacity.non_project - capacity.mentoring) if capacity.working else 0.0
        )
    facts = {
        "available_days": round(sum(free), 2),
        "working_days": len(free),
        "start": period[0].isoformat(),
        "end": period[-1].isoformat(),
    }
    return CriterionValue(round(sum(free) / len(free), 6), facts)


def _work_effect(
    context: _Context, result: CandidateRun, member: str, reference: SideRun
) -> dict[str, float]:
    assert result.side is not None
    threshold = context.threshold
    before = reference.kpis.member_weeks.get(member, {})
    after = result.side.kpis.member_weeks.get(member, {})
    overloaded = sum(1 for w in after.values() if w.rli > threshold + EPS) - sum(
        1 for w in before.values() if w.rli > threshold + EPS
    )
    peak = max((w.rli for w in after.values()), default=0.0) - max(
        (w.rli for w in before.values()), default=0.0
    )
    moved = set(result.candidate.task_ids)
    delay = 0
    schedule = result.side.schedule
    for task_id, outcome in reference.schedule.tasks.items():
        if outcome.owner != member or outcome.state != TaskState.SCHEDULED or task_id in moved:
            continue
        mine = schedule.tasks.get(task_id)
        finish = mine.finish if mine is not None and mine.finish is not None else schedule.end_date
        delay += max(0, signed_working_days(outcome.finish, finish, context.holidays))
    return {"overloaded_weeks": overloaded, "peak_rli": round(peak, 6), "own_delay_days": delay}


def _current_work_scores(work: dict[int, dict[str, float]]) -> dict[int, CriterionValue]:
    parts: dict[int, list[float]] = {i: [] for i in work}
    for component in WORK_COMPONENTS:
        values = {i: facts[component] for i, facts in work.items()}
        if not values:
            continue
        low, high = min(values.values()), max(values.values())
        for i, value in values.items():
            parts[i].append((high - value) / (high - low) if high - low > EPS else 1.0)
    return {i: CriterionValue(round(sum(parts[i]) / len(parts[i]), 6), work[i]) for i in work}


def _kpi_effect(context: _Context, done: list[CandidateRun]) -> list[CriterionValue]:
    portfolio = kpi_effect_scores([r.vs_baseline for r in done])
    before = context.problem_value(context.base.side(context.base.schedule.end_date))
    values = []
    for r in done:
        assert r.side is not None
        values.append(context.problem_value(r.side))
    # Tidak dapat diluncurkan dihitung satu hari kerja lebih buruk dari kandidat terburuk yang
    # dapat diluncurkan, supaya min-max tetap berlaku.
    finite = [v for v in values if v != UNLAUNCHABLE]
    worst = (max(finite) if finite else 0.0) + 1.0
    ordered = [worst if v == UNLAUNCHABLE else v for v in values]
    low, high = min(ordered), max(ordered)
    out: list[CriterionValue] = []
    for result, overall, value, raw in zip(done, portfolio, ordered, values):
        own = (high - value) / (high - low) if high - low > EPS else 1.0
        assert result.side is not None
        facts = {
            **overall.facts,
            "portfolio": overall.score,
            "problem": round(own, 6),
            "before": before if before != UNLAUNCHABLE else None,
            **context.problem_facts(result.side),
            "worsens_problem": raw > before + EPS,
            "improves_problem": raw < before - EPS,
        }
        score = ((overall.score or 0.0) + own) / 2
        out.append(CriterionValue(round(score, 6), facts))
    return out


def _total(criteria: dict[Criterion, CriterionValue], weights: ScoringWeights) -> float:
    applicable = [
        (weights.of(criterion), value.score)
        for criterion, value in criteria.items()
        if value.score is not None
    ]
    total_weight = sum(weight for weight, _ in applicable)
    if total_weight <= 0:
        return 0.0
    return round(sum(weight * score for weight, score in applicable) / total_weight, 6)
