"""Baca final sources D-01 s.d. D-11 langsung dari basis data bersama (schema `public`).

DATA_CONTRACT bagian 4: tWinner membaca tabel J&C lewat basis data bersama, dan ekspor CSV
hanya cadangan. Modul ini mengubah isi tabel menjadi teks CSV berformat DATA_CONTRACT bagian 5,
lalu `snapshot_service.import_snapshot_from_database` memeriksanya dengan validator yang sama
dengan impor CSV. Dengan begitu snapshot dari basis data dan dari CSV yang isinya sama
menghasilkan checksum yang sama, dan simulasi tetap berjalan terhadap snapshot beku.
"""

import csv
import io
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.simulasi.snapshot_models import SNAPSHOT_TABLES
from app.modules.simulasi.snapshot_schemas import PRIMARY_KEYS, ROW_MODELS


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        return repr(value)
    return str(value)


def read_final_sources(db: Session) -> dict[str, str]:
    """Isi kesebelas tabel sebagai `{"projects.csv": "<teks CSV>", ...}`.

    Hanya kolom Data Dictionary yang dibaca (kolom tambahan J&C diabaikan), diurutkan menurut
    primary key. Tabel kosong menjadi CSV berisi baris judul kolom saja.
    """
    import app.modules.data.models  # noqa: F401  (mendaftarkan tabel D-01 s.d. D-11)
    from app.db.base import Base

    tables = Base.metadata.tables
    files: dict[str, str] = {}
    for name in SNAPSHOT_TABLES:
        table = tables[name]
        columns = list(ROW_MODELS[name].model_fields)
        statement = select(*(table.c[column] for column in columns)).order_by(
            table.c[PRIMARY_KEYS[name]]
        )
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(columns)
        for row in db.execute(statement):
            writer.writerow(_cell(value) for value in row)
        files[f"{name}.csv"] = buffer.getvalue()
    return files
