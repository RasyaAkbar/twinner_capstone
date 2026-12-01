"""Respons keputusan yang diterapkan di atas skenario (DSS per skenario, SCRUM-61, SCRUM-63).

Skenario menggambarkan kejadiannya (anggota cuti, task overrun, ...). Respons adalah keputusan
untuk menanggapinya, misalnya memindahkan task ke anggota lain. Mesin simulasi tidak pernah
mengalihkan task sendiri karena pengalihan adalah keputusan (docs/SIMULATION_ENGINE.md,
"Ketidakhadiran"). Respons datang dari resolusi yang dipilih pengguna pada parameter skenario
(`sim_resolution`), atau dari DSS yang mencoba setiap respons yang mungkin sebagai kandidat.

`apply_actions` menerapkan respons pada salinan dunia hasil `sim_rules.apply_scenario`, jadi
dunia baseline tidak pernah berubah. Respons yang tidak masuk akal (anggota atau task tidak
ada, peran tidak cocok, anggota sudah keluar tim atau dirotasi dari proyek task) ditolak dengan
`ResponseActionError` sebelum respons itu mengubah apa pun; kandidat DSS-nya gagal.

- `ReassignTasks` memindahkan task terbuka ke `to_resource_id` mulai `from_date` (sebelum
  tanggal mulai simulasi berarti sejak hari pertama). Pemilik baru memegang peran task sebagai
  peran utama, atau sebagai peran sekunder bila `cross_role_capable` (D-02). Pada hari itu
  penjadwal lebih dulu menjalankan pelepasan task (rotasi, penugasan berakhir), lalu memindahkan
  task dari pemilik lama atau dari pool ke pemilik baru; task yang sudah berjalan dilanjutkan
  dengan sisa effort-nya. Dengan `return_on`, task yang belum selesai kembali ke pemilik
  sebelumnya mulai tanggal itu (pengganti selama cuti). Task yang sudah selesai, dibatalkan,
  atau on hold dilewati dan dicatat. Ketidakhadiran pemilik baru berlaku seperti biasa: task
  menunggunya.
- `AssistTask` menambahkan penolong pada task mulai `from_date`, sampai task selesai. Pemilik
  task tidak berubah. Penolong mengerjakan task-nya sendiri lebih dulu dan membantu dengan
  kapasitas bebas yang tersisa (`sim_scheduler`); syarat perannya sama dengan `ReassignTasks`,
  dan pemilik task tidak dapat menjadi penolongnya sendiri.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.modules.simulasi.sim_rules import AppliedScenario
from app.modules.simulasi.sim_world import Assist, SimResource, SimTask, SimWorld, Transfer


@dataclass(frozen=True)
class ReassignTasks:
    """Pindahkan task terbuka ke anggota lain mulai `from_date`, sampai `return_on` bila ada."""

    task_ids: tuple[str, ...]
    to_resource_id: str
    from_date: date
    return_on: date | None = None

    def as_json(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "type": "reassign_tasks",
            "task_ids": list(self.task_ids),
            "to_resource_id": self.to_resource_id,
            "from_date": self.from_date.isoformat(),
        }
        if self.return_on is not None:
            data["return_on"] = self.return_on.isoformat()
        return data


@dataclass(frozen=True)
class AssistTask:
    """`to_resource_id` membantu task terbuka mulai `from_date` sampai task selesai."""

    task_ids: tuple[str, ...]
    to_resource_id: str
    from_date: date

    def as_json(self) -> dict[str, Any]:
        return {
            "type": "assist_task",
            "task_ids": list(self.task_ids),
            "to_resource_id": self.to_resource_id,
            "from_date": self.from_date.isoformat(),
        }


# Jenis respons yang dikenal mesin; bertambah bila DSS mendapat jenis lever baru.
ResponseAction = ReassignTasks | AssistTask


class ResponseActionError(ValueError):
    """Respons tidak dapat diterapkan pada skenario ini."""


def apply_actions(applied: AppliedScenario, actions: Iterable[ResponseAction]) -> None:
    """Terapkan `actions` berurutan pada `applied.world` (salinan skenario)."""
    for action in actions:
        if isinstance(action, AssistTask):
            _assist(applied, action)
        else:
            _reassign(applied, action)


def _reassign(applied: AppliedScenario, action: ReassignTasks) -> None:
    w = applied.world
    resource = _member(w, action.to_resource_id, action.from_date)
    moving, skipped = _open_tasks(w, action.task_ids)
    for task in moving:
        _check_owner(w, task, resource, action.from_date)
    # Sudah milik anggota itu dan tidak akan dilepas: tidak ada yang dipindahkan.
    moving = [t for t in moving if not (t.owner == resource.resource_id and not t.releases)]

    returned: list[str] = []
    for task in moving:
        previous = task.owner
        task.transfers.append(Transfer(action.from_date, resource.resource_id))
        if action.return_on is not None and previous and previous != resource.resource_id:
            task.transfers.append(Transfer(action.return_on, previous))
            returned.append(f"{task.task_id} ke {previous}")
    applied.targets.add_tasks(w, [t.task_id for t in moving])
    if moving:
        applied.targets.resources.add(resource.resource_id)
        applied.notes.append(
            f"Respons: {', '.join(t.task_id for t in moving)} dialihkan ke "
            f"{resource.resource_id} mulai {action.from_date.isoformat()}; task yang sudah "
            "berjalan dilanjutkan dengan sisa effort-nya."
        )
    if returned and action.return_on is not None:
        applied.notes.append(
            f"Respons: mulai {action.return_on.isoformat()} task yang belum selesai kembali "
            f"({', '.join(returned)})."
        )
    _note_skipped(applied, skipped, "dialihkan")


def _assist(applied: AppliedScenario, action: AssistTask) -> None:
    w = applied.world
    resource = _member(w, action.to_resource_id, action.from_date)
    helped, skipped = _open_tasks(w, action.task_ids)
    for task in helped:
        _check_owner(w, task, resource, action.from_date)
        if task.owner == resource.resource_id:
            raise ResponseActionError(
                f"{resource.resource_id} sudah pemilik {task.task_id}, jadi tidak dapat menjadi "
                "penolongnya"
            )
    for task in helped:
        task.assists.append(Assist(action.from_date, resource.resource_id))
    applied.targets.add_tasks(w, [t.task_id for t in helped])
    if helped:
        applied.targets.resources.add(resource.resource_id)
        applied.notes.append(
            f"Respons: {resource.resource_id} membantu {', '.join(t.task_id for t in helped)} "
            f"mulai {action.from_date.isoformat()} dengan kapasitas yang tersisa dari task-nya "
            "sendiri; bantuan mempercepat pekerjaan dan mempersingkat sisa blokir."
        )
    _note_skipped(applied, skipped, "dibantu")


def _member(w: SimWorld, resource_id: str, on: date) -> SimResource:
    resource = w.resources.get(resource_id)
    if resource is None:
        raise ResponseActionError(f"Anggota {resource_id} tidak ada di baseline")
    if resource.leave_date is not None and resource.leave_date <= on:
        raise ResponseActionError(
            f"{resource.resource_id} sudah keluar tim pada {resource.leave_date.isoformat()}"
        )
    return resource


def _open_tasks(w: SimWorld, task_ids: Iterable[str]) -> tuple[list[SimTask], list[str]]:
    """Task yang masih dijadwalkan, dan label task yang dilewati."""
    found: list[SimTask] = []
    skipped: list[str] = []
    for task_id in dict.fromkeys(task_ids):
        task = w.tasks.get(task_id)
        if task is None:
            raise ResponseActionError(f"Task {task_id} tidak ada di skenario")
        if w.schedulable(task):
            found.append(task)
        else:
            skipped.append(f"{task_id} ({task.status})")
    return found, skipped


def _note_skipped(applied: AppliedScenario, skipped: list[str], verb: str) -> None:
    if skipped:
        applied.notes.append(
            f"Respons: {', '.join(skipped)} tidak {verb} karena tidak lagi dijadwalkan."
        )


def holds_role(resource: SimResource, role_id: str) -> bool:
    """Peran utama sama, atau peran sekunder sama bila anggota cross-role capable (D-02)."""
    return resource.primary_role_id == role_id or (
        resource.cross_role_capable and role_id in resource.secondary_role_ids
    )


def _check_owner(w: SimWorld, task: SimTask, resource: SimResource, on: date) -> None:
    """Anggota memegang peran task dan masih mengerjakan proyek task pada `on`."""
    role = task.required_role_id
    if not holds_role(resource, role):
        raise ResponseActionError(
            f"{resource.resource_id} tidak memegang peran {role} untuk {task.task_id}"
        )
    if not resource.works_on(task.project_id, on):
        raise ResponseActionError(
            f"{resource.resource_id} tidak lagi mengerjakan proyek {task.project_id} mulai "
            f"{resource.excluded_projects[task.project_id].isoformat()}"
        )
