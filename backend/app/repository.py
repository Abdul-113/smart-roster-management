"""Repository functions mapping SQLAlchemy ORM records to/from M1/M2/M3 domain objects."""

from __future__ import annotations

from datetime import date
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import (
    AssignmentModel,
    BrandModel,
    CompOffCreditModel,
    CoverageRuleModel,
    DutyModel,
    EmployeeModel,
    HolidayModel,
    LeaveRequestModel,
    PodModel,
    ProcessModel,
    RosterDayModel,
    RosterModel,
    ShiftModel,
    ViolationModel,
    WeekOffPreferenceModel,
)
from roster_core.models import (
    Assignment,
    AssignmentRole,
    Brand,
    CompOffCredit,
    CompOffStatus,
    CoverageRule,
    DomainConfig,
    Duty,
    Employee,
    Holiday,
    LeaveRequest,
    LeaveStatus,
    LeaveType,
    Pod,
    Process,
    RosterDay,
    RosterDayStatus,
    RosterInput,
    RosterPlan,
    Shift,
    WeekOffPreference,
)
from roster_core.rules import month_bounds, parse_operating_weekdays, required_prior_days_start
from roster_core.validator import ValidationResult


def _previous_month_start(year: int, month: int) -> date:
    if month == 1:
        return date(year - 1, 12, 1)
    return date(year, month - 1, 1)


def load_roster_input_from_db(
    db: Session,
    year: int,
    month: int,
    *,
    config: DomainConfig | None = None,
) -> RosterInput:
    """Reconstruct an authoritative M1 RosterInput directly from PostgreSQL."""
    cfg = config or DomainConfig()
    month_start, month_end = month_bounds(year, month)

    pods = tuple(
        Pod(id=p.id, name=p.name, lead_employee_id=p.lead_employee_id, active=p.active)
        for p in db.scalars(select(PodModel).order_by(PodModel.id)).all()
    )
    employees = tuple(
        Employee(
            id=e.id,
            pod_id=e.pod_id,
            name=e.name,
            daily_capacity=e.daily_capacity,
            weekly_offs=e.weekly_offs,
            max_consecutive_days=e.max_consecutive_days,
            joined_on=e.joined_on,
            left_on=e.left_on,
            active=e.active,
        )
        for e in db.scalars(select(EmployeeModel).order_by(EmployeeModel.id)).all()
    )
    brands = tuple(
        Brand(id=b.id, name=b.name, active=b.active)
        for b in db.scalars(select(BrandModel).order_by(BrandModel.id)).all()
    )
    shifts = tuple(
        Shift(id=s.id, name=s.name, starts_at=s.starts_at, ends_at=s.ends_at, active=s.active)
        for s in db.scalars(select(ShiftModel).order_by(ShiftModel.id)).all()
    )
    processes = tuple(
        Process(
            id=p.id,
            brand_id=p.brand_id,
            shift_id=p.shift_id,
            type=p.type,
            operating_weekdays=parse_operating_weekdays(p.operating_weekdays),
            closed_on_holidays=p.closed_on_holidays,
            load_units=p.load_units,
            active=p.active,
        )
        for p in db.scalars(select(ProcessModel).order_by(ProcessModel.id)).all()
    )
    coverage_rules = tuple(
        CoverageRule(
            id=r.id,
            process_id=r.process_id,
            min_staff=r.min_staff,
            weekday=r.weekday,
            on_date=r.on_date,
            effective_from=r.effective_from,
            effective_to=r.effective_to,
            active=r.active,
        )
        for r in db.scalars(select(CoverageRuleModel).order_by(CoverageRuleModel.id)).all()
    )
    assignments = tuple(
        Assignment(
            id=a.id,
            employee_id=a.employee_id,
            process_id=a.process_id,
            role=AssignmentRole(a.role),
            priority=a.priority,
            effective_from=a.effective_from,
            effective_to=a.effective_to,
            active=a.active,
        )
        for a in db.scalars(select(AssignmentModel).order_by(AssignmentModel.id)).all()
    )
    holidays = tuple(
        Holiday(id=h.id, on_date=h.on_date, name=h.name)
        for h in db.scalars(select(HolidayModel).order_by(HolidayModel.on_date, HolidayModel.id)).all()
    )

    credit_rows = db.scalars(
        select(CompOffCreditModel).order_by(CompOffCreditModel.id)
    ).all()
    compoff_credits = tuple(
        CompOffCredit(
            id=c.id,
            employee_id=c.employee_id,
            earned_on=c.earned_on,
            expires_on=c.expires_on,
            status=CompOffStatus(c.status),
            approved_by=c.approved_by,
            used_leave_id=c.used_leave_id,
        )
        for c in credit_rows
    )

    credits_by_leave_id: dict[int, list[int]] = {}
    for c in credit_rows:
        if c.used_leave_id is not None:
            credits_by_leave_id.setdefault(c.used_leave_id, []).append(c.id)

    leave_requests = tuple(
        LeaveRequest(
            id=lr.id,
            employee_id=lr.employee_id,
            starts_on=lr.starts_on,
            ends_on=lr.ends_on,
            type=LeaveType(lr.type),
            status=LeaveStatus(lr.status),
            compoff_credit_ids=tuple(credits_by_leave_id.get(lr.id, ())),
        )
        for lr in db.scalars(select(LeaveRequestModel).order_by(LeaveRequestModel.id)).all()
    )

    preferences = tuple(
        WeekOffPreference(
            id=pref.id,
            employee_id=pref.employee_id,
            weekday=pref.weekday,
            weight=pref.weight,
        )
        for pref in db.scalars(
            select(WeekOffPreferenceModel).order_by(WeekOffPreferenceModel.id)
        ).all()
    )

    # Load prior-month tail days from the latest published (or latest) previous-month roster.
    max_consec = max((e.max_consecutive_days for e in employees), default=cfg.default_max_consecutive_days)
    prior_start = required_prior_days_start(
        month_start,
        max_consecutive_days=max_consec,
        week_start_weekday=cfg.week_start_weekday,
    )
    prev_month = _previous_month_start(year, month)
    prev_roster = db.scalar(
        select(RosterModel)
        .where(RosterModel.month == prev_month, RosterModel.status == "published")
        .order_by(RosterModel.version.desc())
        .limit(1)
    )
    if prev_roster is None:
        prev_roster = db.scalar(
            select(RosterModel)
            .where(RosterModel.month == prev_month)
            .order_by(RosterModel.version.desc())
            .limit(1)
        )

    prior_days: dict[tuple[int, date], RosterDay] = {}
    if prev_roster is not None:
        prior_rows = db.scalars(
            select(RosterDayModel)
            .options(selectinload(RosterDayModel.duties))
            .where(
                RosterDayModel.roster_id == prev_roster.id,
                RosterDayModel.on_date >= prior_start,
                RosterDayModel.on_date < month_start,
            )
            .order_by(RosterDayModel.employee_id, RosterDayModel.on_date)
        ).all()
        for rd in prior_rows:
            duties = tuple(
                Duty(process_id=d.process_id, is_cover=d.is_cover, locked=d.locked)
                for d in sorted(rd.duties, key=lambda item: item.process_id)
            )
            prior_days[(rd.employee_id, rd.on_date)] = RosterDay(
                employee_id=rd.employee_id,
                on_date=rd.on_date,
                status=RosterDayStatus(rd.status),
                duties=duties,
                is_weekly_off=rd.is_weekly_off,
                locked=rd.locked,
            )

    return RosterInput(
        month_start=month_start,
        month_end=month_end,
        pods=pods,
        employees=employees,
        brands=brands,
        processes=processes,
        shifts=shifts,
        coverage_rules=coverage_rules,
        assignments=assignments,
        holidays=holidays,
        leave_requests=leave_requests,
        compoff_credits=compoff_credits,
        preferences=preferences,
        prior_days=prior_days,
        config=cfg,
    )


def save_roster_version(
    db: Session,
    plan: RosterPlan,
    validation: ValidationResult,
    *,
    version: int,
    status: str,
    solver_status: str,
    parent_id: int | None = None,
    input_snapshot: dict | None = None,
) -> RosterModel:
    """Persist a versioned roster along with its days, duties, and M2 violations."""
    roster_row = RosterModel(
        month=plan.month_start,
        version=version,
        parent_id=parent_id,
        status=status,
        solver_status=solver_status,
        input_snapshot=input_snapshot or {},
    )
    db.add(roster_row)
    db.flush()

    day_rows: list[tuple[RosterDayModel, tuple[Duty, ...]]] = []
    for (_, _), rd in sorted(plan.days.items(), key=lambda item: (item[0][1], item[0][0])):
        day_row = RosterDayModel(
            roster_id=roster_row.id,
            employee_id=rd.employee_id,
            on_date=rd.on_date,
            status=rd.status.value,
            is_weekly_off=rd.is_weekly_off,
            locked=rd.locked,
        )
        db.add(day_row)
        day_rows.append((day_row, rd.duties))

    db.flush()

    for day_row, duties in day_rows:
        for duty in duties:
            db.add(
                DutyModel(
                    roster_day_id=day_row.id,
                    process_id=duty.process_id,
                    is_cover=duty.is_cover,
                    locked=duty.locked,
                )
            )

    for v in validation.violations:
        db.add(
            ViolationModel(
                roster_id=roster_row.id,
                process_id=v.process_id,
                code=v.code.value,
                severity=v.severity.value,
                on_date=v.on_date,
                details={
                    "message": v.message,
                    "employee_ids": list(v.employee_ids),
                    **{
                        k: list(val) if isinstance(val, tuple) else val
                        for k, val in v.details.items()
                    },
                },
                involves_lock=v.involves_lock,
                override_reason=v.override.override_reason if v.override else None,
                override_by=(
                    v.override.override_by
                    if (v.override and isinstance(v.override.override_by, int))
                    else None
                ),
                override_at=v.override.override_at if v.override else None,
            )
        )

    db.flush()
    return roster_row


def get_table_row_counts(db: Session, models: Iterable[type]) -> dict[str, int]:
    """Return exact row count per mapped SQLAlchemy table."""
    counts: dict[str, int] = {}
    for model_cls in models:
        table_name = model_cls.__tablename__
        counts[table_name] = len(db.scalars(select(model_cls.id)).all())
    return counts
