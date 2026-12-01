"""Lever setiap situasi keputusan untuk DSS per skenario (SCRUM-61, SCRUM-62, SCRUM-64).

DSS per skenario mengulang situasi skenario yang sudah disimulasikan untuk setiap nilai yang
mungkin dari satu keputusan, yaitu lever-nya, lalu memeringkat hasilnya (§IV.2.4, FR-07).
Contohnya, untuk skenario New Member setiap anggota yang dapat menjadi mentor dicoba satu per
satu. Keputusan itu sama dengan resolusi opsional pada parameter skenario (`resolution`), jadi
resolusi pilihan pengguna dibandingkan dengan resolusi lain dan dengan "tanpa resolusi".

Ada dua jenis lever:

- `parameter`: keputusannya berupa parameter skenario. Setiap kandidat adalah parameter skenario
  pengguna dengan nilai lever dipasang (`LeverSpec.assign`, bawaannya field `lever`), lalu
  divalidasi ulang terhadap snapshot.
- `reassignment`: keputusannya berupa pengalihan task atau penolong. Kandidat membawa respons
  (`ReassignTasks`, `AssistTask`) yang diterapkan mesin di atas skenario, dengan resolusi
  pengguna dikosongkan; resolusi pengguna sendiri diterjemahkan ke respons yang sama
  (`sim_resolution.resolution_actions`) sehingga keduanya sebanding.

| Situasi | Lever | Jenis |
| --- | --- | --- |
| Mid-sprint Change Request | pemilik task tambahan, per peran | reassignment |
| Member Absence | pengganti untuk task terdampak, sampai ketidakhadiran berakhir | reassignment |
| New Member | mentor (`resolution.mentor_resource_id`), termasuk tanpa mentor | parameter |
| Member Rotation or Withdrawal | pengganti untuk task yang dilepas | reassignment |
| Task Overrun | pengganti atau penolong untuk task | reassignment |
| Task Blocker | pengambil task independen; pengganti atau penolong task terblokir | reassignment |
| Priority Change tingkat proyek | `new_priority_rank` | parameter |
| Priority Change tingkat task | task yang digantikan, termasuk tambah scope | parameter |
| Critical Bug | anggota yang memperbaiki, termasuk pemilik task | parameter |

Opsi lever parameter (SCRUM-62); opsi yang dikecualikan tetap ditampilkan beserta alasannya:

- New Member: tanpa mentor, lalu setiap anggota yang sudah bergabung pada `join_date`.
  Dikecualikan: rotasi keluar yang bertumpuk dengan periode onboarding, atau tidak hadir pada
  setiap hari kerja onboarding.
- Critical Bug: setiap anggota yang sudah bergabung pada tanggal mulai simulasi. Pemilik task
  terdampak pertama berarti tanpa resolusi. Dikecualikan: tidak hadir pada setiap hari kerja
  periode perbaikan.
- Priority Change tingkat proyek: peringkat 1 sampai `max_priority_rank`. Peringkat sekarang
  proyek aktif dikecualikan oleh `check_priority_change`.
- Priority Change tingkat task: tambah scope (tanpa task yang digantikan), lalu setiap task
  terbuka proyek itu yang prioritasnya lebih rendah dari fitur yang masuk, satu per kandidat;
  task berperan sama dengan fitur yang masuk lebih dulu, lalu yang prioritasnya paling rendah.

Rinciannya:

- Periode onboarding adalah `onboarding_working_days(onboarding_weeks)` hari kerja pertama sejak
  `join_date`, sama dengan periode mentoring di kalender kapasitas. Opsi mentor menyimpan
  `mentor_share` skenario pengguna; opsi tanpa mentor mengosongkan resolusinya.
- Periode perbaikan adalah `fixing_days` hari kerja pertama (dibulatkan ke atas) sejak tanggal
  mulai simulasi. Mesin menggeser perbaikan melewati hari tidak hadir, jadi anggota yang tidak
  hadir sebagian tetap layak; keterlambatannya terlihat di KPI.
- Kecocokan peran bukan syarat; nilainya dihitung saat penilaian (SCRUM-66). Anggota diurutkan
  menurut kecocokan peran supaya yang paling relevan tidak terpotong batas kandidat: peran utama
  sama, peran sekunder sama (bila cross-role capable), lalu lainnya, masing-masing menurut
  `resource_id`.

Opsi lever pengalihan (SCRUM-64) dibaca dari dunia skenario pengguna (`LeverContext.scenario`,
setelah aturan situasinya dan tanpa resolusi pengalihannya), jadi pemilik task, task yang
dilepas, dan ID task tambahan sama dengan yang disimulasikan:

| Situasi | Task | Respons | Mulai | Dikecualikan dari calon |
| --- | --- | --- | --- | --- |
| Member Absence | task terdampak | pengganti sampai periode berakhir | awal periode | anggota itu |
| Member Rotation or Withdrawal | task yang dilepas | pengganti | `transfer_date` | anggota itu |
| Task Overrun | `task_id` | pengganti, penolong | mulai simulasi | pemilik task |
| Task Blocker | task independen belum mulai | pengganti | mulai simulasi | pemilik task terblokir |
| Task Blocker | task terblokir | pengganti, penolong | mulai simulasi | pemilik task terblokir |
| Mid-sprint Change Request | task tambahan (`CR-001`, ...) | pemilik | awal periode terdampak | - |

- Task terdampak dan task yang dilepas sama dengan resolusi pengguna (`sim_resolution`).
- Task dikelompokkan menurut perannya. Setiap kelompok punya kandidat sendiri, satu per anggota
  yang memegang peran itu (utama, atau sekunder bila cross-role capable), tanpa perkalian antar
  kelompok, sehingga jumlah kandidat tetap linier. Kelompok terbesar lebih dulu; bila ada lebih
  dari satu kelompok, labelnya menyebut perannya. Untuk satu task, pengganti dan penolong dari
  anggota yang sama berurutan.
- Calon sudah bergabung, belum keluar tim, dan masih mengerjakan proyek task-task itu pada
  tanggal mulai pengalihan, sama dengan syarat `sim_actions`. Untuk Member Absence, calon yang
  tidak hadir pada setiap hari kerja periode ketidakhadiran dikecualikan.
- Bila tidak ada task yang dapat dialihkan atau dibantu, generator melempar `NoLeverError`;
  sweep hanya berisi pilihan pengguna beserta alasannya.
"""

import math
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import StrEnum
from typing import Any

from app.modules.data.enums import AbsenceType
from app.modules.data.workdays import is_working_day, working_days_between
from app.modules.simulasi.scenario_models import Situation
from app.modules.simulasi.scenario_params import (
    BaselineIndex,
    ChangeRequestParams,
    CriticalBugParams,
    MemberAbsenceParams,
    MemberRotationParams,
    NewMemberParams,
    Params,
    PriorityChangeParams,
    TaskBlockerParams,
    TaskOverrunParams,
    is_open,
    max_priority_rank,
)
from app.modules.simulasi.sim_actions import (
    AssistTask,
    ReassignTasks,
    ResponseAction,
    holds_role,
)
from app.modules.simulasi.sim_resolution import (
    absence_return,
    absence_tasks,
    added_tasks,
    independent_tasks,
    open_tasks,
    rotation_tasks,
)
from app.modules.simulasi.sim_world import (
    SimResource,
    SimTask,
    SimWorld,
    onboarding_working_days,
)
from app.modules.simulasi.snapshot_schemas import AvailabilityRow, ResourceRow

ONE_DAY = timedelta(days=1)


class LeverKind(StrEnum):
    PARAMETER = "parameter"
    REASSIGNMENT = "reassignment"


# Nilai lever: ID anggota, ID task, peringkat prioritas, atau kosong (tanpa resolusi). Nilai
# pilihan pengguna dengan beberapa anggota digabung dengan koma.
LeverValue = str | int | None


@dataclass(frozen=True)
class LeverOption:
    """Satu nilai lever yang diusulkan generator.

    - `changes`: field parameter yang diganti sesudah nilai lever dipasang, misalnya
      `resolution` dikosongkan untuk opsi pemilik task (Critical Bug).
    - `actions`: respons yang dicoba, hanya untuk lever pengalihan.
    - `excluded_reason`: diisi bila generator menilai opsi ini tidak memenuhi syarat (misalnya
      anggota cuti sepanjang periode). Kandidatnya tetap ditampilkan sebagai dikecualikan.
    - `label`: kosong berarti label bawaan lever (`LeverSpec.describe`).
    """

    value: LeverValue
    changes: Mapping[str, Any] = field(default_factory=dict)
    actions: tuple[ResponseAction, ...] = ()
    excluded_reason: str | None = None
    label: str | None = None


@dataclass(frozen=True)
class LeverContext:
    """Masukan generator selain parameter skenario."""

    index: BaselineIndex
    # Tanggal mulai simulasi yang disapu, sama dengan simulasi skenario pengguna.
    start_date: date
    holidays: frozenset[date]
    # Dunia skenario pengguna setelah aturan situasinya, tanpa resolusi pengalihannya.
    scenario: SimWorld

    def working_days_from(self, start: date, count: int) -> list[date]:
        """`count` hari kerja pertama pada atau sesudah `start`."""
        days: list[date] = []
        day = start
        while len(days) < count:
            if is_working_day(day, self.holidays):
                days.append(day)
            day += ONE_DAY
        return days


# Menerima parameter skenario pengguna yang sudah lolos validasi. Opsi yang paling relevan
# disebut lebih dulu: bila jumlah kandidat dibatasi, opsi di akhir daftar yang terpotong.
OptionGenerator = Callable[[Any, LeverContext], Iterable[LeverOption]]


class NoLeverError(Exception):
    """Skenario ini tidak punya nilai lever lain untuk dicoba; pesannya adalah alasannya."""


@dataclass(frozen=True)
class LeverSpec:
    situation: Situation
    # Nama lever (disimpan bersama sweep); bawaannya juga nama field parameternya.
    lever: str
    label: str
    kind: LeverKind
    options: OptionGenerator
    # Label nilai kosong: tanpa mentor, tanpa resolusi, atau tambah scope.
    none_label: str = "Tanpa resolusi"
    # Lever parameter: memasang nilai pada parameter kandidat. Kosong berarti field `lever`.
    assign: Callable[[dict[str, Any], LeverValue], None] | None = None
    # Lever parameter: pilihan pengguna (nilai dan label). Kosong berarti field `lever`.
    current: Callable[[Any, LeverContext], LeverOption] | None = None

    def set_value(self, parameters: dict[str, Any], value: LeverValue) -> None:
        if self.assign is not None:
            self.assign(parameters, value)
        else:
            parameters[self.lever] = value

    def current_option(self, params: Params, context: LeverContext) -> LeverOption:
        """Pilihan pengguna untuk lever parameter; lever pengalihan dibaca dari resolusinya."""
        if self.current is not None:
            return self.current(params, context)
        if self.kind == LeverKind.PARAMETER:
            return LeverOption(getattr(params, self.lever))
        return LeverOption(None)

    def describe(self, value: LeverValue, index: BaselineIndex) -> str:
        if value is None:
            return self.none_label
        if isinstance(value, str):
            resource = index.resources.get(value)
            if resource is not None:
                return f"{resource.resource_name} ({value})"
            task = index.tasks.get(value)
            if task is not None:
                return f"{task.task_name} ({value})"
        return f"{self.label} {value}"


# --- lever parameter (SCRUM-62) ----------------------------------------------------------------


def mentor_options(p: NewMemberParams, context: LeverContext) -> Iterator[LeverOption]:
    """Tanpa mentor, lalu setiap anggota yang sudah bergabung saat anggota baru masuk."""
    yield LeverOption(None)
    onboarding = context.working_days_from(p.join_date, onboarding_working_days(p.onboarding_weeks))
    period = _period(onboarding[0], onboarding[-1])
    joined = [r for r in context.index.resources.values() if r.join_date <= p.join_date]
    for resource in _by_role(joined, {p.role_id}):
        rows = _absences(context, resource.resource_id)
        rotation = next(
            (
                row
                for row in rows
                if row.absence_type == AbsenceType.ROTATION_OUT and _overlaps(row, onboarding)
            ),
            None,
        )
        reason = None
        if rotation is not None:
            reason = (
                f"Rotasi keluar {_period(rotation.date_start, rotation.date_end)}, bertumpuk "
                f"dengan onboarding {period}"
            )
        elif covering := _absent_throughout(rows, onboarding):
            reason = f"Tidak hadir sepanjang onboarding {period}: {_listing(covering)}"
        yield LeverOption(resource.resource_id, excluded_reason=reason)


def _assign_mentor(parameters: dict[str, Any], value: LeverValue) -> None:
    share = (parameters.get("resolution") or {}).get("mentor_share")
    parameters["resolution"] = (
        None if value is None else {"mentor_resource_id": value, "mentor_share": share}
    )


def _current_mentor(p: NewMemberParams, context: LeverContext) -> LeverOption:
    return LeverOption(p.resolution.mentor_resource_id if p.resolution is not None else None)


def fixer_options(p: CriticalBugParams, context: LeverContext) -> Iterator[LeverOption]:
    """Setiap anggota yang sudah bergabung pada tanggal mulai simulasi; pemilik task terdampak
    pertama berarti tanpa resolusi."""
    fixing = context.working_days_from(context.start_date, math.ceil(p.fixing_days - 1e-9))
    period = _period(fixing[0], fixing[-1])
    roles = {
        context.index.tasks[task_id].required_role_id
        for task_id in p.affected_task_ids
        if task_id in context.index.tasks
    }
    owner = context.scenario.original_owner(p.affected_task_ids[0])
    active = [r for r in context.index.resources.values() if r.join_date <= context.start_date]
    for resource in _by_role(active, roles):
        reason = None
        if covering := _absent_throughout(_absences(context, resource.resource_id), fixing):
            reason = f"Tidak hadir sepanjang perbaikan {period}: {_listing(covering)}"
        if resource.resource_id == owner:
            yield LeverOption(
                owner,
                changes={"resolution": None},
                excluded_reason=reason,
                label=_owner_label(resource),
            )
        else:
            yield LeverOption(resource.resource_id, excluded_reason=reason)


def _assign_fixer(parameters: dict[str, Any], value: LeverValue) -> None:
    parameters["resolution"] = None if value is None else {"resource_id": value}


def _current_fixer(p: CriticalBugParams, context: LeverContext) -> LeverOption:
    if p.resolution is not None:
        return LeverOption(p.resolution.resource_id)
    owner = context.scenario.original_owner(p.affected_task_ids[0])
    resource = context.index.resources.get(owner or "")
    return LeverOption(owner, label=_owner_label(resource) if resource else None)


def _owner_label(resource: ResourceRow) -> str:
    return f"{resource.resource_name} ({resource.resource_id}), pemilik task"


def rank_options(p: PriorityChangeParams, context: LeverContext) -> Iterator[LeverOption]:
    """Setiap peringkat yang dapat diberikan ke proyeknya, dari yang tertinggi."""
    project = context.index.projects[p.project_id]
    for rank in range(1, max_priority_rank(project, context.index) + 1):
        yield LeverOption(rank)


def replaced_task_options(
    p: PriorityChangeParams, context: LeverContext
) -> Iterator[LeverOption]:
    """Tambah scope, lalu setiap task berprioritas lebih rendah yang dapat digantikan."""
    index = context.index
    yield LeverOption(None)
    raised = {item.task_id for item in p.reprioritized_tasks}
    incoming = [t.priority_rank for t in [*p.new_tasks, *p.reprioritized_tasks]]
    top = min(incoming, default=None)
    roles = {t.required_role_id for t in p.new_tasks} | {
        index.tasks[task_id].required_role_id for task_id in raised if task_id in index.tasks
    }
    lower = [
        task
        for task in index.tasks.values()
        if task.project_id == p.project_id
        and is_open(task)
        and task.task_id not in raised
        and (top is None or task.priority_rank > top)
    ]
    if not lower:
        raise NoLeverError("Tidak ada task berprioritas lebih rendah yang dapat digantikan")
    lower.sort(key=lambda t: (t.required_role_id not in roles, -t.priority_rank, t.task_id))
    for task in lower:
        yield LeverOption(task.task_id)


def _assign_replaced(parameters: dict[str, Any], value: LeverValue) -> None:
    parameters["mode"] = "add_scope" if value is None else "reshuffle"
    parameters["replaced_task_ids"] = [] if value is None else [value]


def _current_replaced(p: PriorityChangeParams, context: LeverContext) -> LeverOption:
    if p.mode != "reshuffle" or not p.replaced_task_ids:
        return LeverOption(None)
    if len(p.replaced_task_ids) == 1:
        return LeverOption(p.replaced_task_ids[0])
    return LeverOption(
        ", ".join(p.replaced_task_ids),
        label=f"Task yang digantikan: {', '.join(p.replaced_task_ids)}",
    )


# --- lever pengalihan (SCRUM-64) ---------------------------------------------------------------


def absence_options(p: MemberAbsenceParams, context: LeverContext) -> Iterator[LeverOption]:
    """Pengganti untuk task anggota yang tidak hadir, mulai awal ketidakhadirannya sampai
    periode itu berakhir."""
    tasks = absence_tasks(p, context.scenario)
    if not tasks:
        raise NoLeverError(f"Tidak ada task terbuka {p.resource_id} yang terdampak ketidakhadiran")
    period = p.absence_period
    first = max(period.start, context.start_date)
    days = working_days_between(first, period.end, context.holidays) if first <= period.end else []
    yield from _reassignments(
        context,
        tasks,
        period.start,
        exclude={p.resource_id},
        absence_days=days,
        absence_label=f"periode ketidakhadiran {p.resource_id}",
        return_on=absence_return(p),
    )


def rotation_options(p: MemberRotationParams, context: LeverContext) -> Iterator[LeverOption]:
    """Pengganti untuk task yang dilepas anggota yang pindah atau keluar, mulai tanggal pindah."""
    tasks = rotation_tasks(p, context.scenario)
    if not tasks:
        raise NoLeverError(
            f"Tidak ada task yang dilepas {p.resource_id} pada {p.transfer_date.isoformat()}"
        )
    yield from _reassignments(context, tasks, p.transfer_date, exclude={p.resource_id})


def overrun_options(p: TaskOverrunParams, context: LeverContext) -> Iterator[LeverOption]:
    """Pengganti atau penolong untuk task yang overrun, mulai tanggal mulai simulasi."""
    w = context.scenario
    task = w.tasks[p.task_id]
    if not open_tasks(w, [task]):
        raise NoLeverError(f"{task.task_id} tidak dijadwalkan ({task.status})")
    owner = {task.owner} if task.owner else set()
    yield from _one_task_options(context, task, exclude=owner, suffix="")


def blocker_options(p: TaskBlockerParams, context: LeverContext) -> Iterator[LeverOption]:
    """Pengambil task independen, lalu pengganti atau penolong task terblokir, mulai tanggal
    mulai simulasi."""
    w = context.scenario
    blocked = w.tasks[p.task_id]
    exclude = {blocked.owner} if blocked.owner else set()
    independent = independent_tasks(p, w)
    blocked_open = bool(open_tasks(w, [blocked]))
    if not independent and not blocked_open:
        raise NoLeverError(
            "Tidak ada task independen yang belum mulai, dan task terblokir tidak dijadwalkan"
        )
    if independent:
        yield from _reassignments(
            context, independent, context.start_date, exclude=exclude, prefix="Task independen: "
        )
    if blocked_open:
        yield from _one_task_options(context, blocked, exclude=exclude, suffix=" task terblokir")


def change_request_options(p: ChangeRequestParams, context: LeverContext) -> Iterator[LeverOption]:
    """Pemilik task tambahan change request, mulai awal periode terdampak."""
    tasks = open_tasks(context.scenario, added_tasks(p, context.scenario))
    if not tasks:
        raise NoLeverError("Change request ini tidak menambah task")
    yield from _reassignments(context, tasks, p.affected_start, exclude=set())


def _reassignments(
    context: LeverContext,
    tasks: list[SimTask],
    on: date,
    *,
    exclude: Collection[str],
    absence_days: list[date] | None = None,
    absence_label: str = "",
    return_on: date | None = None,
    prefix: str = "",
) -> Iterator[LeverOption]:
    """Satu opsi per anggota yang dapat mengambil setiap kelompok peran `tasks` mulai `on`."""
    groups: dict[str, list[SimTask]] = {}
    for task in sorted(tasks, key=lambda t: t.task_id):
        groups.setdefault(task.required_role_id, []).append(task)
    for role, group in sorted(groups.items(), key=lambda item: (-len(item[1]), item[0])):
        task_ids = tuple(t.task_id for t in group)
        for resource in _takers(context, group, on, exclude):
            reason = None
            rows = _absences(context, resource.resource_id)
            if absence_days and (covering := _absent_throughout(rows, absence_days)):
                period = _period(absence_days[0], absence_days[-1])
                reason = f"Tidak hadir sepanjang {absence_label} {period}: {_listing(covering)}"
            role_text = f" untuk {role}" if len(groups) > 1 else ""
            yield LeverOption(
                resource.resource_id,
                actions=(ReassignTasks(task_ids, resource.resource_id, on, return_on),),
                excluded_reason=reason,
                label=f"{prefix}{_name(resource)}{role_text}",
            )


def _one_task_options(
    context: LeverContext, task: SimTask, *, exclude: Collection[str], suffix: str
) -> Iterator[LeverOption]:
    """Pengganti lalu penolong untuk satu task, per anggota yang memegang perannya."""
    on = context.start_date
    for resource in _takers(context, [task], on, exclude):
        rid = resource.resource_id
        yield LeverOption(
            rid,
            actions=(ReassignTasks((task.task_id,), rid, on),),
            label=f"Pengganti{suffix}: {_name(resource)}",
        )
        yield LeverOption(
            rid,
            actions=(AssistTask((task.task_id,), rid, on),),
            label=f"Penolong{suffix}: {_name(resource)}",
        )


def _takers(
    context: LeverContext, tasks: list[SimTask], on: date, exclude: Collection[str]
) -> list[SimResource]:
    """Anggota yang dapat menangani `tasks` (satu peran) mulai `on`, peran utama lebih dulu."""
    role = tasks[0].required_role_id
    projects = {t.project_id for t in tasks}
    return sorted(
        (
            r
            for r in context.scenario.resources.values()
            if r.resource_id not in exclude
            and holds_role(r, role)
            and r.join_date <= on
            and (r.leave_date is None or r.leave_date > on)
            and all(r.works_on(project_id, on) for project_id in projects)
        ),
        key=lambda r: (r.primary_role_id != role, r.resource_id),
    )


def action_label(situation: Situation, action: ResponseAction, params: Params, w: SimWorld) -> str:
    """Label satu respons resolusi pengguna, dengan awalan yang sama dengan opsi DSS."""
    resource = w.resources.get(action.to_resource_id)
    who = _name(resource) if resource is not None else action.to_resource_id
    if situation == Situation.TASK_OVERRUN:
        return f"{'Penolong' if isinstance(action, AssistTask) else 'Pengganti'}: {who}"
    if situation == Situation.TASK_BLOCKER:
        if isinstance(action, AssistTask):
            return f"Penolong task terblokir: {who}"
        if action.task_ids == (getattr(params, "task_id", None),):
            return f"Pengganti task terblokir: {who}"
        return f"Task independen: {who}"
    return who


def _name(resource: SimResource) -> str:
    return f"{resource.name} ({resource.resource_id})"


def _by_role(resources: Iterable[ResourceRow], role_ids: Collection[str]) -> list[ResourceRow]:
    """Peran utama cocok, lalu peran sekunder cocok (cross-role capable), lalu lainnya."""

    def order(resource: ResourceRow) -> tuple[int, str]:
        if resource.primary_role_id in role_ids:
            return 0, resource.resource_id
        secondary = (resource.secondary_role_ids or "").split(";")
        if resource.cross_role_capable and any(role in role_ids for role in secondary):
            return 1, resource.resource_id
        return 2, resource.resource_id

    return sorted(resources, key=order)


def _absences(context: LeverContext, resource_id: str) -> list[AvailabilityRow]:
    """Ketidakhadiran D-09 anggota; rotation_in adalah kedatangan, bukan ketidakhadiran."""
    return [
        row
        for row in context.index.availability_by_resource.get(resource_id, [])
        if row.absence_type != AbsenceType.ROTATION_IN
    ]


def _overlaps(row: AvailabilityRow, days: list[date]) -> bool:
    return row.date_start <= days[-1] and days[0] <= row.date_end


def _absent_throughout(rows: list[AvailabilityRow], days: list[date]) -> list[AvailabilityRow]:
    """Ketidakhadiran yang bersama-sama menutup setiap hari di `days`; kosong bila ada hari
    yang tidak tertutup."""
    covering = [row for row in rows if _overlaps(row, days)]
    if all(any(row.date_start <= day <= row.date_end for row in covering) for day in days):
        return covering
    return []


def _listing(rows: list[AvailabilityRow]) -> str:
    return "; ".join(
        f"{row.absence_type.value} {_period(row.date_start, row.date_end)}" for row in rows
    )


def _period(start: date, end: date) -> str:
    return f"{start.isoformat()} s.d. {end.isoformat()}"


LEVERS: dict[Situation, LeverSpec] = {
    spec.situation: spec
    for spec in (
        LeverSpec(
            Situation.CHANGE_REQUEST,
            "added_task_owner_id",
            "Pemilik task tambahan",
            LeverKind.REASSIGNMENT,
            change_request_options,
        ),
        LeverSpec(
            Situation.MEMBER_ABSENCE,
            "replacement_resource_id",
            "Pengganti",
            LeverKind.REASSIGNMENT,
            absence_options,
        ),
        LeverSpec(
            Situation.NEW_MEMBER,
            "mentor_resource_id",
            "Mentor",
            LeverKind.PARAMETER,
            mentor_options,
            none_label="Tanpa mentor",
            assign=_assign_mentor,
            current=_current_mentor,
        ),
        LeverSpec(
            Situation.MEMBER_ROTATION,
            "replacement_resource_id",
            "Pengganti",
            LeverKind.REASSIGNMENT,
            rotation_options,
        ),
        LeverSpec(
            Situation.TASK_OVERRUN,
            "replacement_resource_id",
            "Pengganti atau penolong",
            LeverKind.REASSIGNMENT,
            overrun_options,
        ),
        LeverSpec(
            Situation.TASK_BLOCKER,
            "independent_task_owner_id",
            "Pengambil task independen, pengganti, atau penolong",
            LeverKind.REASSIGNMENT,
            blocker_options,
        ),
        LeverSpec(
            Situation.PRIORITY_CHANGE,
            "new_priority_rank",
            "Peringkat prioritas",
            LeverKind.PARAMETER,
            rank_options,
        ),
        LeverSpec(
            Situation.CRITICAL_BUG,
            "resource_id",
            "Perbaikan oleh",
            LeverKind.PARAMETER,
            fixer_options,
            assign=_assign_fixer,
            current=_current_fixer,
        ),
    )
}

# Priority Change tingkat task punya lever sendiri: task yang digantikan (reshuffle).
PRIORITY_TASK_LEVER = LeverSpec(
    Situation.PRIORITY_CHANGE,
    "replaced_task_ids",
    "Task yang digantikan",
    LeverKind.PARAMETER,
    replaced_task_options,
    none_label="Tambah scope (tanpa task yang digantikan)",
    assign=_assign_replaced,
    current=_current_replaced,
)


def lever_for(situation: Situation | str, parameters: Mapping[str, Any]) -> LeverSpec:
    """Lever untuk skenario dengan parameter `parameters` (bentuk JSON)."""
    situation = Situation(situation)
    if situation == Situation.PRIORITY_CHANGE and parameters.get("level") == "task":
        return PRIORITY_TASK_LEVER
    return LEVERS[situation]


def lever_named(situation: Situation | str, lever: str) -> LeverSpec:
    """Lever tersimpan sebuah sweep, menurut namanya."""
    situation = Situation(situation)
    if situation == Situation.PRIORITY_CHANGE and lever == PRIORITY_TASK_LEVER.lever:
        return PRIORITY_TASK_LEVER
    return LEVERS[situation]
