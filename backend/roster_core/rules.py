"""Pure-Python domain rules (M1) for calendars, demand, availability, eligibility, and capacity."""

from __future__ import annotations

from calendar import monthrange
from datetime import date, timedelta
from typing import AbstractSet, Iterable, Mapping

from roster_core.models import (
    Assignment,
    AssignmentRole,
    BackupCheckResult,
    Brand,
    CalendarWeek,
    CompOffCredit,
    CompOffStatus,
    CoverageRule,
    DomainConfig,
    Duty,
    Employee,
    LeaveRequest,
    LeaveStatus,
    LeaveType,
    MonthWeeks,
    Process,
    RosterDay,
    RosterDayStatus,
    Shift,
)


def parse_operating_weekdays(raw: str | Iterable[int]) -> frozenset[int]:
    """Parse weekday specification (comma-separated string, digit string, or iterable) into 0..6 set."""
    if isinstance(raw, str):
        tokens = [part.strip() for part in raw.split(",")] if "," in raw else list(raw.strip())
        parsed = {int(token) for token in tokens if token != ""}
    else:
        parsed = set()
        for item in raw:
            if isinstance(item, bool) or not isinstance(item, int):
                raise ValueError(f"Weekday must be an integer in 0..6, got {item!r}")
            parsed.add(item)

    for weekday in parsed:
        if not (0 <= weekday <= 6):
            raise ValueError(f"Weekday must be in 0..6 (0=Monday..6=Sunday), got {weekday}")
    return frozenset(parsed)


def month_bounds(year: int, month: int) -> tuple[date, date]:
    """Return inclusive (month_start, month_end) dates for a calendar month."""
    _, last_day = monthrange(year, month)
    return date(year, month, 1), date(year, month, last_day)


def month_dates(month_start: date, month_end: date) -> tuple[date, ...]:
    """Return all dates in [month_start, month_end] inclusive."""
    if month_start > month_end:
        raise ValueError(f"month_start ({month_start}) cannot be after month_end ({month_end})")
    total_days = (month_end - month_start).days + 1
    return tuple(month_start + timedelta(days=offset) for offset in range(total_days))


def monday_sunday_week_for_date(on_date: date, week_start_weekday: int = 0) -> tuple[date, date]:
    """Return inclusive (week_start, week_end) 7-day window containing on_date."""
    if not (0 <= week_start_weekday <= 6):
        raise ValueError(f"week_start_weekday must be in 0..6, got {week_start_weekday}")
    delta = (on_date.weekday() - week_start_weekday) % 7
    week_start = on_date - timedelta(days=delta)
    return week_start, week_start + timedelta(days=6)


def classify_month_weeks(
    month_start: date,
    month_end: date,
    week_start_weekday: int = 0,
) -> MonthWeeks:
    """Partition Mon-Sun weeks touching [month_start, month_end] into evaluable vs deferred.

    A week is evaluated for C2 only if its end day (Sunday for Mon-Sun) falls inside
    [month_start, month_end]. Weeks extending into the following month are deferred and
    marked pending rather than passed.
    """
    if month_start > month_end:
        raise ValueError(f"month_start ({month_start}) cannot be after month_end ({month_end})")

    first_week_start, _ = monday_sunday_week_for_date(month_start, week_start_weekday)
    evaluable: list[CalendarWeek] = []
    deferred: list[CalendarWeek] = []

    cursor = first_week_start
    while cursor <= month_end:
        week_end = cursor + timedelta(days=6)
        dates = tuple(cursor + timedelta(days=i) for i in range(7))
        carry_in = tuple(d for d in dates if d < month_start)
        in_month = tuple(d for d in dates if month_start <= d <= month_end)
        week = CalendarWeek(
            week_start=cursor,
            week_end=week_end,
            dates=dates,
            in_month_dates=in_month,
            carry_in_dates=carry_in,
        )
        if week_end <= month_end:
            evaluable.append(week)
        else:
            deferred.append(week)
        cursor += timedelta(days=7)

    return MonthWeeks(evaluable_weeks=tuple(evaluable), deferred_weeks=tuple(deferred))


def required_prior_days_start(
    month_start: date,
    max_consecutive_days: int = 6,
    week_start_weekday: int = 0,
) -> date:
    """Return the earliest prior-month date needed to evaluate both C2 and C3."""
    first_week_start, _ = monday_sunday_week_for_date(month_start, week_start_weekday)
    c3_start = month_start - timedelta(days=max_consecutive_days)
    return min(first_week_start, c3_start)


def is_employee_active(employee: Employee, on_date: date) -> bool:
    """Return True if employee is active and employed on on_date (inclusive bounds)."""
    if not employee.active:
        return False
    if employee.joined_on is not None and on_date < employee.joined_on:
        return False
    if employee.left_on is not None and on_date > employee.left_on:
        return False
    return True


def is_full_employment_week(employee: Employee, week: CalendarWeek) -> bool:
    """Return True only when employee is actively employed on all 7 days of the week."""
    return all(is_employee_active(employee, day) for day in week.dates)


def is_process_required(
    process: Process,
    brand: Brand,
    on_date: date,
    holiday_dates: AbstractSet[date],
) -> bool:
    """Return True if process requires coverage on on_date."""
    if not brand.active or not process.active:
        return False
    if on_date.weekday() not in process.operating_weekdays:
        return False
    if process.closed_on_holidays and on_date in holiday_dates:
        return False
    return True


def required_headcount(
    process_id: int,
    coverage_rules: Iterable[CoverageRule],
    on_date: date,
    default_if_missing: int | None = None,
) -> int:
    """Resolve minimum staff using date override > weekday override > default rule."""
    effective_rules = [
        rule
        for rule in coverage_rules
        if rule.active
        and rule.process_id == process_id
        and (rule.effective_from is None or rule.effective_from <= on_date)
        and (rule.effective_to is None or on_date <= rule.effective_to)
    ]

    date_rules = [rule for rule in effective_rules if rule.on_date == on_date]
    if date_rules:
        if len(date_rules) > 1:
            raise ValueError(f"Multiple active date coverage rules for process {process_id} on {on_date}")
        return date_rules[0].min_staff

    weekday = on_date.weekday()
    weekday_rules = [
        rule for rule in effective_rules if rule.on_date is None and rule.weekday == weekday
    ]
    if weekday_rules:
        if len(weekday_rules) > 1:
            raise ValueError(
                f"Multiple active weekday ({weekday}) coverage rules for process {process_id} on {on_date}"
            )
        return weekday_rules[0].min_staff

    default_rules = [
        rule for rule in effective_rules if rule.on_date is None and rule.weekday is None
    ]
    if default_rules:
        if len(default_rules) > 1:
            raise ValueError(f"Multiple active default coverage rules for process {process_id} on {on_date}")
        return default_rules[0].min_staff

    if default_if_missing is not None:
        return default_if_missing
    raise ValueError(f"No active coverage rule found for process {process_id} on {on_date}")


def build_demand_map(
    month_start: date,
    month_end: date,
    brands: Mapping[int, Brand],
    processes: Iterable[Process],
    coverage_rules: Iterable[CoverageRule],
    holiday_dates: AbstractSet[date],
    default_if_missing: int | None = None,
) -> dict[tuple[int, date], int]:
    """Compute required headcount for every required (process_id, date) in the month."""
    rules_list = tuple(coverage_rules)
    demand: dict[tuple[int, date], int] = {}
    for day in month_dates(month_start, month_end):
        for process in processes:
            brand = brands.get(process.brand_id)
            if brand is None:
                continue
            if is_process_required(process, brand, day, holiday_dates):
                demand[(process.id, day)] = required_headcount(
                    process.id,
                    rules_list,
                    day,
                    default_if_missing=default_if_missing,
                )
    return demand


def get_approved_leave(
    employee_id: int,
    on_date: date,
    leave_requests: Iterable[LeaveRequest],
) -> LeaveRequest | None:
    """Return the approved leave covering employee_id on on_date, if any."""
    for leave in leave_requests:
        if (
            leave.employee_id == employee_id
            and leave.status == LeaveStatus.APPROVED
            and leave.starts_on <= on_date <= leave.ends_on
        ):
            return leave
    return None


def find_overlapping_leave_requests(
    leave_requests: Iterable[LeaveRequest],
) -> list[tuple[LeaveRequest, LeaveRequest]]:
    """Return pairs of active (non-rejected, non-cancelled) leave requests that overlap."""
    active_leaves = [
        leave
        for leave in leave_requests
        if leave.status not in (LeaveStatus.REJECTED, LeaveStatus.CANCELLED)
    ]
    overlaps: list[tuple[LeaveRequest, LeaveRequest]] = []
    for idx, first in enumerate(active_leaves):
        for second in active_leaves[idx + 1 :]:
            if (
                first.employee_id == second.employee_id
                and first.starts_on <= second.ends_on
                and second.starts_on <= first.ends_on
            ):
                overlaps.append((first, second))
    return overlaps


def compute_compoff_expiry(earned_on: date, expiry_days: int = 60) -> date:
    """Compute inclusive comp-off credit expiry date (earned_on + expiry_days)."""
    if expiry_days < 0:
        raise ValueError("expiry_days must be non-negative")
    return earned_on + timedelta(days=expiry_days)


def is_compoff_credit_valid(
    credit: CompOffCredit,
    use_date: date,
    leave_id: int | None = None,
) -> bool:
    """Return True if credit is manager-approved, unused (or linked to leave_id), and valid on use_date."""
    if credit.status != CompOffStatus.APPROVED:
        return False
    if not (credit.earned_on <= use_date <= credit.expires_on):
        return False
    if credit.used_leave_id is not None and credit.used_leave_id != leave_id:
        return False
    return True


def required_compoff_credits_for_leave(leave: LeaveRequest) -> int:
    """Return number of credits needed for a leave (1 credit per full comp-off day)."""
    if leave.type != LeaveType.COMP_OFF:
        return 0
    return (leave.ends_on - leave.starts_on).days + 1


def compoff_credits_cover_leave(
    leave: LeaveRequest,
    credits: Iterable[CompOffCredit],
) -> tuple[bool, str]:
    """Check whether approved, unexpired credits cover every day of a comp-off leave (1 per day)."""
    if leave.type != LeaveType.COMP_OFF:
        return True, "Not a comp-off leave"

    leave_days = [
        leave.starts_on + timedelta(days=offset)
        for offset in range((leave.ends_on - leave.starts_on).days + 1)
    ]
    employee_credits = [c for c in credits if c.employee_id == leave.employee_id]

    if leave.compoff_credit_ids:
        credit_by_id = {c.id: c for c in employee_credits}
        pool: list[CompOffCredit] = []
        for credit_id in leave.compoff_credit_ids:
            credit = credit_by_id.get(credit_id)
            if credit is None:
                return False, f"Referenced comp-off credit {credit_id} does not belong to employee {leave.employee_id}"
            pool.append(credit)
    else:
        pool = sorted(employee_credits, key=lambda c: (c.expires_on, c.earned_on, c.id))

    if len(pool) < len(leave_days):
        return False, f"Needs {len(leave_days)} comp-off credit(s), only {len(pool)} available"

    used_ids: set[int] = set()
    # Greedily match earlier-expiring valid credits to earlier leave days.
    for day in leave_days:
        matched = next(
            (
                c
                for c in pool
                if c.id not in used_ids and is_compoff_credit_valid(c, day, leave_id=leave.id)
            ),
            None,
        )
        if matched is None:
            return False, f"No approved, unexpired comp-off credit covers {day}"
        used_ids.add(matched.id)

    return True, "Comp-off credits valid"


def is_assignment_effective(assignment: Assignment, on_date: date) -> bool:
    """Return True if assignment is active and effective on on_date."""
    if not assignment.active:
        return False
    if assignment.effective_from is not None and on_date < assignment.effective_from:
        return False
    if assignment.effective_to is not None and on_date > assignment.effective_to:
        return False
    return True


def is_holiday_off_for_employee(
    employee: Employee,
    on_date: date,
    assignments: Iterable[Assignment],
    processes: Mapping[int, Process],
    brands: Mapping[int, Brand],
    holiday_dates: AbstractSet[date],
) -> bool:
    """Business Rule 10: holiday gives time off only if none of employee's assigned processes require them."""
    if not is_employee_active(employee, on_date) or on_date not in holiday_dates:
        return False

    for assignment in assignments:
        if assignment.employee_id != employee.id or not is_assignment_effective(assignment, on_date):
            continue
        process = processes.get(assignment.process_id)
        if process is None:
            continue
        brand = brands.get(process.brand_id)
        if brand is None:
            continue
        if is_process_required(process, brand, on_date, holiday_dates):
            return False

    return True


def is_eligible_for_compoff_earning(
    roster_day: RosterDay,
    holiday_dates: AbstractSet[date],
    required_process_ids_on_date: AbstractSet[int],
) -> bool:
    """Return True if employee actually worked on a scheduled weekly off or operational holiday."""
    if roster_day.status != RosterDayStatus.WORKING or not roster_day.duties:
        return False
    if roster_day.is_weekly_off:
        return True
    if roster_day.on_date in holiday_dates:
        return any(duty.process_id in required_process_ids_on_date for duty in roster_day.duties)
    return False


def max_compoff_credits_for_day(
    roster_day: RosterDay,
    holiday_dates: AbstractSet[date],
    required_process_ids_on_date: AbstractSet[int],
) -> int:
    """Return at most 1 comp-off credit per date (including overlapping holiday + weekly off)."""
    return 1 if is_eligible_for_compoff_earning(roster_day, holiday_dates, required_process_ids_on_date) else 0


def satisfies_weekly_off(roster_day: RosterDay) -> bool:
    """Return True only when the date is explicitly designated as a weekly off (independent of status)."""
    return roster_day.is_weekly_off


def eligible_assignments(
    process_id: int,
    on_date: date,
    assignments: Iterable[Assignment],
    employees: Mapping[int, Employee],
    preferred_pod_id: int | None = None,
) -> list[Assignment]:
    """Return active, date-effective assignments ordered primary-first, same-pod preferred, by priority."""
    candidates: list[tuple[int, int, int, int, Assignment]] = []
    for assignment in assignments:
        if assignment.process_id != process_id or not is_assignment_effective(assignment, on_date):
            continue
        employee = employees.get(assignment.employee_id)
        if employee is None or not is_employee_active(employee, on_date):
            continue
        role_rank = 0 if assignment.role == AssignmentRole.PRIMARY else 1
        pod_rank = (
            0
            if (preferred_pod_id is None or employee.pod_id == preferred_pod_id)
            else 1
        )
        candidates.append((role_rank, pod_rank, assignment.priority, assignment.employee_id, assignment))

    candidates.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    return [item[4] for item in candidates]


def is_employee_eligible_for_process(
    employee_id: int,
    process_id: int,
    on_date: date,
    assignments: Iterable[Assignment],
    employees: Mapping[int, Employee],
) -> bool:
    """Return True if employee_id is active and holds an effective assignment for process_id on on_date."""
    employee = employees.get(employee_id)
    if employee is None or not is_employee_active(employee, on_date):
        return False
    return any(
        assignment.employee_id == employee_id
        and assignment.process_id == process_id
        and is_assignment_effective(assignment, on_date)
        for assignment in assignments
    )


def is_seven_day_process(process: Process) -> bool:
    """Return True if process operates on all seven weekdays (0..6), regardless of holiday closure."""
    return len(process.operating_weekdays) == 7


def _partition_eligible_roles(
    process_id: int,
    on_date: date,
    assignments: Iterable[Assignment],
    employees: Mapping[int, Employee],
) -> tuple[list[Employee], list[Employee]]:
    """Return (eligible_primaries, eligible_backups) for process_id on on_date."""
    primaries: list[Employee] = []
    backups: list[Employee] = []
    seen_primary: set[int] = set()
    seen_backup: set[int] = set()

    for assignment in eligible_assignments(process_id, on_date, assignments, employees):
        emp = employees[assignment.employee_id]
        if assignment.role == AssignmentRole.PRIMARY:
            if emp.id not in seen_primary:
                primaries.append(emp)
                seen_primary.add(emp.id)
        elif emp.id not in seen_backup:
            backups.append(emp)
            seen_backup.add(emp.id)
    return primaries, backups


def evaluate_seven_day_backup_requirement(
    process: Process,
    brand: Brand,
    check_dates: Iterable[date],
    assignments: Iterable[Assignment],
    employees: Mapping[int, Employee],
    coverage_rules: Iterable[CoverageRule],
    holiday_dates: AbstractSet[date],
    default_min_staff: int | None = None,
    week_start_weekday: int = 0,
) -> list[BackupCheckResult]:
    """Verify backup and multi-primary sufficiency for a 7-weekday process.

    Rules enforced:
    - Applies to any active process operating on all 7 weekdays (0..6), regardless of
      whether closed_on_holidays is True or False.
    - If there is exactly 1 eligible, active, date-effective primary on a date, there
      must also be at least 1 eligible, active, date-effective, qualified backup.
    - Multiple eligible primary employees satisfy this requirement without a separately
      designated backup, provided they can maintain minimum coverage across the week
      even after taking their weekly offs.
    """
    if not brand.active or not process.active or not is_seven_day_process(process):
        return []

    dates_list = sorted(set(check_dates))
    if not dates_list:
        return []

    rules_tuple = tuple(coverage_rules)
    assignments_tuple = tuple(assignments)
    results: list[BackupCheckResult] = []
    daily_state: dict[date, tuple[list[Employee], list[Employee], int]] = {}

    for day in dates_list:
        primaries, backups = _partition_eligible_roles(process.id, day, assignments_tuple, employees)
        min_staff = (
            required_headcount(process.id, rules_tuple, day, default_if_missing=default_min_staff)
            if is_process_required(process, brand, day, holiday_dates)
            else 0
        )
        daily_state[day] = (primaries, backups, min_staff)

        p_ids = tuple(e.id for e in primaries)
        b_ids = tuple(e.id for e in backups)

        if len(primaries) == 1 and len(backups) == 0:
            results.append(
                BackupCheckResult(
                    process_id=process.id,
                    is_seven_day=True,
                    satisfied=False,
                    reason=(
                        f"7-weekday process {process.id} has 1 primary ({p_ids[0]}) on {day} "
                        "and no active, date-effective, qualified backup"
                    ),
                    on_date=day,
                    primary_ids=p_ids,
                    backup_ids=b_ids,
                )
            )
            continue

        total_eligible = len({*p_ids, *b_ids})
        if min_staff > total_eligible:
            results.append(
                BackupCheckResult(
                    process_id=process.id,
                    is_seven_day=True,
                    satisfied=False,
                    reason=(
                        f"Process {process.id} requires {min_staff} staff on {day} "
                        f"but only {total_eligible} eligible active employee(s) exist"
                    ),
                    on_date=day,
                    primary_ids=p_ids,
                    backup_ids=b_ids,
                )
            )
            continue

        results.append(
            BackupCheckResult(
                process_id=process.id,
                is_seven_day=True,
                satisfied=True,
                reason="Eligible primaries/backups satisfy daily 7-weekday coverage",
                on_date=day,
                primary_ids=p_ids,
                backup_ids=b_ids,
            )
        )

    # For full 7-day calendar weeks present in check_dates, verify that when no backup
    # is available on any day of the week, multiple primaries alone have enough weekly
    # working capacity (after weekly_offs) to maintain minimum coverage.
    dates_set = set(dates_list)
    seen_week_starts: set[date] = set()
    for day in dates_list:
        week_start, week_end = monday_sunday_week_for_date(day, week_start_weekday)
        if week_start in seen_week_starts:
            continue
        seen_week_starts.add(week_start)
        week_days = [week_start + timedelta(days=i) for i in range(7)]
        if not all(wd in dates_set for wd in week_days):
            continue

        required_person_days = sum(daily_state[wd][2] for wd in week_days)
        if required_person_days == 0:
            continue

        any_backup_in_week = any(len(daily_state[wd][1]) > 0 for wd in week_days)
        if any_backup_in_week:
            continue

        # No backups exist in this week: check primary-only weekly supply vs demand.
        week_primaries: dict[int, Employee] = {}
        available_days_by_primary: dict[int, int] = {}
        for wd in week_days:
            for emp in daily_state[wd][0]:
                week_primaries[emp.id] = emp
                available_days_by_primary[emp.id] = available_days_by_primary.get(emp.id, 0) + 1

        max_primary_work_days = sum(
            max(0, min(available_days_by_primary[emp_id], 7 - emp.weekly_offs))
            for emp_id, emp in week_primaries.items()
        )
        if max_primary_work_days < required_person_days:
            results.append(
                BackupCheckResult(
                    process_id=process.id,
                    is_seven_day=True,
                    satisfied=False,
                    reason=(
                        f"7-weekday process {process.id} week {week_start}..{week_end} needs "
                        f"{required_person_days} staff-days, but primaries without backup can "
                        f"provide at most {max_primary_work_days} after weekly offs"
                    ),
                    on_date=week_start,
                    primary_ids=tuple(sorted(week_primaries)),
                    backup_ids=(),
                )
            )

    return results


def _shift_interval_minutes(shift: Shift) -> tuple[int, int]:
    """Return [start_minute, end_minute) relative to day start, handling midnight wrap."""
    start_m = shift.starts_at.hour * 60 + shift.starts_at.minute
    end_m = shift.ends_at.hour * 60 + shift.ends_at.minute
    if end_m <= start_m:
        end_m += 1440
    return start_m, end_m


def shifts_compatible_same_day(
    shift_a: Shift,
    shift_b: Shift,
    allow_same_shift: bool = True,
) -> bool:
    """Return True if two shifts can be worked by one employee on the same day.

    Multiple processes on the exact same shift (same shift.id) are allowed when
    allow_same_shift is True (capacity is checked separately). Distinct shifts
    must not overlap in time (including midnight wraparound).
    """
    if shift_a.id == shift_b.id:
        return allow_same_shift

    start_a, end_a = _shift_interval_minutes(shift_a)
    start_b, end_b = _shift_interval_minutes(shift_b)

    # Check both direct intervals and 24-hour shifted intervals for wraparound overlap.
    for offset in (-1440, 0, 1440):
        if start_a < (end_b + offset) and (start_b + offset) < end_a:
            return False
    return True


def consecutive_shifts_compatible(
    prev_shift: Shift,
    next_shift: Shift,
    min_rest_minutes: int = 480,
) -> bool:
    """Return True if rest gap between prev_shift (day d) and next_shift (day d+1) meets minimum."""
    _, prev_end = _shift_interval_minutes(prev_shift)
    next_start, _ = _shift_interval_minutes(next_shift)
    rest_minutes = (1440 + next_start) - prev_end
    return rest_minutes >= min_rest_minutes


def daily_load_units(duties: Iterable[Duty], processes: Mapping[int, Process]) -> int:
    """Sum integer load_units across assigned duties."""
    total = 0
    for duty in duties:
        process = processes.get(duty.process_id)
        if process is None:
            raise KeyError(f"Unknown process_id {duty.process_id}")
        total += process.load_units
    return total


def employee_daily_capacity(employee: Employee, config: DomainConfig | None = None) -> int:
    """Return employee's integer daily capacity (no 1.25 backup multiplier)."""
    _ = config
    return employee.daily_capacity


def is_within_daily_capacity(
    employee: Employee,
    duties: Iterable[Duty],
    processes: Mapping[int, Process],
) -> bool:
    """Return True if total integer load_units does not exceed employee.daily_capacity."""
    return daily_load_units(duties, processes) <= employee_daily_capacity(employee)
