"""Resolusi pilihan pengguna pada parameter skenario (bagian "Resolusi" formulir UC-02).

Resolusi adalah keputusan untuk menanggapi situasi, dan selalu opsional. Mentor (New Member) dan
anggota yang memperbaiki bug (Critical Bug) dibaca langsung oleh aturan situasinya (`sim_rules`,
`RULE_RESOLUTIONS`). Resolusi lain berupa pengalihan task atau penolong, jadi diterjemahkan ke
respons mesin (`sim_actions`) dengan task dan tanggal yang sama dengan yang dicoba DSS per
skenario (`dss.sweep_levers`), sehingga pilihan pengguna dan kandidat DSS sebanding:

- Change Request: pemilik setiap task tambahan (`CR-001`, ...) mendapat task itu lewat
  `ReassignTasks` mulai awal periode terdampak.
- Member Absence: pengganti mendapat task terdampak lewat `ReassignTasks` mulai awal
  ketidakhadiran; task yang belum selesai kembali ke pemiliknya sesudah periode berakhir.
- Rotation / Withdrawal: pengganti mendapat task yang dilepas lewat `ReassignTasks` mulai
  tanggal pindah.
- Task Overrun: penolong (`AssistTask`) atau pengganti (`ReassignTasks`) untuk task overrun
  mulai tanggal mulai simulasi.
- Task Blocker: pengambil task independen yang belum mulai (`ReassignTasks`), dan/atau penolong
  atau pengganti task terblokir, mulai tanggal mulai simulasi. Penolong task terblokir
  mempersingkat sisa blokirnya.

Task terdampak Member Absence tanpa `affected_task_ids`: task terbuka anggota itu yang sudah
berjalan atau dapat dimulai sebelum ketidakhadirannya berakhir.
"""

from collections.abc import Iterable
from datetime import date, timedelta

from app.modules.simulasi.scenario_models import Situation
from app.modules.simulasi.scenario_params import (
    ChangeRequestParams,
    MemberAbsenceParams,
    MemberRotationParams,
    Params,
    TaskBlockerParams,
)
from app.modules.simulasi.sim_actions import (
    AssistTask,
    ReassignTasks,
    ResponseAction,
    ResponseActionError,
    apply_actions,
)
from app.modules.simulasi.sim_rules import AppliedScenario, apply_scenario
from app.modules.simulasi.sim_world import SimTask, SimWorld, build_world
from app.modules.simulasi.snapshot_schemas import BaselineSnapshotData

ONE_DAY = timedelta(days=1)
# Resolusi yang dibaca aturan situasinya sendiri, bukan respons mesin.
RULE_RESOLUTIONS = frozenset({Situation.NEW_MEMBER, Situation.CRITICAL_BUG})


# --- task yang ditangani resolusi --------------------------------------------------------------


def open_tasks(w: SimWorld, tasks: Iterable[SimTask]) -> list[SimTask]:
    """Task yang masih dijadwalkan (belum selesai, tidak dibatalkan atau on hold), tanpa ganda."""
    return [t for t in {t.task_id: t for t in tasks}.values() if w.schedulable(t)]


def added_tasks(p: ChangeRequestParams, w: SimWorld) -> list[SimTask]:
    """Task tambahan change request, urut sesuai `added_tasks` (CR-001, CR-002, ...)."""
    return sorted(
        (t for t in w.tasks.values() if t.added and t.project_id == p.project_id),
        key=lambda t: t.task_id,
    )


def absence_tasks(p: MemberAbsenceParams, w: SimWorld) -> list[SimTask]:
    """Task anggota yang tidak hadir yang dialihkan selama ketidakhadirannya."""
    if p.affected_task_ids:
        tasks = [w.tasks[task_id] for task_id in p.affected_task_ids]
    else:
        tasks = [
            t
            for t in w.tasks.values()
            if t.owner == p.resource_id and (t.started or w.earliest(t) <= p.absence_period.end)
        ]
    return open_tasks(w, tasks)


def absence_return(p: MemberAbsenceParams) -> date:
    """Task kembali ke pemiliknya mulai hari sesudah ketidakhadiran berakhir."""
    return p.absence_period.end + ONE_DAY


def rotation_tasks(p: MemberRotationParams, w: SimWorld) -> list[SimTask]:
    """Task yang dilepas anggota yang pindah atau keluar pada tanggal pindah."""
    released = [
        t
        for t in w.tasks.values()
        if any(r.on == p.transfer_date and r.resource_id == p.resource_id for r in t.releases)
    ]
    return open_tasks(w, released)


def independent_tasks(p: TaskBlockerParams, w: SimWorld) -> list[SimTask]:
    """Task independen yang belum mulai (yang sudah berjalan tetap pada pemiliknya)."""
    tasks = open_tasks(w, [w.tasks[task_id] for task_id in p.independent_task_ids])
    return [t for t in tasks if not t.started]


def one_task(mode: str, task_id: str, resource_id: str, on: date) -> ResponseAction:
    """Penolong (`helper`) atau pengganti (`replacement`) untuk satu task."""
    if mode == "helper":
        return AssistTask((task_id,), resource_id, on)
    return ReassignTasks((task_id,), resource_id, on)


def _ids(tasks: Iterable[SimTask]) -> tuple[str, ...]:
    return tuple(sorted(t.task_id for t in tasks))


# --- resolusi -> respons -----------------------------------------------------------------------


def resolution_actions(
    situation: Situation | str, params: Params, w: SimWorld
) -> tuple[ResponseAction, ...]:
    """Respons mesin untuk resolusi `params` pada dunia skenario `w` (sesudah aturannya)."""
    situation = Situation(situation)
    r = getattr(params, "resolution", None)
    if r is None or situation in RULE_RESOLUTIONS:
        return ()
    start = w.start_date
    if situation == Situation.CHANGE_REQUEST:
        assert isinstance(params, ChangeRequestParams)
        by_owner: dict[str, list[SimTask]] = {}
        for task, owner in zip(added_tasks(params, w), r.added_task_owner_ids):
            by_owner.setdefault(owner, []).append(task)
        on = params.affected_start
        return tuple(ReassignTasks(_ids(tasks), owner, on) for owner, tasks in by_owner.items())
    if situation == Situation.MEMBER_ABSENCE:
        assert isinstance(params, MemberAbsenceParams)
        tasks = absence_tasks(params, w)
        if not tasks:
            return ()
        return (
            ReassignTasks(
                _ids(tasks),
                r.replacement_resource_id,
                params.absence_period.start,
                absence_return(params),
            ),
        )
    if situation == Situation.MEMBER_ROTATION:
        assert isinstance(params, MemberRotationParams)
        tasks = rotation_tasks(params, w)
        if not tasks:
            return ()
        return (ReassignTasks(_ids(tasks), r.replacement_resource_id, params.transfer_date),)
    if situation == Situation.TASK_OVERRUN:
        return (one_task(r.mode, params.task_id, r.resource_id, start),)
    if situation == Situation.TASK_BLOCKER:
        assert isinstance(params, TaskBlockerParams)
        actions: list[ResponseAction] = []
        if r.independent_task_owner_id is not None:
            tasks = independent_tasks(params, w)
            if tasks:
                actions.append(ReassignTasks(_ids(tasks), r.independent_task_owner_id, start))
        if r.blocked_task_mode is not None and r.blocked_task_resource_id is not None:
            actions.append(
                one_task(r.blocked_task_mode, params.task_id, r.blocked_task_resource_id, start)
            )
        return tuple(actions)
    return ()


def apply_resolution(applied: AppliedScenario, situation: Situation | str, params: Params) -> None:
    """Terapkan resolusi pengalihan/penolong pada `applied.world` (sesudah aturan situasi)."""
    apply_actions(applied, resolution_actions(situation, params, applied.world))


def resolution_errors(
    snapshot: BaselineSnapshotData,
    situation: Situation | str,
    params: Params,
    start_date: date | None = None,
) -> list[str]:
    """Penolakan mesin atas resolusi `params` (misalnya peran task yang baru terlihat di
    skenario); kosong bila resolusi dapat diterapkan atau tidak ada."""
    if getattr(params, "resolution", None) is None or Situation(situation) in RULE_RESOLUTIONS:
        return []
    applied = apply_scenario(build_world(snapshot, start_date), situation, params)
    try:
        apply_resolution(applied, situation, params)
    except ResponseActionError as exc:
        return [str(exc)]
    return []
