"""One-off idempotent backfill script storing domain input_snapshot on January 2027 v1."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_database_url  # noqa: E402
from app.db import create_app_engine, get_session_factory  # noqa: E402
from app.models import (  # noqa: E402
    AssignmentModel,
    BrandModel,
    CompOffCreditModel,
    CoverageRuleModel,
    EmployeeModel,
    HolidayModel,
    LeaveRequestModel,
    PodModel,
    ProcessModel,
    RosterModel,
    ShiftModel,
    WeekOffPreferenceModel,
)
from app.snapshots import (  # noqa: E402
    has_valid_input_snapshot,
    roster_input_to_snapshot,
)
from roster_core.models import (  # noqa: E402
    Assignment,
    Brand,
    CompOffCredit,
    CoverageRule,
    Duty,
    Employee,
    Holiday,
    LeaveRequest,
    Pod,
    Process,
    RosterDay,
    RosterInput,
    Shift,
    WeekOffPreference,
)
from roster_core.sample_data import build_sample_dataset  # noqa: E402


@dataclass(frozen=True)
class BackfillResult:
    """Outcome summary of snapshot backfill."""

    roster_id: int
    version: int
    updated: bool


def rebuild_seeded_january_input_with_db_ids(db: Session) -> RosterInput:
    """Rebuild January 2027 RosterInput from M3 sample_data, aligned to DB natural keys."""
    sample = build_sample_dataset(2027, 1, include_deliberate_conflicts=True).roster_input

    shift_by_name = {s.name: s for s in db.scalars(select(ShiftModel)).all()}
    pod_by_name = {p.name: p for p in db.scalars(select(PodModel)).all()}
    brand_by_name = {b.name: b for b in db.scalars(select(BrandModel)).all()}
    emp_by_code = {e.employee_code: e for e in db.scalars(select(EmployeeModel)).all()}
    proc_by_key = {(p.brand_id, p.type): p for p in db.scalars(select(ProcessModel)).all()}
    rule_by_key = {
        (r.process_id, r.weekday, r.on_date, r.effective_from): r
        for r in db.scalars(select(CoverageRuleModel)).all()
    }
    assign_by_key = {
        (a.employee_id, a.process_id, a.effective_from): a
        for a in db.scalars(select(AssignmentModel)).all()
    }
    holiday_by_date = {h.on_date: h for h in db.scalars(select(HolidayModel)).all()}
    leave_by_key = {
        (lr.employee_id, lr.starts_on, lr.ends_on, lr.type): lr
        for lr in db.scalars(select(LeaveRequestModel)).all()
    }
    credit_by_key = {
        (c.employee_id, c.earned_on): c
        for c in db.scalars(select(CompOffCreditModel)).all()
    }
    pref_by_key = {
        (p.employee_id, p.weekday): p
        for p in db.scalars(select(WeekOffPreferenceModel)).all()
    }

    shift_id_map = {s.id: shift_by_name[s.name].id for s in sample.shifts if s.name in shift_by_name}
    pod_id_map = {p.id: pod_by_name[p.name].id for p in sample.pods if p.name in pod_by_name}
    brand_id_map = {b.id: brand_by_name[b.name].id for b in sample.brands if b.name in brand_by_name}
    emp_id_map = {
        e.id: emp_by_code[f"EMP-{e.id:03d}"].id
        for e in sample.employees
        if f"EMP-{e.id:03d}" in emp_by_code
    }
    proc_id_map: dict[int, int] = {}
    for proc in sample.processes:
        db_brand_id = brand_id_map.get(proc.brand_id)
        if db_brand_id is not None and (db_brand_id, proc.type) in proc_by_key:
            proc_id_map[proc.id] = proc_by_key[(db_brand_id, proc.type)].id

    shifts = tuple(
        Shift(
            id=shift_id_map.get(s.id, s.id),
            name=s.name,
            starts_at=s.starts_at,
            ends_at=s.ends_at,
            active=s.active,
        )
        for s in sample.shifts
    )
    pods = tuple(
        Pod(
            id=pod_id_map.get(p.id, p.id),
            name=p.name,
            lead_employee_id=(
                emp_id_map.get(p.lead_employee_id, p.lead_employee_id)
                if p.lead_employee_id is not None
                else None
            ),
            active=p.active,
        )
        for p in sample.pods
    )
    employees = tuple(
        Employee(
            id=emp_id_map.get(e.id, e.id),
            pod_id=pod_id_map.get(e.pod_id, e.pod_id),
            name=e.name,
            daily_capacity=e.daily_capacity,
            weekly_offs=e.weekly_offs,
            max_consecutive_days=e.max_consecutive_days,
            joined_on=e.joined_on,
            left_on=e.left_on,
            active=e.active,
        )
        for e in sample.employees
    )
    brands = tuple(
        Brand(id=brand_id_map.get(b.id, b.id), name=b.name, active=b.active)
        for b in sample.brands
    )
    processes = tuple(
        Process(
            id=proc_id_map.get(p.id, p.id),
            brand_id=brand_id_map.get(p.brand_id, p.brand_id),
            shift_id=shift_id_map.get(p.shift_id, p.shift_id),
            type=p.type,
            operating_weekdays=p.operating_weekdays,
            closed_on_holidays=p.closed_on_holidays,
            load_units=p.load_units,
            active=p.active,
        )
        for p in sample.processes
    )
    coverage_rules = tuple(
        CoverageRule(
            id=(
                rule_by_key[
                    (proc_id_map.get(r.process_id, r.process_id), r.weekday, r.on_date, r.effective_from)
                ].id
                if (proc_id_map.get(r.process_id, r.process_id), r.weekday, r.on_date, r.effective_from)
                in rule_by_key
                else r.id
            ),
            process_id=proc_id_map.get(r.process_id, r.process_id),
            min_staff=r.min_staff,
            weekday=r.weekday,
            on_date=r.on_date,
            effective_from=r.effective_from,
            effective_to=r.effective_to,
            active=r.active,
        )
        for r in sample.coverage_rules
    )
    assignments = tuple(
        Assignment(
            id=(
                assign_by_key[
                    (
                        emp_id_map.get(a.employee_id, a.employee_id),
                        proc_id_map.get(a.process_id, a.process_id),
                        a.effective_from,
                    )
                ].id
                if (
                    emp_id_map.get(a.employee_id, a.employee_id),
                    proc_id_map.get(a.process_id, a.process_id),
                    a.effective_from,
                )
                in assign_by_key
                else a.id
            ),
            employee_id=emp_id_map.get(a.employee_id, a.employee_id),
            process_id=proc_id_map.get(a.process_id, a.process_id),
            role=a.role,
            priority=a.priority,
            effective_from=a.effective_from,
            effective_to=a.effective_to,
            active=a.active,
        )
        for a in sample.assignments
    )
    holidays = tuple(
        Holiday(
            id=holiday_by_date[h.on_date].id if h.on_date in holiday_by_date else h.id,
            on_date=h.on_date,
            name=h.name,
        )
        for h in sample.holidays
    )

    leave_id_map: dict[int, int] = {}
    leave_requests: list[LeaveRequest] = []
    for lr in sample.leave_requests:
        db_emp = emp_id_map.get(lr.employee_id, lr.employee_id)
        row = leave_by_key.get((db_emp, lr.starts_on, lr.ends_on, lr.type.value))
        db_lid = row.id if row is not None else lr.id
        leave_id_map[lr.id] = db_lid
        leave_requests.append(
            LeaveRequest(
                id=db_lid,
                employee_id=db_emp,
                starts_on=lr.starts_on,
                ends_on=lr.ends_on,
                type=lr.type,
                status=lr.status,
                compoff_credit_ids=lr.compoff_credit_ids,
            )
        )

    compoff_credits = tuple(
        CompOffCredit(
            id=(
                credit_by_key[(emp_id_map.get(c.employee_id, c.employee_id), c.earned_on)].id
                if (emp_id_map.get(c.employee_id, c.employee_id), c.earned_on) in credit_by_key
                else c.id
            ),
            employee_id=emp_id_map.get(c.employee_id, c.employee_id),
            earned_on=c.earned_on,
            expires_on=c.expires_on,
            status=c.status,
            approved_by=(
                emp_id_map.get(c.approved_by, c.approved_by)
                if c.approved_by is not None
                else None
            ),
            used_leave_id=(
                leave_id_map.get(c.used_leave_id, c.used_leave_id)
                if c.used_leave_id is not None
                else None
            ),
        )
        for c in sample.compoff_credits
    )
    preferences = tuple(
        WeekOffPreference(
            id=(
                pref_by_key[(emp_id_map.get(p.employee_id, p.employee_id), p.weekday)].id
                if (emp_id_map.get(p.employee_id, p.employee_id), p.weekday) in pref_by_key
                else p.id
            ),
            employee_id=emp_id_map.get(p.employee_id, p.employee_id),
            weekday=p.weekday,
            weight=p.weight,
        )
        for p in sample.preferences
    )
    prior_days = {
        (emp_id_map.get(emp_id, emp_id), d): RosterDay(
            employee_id=emp_id_map.get(emp_id, emp_id),
            on_date=d,
            status=rd.status,
            duties=tuple(
                Duty(
                    process_id=proc_id_map.get(duty.process_id, duty.process_id),
                    is_cover=duty.is_cover,
                    locked=duty.locked,
                )
                for duty in rd.duties
            ),
            is_weekly_off=rd.is_weekly_off,
            locked=rd.locked,
        )
        for (emp_id, d), rd in sample.prior_days.items()
    }

    return RosterInput(
        month_start=sample.month_start,
        month_end=sample.month_end,
        pods=pods,
        employees=employees,
        brands=brands,
        processes=processes,
        shifts=shifts,
        coverage_rules=coverage_rules,
        assignments=assignments,
        holidays=holidays,
        leave_requests=tuple(leave_requests),
        compoff_credits=compoff_credits,
        preferences=preferences,
        prior_days=prior_days,
        config=sample.config,
    )


def backfill_january_v1_snapshot(db: Session) -> BackfillResult:
    """Populate input_snapshot on January 2027 v1 if missing (idempotent)."""
    roster = db.scalar(
        select(RosterModel).where(
            RosterModel.month == date(2027, 1, 1),
            RosterModel.version == 1,
        )
    )
    if roster is None:
        raise RuntimeError("January 2027 v1 roster not found in database.")

    if has_valid_input_snapshot(roster.input_snapshot):
        return BackfillResult(roster_id=roster.id, version=roster.version, updated=False)

    rebuilt = rebuild_seeded_january_input_with_db_ids(db)
    snapshot = roster_input_to_snapshot(rebuilt)
    snapshot["metadata"] = {
        **(roster.input_snapshot if isinstance(roster.input_snapshot, dict) else {}),
        "backfilled_from": "seeded_sample_data_january_2027",
    }
    roster.input_snapshot = snapshot
    db.commit()
    return BackfillResult(roster_id=roster.id, version=roster.version, updated=True)


def main() -> None:
    engine = create_app_engine(get_database_url())
    try:
        SessionLocal = get_session_factory(engine)
        with SessionLocal() as db:
            res = backfill_january_v1_snapshot(db)
    finally:
        engine.dispose()

    print(
        f"roster_id={res.roster_id} version=v{res.version} updated={res.updated}"
    )


if __name__ == "__main__":
    main()
