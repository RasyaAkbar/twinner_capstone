# ruff: noqa: F811  (fixture pytest diimpor lalu dipakai sebagai parameter tes)
"""DSS kondisi saat ini lewat API: impor snapshot sampai rekomendasi per masalah.

Diagnosis, kandidat, penilaian, dan alasannya dites tanpa basis data
(test_dss_baseline_review.py). Di sini dites alurnya terhadap PostgreSQL dengan baseline
sintetis seed 42 (fixture dari test_scenario_api.py). Job review dijalankan langsung di dalam
permintaan (`InlineReviewScheduler`), kecuali tes yang memerlukan review tetap `pending`
(`NoReviewScheduler`, bawaan fixture `client`).
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update

from app.main import app
from app.modules.auth.permissions import Perm
from app.modules.dss.baseline.job import InlineReviewScheduler, get_review_scheduler
from app.modules.dss.baseline.models import DssBaselineReview
from tests.conftest import REQUIRES_DB
from tests.test_data_permissions import required_permissions, walk
from tests.test_scenario_api import (  # noqa: F401  (fixture pytest)
    csv_files,
    import_snapshot,
    no_snapshots,
)

PREFIX = "/api/v1/baseline-dss"

EXPECTED = {
    ("GET", ""): Perm.BASELINE_READ,
    ("GET", "/candidates/{candidate_id}"): Perm.BASELINE_READ,
    ("POST", ""): Perm.BASELINE_READ,
}


def test_every_baseline_dss_endpoint_uses_the_agreed_permission():
    actual = {
        (method, path.removeprefix(PREFIX)): set(inherited) | required_permissions(route.dependant)
        for path, route, inherited in walk(app.routes)
        if path.startswith(PREFIX)
        for method in route.methods
    }
    assert actual == {key: {perm} for key, perm in EXPECTED.items()}


@pytest.fixture
def reviews(client):
    """Client yang menjalankan job review langsung di dalam permintaan."""
    app.dependency_overrides[get_review_scheduler] = InlineReviewScheduler
    return client


def review_of(client) -> dict:
    response = client.get(PREFIX)
    assert response.status_code == 200, response.text
    return response.json()


@REQUIRES_DB[0]
@REQUIRES_DB[1]
class TestDssBaselineApi:
    def test_import_starts_a_review_with_ranked_actions(self, reviews, no_snapshots, csv_files):
        snapshot = import_snapshot(reviews, csv_files)

        review = review_of(reviews)
        assert (review["status"], review["error"]) == ("done", None)
        assert review["snapshot_id"] == review["current_snapshot_id"] == snapshot["snapshot_id"]
        assert review["is_stale"] is False
        assert review["data_source"] == "synthetic"
        assert review["no_action_needed"] is False
        assert review["completed_candidates"] == review["total_candidates"] > 0
        assert review["total_problems"] == len(review["problems"]) > 0
        assert set(review["weights"]) == {
            "role_match",
            "available_capacity",
            "current_work",
            "kpi_effect",
        }
        for problem in review["problems"]:
            assert problem["kind"] in ("project_delay", "member_overload")
            assert problem["summary"]
            candidates = problem["candidates"]
            ranked = [c for c in candidates if c["rank"] is not None]
            assert [c["rank"] for c in ranked] == list(range(1, len(ranked) + 1))
            assert sum(c["is_current"] for c in candidates) == 1
            assert all(c["reason"] for c in candidates)
            for candidate in ranked:
                assert 0 <= candidate["score"] <= 1
            recommended = problem["recommended_candidate_id"]
            if recommended is not None:
                top = ranked[0]
                assert top["candidate_id"] == recommended and not top["is_current"]
                assert problem["no_suitable_candidate"] is False

    def test_candidate_detail_has_criteria_facts_and_kpis(self, reviews, no_snapshots, csv_files):
        import_snapshot(reviews, csv_files)
        problem = review_of(reviews)["problems"][0]
        top = problem["candidates"][0]

        response = reviews.get(f"{PREFIX}/candidates/{top['candidate_id']}")

        assert response.status_code == 200, response.text
        detail = response.json()
        assert detail["problem_id"] == problem["problem_id"]
        assert detail["reason"] == top["reason"]
        assert {item["key"] for item in detail["vs_baseline"]} >= {"schedule_variance"}
        assert "kpi_effect" in detail["criteria_facts"]
        assert reviews.get(f"{PREFIX}/candidates/999999").status_code == 404

    def test_review_is_pending_until_the_job_runs_and_restart_conflicts(
        self, client, no_snapshots, csv_files
    ):
        snapshot = import_snapshot(client, csv_files)

        review = review_of(client)
        assert (review["status"], review["problems"]) == ("pending", [])
        assert review["snapshot_id"] == snapshot["snapshot_id"]
        response = client.post(PREFIX)
        assert response.status_code == 409
        assert response.json()["detail"]["type"] == "review_running"

    def test_stale_review_is_closed_and_can_be_restarted(
        self, client, session_factory, no_snapshots, csv_files
    ):
        import_snapshot(client, csv_files)
        old = datetime.now(UTC) - timedelta(hours=2)
        with session_factory() as session:
            session.execute(update(DssBaselineReview).values(updated_at=old))
            session.commit()

        review = review_of(client)
        assert review["status"] == "failed" and "Terhenti" in review["error"]

        app.dependency_overrides[get_review_scheduler] = InlineReviewScheduler
        response = client.post(PREFIX)
        assert response.status_code == 202, response.text
        assert response.json()["review_id"] > review["review_id"]
        assert review_of(client)["status"] == "done"

    def test_without_snapshot_or_review(self, client, no_snapshots, session_factory):
        response = client.get(PREFIX)
        assert response.status_code == 404
        assert response.json()["detail"]["type"] == "no_snapshot"
        assert client.post(PREFIX).status_code == 404

    def test_dry_run_import_does_not_start_a_review(self, client, no_snapshots, csv_files):
        response = client.post(
            "/api/v1/simulasi/baseline-snapshots/import",
            json={"data_source": "synthetic", "files": csv_files, "dry_run": True},
        )
        assert response.status_code == 200
        assert response.json()["dss_review_id"] is None
