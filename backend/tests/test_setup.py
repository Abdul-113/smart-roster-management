"""Tests for /api/setup CRUD, relationship & pod-lead validation, coverage-rule overlap/precedence, and snapshot preservation."""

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

from app.config import get_test_database_url  # noqa: E402
from app.db import create_app_engine, get_db, get_session_factory  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    AssignmentModel,
    HolidayModel,
    RosterModel,
)
from app.seed import reset_database_data, seed_database  # noqa: E402
from scripts.persist_january_roster import persist_monthly_roster  # noqa: E402


def _alembic_config() -> Config:
    cfg = Config(str(ROOT_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT_DIR / "backend" / "alembic"))
    cfg.set_main_option("prepend_sys_path", str(ROOT_DIR / "backend"))
    cfg.set_main_option("sqlalchemy.url", get_test_database_url())
    return cfg


@pytest.fixture(scope="module")
def setup_test_engine():
    test_url = get_test_database_url()
    command.upgrade(_alembic_config(), "head")
    engine = create_app_engine(test_url)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture()
def seeded_setup_db(setup_test_engine):
    SessionLocal = get_session_factory(setup_test_engine)
    with SessionLocal() as session:
        reset_database_data(session)
        seed_database(session)
        yield session
        session.rollback()


def test_setup_crud_relationships_pod_lead_and_snapshot_preservation(
    seeded_setup_db,
    setup_test_engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SKIP_STARTUP_JOB_CLEANUP", "1")
    v1_summary = persist_monthly_roster(seeded_setup_db, year=2027, month=1)
    v1_row = seeded_setup_db.get(RosterModel, v1_summary.roster_id)
    assert v1_row is not None
    v1_snapshot_before = dict(v1_row.input_snapshot)

    SessionLocal = get_session_factory(setup_test_engine)

    def _override_db():
        with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = _override_db
    try:
        with TestClient(app) as client:
            # 1. Invalid FK relationships rejected cleanly
            bad_emp = client.post(
                "/api/setup/employees",
                json={"name": "Invalid Pod Emp", "pod_id": 999999},
            )
            assert bad_emp.status_code == 422

            bad_proc = client.post(
                "/api/setup/processes",
                json={
                    "brand_id": 999999,
                    "shift_id": 1,
                    "type": "CS",
                    "operating_weekdays": [0, 1, 2],
                },
            )
            assert bad_proc.status_code == 422

            bad_assign = client.post(
                "/api/setup/assignments",
                json={"employee_id": 999999, "process_id": 999999, "role": "primary"},
            )
            assert bad_assign.status_code == 422

            # 2. Pods CRUD + pod-lead membership constraint
            pods_list = client.get("/api/setup/pods").json()["pods"]
            assert len(pods_list) == 4
            emps_list = client.get("/api/setup/employees").json()["employees"]
            shifts_list = client.get("/api/setup/shifts").json()["shifts"]
            assert len(shifts_list) >= 1
            shift_id = shifts_list[0]["id"]

            new_pod = client.post(
                "/api/setup/pods",
                json={"name": "Pod Omega", "lead_employee_id": None, "active": True},
            )
            assert new_pod.status_code == 201
            omega = new_pod.json()["item"]

            # Assigning an employee from another pod as Pod Omega's lead must fail with 422
            outsider_emp = emps_list[0]
            bad_lead = client.put(
                f"/api/setup/pods/{omega['id']}",
                json={
                    "name": "Pod Omega",
                    "lead_employee_id": outsider_emp["id"],
                    "active": True,
                },
            )
            assert bad_lead.status_code == 422

            # Create an employee in Pod Omega, then promote them to Pod Lead
            new_emp_resp = client.post(
                "/api/setup/employees",
                json={
                    "name": "Zoya Siddiqui",
                    "pod_id": omega["id"],
                    "daily_capacity": 100,
                    "weekly_offs": 1,
                    "max_consecutive_days": 6,
                    "joined_on": "2027-01-05",
                    "left_on": None,
                    "active": True,
                },
            )
            assert new_emp_resp.status_code == 201
            zoya = new_emp_resp.json()["item"]

            set_lead_ok = client.put(
                f"/api/setup/pods/{omega['id']}",
                json={
                    "name": "Pod Omega",
                    "lead_employee_id": zoya["id"],
                    "employee_ids": [zoya["id"]],
                    "active": True,
                },
            )
            assert set_lead_ok.status_code == 200
            assert set_lead_ok.json()["item"]["lead_employee_id"] == zoya["id"]
            assert set_lead_ok.json()["item"]["employee_count"] == 1

            # Moving or deactivating Pod Omega's lead without reassigning lead must fail (409)
            move_lead_fail = client.put(
                f"/api/setup/employees/{zoya['id']}",
                json={
                    "name": "Zoya Siddiqui",
                    "employee_code": zoya["employee_code"],
                    "pod_id": pods_list[0]["id"],
                    "daily_capacity": 100,
                    "weekly_offs": 1,
                    "max_consecutive_days": 6,
                    "joined_on": "2027-01-05",
                    "left_on": None,
                    "active": True,
                },
            )
            assert move_lead_fail.status_code == 409

            deact_lead_fail = client.put(
                f"/api/setup/employees/{zoya['id']}",
                json={
                    "name": "Zoya Siddiqui",
                    "employee_code": zoya["employee_code"],
                    "pod_id": omega["id"],
                    "daily_capacity": 100,
                    "weekly_offs": 1,
                    "max_consecutive_days": 6,
                    "joined_on": "2027-01-05",
                    "left_on": None,
                    "active": False,
                },
            )
            assert deact_lead_fail.status_code == 409

            # Clear Pod Omega's lead, then update employee dates & bounds validation
            assert (
                client.put(
                    f"/api/setup/pods/{omega['id']}",
                    json={"name": "Pod Omega", "lead_employee_id": None, "active": True},
                ).status_code
                == 200
            )
            bad_emp_dates = client.put(
                f"/api/setup/employees/{zoya['id']}",
                json={
                    "name": "Zoya Siddiqui",
                    "employee_code": zoya["employee_code"],
                    "pod_id": omega["id"],
                    "daily_capacity": 100,
                    "weekly_offs": 1,
                    "max_consecutive_days": 6,
                    "joined_on": "2027-01-20",
                    "left_on": "2027-01-10",
                    "active": True,
                },
            )
            assert bad_emp_dates.status_code == 422

            # 3. Brands CRUD + roster usage delete protection + deactivation
            brands_list = client.get("/api/setup/brands").json()["brands"]
            velora = next(b for b in brands_list if b["name"] == "Velora Skin")
            assert velora["referenced_by_rosters"] is True
            assert len(velora["processes"]) >= 1
            assert len(velora["assigned_employees"]) >= 1

            # Deleting brand referenced by persisted roster must return 409
            assert client.delete(f"/api/setup/brands/{velora['id']}").status_code == 409

            # Deactivating a historical brand succeeds while preserving snapshot
            assert (
                client.put(
                    f"/api/setup/brands/{velora['id']}",
                    json={"name": "Velora Skin", "active": False},
                ).status_code
                == 200
            )

            # Unused brand can be created and deleted cleanly
            temp_brand = client.post(
                "/api/setup/brands", json={"name": "Temp Setup Brand", "active": True}
            )
            assert temp_brand.status_code == 201
            temp_brand_id = temp_brand.json()["item"]["id"]
            assert client.delete(f"/api/setup/brands/{temp_brand_id}").status_code == 204

            # Create a custom brand + custom process type ("Escalations") without code changes
            custom_brand = client.post(
                "/api/setup/brands", json={"name": "Astra Wellness", "active": True}
            ).json()["item"]
            custom_proc = client.post(
                "/api/setup/processes",
                json={
                    "brand_id": custom_brand["id"],
                    "shift_id": shift_id,
                    "type": "Escalations",
                    "operating_weekdays": [0, 1, 2, 3, 4],
                    "closed_on_holidays": True,
                    "load_units": 40,
                    "active": True,
                },
            )
            assert custom_proc.status_code == 201
            proc_item = custom_proc.json()["item"]
            assert proc_item["type"] == "Escalations"

            # Edit process load & weekdays
            upd_proc = client.put(
                f"/api/setup/processes/{proc_item['id']}",
                json={
                    "brand_id": custom_brand["id"],
                    "shift_id": shift_id,
                    "type": "Escalations",
                    "operating_weekdays": [0, 1, 2, 3, 4, 5],
                    "closed_on_holidays": False,
                    "load_units": 35,
                    "active": True,
                },
            )
            assert upd_proc.status_code == 200
            assert upd_proc.json()["item"]["load_units"] == 35

            # 4. Assignments CRUD, effective dates, and deactivation preserving history
            bad_assign_dates = client.post(
                "/api/setup/assignments",
                json={
                    "employee_id": zoya["id"],
                    "process_id": proc_item["id"],
                    "role": "primary",
                    "priority": 1,
                    "effective_from": "2027-02-10",
                    "effective_to": "2027-02-01",
                },
            )
            assert bad_assign_dates.status_code == 422

            ok_assign = client.post(
                "/api/setup/assignments",
                json={
                    "employee_id": zoya["id"],
                    "process_id": proc_item["id"],
                    "role": "primary",
                    "priority": 1,
                    "effective_from": "2027-01-10",
                    "effective_to": "2027-01-31",
                    "active": True,
                },
            )
            assert ok_assign.status_code == 201
            assign_id = ok_assign.json()["item"]["id"]

            # Deactivate preserves row in DB with active=False
            deact_assign = client.post(f"/api/setup/assignments/{assign_id}/deactivate")
            assert deact_assign.status_code == 200
            assert deact_assign.json()["item"]["active"] is False
            seeded_setup_db.expire_all()
            assert seeded_setup_db.get(AssignmentModel, assign_id) is not None

            # 5. Coverage rules: precedence + overlap rejection
            r_def = client.post(
                "/api/setup/coverage-rules",
                json={
                    "process_id": proc_item["id"],
                    "rule_type": "default",
                    "min_staff": 1,
                    "effective_from": "2027-01-01",
                    "effective_to": "2027-01-31",
                    "active": True,
                },
            )
            assert r_def.status_code == 201

            # Overlapping default rule rejected (409)
            r_def_overlap = client.post(
                "/api/setup/coverage-rules",
                json={
                    "process_id": proc_item["id"],
                    "rule_type": "default",
                    "min_staff": 2,
                    "effective_from": "2027-01-15",
                    "effective_to": "2027-02-15",
                    "active": True,
                },
            )
            assert r_def_overlap.status_code == 409

            # Non-overlapping future default rule allowed
            r_def_next = client.post(
                "/api/setup/coverage-rules",
                json={
                    "process_id": proc_item["id"],
                    "rule_type": "default",
                    "min_staff": 2,
                    "effective_from": "2027-02-01",
                    "effective_to": "2027-02-28",
                    "active": True,
                },
            )
            assert r_def_next.status_code == 201

            # Weekday rule (Mon=0 -> 2 staff) and specific-date rule (Mon 2027-01-18 -> 4 staff)
            assert (
                client.post(
                    "/api/setup/coverage-rules",
                    json={
                        "process_id": proc_item["id"],
                        "rule_type": "weekday",
                        "weekday": 0,
                        "min_staff": 2,
                        "active": True,
                    },
                ).status_code
                == 201
            )
            assert (
                client.post(
                    "/api/setup/coverage-rules",
                    json={
                        "process_id": proc_item["id"],
                        "rule_type": "date",
                        "on_date": "2027-01-18",
                        "min_staff": 4,
                        "active": True,
                    },
                ).status_code
                == 201
            )

            # Duplicate specific-date rule rejected (409)
            assert (
                client.post(
                    "/api/setup/coverage-rules",
                    json={
                        "process_id": proc_item["id"],
                        "rule_type": "date",
                        "on_date": "2027-01-18",
                        "min_staff": 3,
                        "active": True,
                    },
                ).status_code
                == 409
            )

            # Precedence verification: date (4) > weekday (2) > default (1)
            res_tue = client.get(
                "/api/setup/coverage-rules/resolve",
                params={"process_id": proc_item["id"], "on_date": "2027-01-19"},
            )
            assert res_tue.status_code == 200 and res_tue.json()["min_staff"] == 1

            res_other_mon = client.get(
                "/api/setup/coverage-rules/resolve",
                params={"process_id": proc_item["id"], "on_date": "2027-01-11"},
            )
            assert res_other_mon.status_code == 200 and res_other_mon.json()["min_staff"] == 2

            res_spec_mon = client.get(
                "/api/setup/coverage-rules/resolve",
                params={"process_id": proc_item["id"], "on_date": "2027-01-18"},
            )
            assert res_spec_mon.status_code == 200 and res_spec_mon.json()["min_staff"] == 4

            # 6. Holidays CRUD + historical snapshot preservation
            hol_add = client.post(
                "/api/setup/holidays",
                json={"on_date": "2027-03-29", "name": "Holi Festival"},
            )
            assert hol_add.status_code == 201
            hol_id = hol_add.json()["item"]["id"]

            # Duplicate date rejected
            assert (
                client.post(
                    "/api/setup/holidays",
                    json={"on_date": "2027-03-29", "name": "Dup Holi"},
                ).status_code
                == 409
            )

            hol_edit = client.put(
                f"/api/setup/holidays/{hol_id}",
                json={"on_date": "2027-03-30", "name": "Holi Observance"},
            )
            assert hol_edit.status_code == 200
            assert hol_edit.json()["item"]["name"] == "Holi Observance"

            # Deleting Republic Day (2027-01-26) from live holidays leaves historical Jan v1 snapshot intact!
            rep_day = seeded_setup_db.scalar(
                select(HolidayModel).where(HolidayModel.on_date == date(2027, 1, 26))
            )
            assert rep_day is not None
            assert client.delete(f"/api/setup/holidays/{rep_day.id}").status_code == 204

            # Verify historical January v1 roster snapshot and recomputed validation are 100% preserved
            seeded_setup_db.expire_all()
            v1_after = seeded_setup_db.get(RosterModel, v1_summary.roster_id)
            assert v1_after is not None
            assert v1_after.input_snapshot == v1_snapshot_before

            hist_detail = client.get(f"/api/rosters/{v1_summary.roster_id}")
            assert hist_detail.status_code == 200
            assert len(hist_detail.json()["master_data"]["brands"]) == 25
            assert len(hist_detail.json()["master_data"]["holidays"]) >= 1
            assert len(hist_detail.json()["roster"]["coverage_gaps"]) == 2
    finally:
        app.dependency_overrides.clear()
