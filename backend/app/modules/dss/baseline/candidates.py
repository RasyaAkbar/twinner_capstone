"""Kandidat tindakan untuk setiap masalah baseline (DSS kondisi saat ini).

Setiap masalah dari `diagnosis` mendapat daftar kandidatnya sendiri. Kandidat pertama selalu
"Tanpa tindakan" (`is_current`): baseline apa adanya, pembanding semua kandidat lain, sama
dengan peran pilihan pengguna di DSS per skenario. Kandidat lain adalah respons pengalihan task
(`sim_actions.ReassignTasks`) yang diterapkan mesin di atas salinan baseline:

- `project_delay`: task terlambat atau tidak terjadwal proyek itu, dikelompokkan menurut
  pemiliknya di simulasi baseline dan perannya; satu kandidat per kelompok per calon
  pengambil (pemegang peran task selain pemiliknya), mulai tanggal mulai simulasi.
- `member_overload`: satu task anggota itu yang menyentuh minggu berbeban berlebih (yang
  menyentuh paling banyak minggu lebih dulu); satu kandidat per task per calon pengambil
  (pemegang peran task selain anggota itu), mulai awal minggu berbeban berlebih pertama yang
  disentuh task itu.

- Calon memegang peran task sebagai peran utama, atau peran sekunder bila cross-role capable,
  sudah bergabung, belum keluar tim, dan masih mengerjakan proyek task pada tanggal mulai
  pengalihan: syarat yang sama dengan `ReassignTasks`, sehingga mesin tidak menolaknya.
- Calon yang tidak hadir pada setiap hari kerja periode masalah tetap ditampilkan sebagai
  dikecualikan beserta alasannya, dan tidak disimulasikan.
- Pengalihan per satu task untuk beban berlebih supaya rekomendasinya kecil dan mudah
  dijalankan: RLI mingguan dihitung dari jumlah task, jadi satu task yang dipindahkan sudah
  menurunkan RLI minggu itu.
- Kandidat layak per masalah dibatasi `max_candidates` (termasuk "Tanpa tindakan"); sisanya
  dihitung di `omitted`. Bila tidak ada yang dapat dialihkan, `no_lever` berisi alasannya.

Modul ini tidak menyentuh basis data.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from app.modules.data.workdays import working_days_between
from app.modules.dss.baseline.diagnosis import Cause, Diagnosis, Problem, ProblemKind
from app.modules.dss.baseline.wording import absence, hari, periode, tanggal
from app.modules.simulasi.sim_actions import ReassignTasks, holds_role
from app.modules.simulasi.sim_world import SimResource, SimTask, SimWorld

# Bawaan kandidat yang disimulasikan per masalah, termasuk "Tanpa tindakan". Job meneruskan
# `Settings.dss_max_candidates` (env DSS_MAX_CANDIDATES), sama dengan DSS per skenario.
MAX_CANDIDATES = 50
NO_ACTION_LABEL = "Tanpa tindakan"
# Task yang disebut satu per satu dalam label; sisanya diringkas.
MAX_LISTED_TASKS = 3


@dataclass(frozen=True)
class BaselineCandidate:
    # Anggota yang mengambil task; kosong untuk "Tanpa tindakan".
    value: str | None
    label: str
    actions: tuple[ReassignTasks, ...] = ()
    # Pemilik task sebelum dialihkan (di simulasi baseline); kosong untuk task pool.
    from_resource_id: str | None = None
    is_current: bool = False
    excluded_reason: str | None = None

    @property
    def eligible(self) -> bool:
        return self.excluded_reason is None

    @property
    def task_ids(self) -> tuple[str, ...]:
        return tuple(task_id for action in self.actions for task_id in action.task_ids)

    @property
    def from_date(self) -> date | None:
        return min((action.from_date for action in self.actions), default=None)

    def as_json(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "label": self.label,
            "actions": [action.as_json() for action in self.actions],
            "from_resource_id": self.from_resource_id,
            "is_current": self.is_current,
            "excluded_reason": self.excluded_reason,
        }


NO_ACTION = BaselineCandidate(None, NO_ACTION_LABEL, is_current=True)


@dataclass(frozen=True)
class ProblemCandidates:
    problem: Problem
    candidates: list[BaselineCandidate]
    omitted: int = 0
    no_lever: str | None = None

    @property
    def truncated(self) -> bool:
        return self.omitted > 0

    @property
    def current(self) -> BaselineCandidate:
        return self.candidates[0]

    @property
    def eligible(self) -> list[BaselineCandidate]:
        return [c for c in self.candidates if c.eligible]

    @property
    def excluded(self) -> list[BaselineCandidate]:
        return [c for c in self.candidates if not c.eligible]


class _NoLever(Exception):
    pass


def build_candidates(
    diagnosis: Diagnosis, *, max_candidates: int = MAX_CANDIDATES
) -> list[ProblemCandidates]:
    """Satu daftar kandidat per masalah, urutannya sama dengan `diagnosis.problems`."""
    if max_candidates < 1:
        raise ValueError("max_candidates paling sedikit 1 (Tanpa tindakan)")
    return [_for_problem(diagnosis, problem, max_candidates) for problem in diagnosis.problems]


def _for_problem(diagnosis: Diagnosis, problem: Problem, max_candidates: int) -> ProblemCandidates:
    generator = _GENERATORS[problem.kind]
    eligible: list[BaselineCandidate] = []
    excluded: list[BaselineCandidate] = []
    seen: set[tuple[ReassignTasks, ...]] = set()
    # Anggota yang dikecualikan cukup ditampilkan sekali per masalah: alasannya (tidak hadir
    # sepanjang periode masalah) sama untuk setiap task.
    excluded_members: set[str | None] = set()
    no_lever = None
    try:
        for candidate in generator(diagnosis, problem):
            if candidate.actions in seen:
                continue
            seen.add(candidate.actions)
            if candidate.eligible:
                eligible.append(candidate)
            elif candidate.value not in excluded_members:
                excluded_members.add(candidate.value)
                excluded.append(candidate)
    except _NoLever as exc:
        no_lever = str(exc)
    if no_lever is None and not eligible and not excluded:
        no_lever = "Tidak ada anggota lain yang memegang peran task di balik masalah ini"
    room = max_candidates - 1
    return ProblemCandidates(
        problem=problem,
        candidates=[NO_ACTION, *eligible[:room], *excluded],
        omitted=max(0, len(eligible) - room),
        no_lever=no_lever,
    )


# --- generator per jenis masalah ---------------------------------------------------------------


def _project_delay(diagnosis: Diagnosis, problem: Problem) -> Iterator[BaselineCandidate]:
    """Kelompok task terlambat per (pemilik, peran), satu kandidat per calon pengambil."""
    world = diagnosis.baseline.world
    schedule = diagnosis.side.schedule.tasks
    if problem.facts.get("cause") == Cause.DEPENDENCY_CHAIN:
        raise _NoLever(_chain_message(problem))
    tasks = _open(world, problem.task_ids)
    if not tasks:
        raise _NoLever("Tidak ada task terbuka proyek ini yang dapat dialihkan")
    on = diagnosis.baseline.start_date
    groups: dict[tuple[str | None, str], list[SimTask]] = {}
    for task in tasks:
        outcome = schedule.get(task.task_id)
        owner = outcome.owner if outcome is not None and outcome.owner else task.owner
        groups.setdefault((owner, task.required_role_id), []).append(task)
    ordered = sorted(groups.items(), key=lambda item: (-len(item[1]), item[0][0] or "", item[0][1]))
    period = _working_days(diagnosis, problem.start, problem.end)
    for (owner, role), group in ordered:
        task_ids = tuple(t.task_id for t in group)
        projects = {t.project_id for t in group}
        for taker in _takers(world, role, projects, on, exclude={owner} if owner else set()):
            yield BaselineCandidate(
                taker.resource_id,
                _move_label(world, task_ids, owner, taker),
                (ReassignTasks(task_ids, taker.resource_id, on),),
                from_resource_id=owner,
                excluded_reason=_absent_reason(world, taker, period),
            )


def _member_overload(diagnosis: Diagnosis, problem: Problem) -> Iterator[BaselineCandidate]:
    """Satu task anggota berbeban berlebih, satu kandidat per calon pengambil."""
    world = diagnosis.baseline.world
    member = problem.subject_id
    tasks = _open(world, problem.task_ids)
    if not tasks:
        raise _NoLever("Tidak ada task terbuka anggota ini pada minggu berbeban berlebih")
    weeks = [date.fromisoformat(week) for week in problem.facts["overloaded_weeks"]]
    touched = _weeks_touched(diagnosis, member, set(weeks))
    period = _working_days(diagnosis, problem.start, problem.end)
    for task in tasks:
        first_week = min(touched.get(task.task_id, weeks))
        on = max(first_week, diagnosis.baseline.start_date)
        for taker in _takers(world, task.required_role_id, {task.project_id}, on, {member}):
            yield BaselineCandidate(
                taker.resource_id,
                _move_label(world, (task.task_id,), member, taker),
                (ReassignTasks((task.task_id,), taker.resource_id, on),),
                from_resource_id=member,
                excluded_reason=_absent_reason(world, taker, period),
            )


def _chain_message(problem: Problem) -> str:
    """Penjelasan bila keterlambatan berasal dari panjang rangkaian task, bukan beban anggota."""
    chain = problem.facts.get("chain") or []
    shown = " → ".join(chain) if len(chain) <= 6 else f"{chain[0]} → … → {chain[-1]}"
    text = (
        f"Memindahkan task tidak mempercepat proyek ini. Rangkaian {shown} sudah dikerjakan "
        "berurutan tanpa jeda, jadi keterlambatannya berasal dari panjang rangkaian itu sendiri"
    )
    if problem.extra_days:
        text += (
            f". Pilihannya: geser target {hari(problem.extra_days)} ke "
            f"{tanggal(problem.facts['new_target'])}, atau kurangi atau pecah task di rangkaian itu"
        )
    return text


_GENERATORS = {
    ProblemKind.PROJECT_DELAY: _project_delay,
    ProblemKind.MEMBER_OVERLOAD: _member_overload,
}


# --- bantuan -----------------------------------------------------------------------------------


def _open(world: SimWorld, task_ids: tuple[str, ...]) -> list[SimTask]:
    tasks = (world.tasks.get(task_id) for task_id in dict.fromkeys(task_ids))
    return [t for t in tasks if t is not None and world.schedulable(t)]


def _takers(
    world: SimWorld, role: str, projects: set[str], on: date, exclude: set[str]
) -> list[SimResource]:
    """Calon pengambil: peran utama lebih dulu, lalu peran sekunder, masing-masing per ID."""
    return sorted(
        (
            r
            for r in world.resources.values()
            if r.resource_id not in exclude
            and holds_role(r, role)
            and r.join_date <= on
            and (r.leave_date is None or r.leave_date > on)
            and all(r.works_on(project_id, on) for project_id in projects)
        ),
        key=lambda r: (r.primary_role_id != role, r.resource_id),
    )


def _weeks_touched(diagnosis: Diagnosis, member: str, weeks: set[date]) -> dict[str, list[date]]:
    """Minggu berbeban berlebih yang disentuh setiap task anggota, berurutan."""
    touched: dict[str, set[date]] = {}
    for day in diagnosis.side.loads.get(member, []):
        week = day.day - timedelta(days=day.day.weekday())
        if week in weeks:
            for task_id in day.tasks:
                touched.setdefault(task_id, set()).add(week)
    return {task_id: sorted(found) for task_id, found in touched.items()}


def _working_days(diagnosis: Diagnosis, start: date, end: date) -> list[date]:
    if end < start:
        return []
    return working_days_between(start, end, diagnosis.baseline.world.holidays)


def _absent_reason(world: SimWorld, resource: SimResource, days: list[date]) -> str | None:
    """Alasan dikecualikan bila anggota tidak hadir pada setiap hari kerja `days`."""
    if not days:
        return None
    rows = [
        a
        for a in world.absences
        if a.resource_id == resource.resource_id and a.start <= days[-1] and days[0] <= a.end
    ]
    if not rows or not all(any(a.start <= day <= a.end for a in rows) for day in days):
        return None
    listing = "; ".join(f"{absence(a.absence_type)} {periode(a.start, a.end)}" for a in rows)
    return (
        f"{resource.name} tidak hadir sepanjang masa masalah ini "
        f"({periode(days[0], days[-1])}): {listing}"
    )


def task_listing(task_ids: tuple[str, ...] | list[str]) -> str:
    task_ids = list(task_ids)
    if len(task_ids) <= MAX_LISTED_TASKS:
        return ", ".join(task_ids)
    shown = ", ".join(task_ids[:MAX_LISTED_TASKS])
    return f"{shown}, dan {len(task_ids) - MAX_LISTED_TASKS} task lain"


def member_name(world: SimWorld, resource_id: str | None) -> str:
    if resource_id is None:
        return "pool"
    resource = world.resources.get(resource_id)
    return f"{resource.name} ({resource_id})" if resource is not None else resource_id


def _move_label(
    world: SimWorld, task_ids: tuple[str, ...], owner: str | None, taker: SimResource
) -> str:
    source = f"dari {member_name(world, owner)} " if owner else "dari pool "
    return f"Alihkan {task_listing(task_ids)} {source}ke {taker.name} ({taker.resource_id})"
