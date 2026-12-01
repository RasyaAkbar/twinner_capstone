"""Skema dan aturan parameter skenario per situasi keputusan (SCRUM-22, UC-02/SCRUM-20).

Sumber: Tabel 4.2 (delapan situasi) dan Tabel 4.4 (masukan per situasi). Satu model Pydantic
per situasi; nama field-nya mengikuti kolom Data Dictionary bila merujuk data baseline
(`project_id`, `resource_id`, `task_id`, `role_id`). Tabel lengkapnya ada di
docs/SCENARIO_MANAGER.md.

Validasi berjalan dua tahap dan dipakai bersama oleh API dan formulir UC-02 (skema JSON-nya
dikirim lewat `GET /simulasi/scenarios/situations`):

1. Bentuk (Pydantic): field wajib, tipe, format ID dan tanggal, nilai enum, batas angka.
2. Isi terhadap baseline snapshot skenario (`check_*`): anggota, task, proyek, peran, dan
   penugasan yang dipilih ada di snapshot; periode berurutan; tanggal dalam rentang baseline;
   serta aturan khusus situasi (misalnya durasi revisi overrun harus lebih dari durasi awal).

Setiap situasi punya `resolution` opsional: keputusan untuk menanggapi situasinya (misalnya
pengganti anggota yang cuti). Kosong berarti tanpa resolusi; bila diisi, field wajibnya harus
lengkap dan anggotanya harus memegang peran task yang ditanganinya. Mesin menerapkannya lewat
`sim_resolution`.

Tahap 2 tidak menyentuh basis data. `BaselineIndex` dibangun dari `BaselineSnapshotData`,
sehingga aturan dapat dites tanpa PostgreSQL.
"""

import math
from collections import defaultdict, deque
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Annotated, Any, Literal, get_args

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from app.modules.data.enums import (
    ACTIVE_PROJECT_STATUSES,
    ASSIGNMENT_ID_PATTERN,
    AbsenceType,
    ProjectStatus,
    Seniority,
    Severity,
    TaskStatus,
)
from app.modules.simulasi.scenario_models import Situation
from app.modules.simulasi.snapshot_schemas import (
    ID_EXAMPLES,
    AssignmentRow,
    AvailabilityRow,
    BaselineSnapshotData,
    IsoDate,
    ProjectId,
    ProjectRow,
    ResourceId,
    ResourceRow,
    RoleId,
    RoleRow,
    TaskId,
    TaskRow,
)

# Batas jumlah hari untuk durasi dan estimasi: satu tahun kalender sudah jauh di atas task
# terbesar di baseline, dan mencegah salah ketik (misalnya 3000) masuk ke simulasi.
MAX_DAYS = 365
# Periode ketidakhadiran terpanjang, termasuk cuti melahirkan.
MAX_PERIOD_DAYS = 366
# Tanggal skenario boleh melewati tanggal akhir baseline sejauh ini (target baru, misalnya).
HORIZON_SLACK_DAYS = 365
MAX_ITEMS = 200
# Waktu mentor untuk anggota baru (SCRUM-24): bagian kapasitas hariannya selama onboarding.
DEFAULT_MENTOR_SHARE = 0.2
MAX_MENTOR_SHARE = 0.5

# Task yang sudah selesai atau dibatalkan tidak dapat lagi dikurangi, terlambat, atau terblokir.
CLOSED_TASK_STATUSES = frozenset({TaskStatus.DONE, TaskStatus.DROPPED})
# Task yang tidak dijadwalkan mesin: tidak dapat dialihkan atau dibantu.
UNSCHEDULED_TASK_STATUSES = CLOSED_TASK_STATUSES | {TaskStatus.ON_HOLD}
# Task yang sudah berjalan menurut status D-05, selain yang punya actual_start.
STARTED_TASK_STATUSES = frozenset({TaskStatus.IN_PROGRESS, TaskStatus.IN_QA})
# Jenis ketidakhadiran (D-09) untuk situasi Member Absence. Rotasi punya situasinya sendiri.
LeaveType = Literal["planned_leave", "sudden_leave", "maternity_leave"]
LEAVE_TYPES: tuple[str, ...] = get_args(LeaveType)
# Resolusi untuk satu task: penolong (helper) membantu dengan kapasitas yang tersisa dari task-nya
# sendiri; pengganti (replacement) mengambil alih task.
ResolutionMode = Literal["helper", "replacement"]
# Priority Change: urutan prioritas proyek, atau prioritas task di dalam satu proyek.
PriorityLevel = Literal["project", "task"]
# Priority Change tingkat task: tambah scope (task berjalan diselesaikan dulu) atau reshuffle
# (task berprioritas lebih rendah digantikan dan langsung dipending).
PriorityMode = Literal["add_scope", "reshuffle"]

Loc = tuple[str | int, ...]


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


Days = Annotated[float, Field(gt=0, le=MAX_DAYS)]
AssignmentId = Annotated[str, StringConstraints(pattern=ASSIGNMENT_ID_PATTERN, max_length=20)]
TaskName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


def _ids(description: str) -> Any:
    """Daftar ID opsional (bawaan kosong)."""
    return Field(default_factory=list, max_length=MAX_ITEMS, description=description)


class DateRange(Params):
    start: IsoDate = Field(description="Tanggal mulai (YYYY-MM-DD)")
    end: IsoDate = Field(description="Tanggal selesai (YYYY-MM-DD), tidak sebelum mulai")


class NewTask(Params):
    task_name: TaskName
    required_role_id: RoleId = Field(description="Peran yang mengerjakan, dari baseline")
    estimated_days: Days = Field(description="Estimasi hari kerja")


def _resolution(description: str) -> Any:
    return Field(default=None, description=f"Resolusi opsional: {description}")


class ChangeRequestResolution(Params):
    added_task_owner_ids: list[ResourceId] = Field(
        min_length=1,
        max_length=MAX_ITEMS,
        description="Pemilik setiap task tambahan, urut sesuai daftar task tambahan; anggota "
        "harus memegang peran task itu",
    )


class ChangeRequestParams(Params):
    """Mid-sprint Change Request"""

    project_id: ProjectId = Field(description="Proyek yang menerima permintaan perubahan")
    added_tasks: list[NewTask] = Field(
        default_factory=list, max_length=MAX_ITEMS, description="Task baru beserta estimasinya"
    )
    removed_task_ids: list[TaskId] = _ids("Task proyek ini yang dikeluarkan dari scope")
    affected_start: IsoDate = Field(
        description="Mulai periode terdampak; periodenya berlangsung sampai tanggal target"
    )
    target_date: IsoDate = Field(
        description="Target selesai permintaan perubahan, sekaligus akhir periode terdampak"
    )
    resolution: ChangeRequestResolution | None = _resolution(
        "pemilik task tambahan; kosong berarti diambil anggota berperan sama yang paling longgar"
    )

    @model_validator(mode="before")
    @classmethod
    def _legacy_period(cls, data: Any) -> Any:
        """Skenario lama menyimpan periode terdampak sebagai `affected_period` (start, end);
        akhirnya kini tanggal target."""
        if not isinstance(data, dict) or "affected_period" not in data:
            return data
        data = dict(data)
        period = data.pop("affected_period")
        if "affected_start" not in data and isinstance(period, dict) and "start" in period:
            data["affected_start"] = period["start"]
        return data


class MemberAbsenceResolution(Params):
    replacement_resource_id: ResourceId = Field(
        description="Anggota berperan sama yang mengambil task terdampak mulai awal "
        "ketidakhadiran; task kembali ke pemiliknya setelah periode berakhir"
    )


class MemberAbsenceParams(Params):
    """Member Absence"""

    resource_id: ResourceId = Field(description="Anggota yang tidak hadir")
    absence_type: LeaveType = Field(description="Jenis ketidakhadiran")
    absence_period: DateRange = Field(description="Periode ketidakhadiran")
    affected_task_ids: list[TaskId] = _ids(
        "Task anggota ini yang terdampak; kosong berarti semua task aktifnya"
    )
    resolution: MemberAbsenceResolution | None = _resolution(
        "pengganti untuk task terdampak; kosong berarti task menunggu anggotanya kembali"
    )


class NewMemberResolution(Params):
    mentor_resource_id: ResourceId = Field(description="Anggota yang membimbing selama onboarding")
    mentor_share: float | None = Field(
        default=None,
        gt=0,
        le=MAX_MENTOR_SHARE,
        description="Bagian kapasitas harian mentor untuk membimbing (0.2 = 20%); kosong berarti "
        f"{DEFAULT_MENTOR_SHARE:g}",
    )


class NewMemberParams(Params):
    """New Member"""

    role_id: RoleId = Field(description="Peran anggota baru")
    seniority: Seniority
    join_date: IsoDate = Field(description="Tanggal bergabung")
    onboarding_weeks: float = Field(ge=1, le=2, description="Lama onboarding, 1 sampai 2 minggu")
    initial_capacity: float = Field(
        gt=0, le=1, description="Kapasitas selama onboarding, pecahan kapasitas penuh (0.5 = 50%)"
    )
    resolution: NewMemberResolution | None = _resolution("mentor; kosong berarti tanpa mentor")

    @model_validator(mode="before")
    @classmethod
    def _legacy_mentor(cls, data: Any) -> Any:
        """Skenario lama menyimpan mentor di luar `resolution`."""
        if not isinstance(data, dict) or not {"mentor_resource_id", "mentor_share"} & data.keys():
            return data
        data = dict(data)
        mentor = data.pop("mentor_resource_id", None)
        share = data.pop("mentor_share", None)
        if mentor is not None and data.get("resolution") is None:
            data["resolution"] = {"mentor_resource_id": mentor, "mentor_share": share}
        return data


class MemberRotationResolution(Params):
    replacement_resource_id: ResourceId = Field(
        description="Anggota berperan sama yang mengambil task yang dilepas mulai tanggal pindah"
    )


class MemberRotationParams(Params):
    """Member Rotation or Withdrawal"""

    resource_id: ResourceId = Field(description="Anggota yang dipindahkan atau keluar")
    origin_project_id: ProjectId = Field(description="Proyek asal")
    destination_project_id: ProjectId | None = Field(
        default=None, description="Proyek tujuan; kosong berarti anggota keluar dari tim"
    )
    transfer_date: IsoDate = Field(description="Tanggal pindah atau keluar")
    existing_assignment_ids: list[AssignmentId] = _ids(
        "Penugasan di proyek asal yang dilepas; kosong berarti semua penugasan aktifnya"
    )
    resolution: MemberRotationResolution | None = _resolution(
        "pengganti untuk task yang dilepas; kosong berarti diambil anggota berperan sama yang "
        "paling longgar"
    )


class TaskOverrunResolution(Params):
    mode: ResolutionMode = Field(
        description="helper: membantu dengan kapasitas yang tersisa dari task-nya sendiri; "
        "replacement: mengambil alih sisa pekerjaan"
    )
    resource_id: ResourceId = Field(
        description="Anggota berperan sama yang membantu atau mengganti"
    )


class TaskOverrunParams(Params):
    """Task Overrun"""

    task_id: TaskId = Field(description="Task yang melebihi estimasi")
    original_days: Days = Field(description="Estimasi awal, sama dengan estimasi di baseline")
    revised_days: Days = Field(description="Estimasi baru, lebih dari estimasi awal")
    remaining_days: Days = Field(description="Sisa pekerjaan dalam hari kerja")
    resolution: TaskOverrunResolution | None = _resolution("penolong atau pengganti untuk task")


class TaskBlockerResolution(Params):
    independent_task_owner_id: ResourceId | None = Field(
        default=None,
        description="Anggota berperan sama yang mengerjakan task independen yang belum mulai; "
        "kosong berarti pemilik task terblokir",
    )
    blocked_task_mode: ResolutionMode | None = Field(
        default=None,
        description="helper: membantu task terblokir sehingga blokir dan pekerjaannya lebih "
        "singkat; replacement: mengambil alih task terblokir",
    )
    blocked_task_resource_id: ResourceId | None = Field(
        default=None, description="Anggota berperan sama yang membantu atau mengganti"
    )


class TaskBlockerParams(Params):
    """Task Blocker"""

    task_id: TaskId = Field(description="Task yang terblokir")
    blocking_task_id: TaskId | None = Field(
        default=None,
        description="Dependency penghambat (task yang ditunggu); kosong bila penghambatnya "
        "di luar baseline",
    )
    blocking_days: Days = Field(description="Lama blokir dalam hari kerja")
    independent_task_ids: list[TaskId] = _ids("Task yang tetap bisa dikerjakan selama blokir")
    resolution: TaskBlockerResolution | None = _resolution(
        "pengambil task independen, dan/atau penolong atau pengganti task terblokir"
    )


class PriorityTask(NewTask):
    priority_rank: int = Field(ge=1, description="Prioritas task di proyeknya, 1 = tertinggi")


class TaskPriority(Params):
    task_id: TaskId = Field(description="Task proyek ini yang prioritasnya diubah")
    priority_rank: int = Field(ge=1, description="Prioritas baru task, 1 = tertinggi")


PROJECT_LEVEL_FIELDS = ("new_priority_rank", "affected_task_ids", "estimated_days")
TASK_LEVEL_FIELDS = ("mode", "new_tasks", "reprioritized_tasks", "replaced_task_ids")


class PriorityChangeParams(Params):
    """Priority Change"""

    project_id: ProjectId = Field(description="Proyek yang prioritasnya diubah")
    level: PriorityLevel = Field(
        default="project",
        description="project: urutan prioritas proyek; task: prioritas task di dalam proyek",
    )
    new_priority_rank: int | None = Field(
        default=None, ge=1, description="Tingkat proyek: prioritas baru proyek, 1 = tertinggi"
    )
    affected_task_ids: list[TaskId] = _ids(
        "Tingkat proyek: task proyek ini yang terdampak; kosong berarti semua task aktifnya"
    )
    estimated_days: Days | None = Field(
        default=None,
        description="Tingkat proyek: estimasi hari kerja task terdampak; kosong berarti "
        "estimasi baseline",
    )
    mode: PriorityMode | None = Field(
        default=None,
        description="Tingkat task: add_scope (task berjalan diselesaikan dulu, peluncuran dapat "
        "mundur) atau reshuffle (fitur berprioritas lebih rendah digantikan dan langsung "
        "dipending)",
    )
    new_tasks: list[PriorityTask] = Field(
        default_factory=list,
        max_length=MAX_ITEMS,
        description="Tingkat task: fitur baru beserta estimasi dan prioritasnya",
    )
    reprioritized_tasks: list[TaskPriority] = Field(
        default_factory=list,
        max_length=MAX_ITEMS,
        description="Tingkat task: task yang prioritasnya diubah",
    )
    replaced_task_ids: list[TaskId] = _ids(
        "Reshuffle: task berprioritas lebih rendah yang digantikan dan langsung dipending"
    )
    target_date: IsoDate = Field(description="Target baru proyek")


class CriticalBugResolution(Params):
    resource_id: ResourceId = Field(
        description="Anggota yang memperbaiki, menggantikan pemilik task terdampak"
    )


class CriticalBugParams(Params):
    """Critical Bug"""

    severity: Severity
    fixing_days: Days = Field(description="Lama perbaikan dalam hari kerja")
    affected_task_ids: list[TaskId] = Field(
        min_length=1,
        max_length=MAX_ITEMS,
        description="Task yang terdampak bug. Task terbuka berhenti sampai perbaikan selesai; "
        "pemilik task pertama yang memperbaiki bila resolusi kosong",
    )
    resolution: CriticalBugResolution | None = _resolution(
        "anggota lain yang memperbaiki; kosong berarti pemilik task terdampak pertama"
    )

    @model_validator(mode="before")
    @classmethod
    def _legacy_fixer(cls, data: Any) -> Any:
        """Skenario lama menyimpan anggota yang memperbaiki di `resource_id`."""
        if not isinstance(data, dict) or "resource_id" not in data:
            return data
        data = dict(data)
        fixer = data.pop("resource_id")
        if fixer is not None and data.get("resolution") is None:
            data["resolution"] = {"resource_id": fixer}
        return data


# --- indeks baseline ---------------------------------------------------------------------------


@dataclass
class BaselineIndex:
    """Isi baseline snapshot yang sudah diindeks untuk pemeriksaan parameter."""

    projects: dict[str, ProjectRow]
    resources: dict[str, ResourceRow]
    roles: dict[str, RoleRow]
    tasks: dict[str, TaskRow]
    assignments: dict[str, AssignmentRow]
    assignments_by_resource: dict[str, list[AssignmentRow]]
    assignments_by_task: dict[str, list[AssignmentRow]]
    availability_by_resource: dict[str, list[AvailabilityRow]]
    # task -> task yang ditunggunya, dan task -> task yang menunggunya.
    depends_on: dict[str, set[str]]
    dependents: dict[str, set[str]]
    # Rentang tanggal yang masuk akal untuk skenario, None bila baseline tanpa proyek.
    horizon: tuple[date, date] | None

    @classmethod
    def build(cls, baseline: BaselineSnapshotData) -> "BaselineIndex":
        assignments_by_resource: dict[str, list[AssignmentRow]] = defaultdict(list)
        assignments_by_task: dict[str, list[AssignmentRow]] = defaultdict(list)
        for assignment in baseline.assignments:
            assignments_by_resource[assignment.resource_id].append(assignment)
            assignments_by_task[assignment.task_id].append(assignment)
        availability_by_resource: dict[str, list[AvailabilityRow]] = defaultdict(list)
        for row in baseline.availability:
            availability_by_resource[row.resource_id].append(row)
        depends_on: dict[str, set[str]] = defaultdict(set)
        dependents: dict[str, set[str]] = defaultdict(set)
        for dependency in baseline.task_dependencies:
            depends_on[dependency.task_id].add(dependency.depends_on_task_id)
            dependents[dependency.depends_on_task_id].add(dependency.task_id)

        horizon = None
        if baseline.projects:
            ends = [p.target_launch_date for p in baseline.projects]
            ends += [p.actual_launch_date for p in baseline.projects if p.actual_launch_date]
            ends += [t.planned_finish for t in baseline.tasks]
            horizon = (
                min(p.start_date for p in baseline.projects),
                max(ends) + timedelta(days=HORIZON_SLACK_DAYS),
            )
        return cls(
            projects={p.project_id: p for p in baseline.projects},
            resources={r.resource_id: r for r in baseline.resources},
            roles={r.role_id: r for r in baseline.roles},
            tasks={t.task_id: t for t in baseline.tasks},
            assignments={a.assignment_id: a for a in baseline.assignments},
            assignments_by_resource=dict(assignments_by_resource),
            assignments_by_task=dict(assignments_by_task),
            availability_by_resource=dict(availability_by_resource),
            depends_on=dict(depends_on),
            dependents=dict(dependents),
            horizon=horizon,
        )

    def downstream(self, task_id: str) -> set[str]:
        """Semua task yang bergantung, langsung atau tidak langsung, pada `task_id`."""
        found: set[str] = set()
        queue = deque([task_id])
        while queue:
            for dependent in self.dependents.get(queue.popleft(), ()):
                if dependent not in found:
                    found.add(dependent)
                    queue.append(dependent)
        found.discard(task_id)
        return found

    def owner(self, task_id: str) -> str | None:
        """Pemilik task: penugasan aktif (belum dilepas) terakhir, seperti D-07 di mesin."""
        active = [a for a in self.assignments_by_task.get(task_id, []) if a.released_date is None]
        return latest_assignment(active)

    def last_assignee(self, task_id: str) -> str | None:
        """Anggota yang terakhir ditugasi task, termasuk penugasan yang sudah dilepas."""
        return latest_assignment(self.assignments_by_task.get(task_id, []))

    def active_tasks(self, resource_id: str) -> list[TaskRow]:
        """Task terbuka yang dijadwalkan dengan penugasan aktif `resource_id`."""
        found: dict[str, TaskRow] = {}
        for assignment in self.assignments_by_resource.get(resource_id, []):
            task = self.tasks.get(assignment.task_id)
            if assignment.released_date is None and task is not None and is_open(task):
                found[task.task_id] = task
        return list(found.values())


def latest_assignment(assignments: Iterable[AssignmentRow]) -> str | None:
    """Anggota pada penugasan terakhir (urutan yang sama dengan pemilik task di mesin)."""
    last = max(
        assignments,
        key=lambda a: (a.assigned_date, a.is_takeover, a.assignment_id),
        default=None,
    )
    return last.resource_id if last is not None else None


def is_open(task: TaskRow) -> bool:
    """Task yang dijadwalkan mesin: belum selesai, tidak dibatalkan, dan tidak on hold."""
    return task.status not in UNSCHEDULED_TASK_STATUSES


def is_started(task: TaskRow) -> bool:
    return task.actual_start is not None or task.status in STARTED_TASK_STATUSES


def holds_role(resource: ResourceRow, role_id: str) -> bool:
    """Peran utama sama, atau peran sekunder sama bila anggota cross-role capable (D-02)."""
    secondary = (resource.secondary_role_ids or "").split(";")
    return resource.primary_role_id == role_id or (
        resource.cross_role_capable and role_id in secondary
    )


# --- kesalahan parameter -----------------------------------------------------------------------


@dataclass(frozen=True)
class ParameterError:
    """Satu kesalahan; `loc` relatif terhadap objek `parameters`."""

    loc: Loc
    message: str
    type: str

    def as_detail(self) -> dict[str, Any]:
        # Bentuknya sama dengan error validasi FastAPI (dan `FieldError` modul Data), sehingga
        # formulir cukup punya satu cara menandai field yang salah.
        return {"loc": ["body", "parameters", *self.loc], "msg": self.message, "type": self.type}


@dataclass
class _Checker:
    index: BaselineIndex
    errors: list[ParameterError] = field(default_factory=list)

    def add(self, loc: Loc, message: str, kind: str) -> None:
        self.errors.append(ParameterError(loc, message, kind))

    def project(self, loc: Loc, project_id: str) -> ProjectRow | None:
        project = self.index.projects.get(project_id)
        if project is None:
            self.add(loc, f"Proyek {project_id} tidak ada di baseline", "project_not_found")
        return project

    def resource(self, loc: Loc, resource_id: str) -> ResourceRow | None:
        resource = self.index.resources.get(resource_id)
        if resource is None:
            self.add(loc, f"Anggota {resource_id} tidak ada di baseline", "resource_not_found")
        return resource

    def role(self, loc: Loc, role_id: str) -> RoleRow | None:
        role = self.index.roles.get(role_id)
        if role is None:
            self.add(loc, f"Peran {role_id} tidak ada di baseline", "role_not_found")
        return role

    def task(self, loc: Loc, task_id: str, *, open_only: bool) -> TaskRow | None:
        task = self.index.tasks.get(task_id)
        if task is None:
            self.add(loc, f"Task {task_id} tidak ada di baseline", "task_not_found")
            return None
        if open_only and task.status in CLOSED_TASK_STATUSES:
            self.add(loc, f"Task {task_id} sudah berstatus {task.status.value}", "task_closed")
            return None
        return task

    def tasks(
        self, name: str, task_ids: list[str], *, open_only: bool
    ) -> list[tuple[int, TaskRow]]:
        """Periksa daftar task; kembalikan yang lolos beserta posisinya di daftar."""
        found: list[tuple[int, TaskRow]] = []
        seen: set[str] = set()
        for position, task_id in enumerate(task_ids):
            loc = (name, position)
            if task_id in seen:
                self.add(loc, f"Task {task_id} disebut lebih dari sekali", "duplicate")
                continue
            seen.add(task_id)
            task = self.task(loc, task_id, open_only=open_only)
            if task is not None:
                found.append((position, task))
        return found

    def same_project(
        self, name: str, tasks: list[tuple[int, TaskRow]], project: ProjectRow | None
    ) -> None:
        if project is None:
            return
        for position, task in tasks:
            if task.project_id != project.project_id:
                self.add(
                    (name, position),
                    f"Task {task.task_id} milik proyek {task.project_id}, "
                    f"bukan {project.project_id}",
                    "task_other_project",
                )

    def period(self, name: str, period: DateRange) -> bool:
        """Periode berurutan dan tidak terlalu panjang; True bila keduanya terpenuhi."""
        if period.end < period.start:
            self.add(
                (name, "end"),
                f"Tidak boleh sebelum tanggal mulai ({period.start.isoformat()})",
                "end_before_start",
            )
            return False
        if (period.end - period.start).days + 1 > MAX_PERIOD_DAYS:
            self.add(
                (name, "end"), f"Periode paling panjang {MAX_PERIOD_DAYS} hari", "period_too_long"
            )
            return False
        return True

    def member(
        self,
        loc: Loc,
        resource_id: str,
        work: Iterable[tuple[str, str]],
        *,
        exclude: Mapping[str, str] | None = None,
        joined_by: date | None = None,
    ) -> None:
        """Anggota resolusi: ada, tidak dikecualikan (`exclude`: ID -> alasan), sudah bergabung
        pada `joined_by`, dan memegang peran setiap pekerjaan (`work`: label, role_id)."""
        reason = (exclude or {}).get(resource_id)
        if reason is not None:
            self.add(loc, reason, "member_excluded")
            return
        resource = self.resource(loc, resource_id)
        if resource is None:
            return
        if joined_by is not None and resource.join_date > joined_by:
            self.add(
                loc,
                f"{resource_id} baru bergabung {resource.join_date.isoformat()}, setelah "
                f"{joined_by.isoformat()}",
                "member_not_joined",
            )
            return
        for label, role_id in work:
            if not holds_role(resource, role_id):
                self.add(
                    loc,
                    f"{resource_id} tidak memegang peran {role_id} untuk {label}",
                    "role_mismatch",
                )
                return

    def not_given(self, params: BaseModel, names: Iterable[str], scope: str) -> None:
        """Field yang hanya berlaku untuk pilihan lain (`scope`) harus kosong."""
        for name in names:
            if getattr(params, name) not in (None, []):
                self.add((name,), f"Hanya untuk {scope}", "not_applicable")

    def not_before_project(self, loc: Loc, value: date, project: ProjectRow | None) -> None:
        if project is not None and value < project.start_date:
            self.add(
                loc,
                f"Tidak boleh sebelum proyek {project.project_id} dimulai "
                f"({project.start_date.isoformat()})",
                "before_project_start",
            )


# --- aturan per situasi ------------------------------------------------------------------------


def check_change_request(p: ChangeRequestParams, c: _Checker) -> None:
    project = c.project(("project_id",), p.project_id)
    if not p.added_tasks and not p.removed_task_ids:
        c.add(
            ("added_tasks",),
            "Isi minimal satu task yang ditambah atau dikurangi",
            "no_task_change",
        )
    for position, task in enumerate(p.added_tasks):
        c.role(("added_tasks", position, "required_role_id"), task.required_role_id)
    removed = c.tasks("removed_task_ids", p.removed_task_ids, open_only=True)
    c.same_project("removed_task_ids", removed, project)
    c.not_before_project(("affected_start",), p.affected_start, project)
    if p.target_date < p.affected_start:
        c.add(
            ("target_date",),
            f"Tidak boleh sebelum mulai periode terdampak ({p.affected_start.isoformat()})",
            "target_before_period",
        )

    if p.resolution is None:
        return
    if not p.added_tasks:
        c.add(("resolution",), "Tidak ada task tambahan untuk diberi pemilik", "no_added_tasks")
        return
    owners = p.resolution.added_task_owner_ids
    loc = ("resolution", "added_task_owner_ids")
    if len(owners) != len(p.added_tasks):
        c.add(
            loc,
            f"Isi satu pemilik untuk setiap task tambahan ({len(p.added_tasks)} task)",
            "owner_count",
        )
    for position, (owner, task) in enumerate(zip(owners, p.added_tasks)):
        c.member(
            (*loc, position),
            owner,
            [(f"task tambahan {task.task_name!r}", task.required_role_id)],
            joined_by=p.affected_start,
        )


def check_member_absence(p: MemberAbsenceParams, c: _Checker) -> None:
    resource = c.resource(("resource_id",), p.resource_id)
    period_ok = c.period("absence_period", p.absence_period)
    if resource is not None and period_ok:
        # Sama dengan ex_availability_no_overlap J&C: ketidakhadiran satu anggota tidak boleh
        # bertumpuk, kecuali rotation_in (kedatangan, bukan ketidakhadiran).
        for row in c.index.availability_by_resource.get(p.resource_id, []):
            if row.absence_type == AbsenceType.ROTATION_IN:
                continue
            if row.date_start <= p.absence_period.end and p.absence_period.start <= row.date_end:
                c.add(
                    ("absence_period",),
                    f"Bertumpuk dengan {row.absence_type.value} {row.availability_id} "
                    f"({row.date_start.isoformat()} s.d. {row.date_end.isoformat()}) di baseline",
                    "absence_overlap",
                )
                break
    tasks = c.tasks("affected_task_ids", p.affected_task_ids, open_only=True)
    if resource is not None:
        assigned = {a.task_id for a in c.index.assignments_by_resource.get(p.resource_id, [])}
        for position, task in tasks:
            if task.task_id not in assigned:
                c.add(
                    ("affected_task_ids", position),
                    f"Task {task.task_id} tidak ditugaskan ke {p.resource_id} di baseline",
                    "task_not_assigned",
                )

    if p.resolution is None or resource is None:
        return
    handed = [task for _, task in tasks] if p.affected_task_ids else c.index.active_tasks(
        p.resource_id
    )
    handed = [task for task in handed if is_open(task)]
    if not handed:
        c.add(
            ("resolution",),
            f"{p.resource_id} tidak punya task terbuka untuk dialihkan",
            "no_tasks_to_hand_over",
        )
        return
    c.member(
        ("resolution", "replacement_resource_id"),
        p.resolution.replacement_resource_id,
        _work(handed),
        exclude={p.resource_id: "Anggota yang tidak hadir tidak dapat menjadi pengganti"},
        joined_by=p.absence_period.start,
    )


def check_new_member(p: NewMemberParams, c: _Checker) -> None:
    c.role(("role_id",), p.role_id)
    if p.resolution is not None:
        mentor = c.resource(("resolution", "mentor_resource_id"), p.resolution.mentor_resource_id)
        if mentor is not None and mentor.join_date > p.join_date:
            c.add(
                ("resolution", "mentor_resource_id"),
                f"{mentor.resource_id} baru bergabung {mentor.join_date.isoformat()}, "
                "setelah anggota baru",
                "mentor_not_joined",
            )


def check_member_rotation(p: MemberRotationParams, c: _Checker) -> None:
    resource = c.resource(("resource_id",), p.resource_id)
    origin = c.project(("origin_project_id",), p.origin_project_id)
    if p.destination_project_id is not None:
        if p.destination_project_id == p.origin_project_id:
            c.add(
                ("destination_project_id",),
                "Harus berbeda dari proyek asal",
                "same_project",
            )
        else:
            destination = c.project(("destination_project_id",), p.destination_project_id)
            if destination is not None and destination.status == ProjectStatus.RELEASED:
                c.add(
                    ("destination_project_id",),
                    f"Proyek {destination.project_id} sudah rilis",
                    "project_released",
                )
    c.not_before_project(("transfer_date",), p.transfer_date, origin)

    if resource is not None and origin is not None:
        in_origin = [
            a
            for a in c.index.assignments_by_resource.get(p.resource_id, [])
            if _task_project(c.index, a.task_id) == origin.project_id
        ]
        if not in_origin:
            c.add(
                ("origin_project_id",),
                f"{p.resource_id} tidak punya penugasan di proyek {origin.project_id}",
                "no_assignment_in_origin",
            )

    seen: set[str] = set()
    for position, assignment_id in enumerate(p.existing_assignment_ids):
        loc = ("existing_assignment_ids", position)
        if assignment_id in seen:
            c.add(loc, f"Penugasan {assignment_id} disebut lebih dari sekali", "duplicate")
            continue
        seen.add(assignment_id)
        assignment = c.index.assignments.get(assignment_id)
        if assignment is None:
            c.add(loc, f"Penugasan {assignment_id} tidak ada di baseline", "assignment_not_found")
        elif assignment.resource_id != p.resource_id:
            c.add(
                loc,
                f"Penugasan {assignment_id} milik {assignment.resource_id}, bukan {p.resource_id}",
                "assignment_other_member",
            )
        elif origin is not None and _task_project(c.index, assignment.task_id) != origin.project_id:
            c.add(
                loc,
                f"Penugasan {assignment_id} bukan di proyek asal {origin.project_id}",
                "assignment_other_project",
            )
        elif assignment.released_date is not None and assignment.released_date < p.transfer_date:
            c.add(
                loc,
                f"Penugasan {assignment_id} sudah berakhir pada "
                f"{assignment.released_date.isoformat()}, sebelum tanggal pindah",
                "assignment_released",
            )

    if p.resolution is None or resource is None or origin is None:
        return
    if p.destination_project_id is None:
        released = c.index.active_tasks(p.resource_id)
    elif p.existing_assignment_ids:
        released = [
            c.index.tasks[c.index.assignments[a].task_id]
            for a in dict.fromkeys(p.existing_assignment_ids)
            if a in c.index.assignments and c.index.assignments[a].task_id in c.index.tasks
        ]
    else:
        released = [
            t for t in c.index.active_tasks(p.resource_id) if t.project_id == origin.project_id
        ]
    released = [task for task in released if is_open(task)]
    if not released:
        c.add(
            ("resolution",),
            f"Tidak ada task terbuka {p.resource_id} yang dilepas untuk dialihkan",
            "no_tasks_to_hand_over",
        )
        return
    c.member(
        ("resolution", "replacement_resource_id"),
        p.resolution.replacement_resource_id,
        _work(released),
        exclude={p.resource_id: "Anggota yang dipindahkan tidak dapat menjadi pengganti"},
        joined_by=p.transfer_date,
    )


def check_task_overrun(p: TaskOverrunParams, c: _Checker) -> None:
    task = c.task(("task_id",), p.task_id, open_only=True)
    if task is not None and not math.isclose(p.original_days, task.estimated_days):
        c.add(
            ("original_days",),
            f"Harus sama dengan estimasi baseline task {task.task_id} "
            f"({task.estimated_days:g} hari)",
            "original_mismatch",
        )
    if p.revised_days <= p.original_days:
        c.add(
            ("revised_days",),
            f"Harus lebih dari estimasi awal ({p.original_days:g} hari)",
            "not_an_overrun",
        )
    if p.remaining_days > p.revised_days:
        c.add(
            ("remaining_days",),
            f"Tidak boleh lebih dari estimasi baru ({p.revised_days:g} hari)",
            "remaining_exceeds_revised",
        )
    elif task is not None and not is_started(task) and not math.isclose(
        p.remaining_days, p.revised_days
    ):
        # Task yang belum mulai belum punya pekerjaan yang selesai.
        c.add(
            ("remaining_days",),
            f"Task {task.task_id} belum dimulai, jadi sisa pekerjaan harus sama dengan estimasi "
            f"baru ({p.revised_days:g} hari)",
            "remaining_not_started",
        )

    if p.resolution is not None and task is not None and is_open(task):
        _one_task_member(c, ("resolution", "resource_id"), p.resolution.resource_id, task)


def _one_task_member(c: _Checker, loc: Loc, resource_id: str, task: TaskRow) -> None:
    """Penolong atau pengganti untuk satu task: memegang perannya dan bukan pemiliknya."""
    owner = c.index.owner(task.task_id)
    exclude = {owner: f"{owner} sudah pemilik task {task.task_id}"} if owner else {}
    c.member(loc, resource_id, _work([task]), exclude=exclude)


def _work(tasks: Iterable[TaskRow]) -> list[tuple[str, str]]:
    return [(f"task {task.task_id}", task.required_role_id) for task in tasks]


def check_task_blocker(p: TaskBlockerParams, c: _Checker) -> None:
    task = c.task(("task_id",), p.task_id, open_only=True)
    blocker = p.blocking_task_id
    if blocker is not None:
        if blocker == p.task_id:
            c.add(("blocking_task_id",), "Task tidak dapat memblokir dirinya sendiri", "self_block")
        else:
            found = c.task(("blocking_task_id",), blocker, open_only=False)
            if found and task and blocker not in c.index.depends_on.get(p.task_id, set()):
                c.add(
                    ("blocking_task_id",),
                    f"Task {blocker} bukan dependency task {p.task_id} di baseline",
                    "not_a_dependency",
                )

    downstream = c.index.downstream(p.task_id) if task is not None else set()
    independent = c.tasks("independent_task_ids", p.independent_task_ids, open_only=True)
    for position, other in independent:
        if other.task_id == p.task_id:
            c.add(
                ("independent_task_ids", position),
                "Task yang terblokir tidak dapat sekaligus menjadi task independen",
                "blocked_task_listed",
            )
        elif other.task_id in downstream:
            c.add(
                ("independent_task_ids", position),
                f"Task {other.task_id} bergantung pada {p.task_id}, jadi ikut terblokir",
                "depends_on_blocked",
            )

    r = p.resolution
    if r is None or task is None:
        return
    if r.independent_task_owner_id is None and r.blocked_task_resource_id is None and (
        r.blocked_task_mode is None
    ):
        c.add(
            ("resolution",),
            "Isi pengambil task independen, atau penolong/pengganti task terblokir",
            "empty_resolution",
        )
        return
    owner = c.index.owner(task.task_id)
    if r.independent_task_owner_id is not None:
        loc = ("resolution", "independent_task_owner_id")
        unstarted = [
            other
            for _, other in independent
            if other.task_id != task.task_id
            and other.task_id not in downstream
            and is_open(other)
            and not is_started(other)
        ]
        if not unstarted:
            c.add(loc, "Tidak ada task independen yang belum mulai untuk diambil", "no_tasks")
        else:
            reason = f"{owner} adalah pemilik task terblokir, yang tanpa resolusi sudah beralih ke "
            c.member(
                loc,
                r.independent_task_owner_id,
                _work(unstarted),
                exclude={owner: reason + "task independen"} if owner else None,
            )
    if (r.blocked_task_mode is None) != (r.blocked_task_resource_id is None):
        missing = "blocked_task_mode" if r.blocked_task_mode is None else "blocked_task_resource_id"
        c.add(("resolution", missing), "Wajib diisi", "missing")
    elif r.blocked_task_resource_id is not None:
        loc = ("resolution", "blocked_task_resource_id")
        _one_task_member(c, loc, r.blocked_task_resource_id, task)


def check_priority_change(p: PriorityChangeParams, c: _Checker) -> None:
    project = c.project(("project_id",), p.project_id)
    if project is not None and project.status == ProjectStatus.RELEASED:
        c.add(("project_id",), f"Proyek {project.project_id} sudah rilis", "project_released")
        project = None
    if p.level == "project":
        c.not_given(p, TASK_LEVEL_FIELDS, "perubahan prioritas tingkat task")
        _check_project_priority(p, c, project)
    else:
        c.not_given(p, PROJECT_LEVEL_FIELDS, "perubahan prioritas tingkat proyek")
        _check_task_priority(p, c, project)
    if project is not None:
        c.not_before_project(("target_date",), p.target_date, project)


def _check_project_priority(
    p: PriorityChangeParams, c: _Checker, project: ProjectRow | None
) -> None:
    if p.new_priority_rank is None:
        c.add(("new_priority_rank",), "Wajib diisi", "missing")
    elif project is not None:
        is_active = project.status in ACTIVE_PROJECT_STATUSES
        limit = max_priority_rank(project, c.index)
        if p.new_priority_rank > limit:
            c.add(
                ("new_priority_rank",),
                f"Paling besar {limit} (jumlah proyek aktif)",
                "rank_out_of_range",
            )
        elif is_active and p.new_priority_rank == project.priority_rank:
            c.add(
                ("new_priority_rank",),
                f"Sama dengan prioritas sekarang ({project.priority_rank})",
                "rank_unchanged",
            )
    tasks = c.tasks("affected_task_ids", p.affected_task_ids, open_only=True)
    c.same_project("affected_task_ids", tasks, project)


def _check_task_priority(p: PriorityChangeParams, c: _Checker, project: ProjectRow | None) -> None:
    if p.mode is None:
        c.add(("mode",), "Wajib diisi", "missing")
    if project is not None and project.status not in ACTIVE_PROJECT_STATUSES:
        c.add(
            ("project_id",),
            f"Proyek {project.project_id} berstatus {project.status.value}; aktifkan lewat "
            "perubahan prioritas tingkat proyek",
            "project_inactive",
        )
    if not p.new_tasks and not p.reprioritized_tasks:
        c.add(
            ("new_tasks",),
            "Isi minimal satu fitur baru atau task yang prioritasnya diubah",
            "no_task_change",
        )
    for position, new in enumerate(p.new_tasks):
        c.role(("new_tasks", position, "required_role_id"), new.required_role_id)

    incoming = [new.priority_rank for new in p.new_tasks]
    raised: set[str] = set()
    for position, item in enumerate(p.reprioritized_tasks):
        loc = ("reprioritized_tasks", position, "task_id")
        if item.task_id in raised:
            c.add(loc, f"Task {item.task_id} disebut lebih dari sekali", "duplicate")
            continue
        raised.add(item.task_id)
        task = c.task(loc, item.task_id, open_only=True)
        if task is None:
            continue
        if project is not None and task.project_id != project.project_id:
            c.add(
                loc,
                f"Task {task.task_id} milik proyek {task.project_id}, bukan {project.project_id}",
                "task_other_project",
            )
        elif task.priority_rank == item.priority_rank:
            c.add(
                ("reprioritized_tasks", position, "priority_rank"),
                f"Sama dengan prioritas sekarang ({task.priority_rank})",
                "rank_unchanged",
            )
        incoming.append(item.priority_rank)

    replaced = c.tasks("replaced_task_ids", p.replaced_task_ids, open_only=True)
    c.same_project("replaced_task_ids", replaced, project)
    if p.mode == "add_scope" and p.replaced_task_ids:
        c.add(("replaced_task_ids",), "Hanya untuk mode reshuffle", "not_applicable")
    if p.mode != "reshuffle":
        return
    if not p.replaced_task_ids:
        c.add(("replaced_task_ids",), "Pilih task yang digantikan", "missing")
    top = min(incoming, default=None)
    for position, task in replaced:
        loc = ("replaced_task_ids", position)
        if project is not None and task.project_id != project.project_id:
            continue  # sudah dilaporkan same_project
        if task.task_id in raised:
            c.add(loc, f"Task {task.task_id} juga diubah prioritasnya", "replaced_reprioritized")
        elif top is not None and task.priority_rank <= top:
            c.add(
                loc,
                f"Prioritas task {task.task_id} ({task.priority_rank}) tidak lebih rendah dari "
                f"fitur yang masuk ({top})",
                "replaced_not_lower",
            )


def max_priority_rank(project: ProjectRow, index: BaselineIndex) -> int:
    """Peringkat prioritas terbesar yang dapat diberikan ke `project`: jumlah proyek aktif.
    Proyek on_hold yang diberi prioritas ikut menjadi aktif, jadi batasnya bertambah satu."""
    active = sum(1 for x in index.projects.values() if x.status in ACTIVE_PROJECT_STATUSES)
    return active if project.status in ACTIVE_PROJECT_STATUSES else active + 1


def check_critical_bug(p: CriticalBugParams, c: _Checker) -> None:
    # Bug boleh ditemukan pada task yang sudah selesai, jadi status task tidak dibatasi.
    tasks = c.tasks("affected_task_ids", p.affected_task_ids, open_only=False)
    if p.resolution is not None:
        c.resource(("resolution", "resource_id"), p.resolution.resource_id)
        return
    first = next((task for position, task in tasks if position == 0), None)
    if first is not None and c.index.last_assignee(first.task_id) is None:
        c.add(
            ("affected_task_ids", 0),
            f"Task {first.task_id} belum pernah ditugaskan, jadi tidak ada pemilik yang "
            "memperbaiki; isi resolusi (anggota yang memperbaiki)",
            "no_owner",
        )


def _task_project(index: BaselineIndex, task_id: str) -> str | None:
    task = index.tasks.get(task_id)
    return task.project_id if task else None


# --- registri situasi --------------------------------------------------------------------------


@dataclass(frozen=True)
class SituationSpec:
    situation: Situation
    label: str
    description: str
    model: type[Params]
    check: Callable[[Any, _Checker], None]


SITUATIONS: dict[Situation, SituationSpec] = {
    spec.situation: spec
    for spec in (
        SituationSpec(
            Situation.CHANGE_REQUEST,
            "Mid-sprint Change Request",
            "Permintaan perubahan di tengah sprint: task ditambah atau dikeluarkan dari scope.",
            ChangeRequestParams,
            check_change_request,
        ),
        SituationSpec(
            Situation.MEMBER_ABSENCE,
            "Member Absence",
            "Anggota tidak hadir (cuti terencana, mendadak, atau melahirkan) selama suatu periode.",
            MemberAbsenceParams,
            check_member_absence,
        ),
        SituationSpec(
            Situation.NEW_MEMBER,
            "New Member",
            "Anggota baru bergabung dengan masa onboarding dan kapasitas awal yang lebih rendah.",
            NewMemberParams,
            check_new_member,
        ),
        SituationSpec(
            Situation.MEMBER_ROTATION,
            "Member Rotation or Withdrawal",
            "Anggota dipindahkan ke proyek lain atau keluar dari tim.",
            MemberRotationParams,
            check_member_rotation,
        ),
        SituationSpec(
            Situation.TASK_OVERRUN,
            "Task Overrun",
            "Task membutuhkan waktu lebih lama dari estimasinya.",
            TaskOverrunParams,
            check_task_overrun,
        ),
        SituationSpec(
            Situation.TASK_BLOCKER,
            "Task Blocker",
            "Task terhambat dependency selama beberapa hari.",
            TaskBlockerParams,
            check_task_blocker,
        ),
        SituationSpec(
            Situation.PRIORITY_CHANGE,
            "Priority Change",
            "Prioritas proyek atau task diubah: tambah scope, atau reshuffle yang menggantikan "
            "fitur berprioritas lebih rendah.",
            PriorityChangeParams,
            check_priority_change,
        ),
        SituationSpec(
            Situation.CRITICAL_BUG,
            "Critical Bug",
            "Bug pada task tertentu harus segera diperbaiki; task terdampak berhenti sampai "
            "perbaikan selesai.",
            CriticalBugParams,
            check_critical_bug,
        ),
    )
}


# --- validasi ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class ValidationOutcome:
    params: Params | None
    errors: list[ParameterError]

    @property
    def ok(self) -> bool:
        return not self.errors


def validate_parameters(
    situation: Situation | str, raw: Mapping[str, Any], index: BaselineIndex
) -> ValidationOutcome:
    """Validasi penuh parameter satu situasi terhadap baseline snapshot.

    Kesalahan bentuk dilaporkan lebih dulu; aturan isi baru diperiksa bila bentuknya benar,
    karena aturan itu butuh nilai yang sudah bertipe.
    """
    spec = SITUATIONS[Situation(situation)]
    try:
        params = spec.model.model_validate(raw)
    except ValidationError as exc:
        return ValidationOutcome(None, [_from_pydantic(error) for error in exc.errors()])

    checker = _Checker(index)
    spec.check(params, checker)
    _check_horizon(params, checker)
    return ValidationOutcome(params, checker.errors)


def _check_horizon(params: Params, c: _Checker) -> None:
    """Setiap tanggal di dalam rentang baseline; field yang sudah salah tidak dilaporkan lagi."""
    if c.index.horizon is None:
        return
    first, last = c.index.horizon
    reported = {error.loc for error in c.errors}
    for loc, value in _dates(params, ()):
        if not first <= value <= last and loc not in reported:
            c.add(
                loc,
                f"Di luar rentang baseline ({first.isoformat()} s.d. {last.isoformat()})",
                "date_out_of_range",
            )


def _dates(value: Any, loc: Loc) -> Iterator[tuple[Loc, date]]:
    if isinstance(value, date):
        yield loc, value
    elif isinstance(value, BaseModel):
        for name in type(value).model_fields:
            yield from _dates(getattr(value, name), (*loc, name))
    elif isinstance(value, list):
        for position, item in enumerate(value):
            yield from _dates(item, (*loc, position))


def _from_pydantic(error: Mapping[str, Any]) -> ParameterError:
    return ParameterError(tuple(error["loc"]), _message(error), error["type"])


def _message(error: Mapping[str, Any]) -> str:
    """Pesan error Pydantic dalam bahasa pengguna aplikasi."""
    kind = error.get("type", "")
    ctx = error.get("ctx") or {}
    if kind == "missing" or (error.get("input") is None and kind != "extra_forbidden"):
        return "Wajib diisi"
    if kind == "value_error":
        return str(ctx.get("error", error.get("msg", "Nilai tidak sah")))
    if kind == "extra_forbidden":
        return "Field ini tidak dikenal untuk situasi ini"
    if kind in ("enum", "literal_error"):
        return f"Nilai tidak sah, gunakan salah satu dari {ctx.get('expected')}"
    if kind == "string_pattern_mismatch":
        example = ID_EXAMPLES.get(str(ctx.get("pattern")))
        return f"Format tidak sah, contoh {example}" if example else "Format tidak sah"
    if kind == "string_too_short":
        return "Wajib diisi"
    if kind == "string_too_long":
        return f"Paling banyak {ctx.get('max_length')} karakter"
    if kind == "too_long":
        return f"Paling banyak {ctx.get('max_length')} item"
    if kind == "too_short":
        return f"Pilih paling sedikit {ctx.get('min_length')} item"
    if kind.startswith("date"):
        return "Tanggal harus berformat YYYY-MM-DD"
    if kind == "list_type":
        return "Harus berupa daftar"
    if kind in ("model_type", "dict_type", "model_attributes_type"):
        return "Harus berupa objek"
    if kind.startswith("string"):
        return "Harus berupa teks"
    if kind.startswith("int"):
        return "Harus bilangan bulat"
    if kind.startswith("float") or kind == "finite_number":
        return "Harus angka, misalnya 1.5"
    if kind == "greater_than":
        return f"Harus lebih dari {_number(ctx.get('gt'))}"
    if kind == "greater_than_equal":
        return f"Paling kecil {_number(ctx.get('ge'))}"
    if kind == "less_than_equal":
        return f"Paling besar {_number(ctx.get('le'))}"
    return str(error.get("msg", "Nilai tidak sah"))


def _number(value: Any) -> str:
    return f"{value:g}" if isinstance(value, float) else str(value)
