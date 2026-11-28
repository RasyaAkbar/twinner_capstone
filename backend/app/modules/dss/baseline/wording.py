"""Bahasa sehari-hari untuk teks DSS kondisi saat ini: tanggal, periode, dan jenis ketidakhadiran.

Teks diagnosis dan alasan dibaca pengambil keputusan, bukan pengembang, jadi tanggal ditulis
"9 Nov 2026" (bukan 2026-11-09), ketidakhadiran dengan namanya ("cuti melahirkan"), dan beban
sebagai persen kapasitas (bukan RLI).
"""

from datetime import date

from app.modules.simulasi.sim_world import SimWorld

MONTHS = ("Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des")

ABSENCE_LABEL = {
    "planned_leave": "cuti",
    "sudden_leave": "cuti mendadak",
    "maternity_leave": "cuti melahirkan",
    "rotation_out": "dirotasi ke proyek lain",
}


def tanggal(day: date | str | None) -> str:
    """9 Nov 2026."""
    if day is None:
        return "-"
    if isinstance(day, str):
        day = date.fromisoformat(day)
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def periode(start: date | str, end: date | str) -> str:
    """9-13 Nov 2026, 30 Nov - 4 Des 2026, atau tanggal penuh bila tahunnya berbeda."""
    if isinstance(start, str):
        start = date.fromisoformat(start)
    if isinstance(end, str):
        end = date.fromisoformat(end)
    if start == end:
        return tanggal(start)
    if start.year != end.year:
        return f"{tanggal(start)} – {tanggal(end)}"
    if start.month != end.month:
        return f"{start.day} {MONTHS[start.month - 1]} – {tanggal(end)}"
    return f"{start.day}–{tanggal(end)}"


def persen(ratio: float) -> str:
    """Rasio ke persen bulat: 1.2 -> 120%."""
    return f"{round(ratio * 100)}%"


def absence(kind: str) -> str:
    return ABSENCE_LABEL.get(kind, kind.replace("_", " "))


def nama(world: SimWorld, resource_id: str | None) -> str:
    """Nama anggota tanpa ID untuk kalimat; ID tetap ada di label kandidat."""
    if resource_id is None:
        return "pool"
    resource = world.resources.get(resource_id)
    return resource.name if resource is not None else resource_id


def hari(count: float) -> str:
    """Jumlah hari kerja: 1 hari kerja, 2,5 hari kerja."""
    text = f"{round(count, 1):g}".replace(".", ",")
    return f"{text} hari kerja"
