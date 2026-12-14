"""Comprehensive pytest suite for M1 pure-Python domain rules."""

from __future__ import annotations

import sys
from datetime import date, time, timedelta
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
    LeaveRequest,
    LeaveStatus,
    LeaveType,
    Process,
    RosterDay,
    RosterDayStatus,
    Shift,
)
from roster_core.rules import (  # noqa: E402
    build_demand_map,
    classify_month_weeks,
    compoff_credits_cover_leave,
    compute_compoff_expiry,
    consecutive_shifts_compatible,
    daily_load_units,
    eligible_assignments,
    employee_daily_capacity,
    evaluate_seven_day_backup_requirement,
    find_overlapping_leave_requests,
    get_approved_leave,
    is_compoff_credit_valid,
    is_employee_active,
    is_employee_eligible_for_process,
    is_full_employment_week,
    is_holiday_off_for_employee,
    is_process_required,
    is_seven_day_process,
    is_within_daily_capacity,
    max_compoff_credits_for_day,
    monday_sunday_week_for_date,
    month_bounds,
    month_dates,
    parse_operating_weekdays,
    required_compoff_credits_for_leave,
    required_headcount,
    required_prior_days_start,
    satisfies_weekly_off,
    shifts_compatible_same_day,
)

ALL_WEEKDAYS = frozenset(range(7))
MON_TO_SAT = frozenset(range(6))


def _emp(
    emp_id: int,
    pod_id: int = 1,
    *,
    daily_capacity: int = 100,
    weekly_offs: int = 1,
    joined_on: date | None = None,
    left_on: date | None = None,
    active: bool = True,
) -> Employee:
    return Employee(
        id=emp_id,
        pod_id=pod_id,
        name=f"Emp-{emp_id}",
        daily_capacity=daily_capacity,
        weekly_offs=weekly_offs,
        joined_on=joined_on,
        left_on=left_on,
        active=active,
    )


def _process(
    process_id: int,
    *,
    brand_id: int = 1,
    shift_id: int = 1,
    weekdays: frozenset[int] = ALL_WEEKDAYS,
    closed_on_holidays: bool = False,
    load_units: int = 50,
    active: bool = True,
) -> Process:
    return Process(
        id=process_id,
        brand_id=brand_id,
        shift_id=shift_id,
        type="CS",
        operating_weekdays=weekdays,
        closed_on_holidays=closed_on_holidays,
        load_units=load_units,
        active=active,
    )


# ---------------------------------------------------------------------------
# 0. Pure-Python isolation & model validation
# ---------------------------------------------------------------------------


def test_m1_has_no_framework_or_solver_imports() -> None:
    forbidden = ("fastapi", "sqlalchemy", "pydantic", "ortools")
    for module_file in (BACKEND_DIR / "roster_core" / "models.py", BACKEND_DIR / "roster_core" / "rules.py"):
        source = module_file.read_text(encoding="utf-8")
        for pkg in forbidden:
            assert pkg not in source


def test_model_validation_rejects_invalid_weekdays_and_ranges() -> None:
    with pytest.raises(ValueError):
        DomainConfig(week_start_weekday=7)
    with pytest.raises(ValueError):
        Process(
            id=1,
            brand_id=1,
            shift_id=1,
            type="CS",
            operating_weekdays=frozenset({7}),
            closed_on_holidays=False,
            load_units=50,
        )
    with pytest.raises(ValueError):
        Employee(id=1, pod_id=1, name="Bad", joined_on=date(2026, 12, 10), left_on=date(2026, 12, 5))
    with pytest.raises(ValueError):
        CoverageRule(id=1, process_id=1, min_staff=1, weekday=0, on_date=date(2026, 12, 1))


def test_parse_operating_weekdays_formats() -> None:
    assert parse_operating_weekdays("0,1,2,3,4,5,6") == ALL_WEEKDAYS
    assert parse_operating_weekdays("012345") == MON_TO_SAT
    assert parse_operating_weekdays([0, 2, 4]) == frozenset({0, 2, 4})
    with pytest.raises(ValueError):
        parse_operating_weekdays("0,7")


# ---------------------------------------------------------------------------
# 1. Monday-Sunday calendar construction
# ---------------------------------------------------------------------------


def test_monday_sunday_calendar_construction() -> None:
    start, end = month_bounds(2026, 11)
    assert start == date(2026, 11, 1)  # Sunday
    assert end == date(2026, 11, 30)  # Monday
    assert len(month_dates(start, end)) == 30

    # 2026-11-01 is Sunday (weekday 6), belonging to 2026-10-26 (Mon) .. 2026-11-01 (Sun).
    wk_start, wk_end = monday_sunday_week_for_date(date(2026, 11, 1))
    assert wk_start == date(2026, 10, 26)
    assert wk_end == date(2026, 11, 1)
    assert wk_start.weekday() == 0
    assert wk_end.weekday() == 6

    weeks = classify_month_weeks(start, end)
    # Sundays in Nov 2026: Nov 1, 8, 15, 22, 29 -> 5 evaluable weeks.
    assert len(weeks.evaluable_weeks) == 5
    assert weeks.evaluable_weeks[0].carry_in_dates == tuple(
        date(2026, 10, d) for d in range(26, 32)
    )
    assert weeks.evaluable_weeks[0].in_month_dates == (date(2026, 11, 1),)
    # 2026-11-30 (Mon) .. 2026-12-06 (Sun) has Sunday in Dec -> deferred.
    assert len(weeks.deferred_weeks) == 1
    assert weeks.deferred_weeks[0].week_start == date(2026, 11, 30)
    assert weeks.deferred_weeks[0].week_end == date(2026, 12, 6)


# ---------------------------------------------------------------------------
# 2. 28 December 2026 - 3 January 2027 cross-month week ownership & carry-in
# ---------------------------------------------------------------------------


def test_dec_2026_defers_cross_month_week_and_jan_2027_owns_it() -> None:
    dec_start, dec_end = month_bounds(2026, 12)
    dec_weeks = classify_month_weeks(dec_start, dec_end)

    # Dec 2026 has Sundays Dec 6, 13, 20, 27 -> 4 evaluable weeks.
    assert [(w.week_start, w.week_end) for w in dec_weeks.evaluable_weeks] == [
        (date(2026, 11, 30), date(2026, 12, 6)),
        (date(2026, 12, 7), date(2026, 12, 13)),
        (date(2026, 12, 14), date(2026, 12, 20)),
        (date(2026, 12, 21), date(2026, 12, 27)),
    ]
    assert dec_weeks.evaluable_weeks[0].carry_in_dates == (date(2026, 11, 30),)

    # 2026-12-28 (Mon) .. 2027-01-03 (Sun) extends into Jan 2027 -> deferred in Dec 2026.
    assert len(dec_weeks.deferred_weeks) == 1
    dec_deferred = dec_weeks.deferred_weeks[0]
    assert dec_deferred.week_start == date(2026, 12, 28)
    assert dec_deferred.week_end == date(2027, 1, 3)
    assert dec_deferred.in_month_dates == (
        date(2026, 12, 28),
        date(2026, 12, 29),
        date(2026, 12, 30),
        date(2026, 12, 31),
    )

    # Jan 2027 has Sundays Jan 3, 10, 17, 24, 31 -> 5 evaluable weeks, 0 deferred.
    jan_start, jan_end = month_bounds(2027, 1)
    jan_weeks = classify_month_weeks(jan_start, jan_end)
    assert len(jan_weeks.evaluable_weeks) == 5
    assert len(jan_weeks.deferred_weeks) == 0

    jan_first = jan_weeks.evaluable_weeks[0]
    assert jan_first.week_start == date(2026, 12, 28)
    assert jan_first.week_end == date(2027, 1, 3)
    assert jan_first.carry_in_dates == (
        date(2026, 12, 28),
        date(2026, 12, 29),
        date(2026, 12, 30),
        date(2026, 12, 31),
    )
    assert jan_first.in_month_dates == (
        date(2027, 1, 1),
        date(2027, 1, 2),
        date(2027, 1, 3),
    )
    assert required_prior_days_start(jan_start, max_consecutive_days=6) == date(2026, 12, 26)


# ---------------------------------------------------------------------------
# 3. Partial employment weeks
# ---------------------------------------------------------------------------


def test_partial_employment_weeks_and_inclusive_active_bounds() -> None:
    jan_weeks = classify_month_weeks(date(2027, 1, 1), date(2027, 1, 31))
    cross_week = jan_weeks.evaluable_weeks[0]  # 2026-12-28 .. 2027-01-03
    second_week = jan_weeks.evaluable_weeks[1]  # 2027-01-04 .. 2027-01-10

    full_emp = _emp(1, joined_on=date(2026, 12, 1))
    joiner_mid_cross_week = _emp(2, joined_on=date(2026, 12, 30))
    leaver_mid_cross_week = _emp(3, left_on=date(2027, 1, 2))
    inactive_emp = _emp(4, active=False)

    assert is_full_employment_week(full_emp, cross_week) is True
    assert is_full_employment_week(joiner_mid_cross_week, cross_week) is False
    assert is_full_employment_week(joiner_mid_cross_week, second_week) is True
    assert is_full_employment_week(leaver_mid_cross_week, cross_week) is False
    assert is_full_employment_week(inactive_emp, cross_week) is False

    # Inclusive join/leave bounds
    assert is_employee_active(joiner_mid_cross_week, date(2026, 12, 29)) is False
    assert is_employee_active(joiner_mid_cross_week, date(2026, 12, 30)) is True
    assert is_employee_active(leaver_mid_cross_week, date(2027, 1, 2)) is True
    assert is_employee_active(leaver_mid_cross_week, date(2027, 1, 3)) is False


# ---------------------------------------------------------------------------
# 4. Seven-day processes with one primary requiring backup even if closed on holidays
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("closed_on_holidays", [False, True])
def test_seven_day_single_primary_requires_backup_regardless_of_holidays(
    closed_on_holidays: bool,
) -> None:
    brand = Brand(id=1, name="BrandA")
    proc = _process(10, weekdays=ALL_WEEKDAYS, closed_on_holidays=closed_on_holidays)
    assert is_seven_day_process(proc) is True

    employees = {1: _emp(1), 2: _emp(2, pod_id=2)}  # cross-pod backup allowed
    rules = [CoverageRule(id=1, process_id=10, min_staff=1)]
    check_days = [date(2026, 12, 7) + timedelta(days=i) for i in range(7)]
    holidays = {date(2026, 12, 10)}

    only_primary = [Assignment(id=1, employee_id=1, process_id=10, role=AssignmentRole.PRIMARY)]
    fail_results = evaluate_seven_day_backup_requirement(
        proc, brand, check_days, only_primary, employees, rules, holidays
    )
    assert any(not r.satisfied for r in fail_results)

    with_cross_pod_backup = [
        *only_primary,
        Assignment(id=2, employee_id=2, process_id=10, role=AssignmentRole.BACKUP),
    ]
    pass_results = evaluate_seven_day_backup_requirement(
        proc, brand, check_days, with_cross_pod_backup, employees, rules, holidays
    )
    assert all(r.satisfied for r in pass_results)


# ---------------------------------------------------------------------------
# 5. Multiple-primary coverage without a separately designated backup
# ---------------------------------------------------------------------------


def test_multiple_primaries_satisfy_seven_day_rule_only_if_min_coverage_maintained() -> None:
    brand = Brand(id=1, name="BrandB")
    proc = _process(20, weekdays=ALL_WEEKDAYS, closed_on_holidays=False)
    employees = {1: _emp(1), 2: _emp(2), 3: _emp(3)}
    check_days = [date(2026, 12, 7) + timedelta(days=i) for i in range(7)]
    two_primaries = [
        Assignment(id=1, employee_id=1, process_id=20, role=AssignmentRole.PRIMARY),
        Assignment(id=2, employee_id=2, process_id=20, role=AssignmentRole.PRIMARY),
    ]

    # 2 primaries (each works <= 6 days/week => 12 staff-days) can maintain min_staff=1 (7 needed).
    res_min_1 = evaluate_seven_day_backup_requirement(
        proc,
        brand,
        check_days,
        two_primaries,
        employees,
        [CoverageRule(id=1, process_id=20, min_staff=1)],
        set(),
    )
    assert all(r.satisfied for r in res_min_1)

    # 2 primaries CANNOT maintain min_staff=2 across a 7-day week without a backup (12 < 14).
    res_min_2 = evaluate_seven_day_backup_requirement(
        proc,
        brand,
        check_days,
        two_primaries,
        employees,
        [CoverageRule(id=1, process_id=20, min_staff=2)],
        set(),
    )
    assert any(not r.satisfied for r in res_min_2)

    # Adding a 3rd primary (18 >= 14) satisfies min_staff=2 without a separate backup.
    three_primaries = [
        *two_primaries,
        Assignment(id=3, employee_id=3, process_id=20, role=AssignmentRole.PRIMARY),
    ]
    res_three = evaluate_seven_day_backup_requirement(
        proc,
        brand,
        check_days,
        three_primaries,
        employees,
        [CoverageRule(id=1, process_id=20, min_staff=2)],
        set(),
    )
    assert all(r.satisfied for r in res_three)


# ---------------------------------------------------------------------------
# 6. Date-effective backup eligibility & assignment ordering
# ---------------------------------------------------------------------------


def test_date_effective_backup_eligibility_and_ordering() -> None:
    brand = Brand(id=1, name="BrandC")
    proc = _process(30, weekdays=ALL_WEEKDAYS, closed_on_holidays=False)
    rules = [CoverageRule(id=1, process_id=30, min_staff=1)]

    # Backup 2 is active only Dec 7..10; Backup 3 is inactive; Backup 4 joined Dec 11 (same pod).
    employees = {
        1: _emp(1, pod_id=1),
        2: _emp(2, pod_id=2),
        3: _emp(3, pod_id=1, active=False),
        4: _emp(4, pod_id=1, joined_on=date(2026, 12, 11)),
    }
    assignments = [
        Assignment(id=1, employee_id=1, process_id=30, role=AssignmentRole.PRIMARY),
        Assignment(
            id=2,
            employee_id=2,
            process_id=30,
            role=AssignmentRole.BACKUP,
            priority=2,
            effective_from=date(2026, 12, 7),
            effective_to=date(2026, 12, 10),
        ),
        Assignment(id=3, employee_id=3, process_id=30, role=AssignmentRole.BACKUP, priority=1),
        Assignment(id=4, employee_id=4, process_id=30, role=AssignmentRole.BACKUP, priority=1),
    ]

    # Dec 10: Primary 1 + Backup 2 eligible; Backup 3 inactive; Backup 4 not joined yet.
    eligible_dec10 = eligible_assignments(30, date(2026, 12, 10), assignments, employees, preferred_pod_id=1)
    assert [a.employee_id for a in eligible_dec10] == [1, 2]
    assert is_employee_eligible_for_process(2, 30, date(2026, 12, 10), assignments, employees) is True
    assert is_employee_eligible_for_process(2, 30, date(2026, 12, 11), assignments, employees) is False
    assert is_employee_eligible_for_process(4, 30, date(2026, 12, 11), assignments, employees) is True

    # Dec 7..13 has continuous coverage (Backup 2 covers Dec 7..10, Backup 4 covers Dec 11..13).
    res_ok = evaluate_seven_day_backup_requirement(
        proc,
        brand,
        [date(2026, 12, d) for d in range(7, 14)],
        assignments,
        employees,
        rules,
        set(),
    )
    assert all(r.satisfied for r in res_ok)

    # Without Backup 4, Dec 11 fails because Backup 2's assignment expired on Dec 10.
    res_expired = evaluate_seven_day_backup_requirement(
        proc,
        brand,
        [date(2026, 12, 10), date(2026, 12, 11)],
        assignments[:3],
        employees,
        rules,
        set(),
    )
    assert res_expired[0].satisfied is True
    assert res_expired[1].satisfied is False


def test_eligible_assignments_prefer_primary_then_same_pod_then_priority() -> None:
    employees = {
        1: _emp(1, pod_id=1),
        2: _emp(2, pod_id=2),
        3: _emp(3, pod_id=1),
        4: _emp(4, pod_id=2),
    }
    assignments = [
        Assignment(id=1, employee_id=2, process_id=10, role=AssignmentRole.BACKUP, priority=1),
        Assignment(id=2, employee_id=4, process_id=10, role=AssignmentRole.BACKUP, priority=2),
        Assignment(id=3, employee_id=3, process_id=10, role=AssignmentRole.BACKUP, priority=5),
        Assignment(id=4, employee_id=1, process_id=10, role=AssignmentRole.PRIMARY, priority=10),
    ]
    ordered = eligible_assignments(10, date(2026, 12, 15), assignments, employees, preferred_pod_id=1)
    assert [a.employee_id for a in ordered] == [1, 3, 2, 4]


# ---------------------------------------------------------------------------
# 7. Process demand, availability, comp-off, shifts, and integer capacity
# ---------------------------------------------------------------------------


def test_process_required_and_coverage_rule_precedence() -> None:
    active_brand = Brand(id=1, name="B1", active=True)
    inactive_brand = Brand(id=2, name="B2", active=False)
    proc_closed_hol = _process(1, brand_id=1, weekdays=MON_TO_SAT, closed_on_holidays=True)
    proc_open_hol = _process(2, brand_id=1, weekdays=ALL_WEEKDAYS, closed_on_holidays=False)
    proc_inactive_brand = _process(3, brand_id=2, weekdays=ALL_WEEKDAYS, closed_on_holidays=False)

    holidays = {date(2026, 12, 25)}  # Friday
    assert is_process_required(proc_closed_hol, active_brand, date(2026, 12, 24), holidays) is True
    assert is_process_required(proc_closed_hol, active_brand, date(2026, 12, 25), holidays) is False
    assert is_process_required(proc_closed_hol, active_brand, date(2026, 12, 27), holidays) is False  # Sun
    assert is_process_required(proc_open_hol, active_brand, date(2026, 12, 25), holidays) is True
    assert is_process_required(proc_inactive_brand, inactive_brand, date(2026, 12, 24), holidays) is False

    rules = [
        CoverageRule(id=1, process_id=1, min_staff=1),
        CoverageRule(id=2, process_id=1, min_staff=2, weekday=4),  # Friday override
        CoverageRule(id=3, process_id=1, min_staff=3, on_date=date(2026, 12, 18)),  # Specific Friday
        CoverageRule(id=4, process_id=1, min_staff=5, on_date=date(2026, 12, 18), active=False),
    ]
    assert required_headcount(1, rules, date(2026, 12, 17)) == 1  # Thursday -> default
    assert required_headcount(1, rules, date(2026, 12, 11)) == 2  # Friday -> weekday
    assert required_headcount(1, rules, date(2026, 12, 18)) == 3  # Date override wins

    demand = build_demand_map(
        date(2026, 12, 17),
        date(2026, 12, 18),
        {1: active_brand},
        [proc_closed_hol],
        rules,
        holidays,
    )
    assert demand == {(1, date(2026, 12, 17)): 1, (1, date(2026, 12, 18)): 3}

    # Ambiguous overlap at same precedence level raises ValueError
    with pytest.raises(ValueError):
        required_headcount(
            1,
            [
                CoverageRule(id=10, process_id=1, min_staff=1),
                CoverageRule(id=11, process_id=1, min_staff=2),
            ],
            date(2026, 12, 1),
        )


def test_leave_overlap_holiday_off_and_independent_weekly_off() -> None:
    l1 = LeaveRequest(1, 1, date(2026, 12, 10), date(2026, 12, 12), LeaveType.PLANNED, LeaveStatus.APPROVED)
    l2 = LeaveRequest(2, 1, date(2026, 12, 12), date(2026, 12, 14), LeaveType.PLANNED, LeaveStatus.PENDING)
    l3 = LeaveRequest(3, 1, date(2026, 12, 11), date(2026, 12, 11), LeaveType.PLANNED, LeaveStatus.REJECTED)

    assert get_approved_leave(1, date(2026, 12, 11), [l1, l2, l3]) == l1
    assert get_approved_leave(1, date(2026, 12, 13), [l1, l2, l3]) is None
    assert find_overlapping_leave_requests([l1, l2, l3]) == [(l1, l2)]

    brand = Brand(1, "B1")
    proc_closed = _process(1, closed_on_holidays=True)
    proc_open = _process(2, closed_on_holidays=False)
    emp1 = _emp(1)
    emp2 = _emp(2)
    holidays = {date(2026, 12, 25)}
    assignments = [
        Assignment(1, 1, 1, AssignmentRole.PRIMARY),
        Assignment(2, 2, 1, AssignmentRole.PRIMARY),
        Assignment(3, 2, 2, AssignmentRole.PRIMARY),
    ]
    processes = {1: proc_closed, 2: proc_open}
    brands = {1: brand}

    # Emp 1 only has a holiday-closed process -> gets holiday off.
    assert is_holiday_off_for_employee(emp1, date(2026, 12, 25), assignments, processes, brands, holidays) is True
    # Emp 2 also has an open-on-holiday process -> does not get holiday off.
    assert is_holiday_off_for_employee(emp2, date(2026, 12, 25), assignments, processes, brands, holidays) is False

    # Independent weekly-off designation vs holiday status
    holiday_only = RosterDay(1, date(2026, 12, 25), RosterDayStatus.HOLIDAY, is_weekly_off=False)
    holiday_and_wo = RosterDay(1, date(2026, 12, 25), RosterDayStatus.HOLIDAY, is_weekly_off=True)
    assert satisfies_weekly_off(holiday_only) is False
    assert satisfies_weekly_off(holiday_and_wo) is True


def test_compoff_earning_expiry_and_consumption() -> None:
    earned = date(2026, 10, 1)
    expiry = compute_compoff_expiry(earned, expiry_days=60)
    assert expiry == date(2026, 11, 30)

    approved_credit = CompOffCredit(
        id=1,
        employee_id=1,
        earned_on=earned,
        expires_on=expiry,
        status=CompOffStatus.APPROVED,
        approved_by=99,
    )
    pending_credit = CompOffCredit(
        id=2,
        employee_id=1,
        earned_on=earned,
        expires_on=expiry,
        status=CompOffStatus.PENDING,
    )

    # Inclusive of expiry date (day 60 valid, day 61 expired)
    assert is_compoff_credit_valid(approved_credit, date(2026, 11, 30)) is True
    assert is_compoff_credit_valid(approved_credit, date(2026, 12, 1)) is False
    assert is_compoff_credit_valid(approved_credit, date(2026, 9, 30)) is False
    assert is_compoff_credit_valid(pending_credit, date(2026, 11, 15)) is False

    # 1 credit per full comp-off day
    two_day_compoff = LeaveRequest(
        id=10,
        employee_id=1,
        starts_on=date(2026, 11, 20),
        ends_on=date(2026, 11, 21),
        type=LeaveType.COMP_OFF,
        status=LeaveStatus.APPROVED,
    )
    assert required_compoff_credits_for_leave(two_day_compoff) == 2
    ok_one, _ = compoff_credits_cover_leave(two_day_compoff, [approved_credit])
    assert ok_one is False

    second_credit = CompOffCredit(
        id=3,
        employee_id=1,
        earned_on=date(2026, 10, 5),
        expires_on=compute_compoff_expiry(date(2026, 10, 5)),
        status=CompOffStatus.APPROVED,
        approved_by=99,
    )
    ok_two, _ = compoff_credits_cover_leave(two_day_compoff, [approved_credit, second_credit])
    assert ok_two is True

    # Earning rules: max 1 credit per date even when weekly off overlaps operational holiday
    holidays = {date(2026, 12, 25)}
    worked_overlap = RosterDay(
        employee_id=1,
        on_date=date(2026, 12, 25),
        status=RosterDayStatus.WORKING,
        duties=(Duty(process_id=1),),
        is_weekly_off=True,
    )
    off_on_holiday = RosterDay(
        employee_id=1,
        on_date=date(2026, 12, 25),
        status=RosterDayStatus.HOLIDAY,
        duties=(),
        is_weekly_off=True,
    )
    assert max_compoff_credits_for_day(worked_overlap, holidays, {1}) == 1
    assert max_compoff_credits_for_day(off_on_holiday, holidays, {1}) == 0


def test_shifts_and_integer_capacity_without_cover_bump() -> None:
    general = Shift(1, "General", time(9, 0), time(18, 0))
    general_clone = Shift(2, "General-Alt", time(9, 0), time(18, 0))
    evening = Shift(3, "Evening", time(18, 0), time(23, 0))
    night = Shift(4, "Night", time(22, 0), time(6, 0))
    early = Shift(5, "Early", time(5, 0), time(13, 0))

    # Same shift_id allows multiple processes within capacity
    assert shifts_compatible_same_day(general, general) is True
    # Distinct shifts with overlapping times are incompatible
    assert shifts_compatible_same_day(general, general_clone) is False
    assert shifts_compatible_same_day(general, evening) is True
    assert shifts_compatible_same_day(night, early) is False

    # Consecutive-day rest check
    assert consecutive_shifts_compatible(general, general, min_rest_minutes=480) is True
    assert consecutive_shifts_compatible(night, general, min_rest_minutes=480) is False  # 06:00->09:00 = 3h

    # Integer capacity: 100 units, NO 1.25 cover bump
    emp = _emp(1, daily_capacity=100)
    processes = {
        1: _process(1, load_units=60),
        2: _process(2, load_units=40),
        3: _process(3, load_units=25),
    }
    duties_100 = (Duty(process_id=1, is_cover=False), Duty(process_id=2, is_cover=True))
    duties_125 = (
        Duty(process_id=1, is_cover=False),
        Duty(process_id=2, is_cover=False),
        Duty(process_id=3, is_cover=True),
    )
    assert employee_daily_capacity(emp) == 100
    assert daily_load_units(duties_100, processes) == 100
    assert is_within_daily_capacity(emp, duties_100, processes) is True
    assert daily_load_units(duties_125, processes) == 125
    assert is_within_daily_capacity(emp, duties_125, processes) is False
