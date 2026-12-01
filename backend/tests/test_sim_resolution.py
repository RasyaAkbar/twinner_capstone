"""Resolusi opsional pada parameter skenario dan mesin yang menjalankannya.

Contoh dihitung manual dengan bawaan `sim_fixtures`: mulai Senin 2026-01-05 tanpa hari libur,
kapasitas peran 1.0 dan bobot task 1.0, jadi satu anggota menyelesaikan satu hari effort per
hari kerja dan tidak punya sisa kapasitas bila sedang mengerjakan satu task.

    Sen 05  Sel 06  Rab 07  Kam 08  Jum 09  |  Sen 12  Sel 13  Rab 14  Kam 15
"""

import pytest

from app.modules.evaluasi.kpi_calculator import SimulationOutput, waiting_days
from app.modules.simulasi.scenario_models import Situation
from app.modules.simulasi.scenario_params import BaselineIndex, validate_parameters
from app.modules.simulasi.sim_actions import (
    AssistTask,
    ReassignTasks,
    ResponseActionError,
    apply_actions,
)
from app.modules.simulasi.sim_engine import prepare_baseline, simulate_scenario
from app.modules.simulasi.sim_kpi import member_loads
from app.modules.simulasi.sim_resolution import resolution_actions, resolution_errors
from app.modules.simulasi.sim_rules import apply_scenario
from app.modules.simulasi.sim_scheduler import TaskState
from app.modules.simulasi.sim_world import Transfer, build_world
from tests.sim_fixtures import (
    START,
    assignment,
    d,
    dependency,
    project,
    resource,
    snapshot,
    task,
)


def run(baseline, situation: Situation, params: dict):
    outcome = validate_parameters(situation, params, BaselineIndex.build(baseline))
    assert outcome.errors == [], outcome.errors
    base = prepare_baseline(baseline, start_date=START)
    return simulate_scenario(base, situation, outcome.params)


def finish(scenario, task_id):
    return scenario.schedule.tasks[task_id].finish


# --- Task Overrun: penolong dan pengganti -------------------------------------------------------

# TSK-0001 milik RES-001 sudah berjalan; overrun menyisakan 5 hari kerja.
OVERRUN_BASELINE = snapshot(
    resources=[resource("RES-001"), resource("RES-002")],
    tasks=[
        task("TSK-0001", 3, start="2026-01-02", status="in_progress", actual_start="2026-01-02"),
        task("TSK-0002", 2, rank=2),
    ],
    assignments=[assignment("ASG-0001", "TSK-0001", "RES-001")],
)
OVERRUN = {"task_id": "TSK-0001", "original_days": 3, "revised_days": 6, "remaining_days": 5}


def test_overrun_without_resolution():
    # TSK-0002 tanpa pemilik diambil RES-002 (05, 06); RES-001 mengerjakan sisa 5 hari 05..09.
    scenario = run(OVERRUN_BASELINE, Situation.TASK_OVERRUN, OVERRUN)
    assert finish(scenario, "TSK-0001") == d(9)


def test_helper_works_with_the_capacity_left_after_their_own_task():
    params = {**OVERRUN, "resolution": {"mode": "helper", "resource_id": "RES-002"}}

    scenario = run(OVERRUN_BASELINE, Situation.TASK_OVERRUN, params)

    # 05-06 RES-002 penuh oleh TSK-0002, jadi belum membantu: sisa 5 -> 3. 07 keduanya: 3 -> 1.
    # 08 RES-001 menyelesaikannya. Pemilik task tetap RES-001.
    outcome = scenario.schedule.tasks["TSK-0001"]
    assert (outcome.finish, outcome.owner) == (d(8), "RES-001")
    assert finish(scenario, "TSK-0002") == d(6)
    helper_days = {day.day: day for day in scenario.schedule.members["RES-002"]}
    assert helper_days[d(6)].tasks == ("TSK-0002",)
    # Bantuan tercatat sebagai beban penolong.
    assert helper_days[d(7)].tasks == ("TSK-0001",)
    assert helper_days[d(7)].project == pytest.approx(1.0)
    assert any("membantu TSK-0001" in note for note in scenario.notes)


def test_idle_helper_doubles_the_pace():
    baseline = snapshot(
        resources=[resource("RES-001"), resource("RES-002")],
        tasks=[
            task("TSK-0001", 3, start="2026-01-02", status="in_progress", actual_start="2026-01-02")
        ],
        assignments=[assignment("ASG-0001", "TSK-0001", "RES-001")],
    )
    params = {**OVERRUN, "resolution": {"mode": "helper", "resource_id": "RES-002"}}

    scenario = run(baseline, Situation.TASK_OVERRUN, params)

    # 05: 5 -> 3, 06: 3 -> 1, 07: RES-001 menyelesaikannya (bantuan hari itu tidak terpakai).
    assert finish(scenario, "TSK-0001") == d(7)


def test_replacement_takes_over_the_remaining_work():
    params = {**OVERRUN, "resolution": {"mode": "replacement", "resource_id": "RES-002"}}

    scenario = run(OVERRUN_BASELINE, Situation.TASK_OVERRUN, params)

    # RES-002 melanjutkan sisa 5 hari (05..09); RES-001 yang kini longgar mengambil TSK-0002.
    outcome = scenario.schedule.tasks["TSK-0001"]
    assert (outcome.finish, outcome.owner) == (d(9), "RES-002")
    assert scenario.schedule.tasks["TSK-0002"].owner == "RES-001"


# --- Task Blocker: penolong mempersingkat blokir ------------------------------------------------

BLOCKER_BASELINE = snapshot(
    resources=[resource("RES-001"), resource("RES-002")],
    tasks=[task("TSK-0001", 2)],
    assignments=[assignment("ASG-0001", "TSK-0001", "RES-001")],
)
BLOCKER = {"task_id": "TSK-0001", "blocking_days": 4, "independent_task_ids": []}


def test_blocker_without_resolution():
    scenario = run(BLOCKER_BASELINE, Situation.TASK_BLOCKER, BLOCKER)

    # Tertahan 05..08, dikerjakan 09 dan 12.
    assert scenario.schedule.blocked["TSK-0001"] == [d(5), d(6), d(7), d(8)]
    assert finish(scenario, "TSK-0001") == d(12)


def test_helper_shortens_the_block_and_the_work():
    params = {
        **BLOCKER,
        "resolution": {"blocked_task_mode": "helper", "blocked_task_resource_id": "RES-002"},
    }

    scenario = run(BLOCKER_BASELINE, Situation.TASK_BLOCKER, params)

    # Sisa blokir 4: 05 -> 3 - 1 (penolong) = 2, 06 -> 0. Mulai 07 berdua: 2 hari effort selesai.
    assert scenario.schedule.blocked["TSK-0001"] == [d(5), d(6)]
    assert finish(scenario, "TSK-0001") == d(7)
    # Hari tunggu FR-04.10 mengikuti blokir yang lebih singkat.
    loads = member_loads(scenario.world, scenario.schedule, scenario.calendar, d(9))
    output = SimulationOutput(scenario.world, scenario.schedule, loads, scenario.calendar, d(9))
    assert waiting_days(output)["RES-001"] == {d(5), d(6)}


def test_independent_task_owner_takes_the_unstarted_independent_tasks():
    baseline = snapshot(
        resources=[resource("RES-001"), resource("RES-002")],
        tasks=[task("TSK-0001", 2), task("TSK-0002", 2, rank=2)],
        assignments=[
            assignment("ASG-0001", "TSK-0001", "RES-001"),
            assignment("ASG-0002", "TSK-0002", "RES-001"),
        ],
    )
    params = {
        **BLOCKER,
        "independent_task_ids": ["TSK-0002"],
        "resolution": {"independent_task_owner_id": "RES-002"},
    }

    scenario = run(baseline, Situation.TASK_BLOCKER, params)

    assert scenario.schedule.tasks["TSK-0002"].owner == "RES-002"
    assert finish(scenario, "TSK-0002") == d(6)


# --- Member Absence: pengganti selama cuti -----------------------------------------------------

ABSENCE_BASELINE = snapshot(
    resources=[resource("RES-001"), resource("RES-002")],
    tasks=[task("TSK-0001", 6)],
    assignments=[assignment("ASG-0001", "TSK-0001", "RES-001")],
)
ABSENCE = {
    "resource_id": "RES-001",
    "absence_type": "sudden_leave",
    "absence_period": {"start": "2026-01-05", "end": "2026-01-07"},
}


def test_absence_without_resolution_waits():
    scenario = run(ABSENCE_BASELINE, Situation.MEMBER_ABSENCE, ABSENCE)
    # Menunggu RES-001: 08..15.
    assert finish(scenario, "TSK-0001") == d(15)


def test_replacement_hands_the_task_back_after_the_absence():
    params = {**ABSENCE, "resolution": {"replacement_resource_id": "RES-002"}}

    scenario = run(ABSENCE_BASELINE, Situation.MEMBER_ABSENCE, params)

    # RES-002 05..07 (sisa 3), lalu kembali ke RES-001 mulai 08: 08, 09, 12.
    outcome = scenario.schedule.tasks["TSK-0001"]
    assert (outcome.finish, outcome.owner) == (d(12), "RES-001")
    assert scenario.world.tasks["TSK-0001"].transfers == [
        Transfer(d(5), "RES-002"),
        Transfer(d(8), "RES-001"),
    ]
    days = {day.day: day.tasks for day in scenario.schedule.members["RES-002"]}
    assert days[d(7)] == ("TSK-0001",) and days[d(8)] == ()


# --- Member Rotation dan Change Request: pemilik pilihan ---------------------------------------


def test_rotation_replacement_gets_the_released_tasks():
    baseline = snapshot(
        projects=[project("PRJ-001"), project("PRJ-002", rank=2)],
        resources=[resource("RES-001"), resource("RES-002"), resource("RES-003")],
        tasks=[task("TSK-0001", 4)],
        assignments=[assignment("ASG-0001", "TSK-0001", "RES-001")],
    )
    params = {
        "resource_id": "RES-001",
        "origin_project_id": "PRJ-001",
        "destination_project_id": "PRJ-002",
        "transfer_date": "2026-01-07",
    }

    default = run(baseline, Situation.MEMBER_ROTATION, params)
    chosen = run(
        baseline,
        Situation.MEMBER_ROTATION,
        {**params, "resolution": {"replacement_resource_id": "RES-003"}},
    )

    # Tanpa resolusi task diambil anggota paling longgar dengan ID terkecil.
    assert default.schedule.tasks["TSK-0001"].owner == "RES-002"
    assert chosen.schedule.tasks["TSK-0001"].owner == "RES-003"


def test_change_request_owner_per_added_task():
    baseline = snapshot(
        resources=[resource("RES-001"), resource("RES-002"), resource("RES-003", "ROLE-FE")],
    )
    params = {
        "project_id": "PRJ-001",
        "added_tasks": [
            {"task_name": "API", "required_role_id": "ROLE-BE", "estimated_days": 2},
            {"task_name": "Layar", "required_role_id": "ROLE-FE", "estimated_days": 1},
        ],
        "affected_start": "2026-01-05",
        "target_date": "2026-01-30",
        "resolution": {"added_task_owner_ids": ["RES-002", "RES-003"]},
    }

    scenario = run(baseline, Situation.CHANGE_REQUEST, params)

    assert scenario.schedule.tasks["CR-001"].owner == "RES-002"
    assert scenario.schedule.tasks["CR-002"].owner == "RES-003"


# --- Critical Bug: pemilik memperbaiki, task terdampak berhenti --------------------------------

BUG_BASELINE = snapshot(
    resources=[resource("RES-001"), resource("RES-002")],
    tasks=[
        task("TSK-0001", 5, start="2026-01-02", status="in_progress", actual_start="2026-01-02"),
        task("TSK-0002", 2, start="2025-12-29", status="done", actual_finish="2026-01-02"),
    ],
    assignments=[
        assignment("ASG-0001", "TSK-0001", "RES-001"),
        assignment("ASG-0002", "TSK-0002", "RES-002", released="2026-01-02"),
    ],
)
BUG = {"severity": "high", "fixing_days": 2, "affected_task_ids": ["TSK-0001"]}


def test_bug_is_fixed_by_the_task_owner_and_pauses_the_task():
    scenario = run(BUG_BASELINE, Situation.CRITICAL_BUG, BUG)

    item = scenario.world.items[-1]
    assert (item.resource_id, item.pauses) == ("RES-001", ("TSK-0001",))
    # Perbaikan 05-06 (high: 50% kapasitas). TSK-0001 (sisa 4) berhenti lalu 07, 08, 09, 12.
    assert scenario.calendar.pauses == {"TSK-0001": d(6)}
    assert finish(scenario, "TSK-0001") == d(12)


def test_bug_in_a_done_task_is_fixed_by_its_last_assignee():
    scenario = run(
        BUG_BASELINE, Situation.CRITICAL_BUG, {**BUG, "affected_task_ids": ["TSK-0002"]}
    )

    # TSK-0002 sudah selesai: tidak ada yang berhenti, RES-002 yang terakhir mengerjakannya.
    item = scenario.world.items[-1]
    assert (item.resource_id, item.pauses) == ("RES-002", ())
    assert finish(scenario, "TSK-0001") == d(8)


def test_bug_resolution_assigns_another_fixer():
    params = {**BUG, "resolution": {"resource_id": "RES-002"}}

    scenario = run(BUG_BASELINE, Situation.CRITICAL_BUG, params)

    assert scenario.world.items[-1].resource_id == "RES-002"
    # Task terdampak tetap berhenti sampai perbaikan selesai, siapa pun yang memperbaiki.
    assert finish(scenario, "TSK-0001") == d(12)


# --- Priority Change tingkat task ---------------------------------------------------------------

PRIORITY_BASELINE = snapshot(
    resources=[resource("RES-001")],
    tasks=[
        task("TSK-0001", 3, start="2026-01-02", status="in_progress", actual_start="2026-01-02"),
        task("TSK-0002", 2, rank=3),
        task("TSK-0003", 2, rank=4),
    ],
    task_dependencies=[dependency("DEP-001", "TSK-0003", "TSK-0002")],
    assignments=[
        assignment("ASG-0001", "TSK-0001", "RES-001"),
        assignment("ASG-0002", "TSK-0002", "RES-001"),
        assignment("ASG-0003", "TSK-0003", "RES-001"),
    ],
)
TASK_LEVEL = {
    "project_id": "PRJ-001",
    "level": "task",
    "new_tasks": [
        {"task_name": "Fitur baru", "required_role_id": "ROLE-BE", "estimated_days": 2,
         "priority_rank": 1}
    ],
    "target_date": "2026-01-30",
}


def test_add_scope_finishes_the_running_task_first():
    params = {**TASK_LEVEL, "mode": "add_scope"}

    scenario = run(PRIORITY_BASELINE, Situation.PRIORITY_CHANGE, params)

    tasks = scenario.schedule.tasks
    # TSK-0001 (sisa 2) 05-06, lalu fitur baru PC-001 07-08, baru TSK-0002 dan TSK-0003.
    assert (tasks["TSK-0001"].start, tasks["TSK-0001"].finish) == (d(2), d(6))
    assert (tasks["PC-001"].start, tasks["PC-001"].finish) == (d(7), d(8))
    assert tasks["TSK-0003"].state == TaskState.SCHEDULED


def test_reshuffle_pends_the_replaced_task_and_its_dependents():
    params = {**TASK_LEVEL, "mode": "reshuffle", "replaced_task_ids": ["TSK-0002"]}

    scenario = run(PRIORITY_BASELINE, Situation.PRIORITY_CHANGE, params)

    tasks = scenario.schedule.tasks
    assert tasks["TSK-0002"].state == TaskState.ON_HOLD
    assert tasks["TSK-0003"].state == TaskState.ON_HOLD
    assert tasks["PC-001"].finish == d(8)
    assert scenario.schedule.warnings == []
    assert any("TSK-0003" in note and "dipending" in note for note in scenario.notes)


def test_reshuffle_stops_a_running_task_immediately():
    params = {**TASK_LEVEL, "mode": "reshuffle", "replaced_task_ids": ["TSK-0001"]}
    params["new_tasks"] = [{**TASK_LEVEL["new_tasks"][0], "priority_rank": 1}]
    baseline = snapshot(
        resources=[resource("RES-001")],
        tasks=[
            task(
                "TSK-0001", 3, start="2026-01-02", status="in_progress",
                actual_start="2026-01-02", rank=2,
            )
        ],
        assignments=[assignment("ASG-0001", "TSK-0001", "RES-001")],
    )

    scenario = run(baseline, Situation.PRIORITY_CHANGE, params)

    assert scenario.schedule.tasks["TSK-0001"].state == TaskState.ON_HOLD
    assert (scenario.schedule.tasks["PC-001"].start, finish(scenario, "PC-001")) == (d(5), d(6))


def test_reprioritized_task_jumps_the_queue():
    baseline = snapshot(
        resources=[resource("RES-001")],
        tasks=[task("TSK-0001", 2, rank=1), task("TSK-0002", 2, rank=2)],
        assignments=[
            assignment("ASG-0001", "TSK-0001", "RES-001"),
            assignment("ASG-0002", "TSK-0002", "RES-001"),
        ],
    )
    params = {
        "project_id": "PRJ-001",
        "level": "task",
        "mode": "add_scope",
        "reprioritized_tasks": [{"task_id": "TSK-0001", "priority_rank": 3}],
        "target_date": "2026-01-30",
    }

    scenario = run(baseline, Situation.PRIORITY_CHANGE, params)

    # TSK-0001 turun ke prioritas 3, jadi TSK-0002 dikerjakan lebih dulu.
    assert finish(scenario, "TSK-0002") == d(6)
    assert finish(scenario, "TSK-0001") == d(8)


# --- respons mesin -----------------------------------------------------------------------------


def test_assist_rejects_the_task_owner():
    w = build_world(OVERRUN_BASELINE, START)
    applied = apply_scenario(
        w,
        Situation.TASK_OVERRUN,
        validate_parameters(
            Situation.TASK_OVERRUN, OVERRUN, BaselineIndex.build(OVERRUN_BASELINE)
        ).params,
    )
    with pytest.raises(ResponseActionError, match="sudah pemilik TSK-0001"):
        apply_actions(applied, [AssistTask(("TSK-0001",), "RES-001", START)])


def test_resolution_actions_and_errors():
    params = {**ABSENCE, "resolution": {"replacement_resource_id": "RES-002"}}
    typed = validate_parameters(
        Situation.MEMBER_ABSENCE, params, BaselineIndex.build(ABSENCE_BASELINE)
    ).params
    applied = apply_scenario(build_world(ABSENCE_BASELINE, START), Situation.MEMBER_ABSENCE, typed)

    assert resolution_actions(Situation.MEMBER_ABSENCE, typed, applied.world) == (
        ReassignTasks(("TSK-0001",), "RES-002", d(5), d(8)),
    )
    assert resolution_errors(ABSENCE_BASELINE, Situation.MEMBER_ABSENCE, typed, START) == []
    assert ReassignTasks(("TSK-0001",), "RES-002", d(5), d(8)).as_json()["return_on"] == (
        "2026-01-08"
    )
