"""Deployment skeleton tests: SPA fallback, /api/roster/summary, persist idempotency, and benchmark auth."""

from __future__ import annotations

import inspect
import sys
from datetime import date
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, select

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_database_url, get_test_database_url  # noqa: E402
from app.db import create_app_engine, get_db, get_session_factory  # noqa: E402
from app.main import _benchmark_lock, app, benchmark_january_solver  # noqa: E402
from app.models import BrandModel, EmployeeModel, RosterDayModel, RosterModel, ViolationModel  # noqa: E402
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


# ---------------------------------------------------------------------------
# 1. API route precedence & SPA static serving / fallback
# ---------------------------------------------------------------------------


def test_spa_static_serving_and_api_precedence(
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

    def _ok_db():
        yield object()

    app.dependency_overrides[get_db] = _ok_db
    monkeypatch.setattr("app.main.check_db_connectivity", lambda db: True)
    try:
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

            health_resp = client.get("/health")
            assert health_resp.status_code == 200
            assert health_resp.json() == {"status": "ok", "database": "reachable"}
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 2. Idempotent persistence & /api/roster/summary (isolated test DB + live Neon)
# ---------------------------------------------------------------------------


def test_persist_january_idempotent_and_summary_endpoint(
    seeded_test_db,
    deploy_test_engine,
) -> None:
    SessionLocal = get_session_factory(deploy_test_engine)

    def _override_db():
        with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = _override_db
    try:
        with TestClient(app) as client:
            # Before January is persisted, summary returns 404 rather than hardcoded counts.
            missing_resp = client.get("/api/roster/summary")
            assert missing_resp.status_code == 404

            # First run persists January 2027 v1; second run is idempotent.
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


def test_live_neon_summary_endpoint_readonly() -> None:
    """Verify GET /api/roster/summary against the persisted Neon database without mutating data."""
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
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


# ---------------------------------------------------------------------------
# 3. Protected temporary benchmark endpoint safety & non-mutation
# ---------------------------------------------------------------------------


def test_benchmark_endpoint_auth_concurrency_and_readonly(
    seeded_test_db,
    deploy_test_engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert not inspect.iscoroutinefunction(benchmark_january_solver)

    persist_monthly_roster(seeded_test_db, year=2027, month=1)
    before_rosters = int(seeded_test_db.scalar(select(func.count(RosterModel.id))) or 0)
    before_days = int(seeded_test_db.scalar(select(func.count(RosterDayModel.id))) or 0)
    before_violations = int(seeded_test_db.scalar(select(func.count(ViolationModel.id))) or 0)

    SessionLocal = get_session_factory(deploy_test_engine)

    def _override_db():
        with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = _override_db
    monkeypatch.setattr("app.main.load_root_env", lambda: None)
    try:
        with TestClient(app) as client:
            # 1. Disabled entirely when BENCHMARK_TOKEN is unset.
            monkeypatch.delenv("BENCHMARK_TOKEN", raising=False)
            assert client.post("/api/benchmark").status_code == 404

            # 2. Missing or wrong token rejected with 401.
            monkeypatch.setenv("BENCHMARK_TOKEN", "top-secret-bench-token")
            assert client.post("/api/benchmark").status_code == 401
            assert (
                client.post(
                    "/api/benchmark",
                    headers={"Authorization": "Bearer wrong-token"},
                ).status_code
                == 401
            )

            # 3. Reject concurrent execution with 409 Conflict.
            assert _benchmark_lock.acquire(blocking=False)
            try:
                busy_resp = client.post(
                    "/api/benchmark",
                    headers={"Authorization": "Bearer top-secret-bench-token"},
                )
                assert busy_resp.status_code == 409
            finally:
                _benchmark_lock.release()

            # 4. Authorized request succeeds and leaves persisted DB data untouched.
            ok_resp = client.post(
                "/api/benchmark",
                headers={"Authorization": "Bearer top-secret-bench-token"},
            )
            assert ok_resp.status_code == 200
            result = ok_resp.json()
            assert result["roster_outcome"] == "PARTIAL_WITH_GAPS"
            assert result["coverage_gap_count"] == 2
            assert result["elapsed_seconds"] > 0
            assert result["peak_memory_mb"] is not None
    finally:
        app.dependency_overrides.clear()

    seeded_test_db.expire_all()
    assert int(seeded_test_db.scalar(select(func.count(RosterModel.id))) or 0) == before_rosters
    assert int(seeded_test_db.scalar(select(func.count(RosterDayModel.id))) or 0) == before_days
    assert int(seeded_test_db.scalar(select(func.count(ViolationModel.id))) or 0) == before_violations
