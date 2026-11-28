"""Alasan setiap kandidat tindakan masalah baseline, dalam bahasa sehari-hari (FR-08).

Alasan dibaca pengambil keputusan, jadi ditulis sebagai beberapa kalimat pendek, satu gagasan
per baris (dipisah `\n`; layar menampilkannya sebagai daftar), tanpa istilah teknis seperti RLI
atau KPI, dan sesingkat mungkin. Urutannya dari yang paling penting:

1. Apa yang terjadi pada masalahnya: proyek jadi tepat waktu atau masih terlambat (dengan
   penambahan hari yang masih dibutuhkan), atau kelebihan beban anggota hilang atau berkurang.
2. Siapa yang mengambil task: perannya dan waktu luangnya, dalam satu baris.
3. Risiko untuk pekerjaan dia sendiri (hanya bila task miliknya mundur atau ia jadi kelebihan
   beban; tambahan beban biasa tidak disebut).
4. Indikator lain (KPI portofolio) yang membaik dan memburuk.

Kandidat yang memperburuk masalahnya diawali "Tidak disarankan". "Tanpa tindakan" menjelaskan
apa yang terjadi bila rencana dibiarkan, termasuk penambahan hari. Kandidat yang dikecualikan
atau gagal hanya membawa alasannya.

Contoh (kelebihan beban, data sintetis seed 42):

    Beban Yoga Pratama kembali normal.
    Sari Puspitasari: peran utama System Analyst, luang 2,9 dari 5 hari kerja.
    Pekerjaan Sari sendiri tetap aman.
    Indikator lain: 1 membaik, 2 memburuk.
"""

from typing import Any

from app.modules.dss.baseline.diagnosis import Problem, ProblemKind
from app.modules.dss.baseline.runner import CandidateStatus, ReviewRun
from app.modules.dss.baseline.scoring import ProblemRanking, ScoredCandidate
from app.modules.dss.baseline.wording import hari, nama, tanggal
from app.modules.dss.sweep_scoring import Criterion
from app.modules.simulasi.sim_calendar import EPS
from app.modules.simulasi.sim_world import SimWorld

LINE = "\n"


def explain(review: ReviewRun, rankings: list[ProblemRanking]) -> list[list[str]]:
    """Alasan per kandidat setiap masalah, urutannya sama dengan `review.problems[i].results`."""
    world = review.baseline.world
    out: list[list[str]] = []
    for problem_run, ranking in zip(review.problems, rankings, strict=True):
        scored = {id(candidate.result): candidate for candidate in ranking.candidates}
        writer = _Writer(world, problem_run.candidates.problem)
        reasons: list[str] = []
        for result in problem_run.results:
            if result.status == CandidateStatus.EXCLUDED:
                reasons.append(_sentence(f"Tidak dicoba: {_lower_first(result.error)}"))
            elif result.status == CandidateStatus.FAILED:
                reasons.append(
                    _sentence(f"Tidak dapat disimulasikan: {_lower_first(result.error)}")
                )
            else:
                reasons.append(writer.reason(scored[id(result)]))
        out.append(reasons)
    return out


class _Writer:
    def __init__(self, world: SimWorld, problem: Problem) -> None:
        self.world = world
        self.problem = problem

    def reason(self, scored: ScoredCandidate) -> str:
        candidate = scored.result.candidate
        if candidate.is_current:
            return self._no_action()
        who = nama(self.world, candidate.value)
        facts = scored.criteria[Criterion.KPI_EFFECT].facts
        lines = [
            "Tidak disarankan: masalahnya justru memburuk." if facts.get("worsens_problem") else "",
            self._problem_effect(facts),
            self._member(scored, who),
            self._own_work(scored, who),
            self._side_effects(facts),
        ]
        return LINE.join(line for line in lines if line)

    def _no_action(self) -> str:
        lines = ["Rencana sekarang, tanpa perubahan.", _sentence(self.problem.summary)]
        extra = self.problem.facts.get("extra_days")
        if self.problem.kind == ProblemKind.PROJECT_DELAY and extra:
            lines.append(
                f"Target perlu mundur {hari(extra)} "
                f"(ke {tanggal(self.problem.facts['new_target'])})."
            )
        return LINE.join(lines)

    # --- 1. masalahnya -----------------------------------------------------------------------

    def _problem_effect(self, facts: dict[str, Any]) -> str:
        if self.problem.kind == ProblemKind.PROJECT_DELAY:
            return self._project_effect(facts)
        member = nama(self.world, self.problem.subject_id)
        before, after = int(facts["before"]), int(facts["after"])
        if after == 0:
            return f"Beban {member} kembali normal."
        if after < before:
            return f"Kelebihan beban {member} berkurang: {before} → {after} minggu."
        if after == before:
            return f"Kelebihan beban {member} belum teratasi ({after} minggu)."
        return f"Kelebihan beban {member} justru bertambah: {before} → {after} minggu."

    def _project_effect(self, facts: dict[str, Any]) -> str:
        project = self.world.projects[self.problem.subject_id].name
        before, after = facts["before"], facts["after"]
        now = f"sekarang {_late(before)}"
        if after is None:
            return f"{project} tetap belum bisa selesai ({now})."
        if after <= EPS:
            return f"{project} jadi tepat waktu ({now})."
        if before is not None and abs(after - before) <= EPS:
            return f"{project} tetap terlambat {hari(after)}; tindakan ini tidak mempercepatnya."
        text = f"{project} masih terlambat {hari(after)} ({now})."
        if facts.get("extra_days"):
            text += f" Target perlu mundur {hari(facts['extra_days'])}."
        return text

    # --- 2-3. anggota pengambil --------------------------------------------------------------

    def _member(self, scored: ScoredCandidate, who: str) -> str:
        """Peran dan waktu luang dalam satu baris."""
        parts: list[str] = []
        role = scored.criteria[Criterion.ROLE_MATCH]
        if role.score is not None:
            names = _join([self._role_name(r) for r in role.facts["roles"]], "atau")
            match = role.facts["match"]
            if match == "primary":
                parts.append(f"peran utama {names}")
            elif match == "secondary":
                parts.append(f"peran cadangan {names}")
            else:
                parts.append(f"bukan {names}")
        capacity = scored.criteria[Criterion.AVAILABLE_CAPACITY]
        if capacity.score is not None:
            f = capacity.facts
            if f["available_days"] <= EPS:
                parts.append("sedang penuh")
            else:
                free = f"{round(f['available_days'], 1):g}".replace(".", ",")
                parts.append(f"luang {free} dari {hari(f['working_days'])}")
        return f"{who}: {', '.join(parts)}." if parts else ""

    def _own_work(self, scored: ScoredCandidate, who: str) -> str:
        """Hanya risiko yang berarti: task miliknya mundur atau ia jadi kelebihan beban."""
        work = scored.criteria[Criterion.CURRENT_WORK]
        if work.score is None:
            return ""
        f = work.facts
        first = who.split(" ")[0]
        risks: list[str] = []
        if f["own_delay_days"] > 0:
            risks.append(f"task-nya sendiri mundur {hari(f['own_delay_days'])}")
        if f["overloaded_weeks"] > 0:
            risks.append(f"ia jadi kelebihan beban {int(f['overloaded_weeks'])} minggu")
        if not risks:
            return f"Pekerjaan {first} sendiri tetap aman."
        return f"Risiko untuk {first}: {_join(risks)}."

    def _role_name(self, role_id: str) -> str:
        role = self.world.roles.get(role_id)
        return role.name if role is not None else role_id

    # --- 4. indikator lain -------------------------------------------------------------------

    def _side_effects(self, facts: dict[str, Any]) -> str:
        better, worse = facts.get("better", 0), facts.get("worse", 0)
        if not better and not worse:
            return "Indikator lain tidak berubah."
        return f"Indikator lain: {better} membaik, {worse} memburuk."


# --- bantuan -----------------------------------------------------------------------------------


def _late(sv: float | None) -> str:
    if sv is None:
        return "belum bisa selesai"
    if sv > EPS:
        return f"terlambat {hari(sv)}"
    return "tepat waktu"


def _join(items: list[str], word: str = "dan") -> str:
    if len(items) <= 1:
        return "".join(items)
    if len(items) == 2:
        return f"{items[0]} {word} {items[1]}"
    return f"{', '.join(items[:-1])}, {word} {items[-1]}"


def _sentence(text: str) -> str:
    text = text.rstrip()
    return text if text.endswith((".", "!", "?")) else f"{text}."


def _lower_first(text: str | None) -> str:
    """Huruf pertama pesan dikecilkan supaya menyambung setelah titik dua; nama dan ID utuh."""
    if not text:
        return "tanpa keterangan"
    first = text.split(" ", 1)[0]
    if first.isupper() or (first[:1].isupper() and first[1:].islower() and first != "Tidak"):
        return text  # ID, atau nama orang di awal pesan
    return text[0].lower() + text[1:]
