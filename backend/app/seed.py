"""Idempotent database seed script reusing the M3 sample-data builder."""

from __future__ import annotations

import argparse
import os
import sys
from datetime import date
from pathlib import Path

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, selectinload

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_database_url, load_root_env, validate_reset_target_url  # noqa: E402
from app.db import create_app_engine, get_session_factory  # noqa: E402
from app.models import (  # noqa: E402
    AssignmentModel,
    BrandModel,
    CompOffCreditModel,
    CoverageRuleModel,
    DutyModel,
    EmployeeModel,
    GenerationJobModel,
    HolidayModel,
    LeaveRequestModel,
    PodModel,
    ProcessModel,
    RosterDayModel,
    RosterModel,
    ShiftModel,
    ViolationModel,
    ViolationOverrideModel,
    WeekOffPreferenceModel,
)
from app.repository import get_table_row_counts  # noqa: E402
from roster_core.sample_data import build_sample_dataset  # noqa: E402

ALL_MODELS = (
    PodModel,
    EmployeeModel,
    BrandModel,
    ShiftModel,
    ProcessModel,
    CoverageRuleModel,
    AssignmentModel,
    HolidayModel,
    LeaveRequestModel,
    CompOffCreditModel,
    WeekOffPreferenceModel,
    RosterModel,
    RosterDayModel,
    DutyModel,
    ViolationModel,
)


def _employee_code(emp_id: int) -> str:
    return f"EMP-{emp_id:03d}"


def _weekdays_str(weekdays: frozenset[int]) -> str:
    return ",".join(str(wd) for wd in sorted(weekdays))


def seed_database(db: Session) -> dict[str, int]:
    """Idempotently seed Neon/PostgreSQL from M3's build_sample_dataset(2027, 1)."""
    dataset = build_sample_dataset(2027, 1, include_deliberate_conflicts=True)
    ri = dataset.roster_input

    # 1. Shifts (natural key: name)
    existing_shifts = {s.name: s for s in db.scalars(select(ShiftModel)).all()}
    shift_rows: dict[int, ShiftModel] = {}
    for s in ri.shifts:
        row = existing_shifts.get(s.name)
        if row is None:
            row = ShiftModel(name=s.name, starts_at=s.starts_at, ends_at=s.ends_at, active=s.active)
            db.add(row)
        else:
            row.starts_at = s.starts_at
            row.ends_at = s.ends_at
            row.active = s.active
        shift_rows[s.id] = row

    # 2. Pods (natural key: name)
    existing_pods = {p.name: p for p in db.scalars(select(PodModel)).all()}
    pod_rows: dict[int, PodModel] = {}
    for p in ri.pods:
        row = existing_pods.get(p.name)
        if row is None:
            row = PodModel(name=p.name, lead_employee_id=None, active=p.active)
            db.add(row)
        else:
            row.active = p.active
        pod_rows[p.id] = row

    # 4. Brands (natural key: name) - independent of pods/employees
    existing_brands = {b.name: b for b in db.scalars(select(BrandModel)).all()}
    brand_rows: dict[int, BrandModel] = {}
    for b in ri.brands:
        row = existing_brands.get(b.name)
        if row is None:
            row = BrandModel(name=b.name, active=b.active)
            db.add(row)
        else:
            row.active = b.active
        brand_rows[b.id] = row

    # 8. Holidays (natural key: on_date)
    existing_holidays = {h.on_date: h for h in db.scalars(select(HolidayModel)).all()}
    for h in ri.holidays:
        row = existing_holidays.get(h.on_date)
        if row is None:
            db.add(HolidayModel(on_date=h.on_date, name=h.name))
        else:
            row.name = h.name

    db.flush()

    # 3. Employees (natural key: employee_code)
    existing_emps = {e.employee_code: e for e in db.scalars(select(EmployeeModel)).all()}
    emp_rows: dict[int, EmployeeModel] = {}
    for e in ri.employees:
        code = _employee_code(e.id)
        row = existing_emps.get(code)
        db_pod_id = pod_rows[e.pod_id].id
        if row is None:
            row = EmployeeModel(
                employee_code=code,
                pod_id=db_pod_id,
                name=e.name,
                daily_capacity=e.daily_capacity,
                weekly_offs=e.weekly_offs,
                max_consecutive_days=e.max_consecutive_days,
                joined_on=e.joined_on,
                left_on=e.left_on,
                active=e.active,
            )
            db.add(row)
        else:
            row.pod_id = db_pod_id
            row.name = e.name
            row.daily_capacity = e.daily_capacity
            row.weekly_offs = e.weekly_offs
            row.max_consecutive_days = e.max_consecutive_days
            row.joined_on = e.joined_on
            row.left_on = e.left_on
            row.active = e.active
        emp_rows[e.id] = row

    # 5. Processes (natural key: (brand_id, type))
    existing_procs = {(p.brand_id, p.type): p for p in db.scalars(select(ProcessModel)).all()}
    proc_rows: dict[int, ProcessModel] = {}
    for proc in ri.processes:
        db_brand_id = brand_rows[proc.brand_id].id
        db_shift_id = shift_rows[proc.shift_id].id
        wd_str = _weekdays_str(proc.operating_weekdays)
        row = existing_procs.get((db_brand_id, proc.type))
        if row is None:
            row = ProcessModel(
                brand_id=db_brand_id,
                shift_id=db_shift_id,
                type=proc.type,
                operating_weekdays=wd_str,
                closed_on_holidays=proc.closed_on_holidays,
                load_units=proc.load_units,
                active=proc.active,
            )
            db.add(row)
        else:
            row.shift_id = db_shift_id
            row.operating_weekdays = wd_str
            row.closed_on_holidays = proc.closed_on_holidays
            row.load_units = proc.load_units
            row.active = proc.active
        proc_rows[proc.id] = row

    db.flush()

    # Update Pod lead_employee_id
    for p in ri.pods:
        pod_rows[p.id].lead_employee_id = (
            emp_rows[p.lead_employee_id].id if p.lead_employee_id is not None else None
        )

    # 6. Coverage rules (natural key: (process_id, weekday, on_date, effective_from))
    existing_rules = {
        (r.process_id, r.weekday, r.on_date, r.effective_from): r
        for r in db.scalars(select(CoverageRuleModel)).all()
    }
    for rule in ri.coverage_rules:
        db_proc_id = proc_rows[rule.process_id].id
        key = (db_proc_id, rule.weekday, rule.on_date, rule.effective_from)
        row = existing_rules.get(key)
        if row is None:
            db.add(
                CoverageRuleModel(
                    process_id=db_proc_id,
                    weekday=rule.weekday,
                    on_date=rule.on_date,
                    min_staff=rule.min_staff,
                    effective_from=rule.effective_from,
                    effective_to=rule.effective_to,
                    active=rule.active,
                )
            )
        else:
            row.min_staff = rule.min_staff
            row.effective_to = rule.effective_to
            row.active = rule.active

    # 7. Assignments (natural key: (employee_id, process_id, effective_from))
    existing_assignments = {
        (a.employee_id, a.process_id, a.effective_from): a
        for a in db.scalars(select(AssignmentModel)).all()
    }
    for a in ri.assignments:
        db_emp_id = emp_rows[a.employee_id].id
        db_proc_id = proc_rows[a.process_id].id
        key = (db_emp_id, db_proc_id, a.effective_from)
        row = existing_assignments.get(key)
        if row is None:
            db.add(
                AssignmentModel(
                    employee_id=db_emp_id,
                    process_id=db_proc_id,
                    role=a.role.value,
                    priority=a.priority,
                    effective_from=a.effective_from,
                    effective_to=a.effective_to,
                    active=a.active,
                )
            )
        else:
            row.role = a.role.value
            row.priority = a.priority
            row.effective_to = a.effective_to
            row.active = a.active

    # 9. Leave requests (natural key: (employee_id, starts_on, ends_on, type))
    existing_leaves = {
        (lr.employee_id, lr.starts_on, lr.ends_on, lr.type): lr
        for lr in db.scalars(select(LeaveRequestModel)).all()
    }
    leave_rows: dict[int, LeaveRequestModel] = {}
    for lr in ri.leave_requests:
        db_emp_id = emp_rows[lr.employee_id].id
        key = (db_emp_id, lr.starts_on, lr.ends_on, lr.type.value)
        row = existing_leaves.get(key)
        if row is None:
            row = LeaveRequestModel(
                employee_id=db_emp_id,
                starts_on=lr.starts_on,
                ends_on=lr.ends_on,
                type=lr.type.value,
                status=lr.status.value,
            )
            db.add(row)
        else:
            row.status = lr.status.value
        leave_rows[lr.id] = row

    # 11. Weekly-off preferences (natural key: (employee_id, weekday))
    existing_prefs = {
        (pref.employee_id, pref.weekday): pref
        for pref in db.scalars(select(WeekOffPreferenceModel)).all()
    }
    for pref in ri.preferences:
        db_emp_id = emp_rows[pref.employee_id].id
        row = existing_prefs.get((db_emp_id, pref.weekday))
        if row is None:
            db.add(
                WeekOffPreferenceModel(
                    employee_id=db_emp_id, weekday=pref.weekday, weight=pref.weight
                )
            )
        else:
            row.weight = pref.weight

    db.flush()

    # 10. Comp-off credits (natural key: (employee_id, earned_on))
    existing_credits = {
        (c.employee_id, c.earned_on): c
        for c in db.scalars(select(CompOffCreditModel)).all()
    }
    for credit in ri.compoff_credits:
        db_emp_id = emp_rows[credit.employee_id].id
        db_used_leave_id = (
            leave_rows[credit.used_leave_id].id if credit.used_leave_id is not None else None
        )
        db_approved_by = (
            emp_rows[credit.approved_by].id
            if (credit.approved_by is not None and credit.approved_by in emp_rows)
            else credit.approved_by
        )
        row = existing_credits.get((db_emp_id, credit.earned_on))
        if row is None:
            db.add(
                CompOffCreditModel(
                    employee_id=db_emp_id,
                    used_leave_id=db_used_leave_id,
                    approved_by=db_approved_by,
                    status=credit.status.value,
                    earned_on=credit.earned_on,
                    expires_on=credit.expires_on,
                )
            )
        else:
            row.used_leave_id = db_used_leave_id
            row.approved_by = db_approved_by
            row.status = credit.status.value
            row.expires_on = credit.expires_on

    # 12. Seed December 2026 published prior-days roster so January 2027 loads prior_days from DB
    if ri.prior_days:
        dec_month = date(2026, 12, 1)
        dec_roster = db.scalar(
            select(RosterModel).where(
                RosterModel.month == dec_month,
                RosterModel.version == 1,
            )
        )
        if dec_roster is None:
            dec_roster = RosterModel(
                month=dec_month,
                version=1,
                parent_id=None,
                status="published",
                solver_status="OPTIMAL",
                input_snapshot={"source": "M3 sample_data prior_days"},
            )
            db.add(dec_roster)
            db.flush()

        existing_days = {
            (rd.employee_id, rd.on_date): rd
            for rd in db.scalars(
                select(RosterDayModel)
                .options(selectinload(RosterDayModel.duties))
                .where(RosterDayModel.roster_id == dec_roster.id)
            ).all()
        }

        day_rows: dict[tuple[int, date], RosterDayModel] = {}
        for (emp_id, on_date), rd in sorted(
            ri.prior_days.items(), key=lambda item: (item[0][1], item[0][0])
        ):
            db_emp_id = emp_rows[emp_id].id
            day_row = existing_days.get((db_emp_id, on_date))
            if day_row is None:
                day_row = RosterDayModel(
                    roster_id=dec_roster.id,
                    employee_id=db_emp_id,
                    on_date=on_date,
                    status=rd.status.value,
                    is_weekly_off=rd.is_weekly_off,
                    locked=rd.locked,
                )
                db.add(day_row)
            else:
                day_row.status = rd.status.value
                day_row.is_weekly_off = rd.is_weekly_off
                day_row.locked = rd.locked
            day_rows[(emp_id, on_date)] = day_row

        db.flush()

        for (emp_id, on_date), rd in sorted(
            ri.prior_days.items(), key=lambda item: (item[0][1], item[0][0])
        ):
            day_row = day_rows[(emp_id, on_date)]
            desired_proc_ids = {proc_rows[d.process_id].id: d for d in rd.duties}
            existing_duties_by_proc = {d.process_id: d for d in day_row.duties}

            for pid, ex in existing_duties_by_proc.items():
                if pid not in desired_proc_ids:
                    db.delete(ex)

            for db_proc_id, duty in desired_proc_ids.items():
                duty_row = existing_duties_by_proc.get(db_proc_id)
                if duty_row is None:
                    db.add(
                        DutyModel(
                            roster_day_id=day_row.id,
                            process_id=db_proc_id,
                            is_cover=duty.is_cover,
                            locked=duty.locked,
                        )
                    )
                else:
                    duty_row.is_cover = duty.is_cover
                    duty_row.locked = duty.locked

    db.commit()
    return get_table_row_counts(db, ALL_MODELS)


def reset_database_data(db: Session) -> None:
    """Delete all seeded/application rows in FK-safe order."""
    db.execute(update(PodModel).values(lead_employee_id=None))
    for model_cls in (
        GenerationJobModel,
        ViolationOverrideModel,
        ViolationModel,
        DutyModel,
        RosterDayModel,
        RosterModel,
        WeekOffPreferenceModel,
        CompOffCreditModel,
        LeaveRequestModel,
        HolidayModel,
        AssignmentModel,
        CoverageRuleModel,
        ProcessModel,
        BrandModel,
        EmployeeModel,
        PodModel,
        ShiftModel,
    ):
        db.execute(delete(model_cls))
    db.commit()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Idempotently seed the Smart Roster database.")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Destructively clear all tables before reseeding (requires confirmation).",
    )
    args = parser.parse_args(argv)

    load_root_env()
    target_url = get_database_url()

    if args.reset:
        validate_reset_target_url(target_url, os.getenv("TEST_DATABASE_URL"))
        if not sys.stdin.isatty():
            raise RuntimeError("Interactive confirmation is required for --reset.")
        confirm = input("Type 'RESET' to confirm wiping and reseeding the database: ").strip()
        if confirm != "RESET":
            print("Reset aborted.")
            return 1

    engine = create_app_engine(target_url)
    SessionLocal = get_session_factory(engine)
    with SessionLocal() as db:
        if args.reset:
            reset_database_data(db)
        counts = seed_database(db)

    print("Seed completed. Table row counts:")
    for table_name, count in counts.items():
        print(f"  {table_name}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
