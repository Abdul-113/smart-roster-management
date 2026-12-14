"""Comprehensive pytest suite for M2 independent roster validator."""

from __future__ import annotations

import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from roster_core.models import (  # noqa: E402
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
    SolverStatus,
    ViolationCode,
    ViolationSeverity,
    WeekOffPreference,
)
from roster_core.rules import month_dates  # noqa: E402
from roster_core.validator import (  # noqa: E402
    BreachOverride,
    precheck_feasibility,
    validate_roster,
)

ALL_WEEKDAYS = frozenset(range(7))
MON_TO_SAT = frozenset(range(6))
GENERAL_SHIFT = Shift(id=1, name="General", starts_at=time(9, 0), ends_at=time(18, 0))
EVENING_SHIFT = Shift(id=2, name="Evening", starts_at=time(14, 0), ends_at=time(22, 0))
NIGHT_SHIFT = Shift(id=3, name="Night", starts_at=time(22, 0), ends_at=time(6, 0))


def _make_full_week_base(
    month_start: date,
    month_end: date,
    employees: tuple[Employee, ...],
    processes: tuple[Process, ...],
    assignments: tuple[Assignment, ...],
    coverage_rules: tuple[CoverageRule, ...],
    *,
    shifts: tuple[Shift, ...] = (GENERAL_SHIFT,),
    holidays: tuple[Holiday, ...] = (),
    leave_requests: tuple[LeaveRequest, ...] = (),
    compoff_credits: tuple[CompOffCredit, ...] = (),
    preferences: tuple[WeekOffPreference, ...] = (),
    prior_days: dict[tuple[int, date], RosterDay] | None = None,
    config: DomainConfig | None = None,
) -> RosterInput:
    return RosterInput(
        month_start=month_start,
        month_end=month_end,
        pods=(Pod(id=1, name="Pod-1"),),
        employees=employees,
        brands=(Brand(id=1, name="Brand-1"),),
        processes=processes,
        shifts=shifts,
        coverage_rules=coverage_rules,
        assignments=assignments,
        holidays=holidays,
        leave_requests=leave_requests,
        compoff_credits=compoff_credits,
        preferences=preferences,
        prior_days=prior_days or {},
        config=config or DomainConfig(),
    )


def _valid_mon_sun_jan_2027_fixture() -> tuple[RosterInput, RosterPlan]:
    """Build a valid full-month fixture for Jan 2027 (Fri Jan 1..Sun Jan 31) with Dec 28..31 prior_days.

    Two primaries cover a 7-weekday process (min_staff=1, load=50). Emp 1 takes Sundays off;
    Emp 2 takes Saturdays off, including Dec 28..31 prior_days for the 2026-12-28..2027-01-03 week.
    """
    month_start = date(2027, 1, 1)
    month_end = date(2027, 1, 31)
    e1 = Employee(id=1, pod_id=1, name="Alice")
    e2 = Employee(id=2, pod_id=1, name="Bob")
    p1 = Process(
        id=10,
        brand_id=1,
        shift_id=1,
        type="CS",
        operating_weekdays=ALL_WEEKDAYS,
        closed_on_holidays=False,
        load_units=50,
    )
    assignments = (
        Assignment(id=1, employee_id=1, process_id=10, role=AssignmentRole.PRIMARY),
        Assignment(id=2, employee_id=2, process_id=10, role=AssignmentRole.PRIMARY),
    )
    rules = (CoverageRule(id=1, process_id=10, min_staff=1),)

    prior_days: dict[tuple[int, date], RosterDay] = {}
    for d_off in range(28, 32):  # Mon Dec 28 .. Thu Dec 31 2026 (working for both)
        day = date(2026, 12, d_off)
        prior_days[(1, day)] = RosterDay(1, day, RosterDayStatus.WORKING, (Duty(10),))
        prior_days[(2, day)] = RosterDay(2, day, RosterDayStatus.WORKING, (Duty(10),))

    days: dict[tuple[int, date], RosterDay] = {}
    for day in month_dates(month_start, month_end):
        if day.weekday() == 6:  # Sunday off for Alice
            days[(1, day)] = RosterDay(1, day, RosterDayStatus.WEEKLY_OFF, is_weekly_off=True)
        else:
            days[(1, day)] = RosterDay(1, day, RosterDayStatus.WORKING, (Duty(10),))

        if day.weekday() == 5:  # Saturday off for Bob
            days[(2, day)] = RosterDay(2, day, RosterDayStatus.WEEKLY_OFF, is_weekly_off=True)
        else:
            days[(2, day)] = RosterDay(2, day, RosterDayStatus.WORKING, (Duty(10),))

    roster_input = _make_full_week_base(
        month_start,
        month_end,
        (e1, e2),
        (p1,),
        assignments,
        rules,
        prior_days=prior_days,
    )
    plan = RosterPlan(month_start=month_start, month_end=month_end, days=days, prior_days=prior_days)
    return roster_input, plan


# ---------------------------------------------------------------------------
# 1. Pure-Python isolation & valid baseline
# ---------------------------------------------------------------------------


def test_m2_has_no_framework_or_solver_imports() -> None:
    source = (BACKEND_DIR / "roster_core" / "validator.py").read_text(encoding="utf-8")
    for pkg in ("fastapi", "sqlalchemy", "pydantic", "ortools"):
        assert pkg not in source


def test_valid_roster_passes_and_recomputes_metrics() -> None:
    roster_input, plan = _valid_mon_sun_jan_2027_fixture()
    result = validate_roster(roster_input, plan)

    assert result.can_publish is True
    assert result.violations == ()
    assert result.pending_checks == ()
    assert result.recomputed_coverage[(10, date(2027, 1, 2))] == 1  # Bob off, Alice working
    assert result.recomputed_coverage[(10, date(2027, 1, 3))] == 1  # Alice off, Bob working
    assert result.recomputed_coverage[(10, date(2027, 1, 4))] == 2  # Both working
    assert result.recomputed_daily_loads[(1, date(2027, 1, 4))] == 50
    assert result.recomputed_weekly_offs[(1, date(2026, 12, 28))] == 1
    assert result.recomputed_weekly_offs[(2, date(2026, 12, 28))] == 1


# ---------------------------------------------------------------------------
# 2. H1: Approved leave & comp-off (including solver status OPTIMAL distrust)
# ---------------------------------------------------------------------------


def test_h1_rejects_work_on_approved_leave_even_when_solver_claims_optimal() -> None:
    roster_input, plan = _valid_mon_sun_jan_2027_fixture()
    leave_day = date(2027, 1, 12)
    leave = LeaveRequest(
        id=1,
        employee_id=1,
        starts_on=leave_day,
        ends_on=leave_day,
        type=LeaveType.PLANNED,
        status=LeaveStatus.APPROVED,
    )
    # Also raise min_staff to 2 on leave_day so removing leave-violating Emp 1 exposes C1 shortfall!
    rules = roster_input.coverage_rules + (
        CoverageRule(id=2, process_id=10, min_staff=2, on_date=leave_day),
    )
    bad_input = RosterInput(
        month_start=roster_input.month_start,
        month_end=roster_input.month_end,
        pods=roster_input.pods,
        employees=roster_input.employees,
        brands=roster_input.brands,
        processes=roster_input.processes,
        shifts=roster_input.shifts,
        coverage_rules=rules,
        assignments=roster_input.assignments,
        leave_requests=(leave,),
        prior_days=roster_input.prior_days,
    )

    # Even if solver status claims OPTIMAL, validator rejects H1 and does not count Emp 1 as coverage.
    result = validate_roster(
        bad_input,
        plan,
        claimed_solver_status=SolverStatus.OPTIMAL,
    )
    assert result.claimed_solver_status == SolverStatus.OPTIMAL
    assert result.can_publish is False
    codes = {v.code for v in result.violations}
    assert ViolationCode.H1_WORK_ON_LEAVE in codes
    assert ViolationCode.C1_COVERAGE_SHORTFALL in codes
    assert result.recomputed_coverage[(10, leave_day)] == 1

    # Even supplying an override for H1 cannot unblock publishing.
    h1_key = next(v.violation_key for v in result.violations if v.code == ViolationCode.H1_WORK_ON_LEAVE)
    c1_key = next(v.violation_key for v in result.violations if v.code == ViolationCode.C1_COVERAGE_SHORTFALL)
    overrides = {
        h1_key: BreachOverride("Force work", 99, datetime(2027, 1, 1, 10, 0)),
        c1_key: BreachOverride("Client notified", 99, datetime(2027, 1, 1, 10, 0)),
    }
    still_blocked = validate_roster(bad_input, plan, overrides=overrides)
    assert still_blocked.can_publish is False
    assert still_blocked.hard_violations[0].override is None


def test_h1_compoff_valid_vs_expired_or_missing_credit() -> None:
    roster_input, plan = _valid_mon_sun_jan_2027_fixture()
    compoff_day = date(2027, 1, 15)
    leave = LeaveRequest(
        id=5,
        employee_id=1,
        starts_on=compoff_day,
        ends_on=compoff_day,
        type=LeaveType.COMP_OFF,
        status=LeaveStatus.APPROVED,
    )
    days = dict(plan.days)
    days[(1, compoff_day)] = RosterDay(1, compoff_day, RosterDayStatus.COMP_OFF, duties=())
    compoff_plan = RosterPlan(plan.month_start, plan.month_end, days, plan.prior_days)

    # Passing: approved credit earned 60 days earlier (2026-11-16 + 60 = 2027-01-15 inclusive).
    valid_credit = CompOffCredit(
        id=1,
        employee_id=1,
        earned_on=date(2026, 11, 16),
        expires_on=date(2027, 1, 15),
        status=CompOffStatus.APPROVED,
        approved_by=99,
    )
    valid_input = RosterInput(
        month_start=roster_input.month_start,
        month_end=roster_input.month_end,
        pods=roster_input.pods,
        employees=roster_input.employees,
        brands=roster_input.brands,
        processes=roster_input.processes,
        shifts=roster_input.shifts,
        coverage_rules=roster_input.coverage_rules,
        assignments=roster_input.assignments,
        leave_requests=(leave,),
        compoff_credits=(valid_credit,),
        prior_days=roster_input.prior_days,
    )
    assert validate_roster(valid_input, compoff_plan).can_publish is True

    # Failing: credit expired the day before (2027-01-14).
    expired_credit = CompOffCredit(
        id=2,
        employee_id=1,
        earned_on=date(2026, 11, 15),
        expires_on=date(2027, 1, 14),
        status=CompOffStatus.APPROVED,
        approved_by=99,
    )
    expired_input = RosterInput(
        month_start=roster_input.month_start,
        month_end=roster_input.month_end,
        pods=roster_input.pods,
        employees=roster_input.employees,
        brands=roster_input.brands,
        processes=roster_input.processes,
        shifts=roster_input.shifts,
        coverage_rules=roster_input.coverage_rules,
        assignments=roster_input.assignments,
        leave_requests=(leave,),
        compoff_credits=(expired_credit,),
        prior_days=roster_input.prior_days,
    )
    res_expired = validate_roster(expired_input, compoff_plan)
    assert res_expired.can_publish is False
    assert any(v.code == ViolationCode.INVALID_COMPOFF_USAGE for v in res_expired.hard_violations)


# ---------------------------------------------------------------------------
# 3. H2: Eligibility, assignment date bounds, active status & required process
# ---------------------------------------------------------------------------


def test_h2_passes_date_effective_backup_and_fails_expired_or_ineligible() -> None:
    month_start, month_end = date(2027, 1, 4), date(2027, 1, 10)  # Single Mon-Sun week
    e1 = Employee(1, 1, "Primary")
    e2 = Employee(2, 2, "Backup")  # Cross-pod backup
    p1 = Process(10, 1, 1, "CS", ALL_WEEKDAYS, closed_on_holidays=True, load_units=50)
    holidays = (Holiday(1, date(2027, 1, 6), "Midweek Holiday"),)
    rules = (CoverageRule(1, 10, min_staff=1),)

    assignments = (
        Assignment(1, 1, 10, AssignmentRole.PRIMARY),
        Assignment(
            2,
            2,
            10,
            AssignmentRole.BACKUP,
            effective_from=date(2027, 1, 4),
            effective_to=date(2027, 1, 9),
        ),
    )

    days: dict[tuple[int, date], RosterDay] = {}
    for d in month_dates(month_start, month_end):
        if d == date(2027, 1, 6):  # Holiday closed -> both get holiday off (not weekly off)
            days[(1, d)] = RosterDay(1, d, RosterDayStatus.HOLIDAY)
            days[(2, d)] = RosterDay(2, d, RosterDayStatus.HOLIDAY)
        elif d == date(2027, 1, 9):  # Sat: Primary takes weekly off, date-effective backup covers!
            days[(1, d)] = RosterDay(1, d, RosterDayStatus.WEEKLY_OFF, is_weekly_off=True)
            days[(2, d)] = RosterDay(2, d, RosterDayStatus.WORKING, (Duty(10, is_cover=True),))
        elif d == date(2027, 1, 10):  # Sun: Backup takes weekly off, primary works
            days[(1, d)] = RosterDay(1, d, RosterDayStatus.WORKING, (Duty(10),))
            days[(2, d)] = RosterDay(2, d, RosterDayStatus.WEEKLY_OFF, is_weekly_off=True)
        else:
            days[(1, d)] = RosterDay(1, d, RosterDayStatus.WORKING, (Duty(10),))
            days[(2, d)] = RosterDay(2, d, RosterDayStatus.WORKING, (Duty(10, is_cover=True),))

    roster_input = _make_full_week_base(
        month_start, month_end, (e1, e2), (p1,), assignments, rules, holidays=holidays
    )
    ok_res = validate_roster(roster_input, RosterPlan(month_start, month_end, days))
    assert ok_res.can_publish is True

    # Failing H2: assign Backup on Jan 10 (after effective_to=Jan 9) AND assign Primary on closed holiday Jan 6
    bad_days = dict(days)
    bad_days[(2, date(2027, 1, 10))] = RosterDay(2, date(2027, 1, 10), RosterDayStatus.WORKING, (Duty(10),))
    bad_days[(2, date(2027, 1, 8))] = RosterDay(2, date(2027, 1, 8), RosterDayStatus.WEEKLY_OFF, is_weekly_off=True)
    bad_days[(1, date(2027, 1, 6))] = RosterDay(1, date(2027, 1, 6), RosterDayStatus.WORKING, (Duty(10),))
    bad_res = validate_roster(roster_input, RosterPlan(month_start, month_end, bad_days))
    assert bad_res.can_publish is False
    h2_dates = {v.on_date for v in bad_res.hard_violations if v.code == ViolationCode.H2_INELIGIBLE_OR_INACTIVE}
    assert date(2027, 1, 6) in h2_dates
    assert date(2027, 1, 10) in h2_dates


# ---------------------------------------------------------------------------
# 4. H3: Same-shift multi-process allowed vs incompatible/overnight shifts
# ---------------------------------------------------------------------------


def test_h3_allows_same_general_shift_multi_process_and_rejects_overlap_and_short_rest() -> None:
    month_start, month_end = date(2027, 1, 4), date(2027, 1, 10)
    e1 = Employee(1, 1, "Multi", daily_capacity=100)
    p_cs = Process(10, 1, 1, "CS", MON_TO_SAT, False, load_units=50)
    p_acc = Process(11, 1, 1, "ACC", MON_TO_SAT, False, load_units=50)  # Same general shift!
    p_eve = Process(12, 1, 2, "NDR", MON_TO_SAT, False, load_units=25)  # Overlapping evening shift
    p_night = Process(13, 1, 3, "Night", MON_TO_SAT, False, load_units=50)  # Night shift

    assignments = tuple(
        Assignment(i, 1, pid, AssignmentRole.PRIMARY)
        for i, pid in enumerate((10, 11, 12, 13), start=1)
    )
    rules = (
        CoverageRule(1, 10, 1),
        CoverageRule(2, 11, 1),
        CoverageRule(3, 12, 0),
        CoverageRule(4, 13, 0),
    )

    # Passing: CS + ACC on General shift every working day (50 + 50 = 100)
    ok_days: dict[tuple[int, date], RosterDay] = {}
    for d in month_dates(month_start, month_end):
        if d.weekday() == 6:
            ok_days[(1, d)] = RosterDay(1, d, RosterDayStatus.WEEKLY_OFF, is_weekly_off=True)
        else:
            ok_days[(1, d)] = RosterDay(1, d, RosterDayStatus.WORKING, (Duty(10), Duty(11)))

    roster_input = _make_full_week_base(
        month_start,
        month_end,
        (e1,),
        (p_cs, p_acc, p_eve, p_night),
        assignments,
        rules,
        shifts=(GENERAL_SHIFT, EVENING_SHIFT, NIGHT_SHIFT),
    )
    ok_res = validate_roster(roster_input, RosterPlan(month_start, month_end, ok_days))
    assert ok_res.can_publish is True
    assert ok_res.recomputed_daily_loads[(1, date(2027, 1, 4))] == 100

    # Failing H3: same-day overlap (General + Evening on Jan 5) & short overnight rest (Night Jan 6 -> General Jan 7)
    bad_days = dict(ok_days)
    bad_days[(1, date(2027, 1, 5))] = RosterDay(
        1, date(2027, 1, 5), RosterDayStatus.WORKING, (Duty(10), Duty(12))
    )
    bad_days[(1, date(2027, 1, 6))] = RosterDay(1, date(2027, 1, 6), RosterDayStatus.WORKING, (Duty(13),))
    bad_res = validate_roster(roster_input, RosterPlan(month_start, month_end, bad_days))
    assert bad_res.can_publish is False
    h3_dates = {v.on_date for v in bad_res.hard_violations if v.code == ViolationCode.H3_SHIFT_CONFLICT}
    assert h3_dates == {date(2027, 1, 5), date(2027, 1, 7)}


# ---------------------------------------------------------------------------
# 5. H4: Manual locks
# ---------------------------------------------------------------------------


def test_h4_manual_locks_preserved_vs_broken() -> None:
    roster_input, plan = _valid_mon_sun_jan_2027_fixture()
    lock_day = date(2027, 1, 5)
    locked_rd = RosterDay(1, lock_day, RosterDayStatus.WORKING, (Duty(10, locked=True),), locked=True)
    days = dict(plan.days)
    days[(1, lock_day)] = locked_rd
    locked_plan = RosterPlan(plan.month_start, plan.month_end, days, plan.prior_days)

    expected_locks = {(1, lock_day): locked_rd}
    assert validate_roster(roster_input, locked_plan, expected_locks=expected_locks).can_publish is True

    # Mutating the locked day triggers H4_LOCK_BROKEN (HARD)
    broken_days = dict(days)
    broken_days[(1, lock_day)] = RosterDay(1, lock_day, RosterDayStatus.WEEKLY_OFF, is_weekly_off=True)
    broken_res = validate_roster(
        roster_input,
        RosterPlan(plan.month_start, plan.month_end, broken_days, plan.prior_days),
        expected_locks=expected_locks,
    )
    assert broken_res.can_publish is False
    assert any(
        v.code == ViolationCode.H4_LOCK_BROKEN and v.involves_lock for v in broken_res.hard_violations
    )


# ---------------------------------------------------------------------------
# 6. C1-C4 BREACH rules, month-end deferral, partial weeks & independent overrides
# ---------------------------------------------------------------------------


def test_c2_dec_2026_defers_split_week_as_pending_and_jan_2027_evaluates_full_week() -> None:
    # December 2026: Mon Dec 28 .. Thu Dec 31 have zero offs -> deferred as PENDING, not failed or passed!
    dec_start, dec_end = date(2026, 12, 1), date(2026, 12, 31)
    e1 = Employee(1, 1, "Alice")
    e2 = Employee(2, 1, "Bob")
    p1 = Process(10, 1, 1, "CS", ALL_WEEKDAYS, False, load_units=50)
    assignments = (
        Assignment(1, 1, 10, AssignmentRole.PRIMARY),
        Assignment(2, 2, 10, AssignmentRole.PRIMARY),
    )
    rules = (CoverageRule(1, 10, min_staff=1),)

    dec_prior = {
        (1, date(2026, 11, 30)): RosterDay(1, date(2026, 11, 30), RosterDayStatus.WORKING, (Duty(10),)),
        (2, date(2026, 11, 30)): RosterDay(2, date(2026, 11, 30), RosterDayStatus.WORKING, (Duty(10),)),
    }
    dec_days: dict[tuple[int, date], RosterDay] = {}
    for d in month_dates(dec_start, dec_end):
        # Give weekly offs in weeks ending Dec 6, 13, 20, 27; work ALL of Dec 28..31.
        if d <= date(2026, 12, 27) and d.weekday() == 6:
            dec_days[(1, d)] = RosterDay(1, d, RosterDayStatus.WEEKLY_OFF, is_weekly_off=True)
        else:
            dec_days[(1, d)] = RosterDay(1, d, RosterDayStatus.WORKING, (Duty(10),))

        if d <= date(2026, 12, 27) and d.weekday() == 5:
            dec_days[(2, d)] = RosterDay(2, d, RosterDayStatus.WEEKLY_OFF, is_weekly_off=True)
        else:
            dec_days[(2, d)] = RosterDay(2, d, RosterDayStatus.WORKING, (Duty(10),))

    dec_input = _make_full_week_base(
        dec_start, dec_end, (e1, e2), (p1,), assignments, rules, prior_days=dec_prior
    )
    dec_plan = RosterPlan(dec_start, dec_end, dec_days, dec_prior)
    dec_res = validate_roster(dec_input, dec_plan)

    assert dec_res.can_publish is True
    assert dec_res.violations == ()
    assert len(dec_res.pending_checks) == 2
    assert all(pc.status == "pending" for pc in dec_res.pending_checks)
    assert all(
        pc.week_start == date(2026, 12, 28) and pc.week_end == date(2027, 1, 3)
        for pc in dec_res.pending_checks
    )

    # January 2027: reconstructs 2026-12-28..2027-01-03 from Dec 28..31 prior_days.
    # If Emp 1 works Jan 1..3 as well (0 offs in 2026-12-28..2027-01-03), Jan 2027 flags C2!
    jan_input, jan_plan = _valid_mon_sun_jan_2027_fixture()
    jan_days = dict(jan_plan.days)
    jan_days[(1, date(2027, 1, 3))] = RosterDay(1, date(2027, 1, 3), RosterDayStatus.WORKING, (Duty(10),))
    jan_bad_plan = RosterPlan(jan_plan.month_start, jan_plan.month_end, jan_days, jan_plan.prior_days)
    jan_res = validate_roster(jan_input, jan_bad_plan)

    assert jan_res.can_publish is False
    c2_breaches = [v for v in jan_res.breach_violations if v.code == ViolationCode.C2_WEEKLY_OFF_SHORTFALL]
    assert len(c2_breaches) == 1
    assert c2_breaches[0].employee_ids == (1,)
    assert c2_breaches[0].details["week_start"] == "2026-12-28"
    assert c2_breaches[0].details["week_end"] == "2027-01-03"


def test_c2_holiday_without_weekly_off_flag_fails_while_overlap_passes() -> None:
    month_start, month_end = date(2027, 1, 4), date(2027, 1, 10)
    e1 = Employee(1, 1, "Alice")
    p1 = Process(10, 1, 1, "CS", ALL_WEEKDAYS, closed_on_holidays=True, load_units=50)
    holidays = (Holiday(1, date(2027, 1, 6), "Holiday"),)
    assignments = (Assignment(1, 1, 10, AssignmentRole.PRIMARY),)
    rules = (CoverageRule(1, 10, min_staff=1),)

    base_days: dict[tuple[int, date], RosterDay] = {}
    for d in month_dates(month_start, month_end):
        if d == date(2027, 1, 6):
            base_days[(1, d)] = RosterDay(1, d, RosterDayStatus.HOLIDAY, is_weekly_off=False)
        else:
            base_days[(1, d)] = RosterDay(1, d, RosterDayStatus.WORKING, (Duty(10),))

    # Sunday Jan 10 also worked -> 0 weekly offs (holiday without is_weekly_off=True does NOT satisfy C2)
    roster_input = _make_full_week_base(
        month_start, month_end, (e1,), (p1,), assignments, rules, holidays=holidays
    )
    fail_res = validate_roster(roster_input, RosterPlan(month_start, month_end, base_days))
    assert fail_res.can_publish is False
    assert any(v.code == ViolationCode.C2_WEEKLY_OFF_SHORTFALL for v in fail_res.breach_violations)

    # Explicitly designating Jan 6 holiday as is_weekly_off=True satisfies C2 (counted once)
    overlap_days = dict(base_days)
    overlap_days[(1, date(2027, 1, 6))] = RosterDay(1, date(2027, 1, 6), RosterDayStatus.HOLIDAY, is_weekly_off=True)
    pass_res = validate_roster(roster_input, RosterPlan(month_start, month_end, overlap_days))
    assert pass_res.can_publish is True
    assert pass_res.recomputed_weekly_offs[(1, month_start)] == 1


def test_c2_partial_employment_week_exempt_while_c3_still_applies() -> None:
    # Joiner starts Dec 30 2026 -> partial week 2026-12-28..2027-01-03 is exempt from C2,
    # but working Dec 30..Jan 5 (7 consecutive days) still triggers C3 on Jan 5!
    month_start, month_end = date(2027, 1, 1), date(2027, 1, 10)
    joiner = Employee(1, 1, "Joiner", joined_on=date(2026, 12, 30), max_consecutive_days=6)
    p1 = Process(10, 1, 1, "CS", ALL_WEEKDAYS, False, load_units=50)
    assignments = (Assignment(1, 1, 10, AssignmentRole.PRIMARY),)
    rules = (CoverageRule(1, 10, min_staff=1),)

    prior_days = {
        (1, date(2026, 12, 30)): RosterDay(1, date(2026, 12, 30), RosterDayStatus.WORKING, (Duty(10),)),
        (1, date(2026, 12, 31)): RosterDay(1, date(2026, 12, 31), RosterDayStatus.WORKING, (Duty(10),)),
    }
    days: dict[tuple[int, date], RosterDay] = {}
    for d in month_dates(month_start, month_end):
        if d == date(2027, 1, 9):  # weekly off in the full Jan 4..10 week
            days[(1, d)] = RosterDay(1, d, RosterDayStatus.WEEKLY_OFF, is_weekly_off=True)
        else:
            days[(1, d)] = RosterDay(1, d, RosterDayStatus.WORKING, (Duty(10),))

    roster_input = _make_full_week_base(
        month_start, month_end, (joiner,), (p1,), assignments, rules, prior_days=prior_days
    )
    res = validate_roster(roster_input, RosterPlan(month_start, month_end, days, prior_days))

    # No C2 breach for partial week 2026-12-28..2027-01-03!
    assert not any(v.code == ViolationCode.C2_WEEKLY_OFF_SHORTFALL for v in res.violations)
    # C3 triggers continuously across month boundary on Jan 5 (day 7) and Jan 6..8!
    c3_dates = [v.on_date for v in res.breach_violations if v.code == ViolationCode.C3_MAX_CONSECUTIVE_DAYS]
    assert c3_dates[0] == date(2027, 1, 5)


def test_c4_capacity_rejects_125_cover_load_and_enforces_independent_overrides() -> None:
    month_start, month_end = date(2027, 1, 4), date(2027, 1, 10)
    e1 = Employee(1, 1, "Alice", daily_capacity=100)
    p1 = Process(10, 1, 1, "CS", ALL_WEEKDAYS, False, load_units=100)
    p2 = Process(11, 1, 1, "BackupCS", ALL_WEEKDAYS, False, load_units=25)
    assignments = (
        Assignment(1, 1, 10, AssignmentRole.PRIMARY),
        Assignment(2, 1, 11, AssignmentRole.BACKUP),
    )
    rules = (CoverageRule(1, 10, min_staff=1),)  # p2 optional or uncovered -> let's require p2 on Jan 5 too!
    rules_both = (
        CoverageRule(1, 10, min_staff=1),
        CoverageRule(2, 11, min_staff=0),
        CoverageRule(3, 11, min_staff=1, on_date=date(2027, 1, 5)),
    )

    days: dict[tuple[int, date], RosterDay] = {}
    for d in month_dates(month_start, month_end):
        if d.weekday() == 6:
            days[(1, d)] = RosterDay(1, d, RosterDayStatus.WEEKLY_OFF, is_weekly_off=True)
        elif d == date(2027, 1, 5):
            # 100 + 25 (cover) = 125 > 100 (NO 1.25 cover bump!)
            days[(1, d)] = RosterDay(
                1, d, RosterDayStatus.WORKING, (Duty(10), Duty(11, is_cover=True))
            )
        else:
            days[(1, d)] = RosterDay(1, d, RosterDayStatus.WORKING, (Duty(10),))

    roster_input = _make_full_week_base(
        month_start, month_end, (e1,), (p1, p2), assignments, rules_both
    )
    res = validate_roster(roster_input, RosterPlan(month_start, month_end, days))
    assert res.can_publish is False
    # Breaches: C4 on Jan 5 (load 125 > 100) AND C1 on Jan 10 (Alice off, no backup for p1)
    c4 = next(v for v in res.breach_violations if v.code == ViolationCode.C4_CAPACITY_EXCEEDED)
    c1 = next(v for v in res.breach_violations if v.code == ViolationCode.C1_COVERAGE_SHORTFALL)
    assert res.recomputed_daily_loads[(1, date(2027, 1, 5))] == 125
    assert c4.details["excess_units"] == 25

    # Overriding ONLY C4 must NOT resolve C1!
    partial_overrides = {
        c4.violation_key: BreachOverride("Approved overtime load", "mgr-1", datetime(2027, 1, 4, 9, 0)),
    }
    res_partial = validate_roster(
        roster_input, RosterPlan(month_start, month_end, days), overrides=partial_overrides
    )
    assert res_partial.can_publish is False
    assert len(res_partial.unacknowledged_breaches) == 1
    assert res_partial.unacknowledged_breaches[0].code == ViolationCode.C1_COVERAGE_SHORTFALL

    # Incomplete override (blank reason) must NOT unblock C1
    incomplete_overrides = {
        **partial_overrides,
        c1.violation_key: BreachOverride("   ", "mgr-1", datetime(2027, 1, 4, 9, 0)),
    }
    assert (
        validate_roster(
            roster_input, RosterPlan(month_start, month_end, days), overrides=incomplete_overrides
        ).can_publish
        is False
    )

    # Separate complete overrides for BOTH C4 and C1 allow publishing
    full_overrides = {
        c4.violation_key: BreachOverride("Approved overtime load", "mgr-1", datetime(2027, 1, 4, 9, 0)),
        c1.violation_key: BreachOverride("Client agreed reduced Sunday", "mgr-1", datetime(2027, 1, 4, 9, 5)),
    }
    res_full = validate_roster(
        roster_input, RosterPlan(month_start, month_end, days), overrides=full_overrides
    )
    assert res_full.can_publish is True


# ---------------------------------------------------------------------------
# 7. Preferences & pre-check feasibility
# ---------------------------------------------------------------------------


def test_preferences_never_block_publishing() -> None:
    month_start, month_end = date(2027, 1, 4), date(2027, 1, 10)
    e1 = Employee(1, 1, "Primary", daily_capacity=100)
    e2 = Employee(2, 1, "Backup", daily_capacity=100)
    p1 = Process(10, 1, 1, "CS", ALL_WEEKDAYS, False, load_units=50)
    assignments = (
        Assignment(1, 1, 10, AssignmentRole.PRIMARY),
        Assignment(2, 2, 10, AssignmentRole.BACKUP),
    )
    rules = (CoverageRule(1, 10, min_staff=1),)
    prefs = (WeekOffPreference(1, 1, weekday=4, weight=5),)  # Emp 1 prefers Friday off

    days: dict[tuple[int, date], RosterDay] = {}
    for d in month_dates(month_start, month_end):
        if d.weekday() == 6:  # Sunday off instead of preferred Friday -> S1
            days[(1, d)] = RosterDay(1, d, RosterDayStatus.WEEKLY_OFF, is_weekly_off=True)
        else:
            days[(1, d)] = RosterDay(1, d, RosterDayStatus.WORKING, (Duty(10),))

        if d.weekday() == 5:
            days[(2, d)] = RosterDay(2, d, RosterDayStatus.WEEKLY_OFF, is_weekly_off=True)
        elif d.weekday() == 4:
            # Backup works p1 on Friday while Primary is working (on another duty? Here Primary has p1,
            # so let's test S2 cleanly by giving Primary a different process p2 on Friday!)
            days[(2, d)] = RosterDay(2, d, RosterDayStatus.WORKING, (Duty(10, is_cover=True),))
        else:
            days[(2, d)] = RosterDay(2, d, RosterDayStatus.WORKING, (Duty(10, is_cover=True),))

    # Give Primary another process p2 so on Friday Primary works p2 only while Backup covers p1 -> triggers S2
    p2 = Process(11, 1, 1, "ACC", ALL_WEEKDAYS, False, load_units=50)
    assignments_s2 = assignments + (Assignment(3, 1, 11, AssignmentRole.PRIMARY),)
    rules_s2 = rules + (CoverageRule(2, 11, min_staff=0),)
    days[(1, date(2027, 1, 8))] = RosterDay(1, date(2027, 1, 8), RosterDayStatus.WORKING, (Duty(11),))

    roster_input = _make_full_week_base(
        month_start, month_end, (e1, e2), (p1, p2), assignments_s2, rules_s2, preferences=prefs
    )
    baseline = RosterPlan(
        month_start,
        month_end,
        {**days, (2, date(2027, 1, 4)): RosterDay(2, date(2027, 1, 4), RosterDayStatus.WEEKLY_OFF, is_weekly_off=True)},
    )
    res = validate_roster(
        roster_input,
        RosterPlan(month_start, month_end, days),
        published_baseline=baseline,
    )
    assert res.can_publish is True
    pref_codes = {v.code for v in res.preference_violations}
    assert ViolationCode.S1_PREFERRED_OFF_UNMET in pref_codes
    assert ViolationCode.S2_BACKUP_USED_WITH_AVAILABLE_PRIMARY in pref_codes
    assert ViolationCode.S5_PUBLISHED_PLAN_CHANGED in pref_codes


def test_precheck_feasibility_flags_single_primary_7day_and_passes_multi_primary() -> None:
    month_start, month_end = date(2027, 1, 4), date(2027, 1, 10)
    e1 = Employee(1, 1, "P1")
    e2 = Employee(2, 1, "P2")
    p_7d_closed_hol = Process(10, 1, 1, "CS", ALL_WEEKDAYS, closed_on_holidays=True, load_units=50)
    rules = (CoverageRule(1, 10, min_staff=1),)

    single_primary = _make_full_week_base(
        month_start,
        month_end,
        (e1,),
        (p_7d_closed_hol,),
        (Assignment(1, 1, 10, AssignmentRole.PRIMARY),),
        rules,
    )
    pre_fail = precheck_feasibility(single_primary)
    assert any(v.code == ViolationCode.STRUCTURAL_INFEASIBLE for v in pre_fail)

    multi_primary = _make_full_week_base(
        month_start,
        month_end,
        (e1, e2),
        (p_7d_closed_hol,),
        (
            Assignment(1, 1, 10, AssignmentRole.PRIMARY),
            Assignment(2, 2, 10, AssignmentRole.PRIMARY),
        ),
        rules,
    )
    assert precheck_feasibility(multi_primary) == ()


# ---------------------------------------------------------------------------
# 8. Deliberately invalid multi-problem roster (no fail-fast)
# ---------------------------------------------------------------------------


def test_deliberately_invalid_roster_accumulates_all_violations_without_fail_fast() -> None:
    month_start, month_end = date(2027, 1, 4), date(2027, 1, 10)
    e1 = Employee(1, 1, "Alice", daily_capacity=100, max_consecutive_days=6)
    e2 = Employee(2, 1, "Bob", daily_capacity=100)
    p_gen = Process(10, 1, 1, "CS", ALL_WEEKDAYS, False, load_units=80)
    p_eve = Process(11, 1, 2, "Evening", ALL_WEEKDAYS, False, load_units=50)
    p_unassigned = Process(12, 1, 1, "NDR", ALL_WEEKDAYS, False, load_units=20)

    assignments = (
        Assignment(1, 1, 10, AssignmentRole.PRIMARY),
        Assignment(2, 1, 11, AssignmentRole.PRIMARY),
        Assignment(3, 2, 10, AssignmentRole.PRIMARY),
    )
    rules = (
        CoverageRule(1, 10, min_staff=1),
        CoverageRule(2, 11, min_staff=0),
        CoverageRule(3, 12, min_staff=0),
        CoverageRule(4, 12, min_staff=1, on_date=date(2027, 1, 5)),  # C1 gap
    )
    approved_leave = LeaveRequest(
        1, 1, date(2027, 1, 6), date(2027, 1, 6), LeaveType.PLANNED, LeaveStatus.APPROVED
    )
    prefs = (WeekOffPreference(1, 1, weekday=4, weight=5),)

    # 2 consecutive prior working days (Jan 2..3) + Jan 4..8 working = 7 consecutive days -> C3 on Jan 8!
    prior_days = {
        (1, date(2027, 1, 2)): RosterDay(1, date(2027, 1, 2), RosterDayStatus.WORKING, (Duty(10),)),
        (1, date(2027, 1, 3)): RosterDay(1, date(2027, 1, 3), RosterDayStatus.WORKING, (Duty(10),)),
    }
    days: dict[tuple[int, date], RosterDay] = {
        # Jan 4: e1 works p_gen (80) + p_eve (50) = 130 > 100 (C4) AND overlapping shifts (H3)
        (1, date(2027, 1, 4)): RosterDay(
            1, date(2027, 1, 4), RosterDayStatus.WORKING, (Duty(10), Duty(11))
        ),
        # Jan 5: e1 works unassigned p_unassigned (H2) -> also p_unassigned has 0 eligible staff (C1)
        (1, date(2027, 1, 5)): RosterDay(
            1, date(2027, 1, 5), RosterDayStatus.WORKING, (Duty(10), Duty(12))
        ),
        # Jan 6: e1 works on approved leave (H1)
        (1, date(2027, 1, 6)): RosterDay(1, date(2027, 1, 6), RosterDayStatus.WORKING, (Duty(10),)),
        # Jan 7: e1 works normally
        (1, date(2027, 1, 7)): RosterDay(1, date(2027, 1, 7), RosterDayStatus.WORKING, (Duty(10),)),
        # Jan 8 (Fri): e1 works -> 7th consecutive day (C3) AND preferred off day unmet (S1)
        (1, date(2027, 1, 8)): RosterDay(1, date(2027, 1, 8), RosterDayStatus.WORKING, (Duty(10),)),
        # Jan 9 & 10: e1 works all 7 days -> 0 weekly offs in week (C2)
        (1, date(2027, 1, 9)): RosterDay(1, date(2027, 1, 9), RosterDayStatus.WORKING, (Duty(10),)),
        (1, date(2027, 1, 10)): RosterDay(1, date(2027, 1, 10), RosterDayStatus.WORKING, (Duty(10),)),
    }
    for d in month_dates(month_start, month_end):
        if d.weekday() == 6:
            days[(2, d)] = RosterDay(2, d, RosterDayStatus.WEEKLY_OFF, is_weekly_off=True)
        else:
            days[(2, d)] = RosterDay(2, d, RosterDayStatus.WORKING, (Duty(10),))

    # Expect a manual lock on e2 Jan 5 that was unlocked/altered -> H4
    expected_locks = {
        (2, date(2027, 1, 5)): RosterDay(2, date(2027, 1, 5), RosterDayStatus.WORKING, (Duty(10),), locked=True)
    }

    roster_input = _make_full_week_base(
        month_start,
        month_end,
        (e1, e2),
        (p_gen, p_eve, p_unassigned),
        assignments,
        rules,
        shifts=(GENERAL_SHIFT, EVENING_SHIFT),
        leave_requests=(approved_leave,),
        preferences=prefs,
        prior_days=prior_days,
    )
    result = validate_roster(
        roster_input,
        RosterPlan(month_start, month_end, days, prior_days),
        expected_locks=expected_locks,
        claimed_solver_status=SolverStatus.OPTIMAL,
    )

    assert result.can_publish is False
    found_codes = {v.code for v in result.violations}
    assert {
        ViolationCode.H1_WORK_ON_LEAVE,
        ViolationCode.H2_INELIGIBLE_OR_INACTIVE,
        ViolationCode.H3_SHIFT_CONFLICT,
        ViolationCode.H4_LOCK_BROKEN,
        ViolationCode.C1_COVERAGE_SHORTFALL,
        ViolationCode.C2_WEEKLY_OFF_SHORTFALL,
        ViolationCode.C3_MAX_CONSECUTIVE_DAYS,
        ViolationCode.C4_CAPACITY_EXCEEDED,
        ViolationCode.S1_PREFERRED_OFF_UNMET,
    }.issubset(found_codes)
