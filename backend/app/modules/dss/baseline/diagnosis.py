"""Diagnosis masalah baseline snapshot: langkah pertama DSS kondisi saat ini (UC-07).

DSS per skenario (`dss.sweep_*`) bertanya "dengan keputusan lain, apakah skenario saya lebih
baik?". DSS kondisi saat ini bertanya "apa yang sudah bermasalah pada rencana sekarang, dan apa
yang sebaiknya dilakukan?", tanpa skenario. Karena tidak ada situasi keputusan, yang menentukan
tindakan apa yang dicoba adalah masalah yang ditemukan di sini.

`diagnose` menyimulasikan baseline sekali (`sim_engine.prepare_baseline`) sampai hari kerja
terakhirnya, lalu mencari dua jenis masalah UC-07 dari KPI yang sudah dihitung modul Evaluasi:

- `project_delay`: Schedule Variance proyek aktif > 0 (terlambat dari target), atau proyek
  tidak dapat diluncurkan karena ada task tidak terjadwal. Task di balik masalah: task proyek
  itu yang selesai sesudah target atau tidak terjadwal.
- `member_overload`: RLI mingguan anggota > threshold Overload Flag pada paling sedikit satu
  minggu. Task di balik masalah: task yang dikerjakan anggota itu pada minggu berbeban
  berlebih, yang paling banyak menyentuh minggu itu lebih dulu.

Urutan masalah: keterlambatan proyek menurut prioritas proyek, lalu beban berlebih dari yang
paling berat (jumlah minggu, lalu RLI tertinggi). Paling banyak `max_problems` masalah yang
dilanjutkan ke kandidat; sisanya dihitung di `omitted`.

Untuk keterlambatan proyek juga dihitung "penambahan hari" yang dibutuhkan (laporan §IV.2.4:
extra days): jumlah hari kerja keterlambatannya dan target baru bila target digeser sebanyak
itu. Ini fakta diagnosis, bukan kandidat yang diberi peringkat: menggeser target selalu
"memperbaiki" Schedule Variance di atas kertas, sehingga akan selalu menang bila ikut dinilai.

Modul ini tidak menyentuh basis data.
"""

import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import StrEnum
from typing import Any

from app.modules.data.workdays import count_working_days, next_working_day
from app.modules.dss.baseline.wording import hari, persen, tanggal
from app.modules.evaluasi.kpi_definitions import EvaluationConfig
from app.modules.simulasi.sim_calendar import EPS
from app.modules.simulasi.sim_engine import PreparedBaseline, SideRun, prepare_baseline
from app.modules.simulasi.sim_scheduler import TaskState
from app.modules.simulasi.snapshot_schemas import BaselineSnapshotData

ONE_DAY = timedelta(days=1)
ONE_WEEK = timedelta(days=7)
# Bawaan masalah yang dilanjutkan ke kandidat; job meneruskan DSS_BASELINE_MAX_PROBLEMS.
MAX_PROBLEMS = 10
# Proyek yang tidak dapat diluncurkan selalu lebih berat dari keterlambatan berapa pun.
UNLAUNCHABLE_SEVERITY = 10_000.0


class ProblemKind(StrEnum):
    PROJECT_DELAY = "project_delay"
    MEMBER_OVERLOAD = "member_overload"


class Cause(StrEnum):
    """Penyebab keterlambatan proyek; menentukan apakah pengalihan task dapat membantu."""

    # Ada task di rangkaian yang menunggu pemiliknya atau berjalan lambat: pengalihan membantu.
    WORKLOAD = "workload"
    # Rangkaian task berjalan tanpa jeda; terlambat karena panjangnya. Pengalihan tidak membantu.
    DEPENDENCY_CHAIN = "dependency_chain"
    # Ada task tanpa anggota yang memegang perannya.
    UNSCHEDULED = "unscheduled"


CAUSE_LABEL = {
    Cause.WORKLOAD: "Task menunggu anggota yang sibuk",
    Cause.DEPENDENCY_CHAIN: "Rangkaian task terlalu panjang",
    Cause.UNSCHEDULED: "Task tanpa anggota yang bisa mengerjakan",
}
# Batas panjang rangkaian yang ditelusuri mundur.
MAX_CHAIN = 50


@dataclass(frozen=True)
class Problem:
    kind: ProblemKind
    # project_id untuk keterlambatan, resource_id untuk beban berlebih.
    subject_id: str
    label: str
    severity: float
    summary: str
    facts: dict[str, Any]
    # Task di balik masalah, urut menurut relevansinya.
    task_ids: tuple[str, ...]
    # Hari pertama dan terakhir masalah terjadi.
    start: date
    end: date

    @property
    def extra_days(self) -> int | None:
        """Hari kerja yang perlu ditambahkan ke target proyek; kosong untuk jenis lain atau
        proyek yang tidak dapat diluncurkan."""
        return self.facts.get("extra_days")


@dataclass
class Diagnosis:
    baseline: PreparedBaseline
    # Hari kerja terakhir baseline; KPI baseline diagnosis dihitung sampai hari ini.
    until: date
    problems: list[Problem]
    # Masalah yang ditemukan tetapi tidak dilanjutkan karena batas `max_problems`.
    omitted: int = 0
    notes: list[str] = field(default_factory=list)

    @property
    def side(self) -> SideRun:
        return self.baseline.side(self.until)

    @property
    def no_action_needed(self) -> bool:
        return not self.problems


def diagnose(
    snapshot: BaselineSnapshotData,
    *,
    start_date: date | None = None,
    config: EvaluationConfig | None = None,
    max_problems: int = MAX_PROBLEMS,
) -> Diagnosis:
    """Simulasikan baseline dan cari masalahnya; lihat docstring modul."""
    base = prepare_baseline(snapshot, start_date=start_date, config=config)
    return diagnose_prepared(base, max_problems=max_problems)


def diagnose_prepared(base: PreparedBaseline, *, max_problems: int = MAX_PROBLEMS) -> Diagnosis:
    if max_problems < 1:
        raise ValueError("max_problems paling sedikit 1")
    until = base.schedule.end_date
    side = base.side(until)
    problems = [*_project_delays(base, side), *_overloads(base, side)]
    return Diagnosis(
        baseline=base,
        until=until,
        problems=problems[:max_problems],
        omitted=max(0, len(problems) - max_problems),
        notes=list(base.world.notes),
    )


def add_working_days(day: date, count: int, holidays: frozenset[date]) -> date:
    """Hari kerja ke-`count` sesudah `day`."""
    for _ in range(count):
        day = next_working_day(day + ONE_DAY, holidays)
    return day


# --- keterlambatan proyek ------------------------------------------------------------------------


def _project_delays(base: PreparedBaseline, side: SideRun) -> list[Problem]:
    world = base.world
    schedule = side.schedule.tasks
    problems: list[Problem] = []
    outcomes = sorted(side.projects.values(), key=lambda o: (o.priority_rank, o.project_id))
    for outcome in outcomes:
        if outcome.task_count == 0:
            continue
        sv = side.kpis.project_sv.get(outcome.project_id)
        if outcome.unscheduled == 0 and sv is not None and sv <= 0:
            continue
        late: list[str] = []
        for task in sorted(world.tasks.values(), key=lambda t: t.task_id):
            if task.project_id != outcome.project_id or not world.schedulable(task):
                continue
            result = schedule.get(task.task_id)
            if result is None:
                continue
            if result.state == TaskState.UNSCHEDULED or (
                result.state == TaskState.SCHEDULED
                and result.finish is not None
                and result.finish > outcome.target
            ):
                late.append(task.task_id)
        project = world.projects[outcome.project_id]
        label = f"{project.name} ({project.project_id})"
        launchable = sv is not None and not outcome.unscheduled
        extra = int(sv) if launchable and sv is not None and sv > 0 else None
        if launchable:
            chain, bottlenecks = critical_chain(base, side, late)
            cause = Cause.WORKLOAD if bottlenecks else Cause.DEPENDENCY_CHAIN
            # Hanya task yang tertahan anggotanya yang dapat dipercepat dengan pengalihan.
            movable = tuple(bottlenecks)
        else:
            chain, cause = [], Cause.UNSCHEDULED
            movable = tuple(late)
        facts: dict[str, Any] = {
            "project_id": project.project_id,
            "priority_rank": outcome.priority_rank,
            "target": outcome.target.isoformat(),
            "completion": outcome.completion.isoformat() if outcome.completion else None,
            "schedule_variance": sv,
            "unscheduled_tasks": outcome.unscheduled,
            "late_tasks": len(late),
            "late_task_ids": late,
            "extra_days": extra,
            "new_target": (
                add_working_days(outcome.target, extra, world.holidays).isoformat()
                if extra
                else None
            ),
            "cause": cause.value,
            "cause_label": CAUSE_LABEL[cause],
            "chain": chain,
            "bottlenecks": list(movable) if cause == Cause.WORKLOAD else [],
        }
        if launchable:
            summary = (
                f"{project.name} diperkirakan selesai {tanggal(outcome.completion)}, "
                f"{hari(extra or 0)} setelah target {tanggal(outcome.target)}"
            )
            severity = float(extra or 0)
        else:
            summary = (
                f"{project.name} belum bisa selesai: {outcome.unscheduled} task tidak dapat "
                f"dijadwalkan karena tidak ada anggota yang bisa mengerjakannya "
                f"(target {tanggal(outcome.target)})"
            )
            severity = UNLAUNCHABLE_SEVERITY + outcome.unscheduled
        problems.append(
            Problem(
                kind=ProblemKind.PROJECT_DELAY,
                subject_id=project.project_id,
                label=label,
                severity=severity,
                summary=summary,
                facts=facts,
                task_ids=movable,
                start=base.start_date,
                end=max(outcome.completion or side.schedule.end_date, outcome.target),
            )
        )
    return problems


def critical_chain(
    base: PreparedBaseline, side: SideRun, late: list[str]
) -> tuple[list[str], list[str]]:
    """Rangkaian task yang menentukan tanggal selesai, dan task di dalamnya yang tertahan.

    Dari task terlambat yang selesai paling akhir, mundur ke pendahulu yang selesai paling
    akhir (pendahulu yang mengikat) sampai tidak ada pendahulu terbuka lagi. Urutannya dari
    task pertama ke task terakhir.

    Task di rangkaian "tertahan" bila mulainya menunggu pemiliknya (mulai sesudah siap
    dikerjakan) atau berjalan lebih lambat dari effort-nya (pemilik sibuk, cuti, atau beban
    non-proyek). Hanya task seperti itu yang dapat dipercepat dengan pengalihan; bila tidak ada,
    keterlambatan berasal dari panjang rangkaian itu sendiri. Task terlambat lain yang tertahan
    ikut dihitung, karena proyek baru tepat waktu bila semuanya selesai sebelum target.
    """
    world = base.world
    schedule = side.schedule.tasks
    predecessors: dict[str, list[str]] = {}
    for dependency in world.dependencies:
        predecessors.setdefault(dependency.task_id, []).append(dependency.depends_on_task_id)

    def finish(task_id: str) -> date | None:
        outcome = schedule.get(task_id)
        if outcome is None or outcome.state != TaskState.SCHEDULED:
            return None
        return outcome.finish

    def path_to(task_id: str) -> list[str]:
        path = [task_id]
        seen = {task_id}
        while len(path) < MAX_CHAIN:
            open_preds = [
                p
                for p in predecessors.get(path[-1], [])
                if p not in seen
                and p in world.tasks
                and world.schedulable(world.tasks[p])
                and finish(p) is not None
            ]
            if not open_preds:
                break
            binding = max(open_preds, key=lambda p: (finish(p), p))
            path.append(binding)
            seen.add(binding)
        return list(reversed(path))

    scheduled_late = [t for t in late if finish(t) is not None]
    if not scheduled_late:
        return [], []
    root = max(scheduled_late, key=lambda t: (finish(t), t))
    chain = path_to(root)
    candidates = dict.fromkeys(t for task_id in scheduled_late for t in path_to(task_id))
    bottlenecks = [t for t in candidates if _held_up(base, side, t)]
    return chain, bottlenecks


def _held_up(base: PreparedBaseline, side: SideRun, task_id: str) -> bool:
    world = base.world
    task = world.tasks[task_id]
    outcome = side.schedule.tasks[task_id]
    if outcome.start is None or outcome.finish is None:
        return False
    if task.actual_start is None:
        ready = max(
            outcome.dependency_ready or base.start_date, world.earliest(task), base.start_date
        )
        if outcome.start > ready:
            return True  # menunggu pemiliknya
    first = max(outcome.start, base.start_date)
    taken = count_working_days(first, outcome.finish, world.holidays)
    remaining = world.initial_remaining(task, outcome.effort or task.estimated_days)
    return taken > math.ceil(remaining - 1e-9)  # berjalan lebih lambat dari effort-nya


# --- beban berlebih anggota ----------------------------------------------------------------------


def overloaded_weeks(side: SideRun, resource_id: str, threshold: float) -> list[date]:
    """Awal minggu (Senin) dengan RLI anggota di atas threshold Overload Flag, berurutan."""
    weeks = side.kpis.member_weeks.get(resource_id, {})
    return sorted(week for week, load in weeks.items() if load.rli > threshold + EPS)


def longest_run(weeks: list[date]) -> int:
    """Minggu berbeban berlebih berturut-turut terpanjang."""
    best = run = 0
    previous: date | None = None
    for week in weeks:
        run = run + 1 if previous is not None and week - previous == ONE_WEEK else 1
        best = max(best, run)
        previous = week
    return best


def _overloads(base: PreparedBaseline, side: SideRun) -> list[Problem]:
    world = base.world
    config = base.config
    threshold = config.overload_threshold
    problems: list[Problem] = []
    for resource_id in sorted(world.resources):
        weeks = overloaded_weeks(side, resource_id, threshold)
        if not weeks:
            continue
        member = world.resources[resource_id]
        member_weeks = side.kpis.member_weeks[resource_id]
        peak = max(member_weeks[week].rli for week in weeks)
        run = longest_run(weeks)
        flagged = set(weeks)
        coverage: dict[str, set[date]] = {}
        for day in side.loads.get(resource_id, []):
            week = day.day - timedelta(days=day.day.weekday())
            if week not in flagged:
                continue
            for task_id in day.tasks:
                task = world.tasks.get(task_id)
                if task is not None and world.schedulable(task):
                    coverage.setdefault(task_id, set()).add(week)
        task_ids = sorted(coverage, key=lambda t: (-len(coverage[t]), t))
        label = f"{member.name} ({resource_id})"
        sustained = run >= config.soi_min_weeks
        facts: dict[str, Any] = {
            "resource_id": resource_id,
            "overloaded_weeks": [week.isoformat() for week in weeks],
            "overloaded_week_count": len(weeks),
            "peak_rli": round(peak, 4),
            "threshold": threshold,
            "longest_run": run,
            "sustained": sustained,
            "task_weeks": {task_id: len(coverage[task_id]) for task_id in task_ids},
        }
        # RLI = beban seminggu dibagi kapasitas, jadi ditulis sebagai persen kapasitas.
        summary = (
            f"{member.name} kelebihan beban selama {len(weeks)} minggu; di minggu tersibuk "
            f"bebannya {persen(peak)} dari kapasitas (batas {persen(threshold)})"
        )
        if sustained:
            summary += f", {run} minggu berturut-turut"
        problems.append(
            Problem(
                kind=ProblemKind.MEMBER_OVERLOAD,
                subject_id=resource_id,
                label=label,
                severity=round(len(weeks) + peak / 10, 6),
                summary=summary,
                facts=facts,
                task_ids=tuple(task_ids),
                start=max(weeks[0], base.start_date),
                end=min(weeks[-1] + timedelta(days=6), side.schedule.end_date),
            )
        )
    problems.sort(key=lambda p: (-p.severity, p.subject_id))
    return problems
