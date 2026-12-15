"""Deployment skeleton tests: SPA fallback, /api/roster/summary, persist idempotency, and benchmark removal."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_database_url, get_test_database_url  # noqa: E402
from app.db import create_app_engine, get_db, get_session_factory  # noqa: E402
from app.main import app  # noqa: E402
from app.models import RosterModel  # noqa: E402
from app.seed import reset_database_data, seed_database  # noqa: E402
from scripts.persist_january_roster import persist_monthly_roster  # noqa: E402


def _alembic_config() -> Config:
    cfg = Config(str(ROOT_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT_DIR / "backend" / "alembic"))
    cfg.set_main_option("prepend_sys_path", str(ROOT_DIR / "backend"))
    cfg.set_main_option("sqlalchemy.url", get_test_database_url())
    return cfg


@pytest.fixture(scope="module")
def deploy_test_engine():
    test_url = get_test_database_url()
    command.upgrade(_alembic_config(), "head")
    engine = create_app_engine(test_url)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture()
def seeded_test_db(deploy_test_engine):
    SessionLocal = get_session_factory(deploy_test_engine)
    with SessionLocal() as session:
        reset_database_data(session)
        seed_database(session)
        yield session
        session.rollback()


def test_spa_static_serving_api_precedence_and_benchmark_removed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dist_dir = tmp_path / "dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text("<html><body>SPA_INDEX</body></html>", encoding="utf-8")
    (assets_dir / "app.js").write_text("console.log('roster-ui');", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("SECRET", encoding="utf-8")

    monkeypatch.setenv("FRONTEND_DIST_DIR", str(dist_dir))
    monkeypatch.setenv("SKIP_STARTUP_JOB_CLEANUP", "1")

    def _ok_db():
        yield object()

    app.dependency_overrides[get_db] = _ok_db
    monkeypatch.setattr("app.main.check_db_connectivity", lambda db: True)
    try:
        route_paths = {route.path for route in app.routes}
        assert "/api/benchmark" not in route_paths

        with TestClient(app) as client:
            root_resp = client.get("/")
            assert root_resp.status_code == 200
            assert "SPA_INDEX" in root_resp.text

            asset_resp = client.get("/assets/app.js")
            assert asset_resp.status_code == 200
            assert "roster-ui" in asset_resp.text

            spa_resp = client.get("/conflicts/2027-01-22")
            assert spa_resp.status_code == 200
            assert "SPA_INDEX" in spa_resp.text

            traversal_resp = client.get("/../outside.txt")
            assert traversal_resp.status_code == 200
            assert "SECRET" not in traversal_resp.text

            api_miss = client.get("/api/does-not-exist")
            assert api_miss.status_code == 404
            assert api_miss.json()["detail"] == "Not found."

            benchmark_post = client.post("/api/benchmark")
            assert benchmark_post.status_code in (404, 405)

            health_resp = client.get("/health")
            assert health_resp.status_code == 200
            assert health_resp.json() == {"status": "ok", "database": "reachable"}
    finally:
        app.dependency_overrides.clear()


def test_persist_january_idempotent_and_summary_endpoint(
    seeded_test_db,
    deploy_test_engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SKIP_STARTUP_JOB_CLEANUP", "1")
    SessionLocal = get_session_factory(deploy_test_engine)

    def _override_db():
        with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = _override_db
    try:
        with TestClient(app) as client:
            missing_resp = client.get("/api/roster/summary")
            assert missing_resp.status_code == 404

            first = persist_monthly_roster(seeded_test_db, year=2027, month=1)
            second = persist_monthly_roster(seeded_test_db, year=2027, month=1)

            assert first.created is True
            assert second.created is False
            assert first.roster_id == second.roster_id
            assert first.version == 1
            assert second.version == 1
            assert first.coverage_gap_count == 2
            assert second.coverage_gap_count == 2

            jan_rosters = seeded_test_db.scalars(
                select(RosterModel).where(RosterModel.month == date(2027, 1, 1))
            ).all()
            assert len(jan_rosters) == 1

            summary_resp = client.get("/api/roster/summary")
            assert summary_resp.status_code == 200
            payload = summary_resp.json()
            assert payload["month"] == "2027-01"
            assert payload["version"] == 1
            assert payload["employee_count"] == 34
            assert payload["brand_count"] == 25
            assert payload["coverage_gap_count"] == 2
    finally:
        app.dependency_overrides.clear()


def test_live_neon_read_endpoints_readonly(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify live Neon read endpoints (summary, meta, rosters, detail, violations) without mutations."""
    monkeypatch.setenv("SKIP_STARTUP_JOB_CLEANUP", "1")
    engine = create_app_engine(get_database_url())
    SessionLocal = get_session_factory(engine)

    def _override_live_db():
        with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = _override_live_db
    try:
        with TestClient(app) as client:
            health_resp = client.get("/health")
            assert health_resp.status_code == 200
            assert health_resp.json() == {"status": "ok", "database": "reachable"}

            summary_resp = client.get("/api/roster/summary")
            assert summary_resp.status_code == 200
            data = summary_resp.json()
            assert data["month"] == "2027-01"
            assert data["version"] >= 1
            assert data["employee_count"] >= 30
            assert data["brand_count"] >= 25
            assert data["coverage_gap_count"] == 2

            meta_resp = client.get("/api/meta")
            assert meta_resp.status_code == 200
            meta = meta_resp.json()
            assert len(meta["pods"]) == 4
            assert len(meta["brands"]) == 25
            assert len(meta["processes"]) >= 40

            rosters_resp = client.get("/api/rosters")
            assert rosters_resp.status_code == 200
            jan_rows = [r for r in rosters_resp.json()["rosters"] if r["month"] == "2027-01"]
            assert jan_rows
            assert jan_rows[0]["has_input_snapshot"] is True

            jan_id = jan_rows[0]["id"]
            detail_resp = client.get(f"/api/rosters/{jan_id}")
            assert detail_resp.status_code == 200
            detail = detail_resp.json()
            assert detail["month"] == "2027-01"
            assert len(detail["master_data"]["employees"]) == 34
            assert len(detail["roster"]["coverage_gaps"]) == 2

            viol_resp = client.get(f"/api/rosters/{jan_id}/violations")
            assert viol_resp.status_code == 200
            viol = viol_resp.json()
            assert viol["total_shortfall"] == 2
            assert len(viol["coverage_gaps"]) == 2
            for gap in viol["coverage_gaps"]:
                assert gap["brand_name"]
                assert gap["process_type"]
                assert gap["required"] >= 1
                assert "eligible" in gap
                assert "actual" in gap
                assert "replacement_candidates" in gap
                assert gap["reason"]
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
