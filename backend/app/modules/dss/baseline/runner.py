"""Menyimulasikan kandidat tindakan setiap masalah baseline dan membandingkan KPI-nya.

Baseline sudah disiapkan sekali oleh `diagnosis` (dunia, kalender kapasitas, jadwal). Setiap
kandidat layak disimulasikan deterministik pada salinan dunia baseline dengan responsnya saja
(`simulate_actions`): tidak ada aturan situasi karena tidak ada skenario. KPI kandidat
dibandingkan dengan baseline (`vs_baseline`, `kpi_items` modul Evaluasi) sampai hari kerja
terakhir keduanya, sama dengan `run_engine`.

- "Tanpa tindakan" adalah baseline sendiri, jadi tidak disimulasikan ulang dan semua KPI-nya
  `same`.
- Kandidat dengan respons yang sama di dua masalah (misalnya satu task yang menyebabkan beban
  berlebih sekaligus keterlambatan) disimulasikan sekali.
- Kandidat yang gagal (respons ditolak mesin) dicatat `failed` dan review berlanjut; yang
  dikecualikan tidak disimulasikan.
- `progress(selesai, total)` dipanggil setelah setiap kandidat layak, untuk job latar belakang.

Replikasi Monte Carlo hanya untuk kandidat teratas setiap masalah setelah penilaian
(`replicate`, `TOP_REPLICATED`) dan hanya bila diminta (DSS_BASELINE_REPLICATIONS > 0), karena
review mencakup banyak masalah sekaligus.

Modul ini tidak menyentuh basis data.
"""

import copy
import logging
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum

from app.modules.dss.baseline.candidates import BaselineCandidate, ProblemCandidates
from app.modules.dss.baseline.diagnosis import Diagnosis
from app.modules.evaluasi.evaluation import kpi_items
from app.modules.evaluasi.schemas import KpiEvaluationItem
from app.modules.simulasi.sim_actions import ResponseAction, apply_actions
from app.modules.simulasi.sim_calendar import CapacityCalendar
from app.modules.simulasi.sim_engine import (
    PreparedBaseline,
    ScenarioRun,
    SideRun,
    comparison_end,
    replicate_scenario,
    scenario_side,
)
from app.modules.simulasi.sim_replication import DEFAULT_SEED, ReplicationSummary
from app.modules.simulasi.sim_rules import AppliedScenario
from app.modules.simulasi.sim_scheduler import simulate

logger = logging.getLogger(__name__)

# Kandidat teratas per masalah yang mendapat replikasi Monte Carlo (bila diminta).
TOP_REPLICATED = 1

Progress = Callable[[int, int], None]


class CandidateStatus(StrEnum):
    DONE = "done"
    FAILED = "failed"
    EXCLUDED = "excluded"


@dataclass
class CandidateRun:
    candidate: BaselineCandidate
    status: CandidateStatus
    error: str | None = None
    side: SideRun | None = None
    until: date | None = None
    vs_baseline: list[KpiEvaluationItem] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    replication: ReplicationSummary | None = None
    duration_ms: int = 0
    # Jadwal kandidat, dipakai ulang oleh `replicate`; kosong untuk "Tanpa tindakan".
    run: ScenarioRun | None = None


@dataclass
class ProblemRun:
    candidates: ProblemCandidates
    # Satu hasil per kandidat, urutannya sama dengan `candidates.candidates`.
    results: list[CandidateRun]

    @property
    def current(self) -> CandidateRun:
        return self.results[0]

    @property
    def done(self) -> list[CandidateRun]:
        return [r for r in self.results if r.status == CandidateStatus.DONE]


@dataclass
class ReviewRun:
    diagnosis: Diagnosis
    problems: list[ProblemRun]
    runs: int | None
    seed: int
    duration_ms: int

    @property
    def baseline(self) -> PreparedBaseline:
        return self.diagnosis.baseline


def simulate_actions(base: PreparedBaseline, actions: Sequence[ResponseAction]) -> ScenarioRun:
    """Langkah 2 sampai 5 mesin simulasi dengan respons saja, pada salinan dunia baseline."""
    applied = AppliedScenario(copy.deepcopy(base.world))
    apply_actions(applied, actions)
    calendar = CapacityCalendar(applied.world)
    return ScenarioRun(
        world=applied.world,
        calendar=calendar,
        schedule=simulate(applied.world, calendar),
        targets=applied.targets,
        notes=applied.notes,
    )


def total_candidates(sets: Iterable[ProblemCandidates]) -> int:
    """Kandidat yang diproses runner (layak, termasuk "Tanpa tindakan")."""
    return sum(len(s.eligible) for s in sets)


def run_review(
    diagnosis: Diagnosis,
    sets: list[ProblemCandidates],
    *,
    runs: int | None = None,
    seed: int = DEFAULT_SEED,
    progress: Progress | None = None,
) -> ReviewRun:
    began = time.perf_counter()
    base = diagnosis.baseline
    total = total_candidates(sets)
    completed = 0
    cache: dict[tuple[ResponseAction, ...], ScenarioRun | Exception] = {}
    problems: list[ProblemRun] = []
    for candidate_set in sets:
        results: list[CandidateRun] = []
        for candidate in candidate_set.candidates:
            if not candidate.eligible:
                results.append(
                    CandidateRun(
                        candidate, CandidateStatus.EXCLUDED, error=candidate.excluded_reason
                    )
                )
                continue
            started = time.perf_counter()
            result = (
                _no_action(diagnosis, candidate)
                if candidate.is_current
                else _evaluate(base, candidate, cache)
            )
            result.duration_ms = round((time.perf_counter() - started) * 1000)
            results.append(result)
            completed += 1
            if progress is not None:
                progress(completed, total)
        problems.append(ProblemRun(candidate_set, results))
    return ReviewRun(
        diagnosis=diagnosis,
        problems=problems,
        runs=runs,
        seed=seed,
        duration_ms=round((time.perf_counter() - began) * 1000),
    )


def replicate(review: ReviewRun, results: Iterable[CandidateRun]) -> None:
    """Replikasi Monte Carlo untuk `results` (kandidat teratas setelah penilaian)."""
    if not review.runs:
        return
    base = review.baseline
    for result in results:
        if result.status != CandidateStatus.DONE or result.run is None:
            continue
        if result.replication is not None:
            continue
        assert result.side is not None and result.until is not None
        result.replication = replicate_scenario(base, result.run, review.runs, review.seed)
        result.vs_baseline = kpi_items(
            base.side(result.until).kpis, result.side.kpis, result.replication.kpis, base.config
        )


def _no_action(diagnosis: Diagnosis, candidate: BaselineCandidate) -> CandidateRun:
    side = diagnosis.side
    config = diagnosis.baseline.config
    return CandidateRun(
        candidate,
        CandidateStatus.DONE,
        side=side,
        until=diagnosis.until,
        vs_baseline=kpi_items(side.kpis, side.kpis, None, config),
    )


def _evaluate(
    base: PreparedBaseline,
    candidate: BaselineCandidate,
    cache: dict[tuple[ResponseAction, ...], ScenarioRun | Exception],
) -> CandidateRun:
    try:
        if candidate.actions not in cache:
            try:
                cache[candidate.actions] = simulate_actions(base, candidate.actions)
            except Exception as exc:  # disimpan supaya kandidat kembar gagal dengan pesan sama
                cache[candidate.actions] = exc
        run = cache[candidate.actions]
        if isinstance(run, Exception):
            raise run
        until = comparison_end(base, run)
        side = scenario_side(base, run, until)
        return CandidateRun(
            candidate,
            CandidateStatus.DONE,
            side=side,
            until=until,
            vs_baseline=kpi_items(base.side(until).kpis, side.kpis, None, base.config),
            notes=list(run.notes),
            run=run,
        )
    except Exception as exc:
        logger.warning("Kandidat DSS baseline %s gagal", candidate.label, exc_info=True)
        return CandidateRun(candidate, CandidateStatus.FAILED, error=str(exc) or repr(exc))
