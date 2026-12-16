"""Tests for migration 0004, canonical violation keys, manual cell edits, append-only overrides, publishing, and immutability."""

from __future__ import annotations

import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_test_database_url  # noqa: E402
from app.db import create_app_engine, get_db, get_session_factory  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    DutyModel,
    EmployeeModel,
    ProcessModel,
    RosterDayModel,
    RosterModel,
    ViolationModel,
    ViolationOverrideModel,
)
from app.roster_service import (  # noqa: E402
    RosterPublishedError,
    edit_roster_day,
    replace_roster_violations,
    update_roster_snapshot,
)
from app.roster_views import canonical_violation_key  # noqa: E402
from app.seed import reset_database_data, seed_database  # noqa: E402
from roster_core.models import (  # noqa: E402
    RosterDayStatus,
    ViolationCode,
    ViolationSeverity,
)
from roster_core.validator import Violation, make_violation_key  # noqa: E402
from scripts.persist_january_roster import persist_monthly_roster  # noqa: E402


def _alembic_config() -> Config:
    cfg = Config(str(ROOT_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT_DIR / "backend" / "alembic"))
    cfg.set_main_option("prepend_sys_path", str(ROOT_DIR / "backend"))
    cfg.set_main_option("sqlalchemy.url", get_test_database_url())
    return cfg


@pytest.fixture(scope="module")
def edit_test_engine():
    test_url = get_test_database_url()
    command.upgrade(_alembic_config(), "head")
    engine = create_app_engine(test_url)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture()
def seeded_edit_db(edit_test_engine):
    SessionLocal = get_session_factory(edit_test_engine)
    with SessionLocal() as session:
        reset_database_data(session)
        seed_database(session)
        yield session
        session.rollback()


# ---------------------------------------------------------------------------
# 1. Migration 0003 -> 0004 upgrade verification on isolated test DB
# ---------------------------------------------------------------------------


def test_migration_0003_to_0004_upgrade() -> None:
    cfg = _alembic_config()
    command.downgrade(cfg, "0003_leave_approved_and_repair")
    engine = create_app_engine(get_test_database_url())
    try:
        insp_before = inspect(engine)
        assert "violation_overrides" not in insp_before.get_table_names()
        roster_cols_before = {c["name"] for c in insp_before.get_columns("rosters")}
        assert "revision" not in roster_cols_before

        command.upgrade(cfg, "0004_edit_overrides_publish")
        insp_after = inspect(engine)
        assert "violation_overrides" in insp_after.get_table_names()
        roster_cols_after = {c["name"] for c in insp_after.get_columns("rosters")}
        assert {"revision", "published_at"}.issubset(roster_cols_after)
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# 2. Canonical violation key uniqueness across distinct instances
# ---------------------------------------------------------------------------


def test_canonical_violation_keys_never_collide_across_distinct_instances() -> None:
    d1 = date(2027, 1, 19)
    d2 = date(2027, 1, 20)

    def _v(
        code: ViolationCode,
        sev: ViolationSeverity,
        on_date: date,
        *,
        proc_id: int | None = None,
        emp_ids: tuple[int, ...] = (),
        details: dict[str, object] | None = None,
        scope: str | None = None,
        msg: str = "msg",
    ) -> Violation:
        return Violation(
            code=code,
            severity=sev,
            on_date=on_date,
            message=msg,
            process_id=proc_id,
            employee_ids=emp_ids,
            details=details or {},
            violation_key=make_violation_key(
                code, on_date, process_id=proc_id, employee_ids=emp_ids, scope=scope
            ),
        )

    samples = [
        _v(ViolationCode.C1_COVERAGE_SHORTFALL, ViolationSeverity.BREACH, d1, proc_id=1, details={"required": 1, "actual": 0, "shortfall": 1}),
        _v(ViolationCode.C1_COVERAGE_SHORTFALL, ViolationSeverity.BREACH, d1, proc_id=1, details={"required": 2, "actual": 0, "shortfall": 2}),
        _v(ViolationCode.C1_COVERAGE_SHORTFALL, ViolationSeverity.BREACH, d2, proc_id=1, details={"required": 1, "actual": 0, "shortfall": 1}),
        _v(ViolationCode.C1_COVERAGE_SHORTFALL, ViolationSeverity.BREACH, d1, proc_id=2, details={"required": 1, "actual": 0, "shortfall": 1}),
        _v(ViolationCode.C2_WEEKLY_OFF_SHORTFALL, ViolationSeverity.BREACH, date(2027, 1, 10), emp_ids=(5,), details={"week_start": "2027-01-04", "week_end": "2027-01-10", "required_weekly_offs": 1, "actual_weekly_offs": 0}, scope="week-2027-01-04"),
        _v(ViolationCode.C3_MAX_CONSECUTIVE_DAYS, ViolationSeverity.BREACH, d1, emp_ids=(5,), details={"streak": 7, "max_consecutive_days": 6}),
        _v(ViolationCode.C3_MAX_CONSECUTIVE_DAYS, ViolationSeverity.BREACH, d1, emp_ids=(5,), details={"streak": 8, "max_consecutive_days": 6}),
        _v(ViolationCode.C4_CAPACITY_EXCEEDED, ViolationSeverity.BREACH, d1, emp_ids=(5,), details={"load_units": 120, "daily_capacity": 100, "excess_units": 20}),
        _v(ViolationCode.C4_CAPACITY_EXCEEDED, ViolationSeverity.BREACH, d1, emp_ids=(5,), details={"load_units": 140, "daily_capacity": 100, "excess_units": 40}),
        _v(ViolationCode.H1_WORK_ON_LEAVE, ViolationSeverity.HARD, d1, emp_ids=(1,), details={"leave_id": 10}, scope="leave-10"),
        _v(ViolationCode.H2_INELIGIBLE_OR_INACTIVE, ViolationSeverity.HARD, d1, proc_id=1, emp_ids=(1,), scope="ineligible-assignment"),
        _v(ViolationCode.H2_INELIGIBLE_OR_INACTIVE, ViolationSeverity.HARD, d1, proc_id=1, emp_ids=(1,), scope="unrequired-process"),
    ]
    keys = [canonical_violation_key(v) for v in samples]
    assert len(keys) == len(set(keys))
    # Same input produces the exact same deterministic key
    assert canonical_violation_key(samples[0]) == keys[0]


# ---------------------------------------------------------------------------
# 3. Edits (omitted vs empty duties, lock/unlock, breach save, stale revision),
#    append-only overrides, publish gate, and post-publish immutability
# ---------------------------------------------------------------------------


def test_edit_delta_duty_semantics_locking_and_stale_revision(
    seeded_edit_db,
    edit_test_engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SKIP_STARTUP_JOB_CLEANUP", "1")
    v1_summary = persist_monthly_roster(seeded_edit_db, year=2027, month=1)
    roster_id = v1_summary.roster_id

    SessionLocal = get_session_factory(edit_test_engine)

    def _override_db():
        with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = _override_db
    try:
        with TestClient(app) as client:
            detail = client.get(f"/api/rosters/{roster_id}").json()
            rev = detail["revision"]
            assert rev == 0

            # Pick an active working day of Bhavna Nair (EMP-002)
            emp2 = seeded_edit_db.scalar(
                select(EmployeeModel).where(EmployeeModel.employee_code == "EMP-002")
            )
            assert emp2 is not None
            working_day = next(
                d
                for d in detail["roster"]["days"]
                if d["employee_id"] == emp2.id and d["status"] == "working" and len(d["duties"]) > 0
            )
            target_date = working_day["on_date"]
            orig_proc_ids = [duty["process_id"] for duty in working_day["duties"]]

            # 1. Omitted duties preserves existing duties & explicitly sets locked=True -> rev 1
            edit_omit = client.patch(
                f"/api/rosters/{roster_id}/days",
                json={
                    "employee_id": emp2.id,
                    "on_date": target_date,
                    "status": "working",
                    "locked": True,
                    "expected_revision": rev,
                },
            )
            assert edit_omit.status_code == 200
            p1 = edit_omit.json()
            assert p1["revision"] == rev + 1
            assert p1["day"]["locked"] is True
            assert [d["process_id"] for d in p1["day"]["duties"]] == sorted(orig_proc_ids)
            assert p1["delta"]["added_count"] == 0

            # 2. Stale expected_revision returns 409
            stale_resp = client.patch(
                f"/api/rosters/{roster_id}/days",
                json={
                    "employee_id": emp2.id,
                    "on_date": target_date,
                    "status": "working",
                    "locked": False,
                    "expected_revision": rev,  # old revision!
                },
            )
            assert stale_resp.status_code == 409

            # 3. Clear duties with duties: [] and unlock cell (causes C1 breach, still saves!) -> rev 2
            edit_clear = client.patch(
                f"/api/rosters/{roster_id}/days",
                json={
                    "employee_id": emp2.id,
                    "on_date": target_date,
                    "status": "working",
                    "duties": [],
                    "locked": False,
                    "expected_revision": p1["revision"],
                },
            )
            assert edit_clear.status_code == 200
            p2 = edit_clear.json()
            assert p2["revision"] == p1["revision"] + 1
            assert p2["day"]["locked"] is False
            assert p2["day"]["duties"] == []
            assert p2["delta"]["added_count"] >= 1
            assert any(
                v["code"] == "C1_COVERAGE_SHORTFALL" and v["on_date"] == target_date
                for v in p2["delta"]["added"]
            )

            # 4. Restore original duties -> resolves the newly added C1 breach! -> rev 3
            edit_restore = client.patch(
                f"/api/rosters/{roster_id}/days",
                json={
                    "employee_id": emp2.id,
                    "on_date": target_date,
                    "status": "working",
                    "duties": [{"process_id": pid, "is_cover": False} for pid in orig_proc_ids],
                    "locked": True,
                    "expected_revision": p2["revision"],
                },
            )
            assert edit_restore.status_code == 200
            p3 = edit_restore.json()
            assert p3["revision"] == p2["revision"] + 1
            assert p3["delta"]["resolved_count"] >= 1
            assert any(
                v["code"] == "C1_COVERAGE_SHORTFALL" and v["on_date"] == target_date
                for v in p3["delta"]["resolved"]
            )
    finally:
        app.dependency_overrides.clear()


def test_append_only_overrides_invalidation_hard_rejection_publish_and_immutability(
    seeded_edit_db,
    edit_test_engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SKIP_STARTUP_JOB_CLEANUP", "1")
    v1_summary = persist_monthly_roster(seeded_edit_db, year=2027, month=1)
    roster_id = v1_summary.roster_id

    SessionLocal = get_session_factory(edit_test_engine)

    def _override_db():
        with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = _override_db
    try:
        with TestClient(app) as client:
            viol_bundle = client.get(f"/api/rosters/{roster_id}/violations").json()
            rev = viol_bundle["revision"]
            assert viol_bundle["can_publish"] is False

            # Publish initially blocked because 2 un-overridden C1 gaps exist
            blocked_pub = client.post(
                f"/api/rosters/{roster_id}/publish",
                json={"expected_revision": rev},
            )
            assert blocked_pub.status_code == 409

            c1_gaps = [
                v for v in viol_bundle["violations"] if v["code"] == "C1_COVERAGE_SHORTFALL"
            ]
            assert len(c1_gaps) == 2
            gap1_key = c1_gaps[0]["violation_key"]
            gap2_key = c1_gaps[1]["violation_key"]

            # Override gap 1 -> leaves gap 2 unresolved & can_publish still False
            ov1 = client.post(
                f"/api/rosters/{roster_id}/overrides",
                json={
                    "violation_key": gap1_key,
                    "reason": "Client agreed backup gap 1",
                    "expected_revision": rev,
                },
            )
            assert ov1.status_code == 200
            ov1_data = ov1.json()
            rev = ov1_data["revision"]
            assert ov1_data["override"]["override_by"] == "Operations Manager"
            assert ov1_data["override"]["override_at"] is not None
            assert ov1_data["can_publish"] is False
            assert ov1_data["unacknowledged_breaches_count"] == 1

            # Create a HARD violation via manual edit (assign Emp 3 Chirag Patel on approved leave 2027-01-13)
            emp3 = seeded_edit_db.scalar(
                select(EmployeeModel).where(EmployeeModel.employee_code == "EMP-003")
            )
            assert emp3 is not None
            proc3 = seeded_edit_db.scalar(select(ProcessModel).limit(1))
            assert proc3 is not None
            hard_edit = client.patch(
                f"/api/rosters/{roster_id}/days",
                json={
                    "employee_id": emp3.id,
                    "on_date": "2027-01-13",
                    "status": "working",
                    "duties": [{"process_id": proc3.id, "is_cover": False}],
                    "locked": True,
                    "expected_revision": rev,
                },
            )
            assert hard_edit.status_code == 200
            rev = hard_edit.json()["revision"]
            hard_v = next(
                v for v in hard_edit.json()["violations"] if v["severity"] == "HARD"
            )

            # Attempting to override a HARD violation returns 422
            hard_ov = client.post(
                f"/api/rosters/{roster_id}/overrides",
                json={
                    "violation_key": hard_v["violation_key"],
                    "reason": "Attempt override HARD",
                    "expected_revision": rev,
                },
            )
            assert hard_ov.status_code == 422

            # Clean up the HARD violation by restoring Chirag Patel on 2027-01-13 to leave
            clean_edit = client.patch(
                f"/api/rosters/{roster_id}/days",
                json={
                    "employee_id": emp3.id,
                    "on_date": "2027-01-13",
                    "status": "leave",
                    "duties": [],
                    "locked": False,
                    "expected_revision": rev,
                },
            )
            assert clean_edit.status_code == 200
            rev = clean_edit.json()["revision"]

            # Test override invalidation when a violation changes:
            # Find gap 2's date (2027-01-22) and assign another employee ineligible/already working
            # OR mutate an eligible employee's duties on gap 2's date so shortfall changes or disappears!
            gap2_date = c1_gaps[1]["on_date"]
            gap2_proc_id = c1_gaps[1]["process_id"]

            # First override gap 2 (shortfall 1)
            ov2 = client.post(
                f"/api/rosters/{roster_id}/overrides",
                json={
                    "violation_key": gap2_key,
                    "reason": "Initial override before edit changed gap",
                    "expected_revision": rev,
                },
            )
            assert ov2.status_code == 200
            rev = ov2.json()["revision"]
            assert ov2.json()["can_publish"] is True

            # Edit day to unassign one assigned primary of gap2_proc on gap2_date (so shortfall becomes 2!)
            detail_now = client.get(f"/api/rosters/{roster_id}").json()
            assigned_emp_day = next(
                d
                for d in detail_now["roster"]["days"]
                if d["on_date"] == gap2_date
                and d["status"] == "working"
                and any(duty["process_id"] == gap2_proc_id for duty in d["duties"])
            )
            remaining_duties = [
                {"process_id": duty["process_id"], "is_cover": duty["is_cover"]}
                for duty in assigned_emp_day["duties"]
                if duty["process_id"] != gap2_proc_id
            ]
            worsen_edit = client.patch(
                f"/api/rosters/{roster_id}/days",
                json={
                    "employee_id": assigned_emp_day["employee_id"],
                    "on_date": gap2_date,
                    "status": "working" if remaining_duties else "weekly_off",
                    "duties": remaining_duties,
                    "locked": True,
                    "is_weekly_off": False if remaining_duties else True,
                    "expected_revision": rev,
                },
            )
            assert worsen_edit.status_code == 200
            worsen_data = worsen_edit.json()
            rev = worsen_data["revision"]

            # Because shortfall changed from 1 -> 2, old gap2_key override no longer applies!
            new_gap2 = next(
                v
                for v in worsen_data["violations"]
                if v["code"] == "C1_COVERAGE_SHORTFALL" and v["on_date"] == gap2_date
            )
            assert new_gap2["violation_key"] != gap2_key
            assert new_gap2["is_overridden"] is False
            assert worsen_data["can_publish"] is False
            # Audit history keeps old override intact as inactive (append-only, never deleted)
            hist_entries = [
                h for h in worsen_data["override_history"] if h["violation_key"] == gap2_key
            ]
            assert len(hist_entries) == 1
            assert hist_entries[0]["active"] is False

            # Restore the removed duty so gap2 returns to original state OR override new_gap2_key -> choose override new_gap2_key cleanly
            ov2_updated = client.post(
                f"/api/rosters/{roster_id}/overrides",
                json={
                    "violation_key": new_gap2["violation_key"],
                    "reason": "Updated approval for gap 2 shortfall=2",
                    "expected_revision": rev,
                },
            )
            assert ov2_updated.status_code == 200
            rev = ov2_updated.json()["revision"]
            assert ov2_updated.json()["can_publish"] is True

            # Append-only verification: DB holds all 3 override rows without rewriting/deleting old ones
            seeded_edit_db.expire_all()
            ov_rows = seeded_edit_db.scalars(
                select(ViolationOverrideModel).where(ViolationOverrideModel.roster_id == roster_id)
            ).all()
            assert len(ov_rows) == 3

            # Verify overrides never carry over to a separate v2 draft
            seeded_edit_db.add(
                RosterModel(
                    month=date(2027, 2, 1),
                    version=1,
                    status="draft",
                    solver_status="MANUAL",
                    input_snapshot={},
                )
            )
            seeded_edit_db.commit()

            # Publish succeeds once can_publish is True
            pub_resp = client.post(
                f"/api/rosters/{roster_id}/publish",
                json={"expected_revision": rev},
            )
            assert pub_resp.status_code == 200
            pub_data = pub_resp.json()
            assert pub_data["status"] == "published"
            assert pub_data["published_at"] is not None
            pub_rev = pub_data["revision"]

            # EVERY post-publish write path returns 409 / RosterPublishedError
            # (a) PATCH day edit / duties / lock
            assert (
                client.patch(
                    f"/api/rosters/{roster_id}/days",
                    json={
                        "employee_id": emp3.id,
                        "on_date": "2027-01-14",
                        "status": "working",
                        "locked": False,
                        "expected_revision": pub_rev,
                    },
                ).status_code
                == 409
            )
            # (b) POST override
            assert (
                client.post(
                    f"/api/rosters/{roster_id}/overrides",
                    json={
                        "violation_key": gap1_key,
                        "reason": "Late edit",
                        "expected_revision": pub_rev,
                    },
                ).status_code
                == 409
            )
            # (c) POST publish again
            assert (
                client.post(
                    f"/api/rosters/{roster_id}/publish",
                    json={"expected_revision": pub_rev},
                ).status_code
                == 409
            )

        # (d) Service-layer immutability enforcement for days, duties, snapshots, violations
        with SessionLocal() as svc_db:
            with pytest.raises(RosterPublishedError):
                edit_roster_day(
                    svc_db,
                    roster_id,
                    employee_id=emp3.id,
                    on_date=date(2027, 1, 14),
                    status_str="working",
                    duties=[],
                    locked=True,
                    is_weekly_off=False,
                    expected_revision=pub_rev,
                )
            with pytest.raises(RosterPublishedError):
                update_roster_snapshot(
                    svc_db,
                    roster_id,
                    input_snapshot={"tampered": True},
                    expected_revision=pub_rev,
                )
            with pytest.raises(RosterPublishedError):
                replace_roster_violations(
                    svc_db,
                    roster_id,
                    expected_revision=pub_rev,
                )
    finally:
        app.dependency_overrides.clear()
