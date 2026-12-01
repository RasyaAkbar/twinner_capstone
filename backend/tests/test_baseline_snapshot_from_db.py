"""Baseline snapshot dibaca langsung dari D-01 s.d. D-11 di basis data bersama."""

from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.modules.simulasi import snapshot_cli
from app.modules.simulasi import snapshot_service as service
from app.modules.simulasi.snapshot_db_source import read_final_sources
from app.modules.simulasi.snapshot_import import parse_snapshot_files
from app.modules.simulasi.snapshot_models import SNAPSHOT_TABLES
from app.modules.simulasi.snapshot_schemas import SnapshotFromDatabaseRequest
from synthetic import load as loader
from synthetic.final_sources import final_source_rows, write_final_sources
from synthetic.world import build_world
from tests.conftest import REQUIRES_DB

pytestmark = REQUIRES_DB
AS_OF = date(2026, 11, 6)


@pytest.fixture
def seeded(session_factory):
    """Basis data berisi data sintetis seed 42, tanpa snapshot.

    Semuanya di dalam satu transaksi luar yang di-rollback; `commit()` milik service hanya
    melepas savepoint, jadi tes lain tidak terpengaruh."""
    connection = session_factory.kw["bind"].connect()
    outer = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    session.execute(text("TRUNCATE twinner.baseline_snapshot CASCADE"))
    session.execute(
        text(
            "TRUNCATE change_events, availability, workload_items, assignments,"
            " task_dependencies, tasks, resources, projects, holidays CASCADE"
        )
    )
    loader.load(session.connection(), 42, AS_OF)
    yield session
    session.close()
    outer.rollback()
    connection.close()


def request(**extra):
    return SnapshotFromDatabaseRequest(data_source="synthetic", **{"dry_run": False, **extra})


def test_snapshot_from_database_matches_csv_import(seeded, tmp_path):
    result = service.import_snapshot_from_database(seeded, request(), imported_by="tes")
    assert result.error_count == 0, result.errors
    assert result.applied

    expected = {k: len(v) for k, v in final_source_rows(build_world(42, AS_OF)).items()}
    assert result.row_counts == {table: expected[table] for table in SNAPSHOT_TABLES}

    # Isi yang sama lewat CSV menghasilkan checksum yang sama.
    write_final_sources(build_world(42, AS_OF), tmp_path)
    csv_files = {p.name: p.read_text(encoding="utf-8") for p in tmp_path.glob("*.csv")}
    parsed = parse_snapshot_files(csv_files)
    data = {
        table: [row.model_dump(mode="json") for row in parsed.tables[table]]
        for table in SNAPSHOT_TABLES
    }
    assert result.snapshot.checksum == service.checksum(data)

    baseline = service.load_snapshot(seeded)
    assert baseline.snapshot_id == result.snapshot.snapshot_id
    assert len(baseline.tasks) == expected["tasks"]


def test_dry_run_saves_nothing(seeded):
    result = service.import_snapshot_from_database(seeded, request(dry_run=True), None)
    assert result.error_count == 0
    assert not result.applied
    assert service.current_snapshot_id(seeded) is None


def test_dependency_cycle_in_database_is_rejected(seeded):
    first = seeded.execute(
        text(
            "SELECT task_id, depends_on_task_id FROM task_dependencies WHERE dependency_type"
            " = 'hard' ORDER BY dependency_id LIMIT 1"
        )
    ).one()
    seeded.execute(
        text(
            "INSERT INTO task_dependencies (dependency_id, task_id, depends_on_task_id,"
            " dependency_type, propagation_factor) VALUES ('DEP-9999', :a, :b, 'hard', 1.0)"
        ),
        {"a": first.depends_on_task_id, "b": first.task_id},
    )
    result = service.import_snapshot_from_database(seeded, request(), None)
    assert not result.applied
    assert any(e.file == "task_dependencies.csv" for e in result.errors)
    assert service.current_snapshot_id(seeded) is None


def test_cli_from_db(seeded, monkeypatch, capsys):
    monkeypatch.setattr("app.db.session.SessionLocal", lambda: seeded)
    assert snapshot_cli.main(["--from-db", "--source", "synthetic", "--dry-run"]) == 0
    assert "dry run" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        snapshot_cli.main(["--source", "synthetic"])  # folder dan --from-db dua-duanya kosong


def test_reader_keeps_data_dictionary_columns(seeded):
    files = read_final_sources(seeded)
    assert sorted(files) == sorted(f"{t}.csv" for t in SNAPSHOT_TABLES)
    assert files["projects.csv"].splitlines()[0].startswith("project_id,")
