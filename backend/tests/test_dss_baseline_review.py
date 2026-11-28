"""DSS kondisi saat ini tanpa basis data: diagnosis, kandidat, simulasi, penilaian, dan alasan.

Baseline uji (`tests.sim_fixtures`, satu task per anggota per hari, capacity_reference 1 jadi
RLI mingguan = jumlah task yang disentuh seminggu): PRJ-001 target Jumat 2026-01-09. RES-001
memegang TSK-0001 dan TSK-0002 (3 hari masing-masing), RES-002 BE tanpa task, RES-003 FE,
RES-004 BE cuti 2026-01-05 s.d. 2026-01-09.

    baseline          TSK-0001 01-05..07, TSK-0002 01-08..12: PRJ-001 selesai 01-12, SV +1
                      RES-001 menyentuh 2 task pada minggu 01-05: RLI 2 > threshold 1
    TSK-0002->RES-002 dikerjakan 01-05..07 berdampingan: SV -2, RES-001 RLI 1 (teratasi)
    TSK-0002->RES-004 menunggu cuti, 01-12..14: SV +3 (memperburuk keterlambatan)
"""

from datetime import date

import pytest

from app.modules.dss.baseline import runner
from app.modules.dss.baseline.candidates import NO_ACTION_LABEL, build_candidates
from app.modules.dss.baseline.diagnosis import (
    UNLAUNCHABLE_SEVERITY,
    ProblemKind,
    add_working_days,
    diagnose,
    longest_run,
)
from app.modules.dss.baseline.reasons import explain
from app.modules.dss.baseline.runner import (
    CandidateStatus,
    replicate,
    run_review,
    simulate_actions,
    total_candidates,
)
from app.modules.dss.baseline.scoring import rank_review
from app.modules.dss.sweep_scoring import Criterion
from app.modules.evaluasi.kpi_definitions import SCHEDULE_VARIANCE, KpiStatus
from app.modules.simulasi.sim_actions import ReassignTasks
from tests.sim_fixtures import (
    START,
    absence,
    assignment,
    d,
    dependency,
    project,
    resource,
    snapshot,
    task,
)

SNAPSHOT = snapshot(
    projects=[project(target="2026-01-09")],
    resources=[
        resource("RES-001"),
        resource("RES-002"),
        resource("RES-003", role_id="ROLE-FE"),
        resource("RES-004"),
    ],
    tasks=[task("TSK-0001", 3), task("TSK-0002", 3)],
    assignments=[
        assignment("ASG-0001", "TSK-0001", "RES-001"),
        assignment("ASG-0002", "TSK-0002", "RES-001"),
    ],
    availability=[absence("AVL-001", "RES-004", "2026-01-05", "2026-01-09")],
)


def review(**kwargs):
    diagnosis = diagnose(SNAPSHOT, start_date=START)
    sets = build_candidates(diagnosis)
    result = run_review(diagnosis, sets, **kwargs)
    return diagnosis, sets, result


def problem(diagnosis, kind):
    return next(p for p in diagnosis.problems if p.kind == kind)


def labels(candidates):
    return [c.label for c in candidates]


# --- diagnosis ---------------------------------------------------------------------------------


def test_late_project_comes_first_with_extra_days():
    diagnosis = diagnose(SNAPSHOT, start_date=START)

    assert [(p.kind, p.subject_id) for p in diagnosis.problems] == [
        (ProblemKind.PROJECT_DELAY, "PRJ-001"),
        (ProblemKind.MEMBER_OVERLOAD, "RES-001"),
    ]
    late = diagnosis.problems[0]
    assert late.task_ids == ("TSK-0002",)
    assert late.facts["schedule_variance"] == 1
    assert late.facts["completion"] == "2026-01-12"
    assert late.extra_days == 1
    assert late.facts["new_target"] == "2026-01-12"
    assert (late.start, late.end) == (START, d(12))
    assert late.summary == (
        "Proyek PRJ-001 diperkirakan selesai 12 Jan 2026, 1 hari kerja setelah target 9 Jan 2026"
    )
    assert not diagnosis.no_action_needed


def test_overloaded_member_lists_tasks_in_overloaded_weeks():
    diagnosis = diagnose(SNAPSHOT, start_date=START)
    overload = problem(diagnosis, ProblemKind.MEMBER_OVERLOAD)

    assert overload.facts["overloaded_weeks"] == ["2026-01-05"]
    assert overload.facts["peak_rli"] == 2.0
    assert overload.facts["sustained"] is False
    assert overload.task_ids == ("TSK-0001", "TSK-0002")
    # Minggu itu dipotong pada hari kerja terakhir baseline.
    assert (overload.start, overload.end) == (START, d(11))
    assert overload.extra_days is None


def test_healthy_baseline_needs_no_action():
    healthy = snapshot(
        resources=[resource("RES-001")],
        tasks=[task("TSK-0001", 2)],
        assignments=[assignment("ASG-0001", "TSK-0001", "RES-001")],
    )
    diagnosis = diagnose(healthy, start_date=START)

    assert diagnosis.problems == []
    assert diagnosis.no_action_needed
    assert build_candidates(diagnosis) == []


def test_unlaunchable_project_is_most_severe_and_has_no_lever():
    # Tidak ada anggota FE: task FE tidak terjadwal, proyek tidak dapat diluncurkan.
    blocked = snapshot(
        resources=[resource("RES-001")],
        tasks=[task("TSK-0001", 2, role_id="ROLE-FE")],
    )
    diagnosis = diagnose(blocked, start_date=START)
    late = diagnosis.problems[0]

    assert late.kind == ProblemKind.PROJECT_DELAY
    assert late.severity > UNLAUNCHABLE_SEVERITY
    assert late.extra_days is None
    assert "belum bisa selesai: 1 task tidak dapat dijadwalkan" in late.summary
    [candidates] = build_candidates(diagnosis)
    assert labels(candidates.candidates) == [NO_ACTION_LABEL]
    assert candidates.no_lever is not None


def test_problems_beyond_the_limit_are_counted():
    diagnosis = diagnose(SNAPSHOT, start_date=START, max_problems=1)

    assert [p.kind for p in diagnosis.problems] == [ProblemKind.PROJECT_DELAY]
    assert diagnosis.omitted == 1
    with pytest.raises(ValueError):
        diagnose(SNAPSHOT, start_date=START, max_problems=0)


def test_helpers():
    assert add_working_days(d(9), 1, frozenset()) == d(12)  # Jumat + 1 = Senin
    assert add_working_days(d(9), 1, frozenset({d(12)})) == d(13)
    assert longest_run([d(5), d(12), d(26)]) == 2
    assert longest_run([]) == 0


# --- kandidat ----------------------------------------------------------------------------------


def test_candidates_per_problem_start_with_no_action():
    diagnosis = diagnose(SNAPSHOT, start_date=START)
    late, overload = build_candidates(diagnosis)

    assert labels(late.candidates) == [
        NO_ACTION_LABEL,
        "Alihkan TSK-0002 dari Anggota RES-001 (RES-001) ke Anggota RES-002 (RES-002)",
        "Alihkan TSK-0002 dari Anggota RES-001 (RES-001) ke Anggota RES-004 (RES-004)",
    ]
    assert late.candidates[1].actions == (ReassignTasks(("TSK-0002",), "RES-002", START),)
    # RES-003 tidak memegang peran BE; RES-004 hanya cuti sebagian dari periode keterlambatan.
    assert all(c.eligible for c in late.candidates)

    assert [(c.value, c.task_ids) for c in overload.eligible] == [
        (None, ()),
        ("RES-002", ("TSK-0001",)),
        ("RES-002", ("TSK-0002",)),
    ]
    # RES-004 cuti sepanjang minggu berbeban berlebih: ditampilkan sekali, tidak per task.
    [excluded] = overload.excluded
    assert excluded.value == "RES-004"
    assert excluded.excluded_reason == (
        "Anggota RES-004 tidak hadir sepanjang masa masalah ini (5–9 Jan 2026): cuti 5–9 Jan 2026"
    )


def test_candidate_limit_counts_omitted():
    diagnosis = diagnose(SNAPSHOT, start_date=START)
    _, overload = build_candidates(diagnosis, max_candidates=2)

    assert [c.value for c in overload.eligible] == [None, "RES-002"]
    assert overload.omitted == 1 and overload.truncated
    with pytest.raises(ValueError):
        build_candidates(diagnosis, max_candidates=0)


# --- simulasi ----------------------------------------------------------------------------------


def test_no_action_is_the_baseline_itself():
    _, _, result = review()
    current = result.problems[0].current

    assert current.candidate.is_current and current.status == CandidateStatus.DONE
    assert current.run is None
    assert {item.status for item in current.vs_baseline} == {KpiStatus.SAME}


def test_candidate_is_simulated_with_its_action_only():
    diagnosis, sets, result = review()
    moved = result.problems[0].results[1]

    assert moved.side.schedule.tasks["TSK-0002"].finish == d(7)
    assert moved.side.schedule.tasks["TSK-0002"].owner == "RES-002"
    sv = next(item for item in moved.vs_baseline if item.key == SCHEDULE_VARIANCE)
    assert (sv.baseline, sv.scenario, sv.status) == (1, -2, KpiStatus.BETTER)
    # Baseline tidak berubah oleh respons kandidat.
    assert diagnosis.baseline.world.tasks["TSK-0002"].transfers == []
    assert diagnosis.baseline.schedule.tasks["TSK-0002"].owner == "RES-001"


def test_same_action_in_two_problems_is_simulated_once(monkeypatch):
    calls = []
    original = runner.simulate_actions

    def counting(base, actions):
        calls.append(actions)
        return original(base, actions)

    monkeypatch.setattr(runner, "simulate_actions", counting)
    diagnosis, sets, result = review()

    # TSK-0002 -> RES-002 muncul di kedua masalah; RES-004 dikecualikan di masalah kedua.
    assert len(calls) == 3
    assert total_candidates(sets) == 3 + 3
    assert all(r.status != CandidateStatus.FAILED for p in result.problems for r in p.results)


def test_failed_candidate_does_not_stop_the_review(monkeypatch):
    def broken(base, actions):
        raise RuntimeError("respons ditolak")

    monkeypatch.setattr(runner, "simulate_actions", broken)
    progress = []
    _, sets, result = review(progress=lambda done, total: progress.append((done, total)))

    failed = [r for p in result.problems for r in p.results if r.status == CandidateStatus.FAILED]
    assert len(failed) == 4 and failed[0].error == "respons ditolak"
    assert progress[-1] == (6, 6)


def test_simulate_actions_matches_reassignment_from_scratch():
    diagnosis = diagnose(SNAPSHOT, start_date=START)
    run = simulate_actions(diagnosis.baseline, [ReassignTasks(("TSK-0001",), "RES-002", START)])

    assert run.schedule.tasks["TSK-0001"].owner == "RES-002"
    assert run.targets.tasks == {"TSK-0001"}
    assert any("dialihkan ke RES-002" in note for note in run.notes)


# --- penilaian ---------------------------------------------------------------------------------


def test_best_reassignment_ranks_first_and_resolves_the_delay():
    _, _, result = review()
    late, _ = rank_review(result)

    ranked = [(c.result.candidate.value, c.rank) for c in late.candidates]
    assert ranked == [("RES-002", 1), (None, 2), ("RES-004", 3)]
    best = late.recommended
    assert best is not None and best.score == 1.0
    effect = best.criteria[Criterion.KPI_EFFECT].facts
    assert effect["resolved"] is True and effect["extra_days"] == 0
    assert late.no_suitable_candidate is False


def test_candidate_that_worsens_the_problem_ranks_below_no_action():
    _, _, result = review()
    late, _ = rank_review(result)
    worse = next(c for c in late.candidates if c.result.candidate.value == "RES-004")

    # RES-004 cocok peran dan totalnya di atas "Tanpa tindakan", tetapi PRJ-001 makin terlambat.
    assert worse.score > late.current.score
    assert worse.worsens_problem
    assert worse.rank > late.current.rank
    assert worse.criteria[Criterion.KPI_EFFECT].facts["extra_days"] == 3


def test_no_action_only_scored_on_kpi_effect():
    _, _, result = review()
    _, overload = rank_review(result)
    current = overload.current

    assert {k: v.score for k, v in current.criteria.items()} == {
        Criterion.ROLE_MATCH: None,
        Criterion.AVAILABLE_CAPACITY: None,
        Criterion.CURRENT_WORK: None,
        Criterion.KPI_EFFECT: 0.0,
    }
    assert current.rank == 3


def test_no_suitable_candidate_when_nothing_beats_no_action():
    # Satu-satunya pengambil cuti sepanjang minggu itu, jadi hanya "Tanpa tindakan" dinilai.
    lonely = snapshot(
        resources=[resource("RES-001"), resource("RES-004")],
        tasks=[task("TSK-0001", 2), task("TSK-0002", 2)],
        assignments=[
            assignment("ASG-0001", "TSK-0001", "RES-001"),
            assignment("ASG-0002", "TSK-0002", "RES-001"),
        ],
        availability=[absence("AVL-001", "RES-004", "2026-01-05", "2026-01-09")],
    )
    diagnosis = diagnose(lonely, start_date=START)
    [overload] = rank_review(run_review(diagnosis, build_candidates(diagnosis)))

    assert overload.no_suitable_candidate is True
    assert overload.recommended is None


# --- alasan ------------------------------------------------------------------------------------


def test_reasons_are_short_plain_lines():
    _, _, result = review()
    rankings = rank_review(result)
    late, overload = explain(result, rankings)

    assert late[0].split("\n") == [
        "Rencana sekarang, tanpa perubahan.",
        "Proyek PRJ-001 diperkirakan selesai 12 Jan 2026, 1 hari kerja setelah target 9 Jan 2026.",
        "Target perlu mundur 1 hari kerja (ke 12 Jan 2026).",
    ]
    assert late[1].split("\n") == [
        "Proyek PRJ-001 jadi tepat waktu (sekarang terlambat 1 hari kerja).",
        "Anggota RES-002: peran utama ROLE-BE, luang 3 dari 3 hari kerja.",
        "Pekerjaan Anggota sendiri tetap aman.",
        "Indikator lain: 5 membaik, 0 memburuk.",
    ]
    worse = late[2].split("\n")
    assert worse[0] == "Tidak disarankan: masalahnya justru memburuk."
    assert worse[1] == (
        "Proyek PRJ-001 masih terlambat 3 hari kerja (sekarang terlambat 1 hari kerja). "
        "Target perlu mundur 3 hari kerja."
    )
    assert overload[1].startswith("Beban Anggota RES-001 kembali normal.")
    assert overload[3] == (
        "Tidak dicoba: Anggota RES-004 tidak hadir sepanjang masa masalah ini (5–9 Jan 2026): "
        "cuti 5–9 Jan 2026."
    )
    # Singkat: paling banyak lima baris pendek.
    for text in [*late, *overload]:
        assert len(text.split("\n")) <= 5
        assert all(len(line) <= 120 for line in text.split("\n"))
    # Tanpa istilah teknis di teks yang dibaca pengguna.
    for text in [*late, *overload]:
        assert "RLI" not in text and "KPI" not in text and "baseline" not in text


def test_wording_helpers():
    from app.modules.dss.baseline.wording import hari, periode, persen, tanggal

    assert tanggal("2026-11-09") == "9 Nov 2026"
    assert periode("2026-11-09", "2026-11-13") == "9–13 Nov 2026"
    assert periode("2026-11-30", "2026-12-04") == "30 Nov – 4 Des 2026"
    assert periode("2026-12-30", "2027-01-04") == "30 Des 2026 – 4 Jan 2027"
    assert periode("2026-11-09", "2026-11-09") == "9 Nov 2026"
    assert persen(1.333) == "133%"
    assert hari(2.5) == "2,5 hari kerja"


# --- replikasi ---------------------------------------------------------------------------------


def test_replication_only_when_requested_for_top_candidates():
    _, _, result = review()
    rankings = rank_review(result)
    top = [run for ranking in rankings for run in ranking.top(runner.TOP_REPLICATED)]
    replicate(result, top)
    assert all(run.replication is None for run in top)

    _, _, result = review(runs=20, seed=7)
    rankings = rank_review(result)
    top = [run for ranking in rankings for run in ranking.top(runner.TOP_REPLICATED)]
    replicate(result, top)
    assert all(run.replication is not None and run.replication.runs == 20 for run in top)
    sv = next(item for item in top[0].vs_baseline if item.key == SCHEDULE_VARIANCE)
    assert sv.basis == "median"
    others = [r for p in result.problems for r in p.results if r not in top]
    assert all(r.replication is None for r in others)


def test_dates_are_plain_dates():
    diagnosis = diagnose(SNAPSHOT, start_date=START)
    assert isinstance(diagnosis.until, date)


# --- penyebab keterlambatan --------------------------------------------------------------------


def test_waiting_for_a_busy_owner_is_a_workload_delay():
    # TSK-0002 siap 01-05 tetapi baru mulai 01-08 karena RES-001 masih mengerjakan TSK-0001.
    late = diagnose(SNAPSHOT, start_date=START).problems[0]

    assert late.facts["cause"] == "workload"
    assert late.facts["bottlenecks"] == ["TSK-0002"]
    assert late.task_ids == ("TSK-0002",)


def test_long_dependency_chain_cannot_be_fixed_by_moving_tasks():
    # TSK-0001 -> TSK-0002 (hard), 3 + 3 hari tanpa jeda: selesai 01-12, target 01-09.
    chain = snapshot(
        projects=[project(target="2026-01-09")],
        resources=[resource("RES-001"), resource("RES-002"), resource("RES-003")],
        tasks=[task("TSK-0001", 3), task("TSK-0002", 3)],
        task_dependencies=[dependency("DEP-001", "TSK-0002", "TSK-0001")],
        assignments=[
            assignment("ASG-0001", "TSK-0001", "RES-001"),
            assignment("ASG-0002", "TSK-0002", "RES-002"),
        ],
    )
    diagnosis = diagnose(chain, start_date=START)
    late = next(p for p in diagnosis.problems if p.kind == ProblemKind.PROJECT_DELAY)

    assert late.facts["cause"] == "dependency_chain"
    assert late.facts["chain"] == ["TSK-0001", "TSK-0002"]
    assert late.task_ids == ()
    late_set = build_candidates(diagnosis)[0]
    assert labels(late_set.candidates) == [NO_ACTION_LABEL]
    assert late_set.no_lever.startswith("Memindahkan task tidak mempercepat proyek ini.")
    assert "TSK-0001 → TSK-0002" in late_set.no_lever
    assert "geser target 1 hari kerja ke 12 Jan 2026" in late_set.no_lever
    [ranking] = [r for r in rank_review(run_review(diagnosis, [late_set]))]
    assert ranking.no_suitable_candidate and ranking.recommended is None


def test_candidate_that_only_helps_other_indicators_is_never_recommended():
    _, _, result = review()
    late, _ = rank_review(result)

    assert all(
        c.improves_problem
        for c in late.candidates
        if not c.is_current and c.rank < late.current.rank
    )
    assert late.recommended is not None and late.recommended.improves_problem
