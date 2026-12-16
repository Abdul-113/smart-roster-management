"""Backend API, snapshot recomputation, generation job locking, restart recovery, and versioning tests."""

from __future__ import annotations

import sys
import time
from datetime import date, datetime, timezone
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

from app.config import get_test_database_url  # noqa: E402
from app.db import create_app_engine, get_db, get_session_factory  # noqa: E402
from app.jobs import (  # noqa: E402
    ABANDONED_JOB_REASON,
    ActiveGenerationJobConflictError,
    create_generation_job,
    execute_generation_job,
)
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    BrandModel,
    GenerationJobModel,
    LeaveRequestModel,
    RosterModel,
    ViolationModel,
)
from app.seed import reset_database_data, seed_database  # noqa: E402
from scripts.backfill_roster_snapshots import backfill_january_v1_snapshot  # noqa: E402
from scripts.persist_january_roster import persist_monthly_roster  # noqa: E402


def _alembic_config() -> Config:
    cfg = Config(str(ROOT_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT_DIR / "backend" / "alembic"))
    cfg.set_main_option("prepend_sys_path", str(ROOT_DIR / "backend"))
    cfg.set_main_option("sqlalchemy.url", get_test_database_url())
    return cfg


@pytest.fixture(scope="module")
def api_test_engine():
    test_url = get_test_database_url()
    command.upgrade(_alembic_config(), "head")
    engine = create_app_engine(test_url)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture()
def seeded_api_db(api_test_engine):
    SessionLocal = get_session_factory(api_test_engine)
    with SessionLocal() as session:
        reset_database_data(session)
        seed_database(session)
        yield session
        session.rollback()


def test_read_endpoints_snapshot_recomputation_and_backfill(
    seeded_api_db,
    api_test_engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SKIP_STARTUP_JOB_CLEANUP", "1")
    persisted = persist_monthly_roster(seeded_api_db, year=2027, month=1)

    # Simulate pre-milestone v1 roster missing full input_snapshot, then verify idempotent backfill.
    roster_row = seeded_api_db.get(RosterModel, persisted.roster_id)
    assert roster_row is not None
    roster_row.input_snapshot = {"source": "legacy_v1"}
    seeded_api_db.commit()

    SessionLocal = get_session_factory(api_test_engine)

    def _override_db():
        with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = _override_db
    try:
        with TestClient(app) as client:
            # Never silently fall back to current master data when input_snapshot is missing.
            no_snap_detail = client.get(f"/api/rosters/{persisted.roster_id}")
            assert no_snap_detail.status_code == 409
            no_snap_viol = client.get(f"/api/rosters/{persisted.roster_id}/violations")
            assert no_snap_viol.status_code == 409

            # Idempotent backfill populates full snapshot from seeded sample_data.
            first_bf = backfill_january_v1_snapshot(seeded_api_db)
            second_bf = backfill_january_v1_snapshot(seeded_api_db)
            assert first_bf.updated is True
            assert second_bf.updated is False

            # Delete stored violation rows to prove /violations recomputes from M1/M2 live.
            for viol_row in seeded_api_db.scalars(
                select(ViolationModel).where(ViolationModel.roster_id == persisted.roster_id)
            ).all():
                seeded_api_db.delete(viol_row)
            seeded_api_db.commit()

            # Mutate live master data AFTER snapshot capture (deactivate a brand & reject leaves).
            brand = seeded_api_db.scalar(select(BrandModel).limit(1))
            assert brand is not None
            brand.active = False
            for lr in seeded_api_db.scalars(select(LeaveRequestModel)).all():
                lr.status = "rejected"
            seeded_api_db.commit()

            # Meta reflects current master data (24 active brands),
            meta_resp = client.get("/api/meta")
            assert meta_resp.status_code == 200
            assert len(meta_resp.json()["brands"]) == 24

            # While historical roster detail & violations use v1's immutable snapshot (25 brands, 2 gaps).
            rosters_resp = client.get("/api/rosters")
            assert rosters_resp.status_code == 200
            assert any(r["id"] == persisted.roster_id for r in rosters_resp.json()["rosters"])

            detail_resp = client.get(f"/api/rosters/{persisted.roster_id}")
            assert detail_resp.status_code == 200
            detail = detail_resp.json()
            assert len(detail["master_data"]["brands"]) == 25
            assert len(detail["master_data"]["assignments"]) > 0
            assert len(detail["roster"]["coverage_gaps"]) == 2
            proc_cov = detail["roster"]["process_coverage"]
            assert len(proc_cov) > 0
            gap_cov = [c for c in proc_cov if c["is_required"] and c["shortfall"] > 0]
            assert len(gap_cov) == 2
            for entry in gap_cov:
                assert entry["required"] > entry["actual"]
                assert isinstance(entry["unavailable_employees"], list)

            viol_resp = client.get(f"/api/rosters/{persisted.roster_id}/violations")
            assert viol_resp.status_code == 200
            viol_data = viol_resp.json()
            assert viol_data["total_shortfall"] == 2
            assert len(viol_data["coverage_gaps"]) == 2
            for gap in viol_data["coverage_gaps"]:
                assert gap["brand_name"]
                assert gap["process_type"]
                assert gap["on_date"]
                assert gap["required"] >= 1
                assert "eligible" in gap
                assert "actual" in gap
                assert gap["reason"]
                assert "replacement_candidates" in gap
    finally:
        app.dependency_overrides.clear()


def test_atomic_job_lock_and_409_conflict(
    seeded_api_db,
    api_test_engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SKIP_STARTUP_JOB_CLEANUP", "1")
    SessionLocal = get_session_factory(api_test_engine)

    # DB partial unique index blocks a second active job across independent DB sessions.
    with SessionLocal() as s1, SessionLocal() as s2:
        job1 = create_generation_job(s1, 2027, 1)
        assert job1.status == "PENDING"
        with pytest.raises(ActiveGenerationJobConflictError):
            create_generation_job(s2, 2027, 1)

    def _override_db():
        with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = _override_db
    try:
        with TestClient(app) as client:
            conflict_resp = client.post("/api/rosters/generate", json={"month": "2027-01"})
            assert conflict_resp.status_code == 409
    finally:
        app.dependency_overrides.clear()


def test_abandoned_jobs_marked_failed_on_startup(
    seeded_api_db,
    api_test_engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SKIP_STARTUP_JOB_CLEANUP", raising=False)
    SessionLocal = get_session_factory(api_test_engine)

    abandoned = GenerationJobModel(
        month=date(2027, 1, 1),
        status="RUNNING",
        stage="optimise",
        workers=1,
        time_limit_seconds=10.0,
        created_at=datetime.now(timezone.utc),
        started_at=datetime.now(timezone.utc),
    )
    seeded_api_db.add(abandoned)
    seeded_api_db.commit()
    abandoned_id = abandoned.id

    def _override_db():
        with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = _override_db
    try:
        with TestClient(app) as client:
            job_resp = client.get(f"/api/jobs/{abandoned_id}")
            assert job_resp.status_code == 200
            payload = job_resp.json()
            assert payload["status"] == "FAILED"
            assert payload["stage"] == "failed"
            assert payload["error_message"] == ABANDONED_JOB_REASON
            assert payload["finished_at"] is not None

            # Because the abandoned job transitioned to FAILED, a new job can now be created cleanly.
            next_job = create_generation_job(seeded_api_db, 2027, 1)
            assert next_job.status == "PENDING"
    finally:
        app.dependency_overrides.clear()


def test_job_failure_marks_failed_and_releases_lock(
    seeded_api_db,
    api_test_engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    SessionLocal = get_session_factory(api_test_engine)
    job = create_generation_job(seeded_api_db, 2027, 1)

    def _boom(*args, **kwargs):
        raise RuntimeError("Simulated solver crash")

    monkeypatch.setattr("app.jobs.solve_roster", _boom)
    execute_generation_job(job.id, SessionLocal, year=2027, month=1, time_limit_seconds=10.0, workers=1)

    seeded_api_db.expire_all()
    failed_row = seeded_api_db.get(GenerationJobModel, job.id)
    assert failed_row is not None
    assert failed_row.status == "FAILED"
    assert failed_row.stage == "failed"
    assert "Simulated solver crash" in (failed_row.error_message or "")

    # Lock is now released cleanly.
    replacement = create_generation_job(seeded_api_db, 2027, 1)
    assert replacement.status == "PENDING"


def test_generate_job_completion_creates_new_draft_without_overwriting_published(
    seeded_api_db,
    api_test_engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SKIP_STARTUP_JOB_CLEANUP", "1")
    v1_summary = persist_monthly_roster(seeded_api_db, year=2027, month=1)
    v1_row = seeded_api_db.get(RosterModel, v1_summary.roster_id)
    assert v1_row is not None
    v1_row.status = "published"
    seeded_api_db.commit()

    SessionLocal = get_session_factory(api_test_engine)

    def _override_db():
        with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = _override_db
    try:
        with TestClient(app) as client:
            start_resp = client.post("/api/rosters/generate", json={"month": "2027-01"})
            assert start_resp.status_code == 202
            job_data = start_resp.json()
            job_id = job_data["id"]
            assert job_data["workers"] == 1
            assert job_data["time_limit_seconds"] == 10.0

            deadline = time.monotonic() + 45.0
            final_job = job_data
            while time.monotonic() < deadline:
                poll_resp = client.get(f"/api/jobs/{job_id}")
                assert poll_resp.status_code == 200
                final_job = poll_resp.json()
                if final_job["status"] in ("COMPLETED", "FAILED"):
                    break
                time.sleep(0.5)

            assert final_job["status"] == "COMPLETED"
            assert final_job["stage"] == "completed"
            assert final_job["solver_status"] == "PARTIAL_WITH_GAPS"
            assert final_job["elapsed_seconds"] < 60.0
            assert final_job["result_roster_id"] is not None

            v2_id = final_job["result_roster_id"]
            assert v2_id != v1_summary.roster_id

            # Existing published v1 remains untouched and still published.
            seeded_api_db.expire_all()
            v1_after = seeded_api_db.get(RosterModel, v1_summary.roster_id)
            v2_row = seeded_api_db.get(RosterModel, v2_id)
            assert v1_after is not None and v1_after.status == "published" and v1_after.version == 1
            assert v2_row is not None and v2_row.status == "draft" and v2_row.version == 2
            assert v2_row.parent_id == v1_summary.roster_id

            v2_detail = client.get(f"/api/rosters/{v2_id}")
            assert v2_detail.status_code == 200
            assert v2_detail.json()["version"] == 2
            assert v2_detail.json()["status"] == "draft"
            assert v2_detail.json()["roster"]["solver_status"] == "PARTIAL_WITH_GAPS"
            assert len(v2_detail.json()["roster"]["coverage_gaps"]) == 2
    finally:
        app.dependency_overrides.clear()
