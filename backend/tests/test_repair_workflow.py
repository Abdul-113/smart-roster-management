"""Tests for transactional leave approval, comp-off credits, persistent repair jobs, and repair diffs."""

from __future__ import annotations

import sys
import time
from datetime import date, datetime, timedelta, timezone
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
from app.jobs import ActiveGenerationJobConflictError, create_generation_job, create_repair_job  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    BrandModel,
    CompOffCreditModel,
    EmployeeModel,
    LeaveRequestModel,
    ProcessModel,
    RosterDayModel,
    RosterModel,
    ViolationModel,
)
from app.repository import load_roster_input_from_db, save_roster_version  # noqa: E402
from app.seed import reset_database_data, seed_database  # noqa: E402
from app.snapshots import roster_input_from_snapshot, roster_input_to_snapshot  # noqa: E402
from roster_core.models import Duty, RosterDay, RosterDayStatus, RosterPlan  # noqa: E402
from roster_core.rules import compute_compoff_expiry  # noqa: E402
from roster_core.validator import validate_roster  # noqa: E402
from scripts.persist_january_roster import persist_monthly_roster  # noqa: E402


def _alembic_config() -> Config:
    cfg = Config(str(ROOT_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT_DIR / "backend" / "alembic"))
    cfg.set_main_option("prepend_sys_path", str(ROOT_DIR / "backend"))
    cfg.set_main_option("sqlalchemy.url", get_test_database_url())
    return cfg


@pytest.fixture(scope="module")
def repair_test_engine():
    test_url = get_test_database_url()
    command.upgrade(_alembic_config(), "head")
    engine = create_app_engine(test_url)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture()
def seeded_repair_db(repair_test_engine):
    SessionLocal = get_session_factory(repair_test_engine)
    with SessionLocal() as session:
        reset_database_data(session)
        seed_database(session)
        yield session
        session.rollback()


def test_leave_request_approval_overlap_and_compoff_rules(
    seeded_repair_db,
    repair_test_engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SKIP_STARTUP_JOB_CLEANUP", "1")
    SessionLocal = get_session_factory(repair_test_engine)

    emp = seeded_repair_db.scalar(
        select(EmployeeModel).where(EmployeeModel.employee_code == "EMP-002")
    )
    assert emp is not None

    # Seed comp-off credits for EMP-002:
    # - 1 expired before 2027-01-20
    # - 1 unapproved (pending) valid by date
    # - 2 approved, unexpired credits
    c_expired = CompOffCreditModel(
        employee_id=emp.id,
        earned_on=date(2026, 11, 1),
        expires_on=compute_compoff_expiry(date(2026, 11, 1), 60),  # 2026-12-31
        status="approved",
        approved_by=1,
    )
    c_pending = CompOffCreditModel(
        employee_id=emp.id,
        earned_on=date(2026, 12, 20),
        expires_on=compute_compoff_expiry(date(2026, 12, 20), 60),
        status="pending",
    )
    c_valid_1 = CompOffCreditModel(
        employee_id=emp.id,
        earned_on=date(2026, 12, 15),
        expires_on=compute_compoff_expiry(date(2026, 12, 15), 60),  # 2027-02-13
        status="approved",
        approved_by=1,
    )
    c_valid_2 = CompOffCreditModel(
        employee_id=emp.id,
        earned_on=date(2026, 12, 18),
        expires_on=compute_compoff_expiry(date(2026, 12, 18), 60),  # 2027-02-16
        status="approved",
        approved_by=1,
    )
    seeded_repair_db.add_all([c_expired, c_pending, c_valid_1, c_valid_2])
    seeded_repair_db.commit()

    def _override_db():
        with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = _override_db
    try:
        with TestClient(app) as client:
            # 1. Reversed dates rejected cleanly.
            bad_dates = client.post(
                "/api/leave-requests",
                json={
                    "employee_id": emp.id,
                    "starts_on": "2027-01-22",
                    "ends_on": "2027-01-20",
                    "type": "planned",
                },
            )
            assert bad_dates.status_code == 422

            # 2. COMP_OFF requiring 3 credits when only 2 valid approved credits exist is rejected;
            #    neither valid credit may be partially consumed.
            too_many = client.post(
                "/api/leave-requests",
                json={
                    "employee_id": emp.id,
                    "starts_on": "2027-01-20",
                    "ends_on": "2027-01-22",
                    "type": "comp_off",
                },
            )
            assert too_many.status_code == 409
            seeded_repair_db.expire_all()
            assert seeded_repair_db.get(CompOffCreditModel, c_valid_1.id).used_leave_id is None
            assert seeded_repair_db.get(CompOffCreditModel, c_valid_2.id).used_leave_id is None

            # 3. COMP_OFF for 2 days consumes both valid credits atomically & sets approved_at.
            ok_compoff = client.post(
                "/api/leave-requests",
                json={
                    "employee_id": emp.id,
                    "starts_on": "2027-01-20",
                    "ends_on": "2027-01-21",
                    "type": "comp_off",
                },
            )
            assert ok_compoff.status_code == 201
            comp_payload = ok_compoff.json()
            assert comp_payload["status"] == "approved"
            assert comp_payload["approved_at"] is not None
            assert set(comp_payload["consumed_credit_ids"]) == {c_valid_1.id, c_valid_2.id}

            seeded_repair_db.expire_all()
            assert (
                seeded_repair_db.get(CompOffCreditModel, c_valid_1.id).used_leave_id
                == comp_payload["id"]
            )
            assert (
                seeded_repair_db.get(CompOffCreditModel, c_valid_2.id).used_leave_id
                == comp_payload["id"]
            )

            # 4. Overlapping leave request for the same employee is rejected with 409.
            overlap = client.post(
                "/api/leave-requests",
                json={
                    "employee_id": emp.id,
                    "starts_on": "2027-01-21",
                    "ends_on": "2027-01-23",
                    "type": "unplanned",
                },
            )
            assert overlap.status_code == 409

            # 5. Another COMP_OFF leave on non-overlapping dates fails because credits were consumed.
            dup_credit = client.post(
                "/api/leave-requests",
                json={
                    "employee_id": emp.id,
                    "starts_on": "2027-01-28",
                    "ends_on": "2027-01-28",
                    "type": "comp_off",
                },
            )
            assert dup_credit.status_code == 409
    finally:
        app.dependency_overrides.clear()


def test_repair_workflow_preserves_published_parent_and_creates_child(
    seeded_repair_db,
    repair_test_engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SKIP_STARTUP_JOB_CLEANUP", "1")
    v1_summary = persist_monthly_roster(seeded_repair_db, year=2027, month=1)
    v1_row = seeded_repair_db.get(RosterModel, v1_summary.roster_id)
    assert v1_row is not None
    v1_row.status = "published"
    seeded_repair_db.commit()

    v1_snapshot_before = dict(v1_row.input_snapshot)
    v1_violations_before = len(
        seeded_repair_db.scalars(
            select(ViolationModel).where(ViolationModel.roster_id == v1_row.id)
        ).all()
    )

    # Single-primary employee EMP-002 (Bhavna Nair, Brand 2)
    emp2 = seeded_repair_db.scalar(
        select(EmployeeModel).where(EmployeeModel.employee_code == "EMP-002")
    )
    assert emp2 is not None

    # Also test atomic single-active job lock shared between generate & repair
    SessionLocal = get_session_factory(repair_test_engine)

    def _override_db():
        with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = _override_db
    try:
        with TestClient(app) as client:
            # Approve unplanned leave for Bhavna Nair on Tue 2027-01-20
            leave_resp = client.post(
                "/api/leave-requests",
                json={
                    "employee_id": emp2.id,
                    "starts_on": "2027-01-20",
                    "ends_on": "2027-01-20",
                    "type": "unplanned",
                },
            )
            assert leave_resp.status_code == 201
            leave_data = leave_resp.json()
            assert leave_data["status"] == "approved"
            assert leave_data["approved_at"] is not None

            # Verify atomic job lock prevents starting repair when a generate job is active
            with SessionLocal() as s_lock:
                blocking_job = create_generation_job(s_lock, 2027, 1)
            conflict_repair = client.post(
                f"/api/rosters/{v1_row.id}/repair",
                json={"leave_request_id": leave_data["id"]},
            )
            assert conflict_repair.status_code == 409

            with SessionLocal() as s_clear:
                j = s_clear.get(type(blocking_job), blocking_job.id)
                j.status = "FAILED"
                j.stage = "failed"
                s_clear.commit()

            # Now mutate live master data AFTER v1 to confirm repair still uses v1's snapshot
            brand_to_mutate = seeded_repair_db.scalar(
                select(BrandModel).where(BrandModel.name != "Velora Skin").limit(1)
            )
            assert brand_to_mutate is not None
            brand_to_mutate.active = False
            seeded_repair_db.commit()

            # Trigger real persisted repair job from published v1
            repair_resp = client.post(
                f"/api/rosters/{v1_row.id}/repair",
                json={"leave_request_id": leave_data["id"]},
            )
            assert repair_resp.status_code == 202
            job_data = repair_resp.json()
            assert job_data["job_type"] == "repair"
            assert job_data["source_roster_id"] == v1_row.id
            assert job_data["leave_request_id"] == leave_data["id"]

            deadline = time.monotonic() + 45.0
            final_job = job_data
            while time.monotonic() < deadline:
                poll = client.get(f"/api/jobs/{job_data['id']}")
                assert poll.status_code == 200
                final_job = poll.json()
                if final_job["status"] in ("COMPLETED", "FAILED"):
                    break
                time.sleep(0.5)

            assert final_job["status"] == "COMPLETED"
            assert final_job["stage"] == "completed"
            child_id = final_job["result_roster_id"]
            assert child_id is not None and child_id != v1_row.id

            # Verify parent remains published, immutable, with identical snapshot & violations
            seeded_repair_db.expire_all()
            v1_after = seeded_repair_db.get(RosterModel, v1_row.id)
            child_after = seeded_repair_db.get(RosterModel, child_id)
            assert v1_after is not None
            assert v1_after.status == "published"
            assert v1_after.input_snapshot == v1_snapshot_before
            v1_violations_after = len(
                seeded_repair_db.scalars(
                    select(ViolationModel).where(ViolationModel.roster_id == v1_row.id)
                ).all()
            )
            assert v1_violations_after == v1_violations_before

            assert child_after is not None
            assert child_after.status == "draft"
            assert child_after.parent_id == v1_row.id
            assert child_after.version == 2
            child_snap = roster_input_from_snapshot(child_after.input_snapshot)
            assert any(lr.id == leave_data["id"] for lr in child_snap.leave_requests)
            # Child preserved all 25 brands from v1's snapshot despite live brand deactivation
            assert all(b.active for b in child_snap.brands)

            # Inspect /repair-diff response
            diff_resp = client.get(f"/api/rosters/{child_id}/repair-diff")
            assert diff_resp.status_code == 200
            diff = diff_resp.json()
            assert diff["source_roster"]["id"] == v1_row.id
            assert diff["repaired_roster"]["id"] == child_id
            assert diff["repaired_roster"]["parent_id"] == v1_row.id
            assert diff["leave_request"]["id"] == leave_data["id"]
            assert diff["effective_from"] == "2027-01-20"

            # Emp 2's cell on 2027-01-20 must appear in changed_cells transitioning to leave
            emp2_changes = [
                c
                for c in diff["changed_cells"]
                if c["employee_id"] == emp2.id and c["on_date"] == "2027-01-20"
            ]
            assert len(emp2_changes) == 1
            assert emp2_changes[0]["after"]["status"] == "leave"
            # All dates before effective_from (2027-01-20) must remain unchanged
            assert all(c["on_date"] >= "2027-01-20" for c in diff["changed_cells"])
    finally:
        app.dependency_overrides.clear()


def test_repair_diff_accuracy_for_changed_created_resolved_and_unchanged_gaps(
    seeded_repair_db,
    repair_test_engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Directly verify /repair-diff reports changed cells plus created, resolved, and unchanged gaps."""
    monkeypatch.setenv("SKIP_STARTUP_JOB_CLEANUP", "1")
    ri = load_roster_input_from_db(seeded_repair_db, 2027, 1)

    emp_by_id = {e.id: e for e in ri.employees}
    # Build two valid minimal deterministic plans differing deliberately on two process-days:
    # - Unchanged gap: Process 1 on 2027-01-05 (absent in both parent and child)
    # - Resolved gap: Process 2 on 2027-01-06 (absent in parent, covered by primary in child)
    # - Created gap: Process 3 on 2027-01-07 (covered in parent, moved to leave in child)
    proc_by_id = {p.id: p for p in ri.processes}
    # Find each process's primary employee from snapshot assignments
    primary_for_proc = {}
    for a in ri.assignments:
        if a.role.value == "primary" and a.process_id not in primary_for_proc:
            primary_for_proc[a.process_id] = a.employee_id

    p1, p2, p3 = ri.processes[0].id, ri.processes[1].id, ri.processes[2].id
    e1, e2, e3 = primary_for_proc[p1], primary_for_proc[p2], primary_for_proc[p3]
    d_unchanged = date(2027, 1, 5)  # Tue
    d_resolved = date(2027, 1, 6)   # Wed
    d_created = date(2027, 1, 7)    # Thu

    def _base_days(drop_p1: bool, drop_p2: bool, drop_p3: bool) -> dict[tuple[int, date], RosterDay]:
        days: dict[tuple[int, date], RosterDay] = {}
        from roster_core.rules import month_dates

        for emp in ri.employees:
            for d in month_dates(ri.month_start, ri.month_end):
                is_wo = d.weekday() == 6
                if is_wo:
                    days[(emp.id, d)] = RosterDay(emp.id, d, RosterDayStatus.WEEKLY_OFF, (), True, False)
                    continue
                if emp.id == e1 and d == d_unchanged and drop_p1:
                    days[(emp.id, d)] = RosterDay(emp.id, d, RosterDayStatus.LEAVE, (), False, False)
                    continue
                if emp.id == e2 and d == d_resolved and drop_p2:
                    days[(emp.id, d)] = RosterDay(emp.id, d, RosterDayStatus.LEAVE, (), False, False)
                    continue
                if emp.id == e3 and d == d_created and drop_p3:
                    days[(emp.id, d)] = RosterDay(emp.id, d, RosterDayStatus.LEAVE, (), False, False)
                    continue
                # Assign emp's first primary process on working days for clean deterministic test
                my_procs = tuple(
                    Duty(process_id=a.process_id, is_cover=False, locked=False)
                    for a in ri.assignments
                    if a.employee_id == emp.id and a.role.value == "primary"
                )[:1]
                if my_procs:
                    days[(emp.id, d)] = RosterDay(emp.id, d, RosterDayStatus.WORKING, my_procs, False, False)
                else:
                    days[(emp.id, d)] = RosterDay(emp.id, d, RosterDayStatus.WEEKLY_OFF, (), True, False)
        return days

    parent_plan = RosterPlan(ri.month_start, ri.month_end, _base_days(True, True, False), ri.prior_days)
    child_plan = RosterPlan(ri.month_start, ri.month_end, _base_days(True, False, True), ri.prior_days)

    parent_val = validate_roster(ri, parent_plan)
    child_val = validate_roster(ri, child_plan)

    parent_row = save_roster_version(
        seeded_repair_db,
        parent_plan,
        parent_val,
        version=1,
        status="published",
        solver_status="PARTIAL_WITH_GAPS",
        input_snapshot=roster_input_to_snapshot(ri),
    )
    child_snap = roster_input_to_snapshot(ri)
    child_snap["metadata"] = {"effective_from": d_resolved.isoformat()}
    child_row = save_roster_version(
        seeded_repair_db,
        child_plan,
        child_val,
        version=2,
        status="draft",
        solver_status="PARTIAL_WITH_GAPS",
        parent_id=parent_row.id,
        input_snapshot=child_snap,
    )
    seeded_repair_db.commit()

    SessionLocal = get_session_factory(repair_test_engine)

    def _override_db():
        with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = _override_db
    try:
        with TestClient(app) as client:
            resp = client.get(f"/api/rosters/{child_row.id}/repair-diff")
            assert resp.status_code == 200
            diff = resp.json()

            changed_keys = {(c["employee_id"], c["on_date"]) for c in diff["changed_cells"]}
            assert changed_keys == {(e2, d_resolved.isoformat()), (e3, d_created.isoformat())}

            created_keys = {(g["process_id"], g["on_date"]) for g in diff["gaps_created"]}
            resolved_keys = {(g["process_id"], g["on_date"]) for g in diff["gaps_resolved"]}
            unchanged_keys = {(g["process_id"], g["on_date"]) for g in diff["gaps_unchanged"]}

            assert (p3, d_created.isoformat()) in created_keys
            assert (p2, d_resolved.isoformat()) in resolved_keys
            assert (p1, d_unchanged.isoformat()) in unchanged_keys
    finally:
        app.dependency_overrides.clear()
