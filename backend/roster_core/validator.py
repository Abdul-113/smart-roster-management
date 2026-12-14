"""Independent pure-Python roster validator (M2).

Recomputes all demand, eligibility, leave/comp-off validity, coverage, shift
compatibility, integer workload capacity, weekly-off compliance, consecutive
working days, and manual lock integrity from authoritative inputs without
reusing solver logic or trusting cached statuses.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Mapping

from roster_core.models import (
    AssignmentRole,
    CompOffCredit,
    Duty,
    Employee,
    LeaveType,
    Process,
    RosterDay,
    RosterDayStatus,
    RosterInput,
    RosterPlan,
    SolverStatus,
    ViolationCode,
    ViolationSeverity,
)
from roster_core.rules import (
    build_demand_map,
    classify_month_weeks,
    compoff_credits_cover_leave,
    consecutive_shifts_compatible,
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
    month_dates,
    satisfies_weekly_off,
    shifts_compatible_same_day,
)


@dataclass(frozen=True)
class BreachOverride:
    """Manager-recorded override attached to a single BREACH violation."""

    override_reason: str
    override_by: int | str
    override_at: datetime

    def is_valid(self) -> bool:
        """Return True only when reason, user, and timestamp are all present."""
        if not isinstance(self.override_reason, str) or not self.override_reason.strip():
            return False
        if isinstance(self.override_by, bool):
            return False
        if isinstance(self.override_by, str):
            if not self.override_by.strip():
                return False
        elif not isinstance(self.override_by, int):
            return False
        if not isinstance(self.override_at, datetime):
            return False
        return True


@dataclass(frozen=True)
class Violation:
    """Single independently detected validation finding."""

    code: ViolationCode
    severity: ViolationSeverity
    on_date: date
    message: str
    process_id: int | None = None
    employee_ids: tuple[int, ...] = ()
    details: dict[str, object] = field(default_factory=dict)
    involves_lock: bool = False
    violation_key: str = ""
    override: BreachOverride | None = None

    @property
    def is_overridden(self) -> bool:
        """Return True only for BREACH violations with a valid manager override."""
        return (
            self.severity == ViolationSeverity.BREACH
            and self.override is not None
            and self.override.is_valid()
        )


@dataclass(frozen=True)
class PendingCheck:
    """Deferred validation check (e.g. C2 week ending in the following month)."""

    code: ViolationCode
    employee_id: int
    week_start: date
    week_end: date
    status: str = "pending"
    reason: str = ""


@dataclass(frozen=True)
class ValidationResult:
    """Complete validation output with independent recomputations and publish gate."""

    violations: tuple[Violation, ...]
    pending_checks: tuple[PendingCheck, ...]
    recomputed_coverage: dict[tuple[int, date], int]
    recomputed_daily_loads: dict[tuple[int, date], int]
    recomputed_weekly_offs: dict[tuple[int, date], int]
    can_publish: bool
    claimed_solver_status: SolverStatus | None = None

    @property
    def hard_violations(self) -> tuple[Violation, ...]:
        return tuple(v for v in self.violations if v.severity == ViolationSeverity.HARD)

    @property
    def breach_violations(self) -> tuple[Violation, ...]:
        return tuple(v for v in self.violations if v.severity == ViolationSeverity.BREACH)

    @property
    def unacknowledged_breaches(self) -> tuple[Violation, ...]:
        return tuple(
            v
            for v in self.violations
            if v.severity == ViolationSeverity.BREACH and not v.is_overridden
        )

    @property
    def preference_violations(self) -> tuple[Violation, ...]:
        return tuple(v for v in self.violations if v.severity == ViolationSeverity.PREFERENCE)


def make_violation_key(
    code: ViolationCode,
    on_date: date,
    *,
    process_id: int | None = None,
    employee_ids: tuple[int, ...] = (),
    scope: str | None = None,
) -> str:
    """Build a deterministic per-violation key so overrides never leak across violations."""
    emp_part = ",".join(str(eid) for eid in sorted(employee_ids))
    parts = [code.value, on_date.isoformat(), f"p={process_id if process_id is not None else '-'}", f"e={emp_part or '-'}"]
    if scope:
        parts.append(f"s={scope}")
    return ":".join(parts)


def _merge_prior_days(
    roster_input: RosterInput,
    roster_plan: RosterPlan,
) -> dict[tuple[int, date], RosterDay]:
    """Merge prior-month days, preferring plan carry-in if both exist."""
    merged = dict(roster_input.prior_days)
    merged.update(roster_plan.prior_days)
    return merged


def _build_violation(
    code: ViolationCode,
    severity: ViolationSeverity,
    on_date: date,
    message: str,
    *,
    process_id: int | None = None,
    employee_ids: tuple[int, ...] = (),
    details: dict[str, object] | None = None,
    involves_lock: bool = False,
    scope: str | None = None,
    overrides: Mapping[str, BreachOverride] | None = None,
) -> Violation:
    """Create a Violation and bind a matching BREACH override only when valid."""
    key = make_violation_key(
        code,
        on_date,
        process_id=process_id,
        employee_ids=employee_ids,
        scope=scope,
    )
    bound_override: BreachOverride | None = None
    if severity == ViolationSeverity.BREACH and overrides is not None:
        candidate = overrides.get(key)
        if candidate is not None and candidate.is_valid():
            bound_override = candidate

    return Violation(
        code=code,
        severity=severity,
        on_date=on_date,
        message=message,
        process_id=process_id,
        employee_ids=tuple(employee_ids),
        details=dict(details or {}),
        involves_lock=involves_lock,
        violation_key=key,
        override=bound_override,
    )


def precheck_feasibility(roster_input: RosterInput) -> tuple[Violation, ...]:
    """Detect structural infeasibilities and invalid inputs before solving."""
    violations: list[Violation] = []
    emp_by_id = {e.id: e for e in roster_input.employees}
    brand_by_id = {b.id: b for b in roster_input.brands}
    holiday_dates = {h.on_date for h in roster_input.holidays}
    month_days = month_dates(roster_input.month_start, roster_input.month_end)

    # Overlapping non-rejected leave requests
    for first, second in find_overlapping_leave_requests(roster_input.leave_requests):
        violations.append(
            _build_violation(
                ViolationCode.INVALID_DAY_STATE,
                ViolationSeverity.HARD,
                max(first.starts_on, second.starts_on),
                (
                    f"Employee {first.employee_id} has overlapping leave requests "
                    f"#{first.id} ({first.starts_on}..{first.ends_on}) and "
                    f"#{second.id} ({second.starts_on}..{second.ends_on})"
                ),
                employee_ids=(first.employee_id,),
                details={"leave_ids": (first.id, second.id)},
                scope=f"overlap-{first.id}-{second.id}",
            )
        )

    # Approved comp-off leave without valid approved unexpired credits
    for leave in roster_input.leave_requests:
        if leave.type == LeaveType.COMP_OFF and leave.status.value == "approved":
            ok, reason = compoff_credits_cover_leave(leave, roster_input.compoff_credits)
            if not ok:
                violations.append(
                    _build_violation(
                        ViolationCode.INVALID_COMPOFF_USAGE,
                        ViolationSeverity.HARD,
                        leave.starts_on,
                        f"Employee {leave.employee_id} comp-off leave #{leave.id} invalid: {reason}",
                        employee_ids=(leave.employee_id,),
                        details={"leave_id": leave.id, "reason": reason},
                        scope=f"leave-{leave.id}",
                    )
                )

    # 7-weekday process backup / multi-primary coverage sufficiency
    for process in roster_input.processes:
        brand = brand_by_id.get(process.brand_id)
        if brand is None:
            continue
        checks = evaluate_seven_day_backup_requirement(
            process,
            brand,
            month_days,
            roster_input.assignments,
            emp_by_id,
            roster_input.coverage_rules,
            holiday_dates,
            week_start_weekday=roster_input.config.week_start_weekday,
        )
        for check in checks:
            if not check.satisfied and check.on_date is not None:
                violations.append(
                    _build_violation(
                        ViolationCode.STRUCTURAL_INFEASIBLE,
                        ViolationSeverity.HARD,
                        check.on_date,
                        check.reason,
                        process_id=process.id,
                        employee_ids=check.primary_ids + check.backup_ids,
                        details={
                            "primary_ids": check.primary_ids,
                            "backup_ids": check.backup_ids,
                        },
                        scope="seven-day-backup",
                    )
                )

    # Process-day eligible supply vs demand (structural and after approved leave)
    demand = build_demand_map(
        roster_input.month_start,
        roster_input.month_end,
        brand_by_id,
        roster_input.processes,
        roster_input.coverage_rules,
        holiday_dates,
    )
    for (process_id, day), min_staff in sorted(demand.items(), key=lambda item: (item[0][1], item[0][0])):
        eligible = eligible_assignments(process_id, day, roster_input.assignments, emp_by_id)
        eligible_emp_ids = tuple(dict.fromkeys(a.employee_id for a in eligible))
        if len(eligible_emp_ids) < min_staff:
            violations.append(
                _build_violation(
                    ViolationCode.STRUCTURAL_INFEASIBLE,
                    ViolationSeverity.HARD,
                    day,
                    (
                        f"Process {process_id} on {day} requires {min_staff} staff, "
                        f"but only {len(eligible_emp_ids)} eligible active employee(s) exist"
                    ),
                    process_id=process_id,
                    employee_ids=eligible_emp_ids,
                    details={"required": min_staff, "eligible_count": len(eligible_emp_ids)},
                    scope="min-staff-vs-eligible",
                )
            )
            continue

        available_ids = tuple(
            eid
            for eid in eligible_emp_ids
            if get_approved_leave(eid, day, roster_input.leave_requests) is None
        )
        if len(available_ids) < min_staff:
            violations.append(
                _build_violation(
                    ViolationCode.STRUCTURAL_INFEASIBLE,
                    ViolationSeverity.HARD,
                    day,
                    (
                        f"Process {process_id} on {day} requires {min_staff} staff, "
                        f"but approved leave leaves only {len(available_ids)} available employee(s)"
                    ),
                    process_id=process_id,
                    employee_ids=eligible_emp_ids,
                    details={
                        "required": min_staff,
                        "eligible_count": len(eligible_emp_ids),
                        "available_after_leave": len(available_ids),
                    },
                    scope="min-staff-after-leave",
                )
            )

    return tuple(violations)


def _check_day_state_and_hard_rules(
    roster_input: RosterInput,
    roster_plan: RosterPlan,
    prior_days: Mapping[tuple[int, date], RosterDay],
    emp_by_id: Mapping[int, Employee],
    brand_by_id: Mapping[int, object],
    process_by_id: Mapping[int, Process],
    shift_by_id: Mapping[int, object],
    holiday_dates: set[date],
    expected_locks: Mapping[tuple[int, date], RosterDay] | None,
    overrides: Mapping[str, BreachOverride] | None,
) -> tuple[list[Violation], dict[tuple[int, date], int]]:
    """Independently check day consistency, H1-H4, comp-offs, and daily load/C4."""
    violations: list[Violation] = []
    recomputed_loads: dict[tuple[int, date], int] = {}
    all_days = month_dates(roster_input.month_start, roster_input.month_end)
    config = roster_input.config

    # 1. Input leave integrity
    for first, second in find_overlapping_leave_requests(roster_input.leave_requests):
        violations.append(
            _build_violation(
                ViolationCode.INVALID_DAY_STATE,
                ViolationSeverity.HARD,
                max(first.starts_on, second.starts_on),
                (
                    f"Overlapping leave requests #{first.id} and #{second.id} "
                    f"for employee {first.employee_id}"
                ),
                employee_ids=(first.employee_id,),
                details={"leave_ids": (first.id, second.id)},
                scope=f"overlap-{first.id}-{second.id}",
            )
        )

    # Track comp-off credit usage per employee so one credit cannot cover multiple days.
    credits_by_emp: dict[int, list[CompOffCredit]] = defaultdict(list)
    for credit in roster_input.compoff_credits:
        credits_by_emp[credit.employee_id].append(credit)
    consumed_credit_ids_by_emp: dict[int, set[int]] = defaultdict(set)

    # Validate explicit approved comp-off leaves against credits
    for leave in roster_input.leave_requests:
        if leave.type == LeaveType.COMP_OFF and leave.status.value == "approved":
            ok, reason = compoff_credits_cover_leave(leave, roster_input.compoff_credits)
            if not ok:
                violations.append(
                    _build_violation(
                        ViolationCode.INVALID_COMPOFF_USAGE,
                        ViolationSeverity.HARD,
                        leave.starts_on,
                        f"Employee {leave.employee_id} approved comp-off leave #{leave.id} invalid: {reason}",
                        employee_ids=(leave.employee_id,),
                        details={"leave_id": leave.id, "reason": reason},
                        scope=f"leave-{leave.id}",
                    )
                )

    # 2. Daily checks per employee & date
    for emp in roster_input.employees:
        for day in all_days:
            roster_day = roster_plan.days.get((emp.id, day))
            active = is_employee_active(emp, day)

            if roster_day is None:
                if active:
                    violations.append(
                        _build_violation(
                            ViolationCode.INVALID_DAY_STATE,
                            ViolationSeverity.HARD,
                            day,
                            f"Missing roster entry for active employee {emp.id} ({emp.name}) on {day}",
                            employee_ids=(emp.id,),
                            scope="missing-day",
                        )
                    )
                continue

            if roster_day.employee_id != emp.id or roster_day.on_date != day:
                violations.append(
                    _build_violation(
                        ViolationCode.INVALID_DAY_STATE,
                        ViolationSeverity.HARD,
                        day,
                        f"RosterDay key ({emp.id}, {day}) mismatches payload ({roster_day.employee_id}, {roster_day.on_date})",
                        employee_ids=(emp.id,),
                        involves_lock=roster_day.locked,
                        scope="key-mismatch",
                    )
                )

            day_locked = roster_day.locked or any(d.locked for d in roster_day.duties)

            if not active:
                if (
                    roster_day.status != RosterDayStatus.INACTIVE
                    or roster_day.duties
                    or roster_day.is_weekly_off
                ):
                    violations.append(
                        _build_violation(
                            ViolationCode.H2_INELIGIBLE_OR_INACTIVE,
                            ViolationSeverity.HARD,
                            day,
                            f"Inactive employee {emp.id} ({emp.name}) cannot have active status/duties on {day}",
                            employee_ids=(emp.id,),
                            details={"status": roster_day.status.value},
                            involves_lock=day_locked,
                            scope="inactive-employee",
                        )
                    )
                recomputed_loads[(emp.id, day)] = 0
                continue

            # Active employee state invariants
            if roster_day.status == RosterDayStatus.INACTIVE:
                violations.append(
                    _build_violation(
                        ViolationCode.INVALID_DAY_STATE,
                        ViolationSeverity.HARD,
                        day,
                        f"Active employee {emp.id} ({emp.name}) marked INACTIVE on {day}",
                        employee_ids=(emp.id,),
                        involves_lock=day_locked,
                        scope="active-marked-inactive",
                    )
                )

            if roster_day.status == RosterDayStatus.WORKING and not roster_day.duties:
                violations.append(
                    _build_violation(
                        ViolationCode.INVALID_DAY_STATE,
                        ViolationSeverity.HARD,
                        day,
                        f"Employee {emp.id} ({emp.name}) is WORKING on {day} with zero duties",
                        employee_ids=(emp.id,),
                        involves_lock=day_locked,
                        scope="working-no-duties",
                    )
                )

            if roster_day.status != RosterDayStatus.WORKING and roster_day.duties:
                violations.append(
                    _build_violation(
                        ViolationCode.INVALID_DAY_STATE,
                        ViolationSeverity.HARD,
                        day,
                        (
                            f"Employee {emp.id} ({emp.name}) has {len(roster_day.duties)} duty(ies) "
                            f"on non-working status {roster_day.status.value} on {day}"
                        ),
                        employee_ids=(emp.id,),
                        details={"status": roster_day.status.value},
                        involves_lock=day_locked,
                        scope="duties-on-non-working",
                    )
                )

            if roster_day.status == RosterDayStatus.WEEKLY_OFF and not roster_day.is_weekly_off:
                violations.append(
                    _build_violation(
                        ViolationCode.INVALID_DAY_STATE,
                        ViolationSeverity.HARD,
                        day,
                        f"Employee {emp.id} ({emp.name}) has status WEEKLY_OFF on {day} with is_weekly_off=False",
                        employee_ids=(emp.id,),
                        involves_lock=day_locked,
                        scope="weekly-off-flag-mismatch",
                    )
                )

            if roster_day.status == RosterDayStatus.HOLIDAY:
                if not is_holiday_off_for_employee(
                    emp,
                    day,
                    roster_input.assignments,
                    process_by_id,
                    brand_by_id,  # type: ignore[arg-type]
                    holiday_dates,
                ):
                    violations.append(
                        _build_violation(
                            ViolationCode.INVALID_DAY_STATE,
                            ViolationSeverity.HARD,
                            day,
                            (
                                f"Employee {emp.id} ({emp.name}) marked HOLIDAY on {day}, "
                                "which is either not a holiday or has an operational assigned process"
                            ),
                            employee_ids=(emp.id,),
                            involves_lock=day_locked,
                            scope="invalid-holiday-status",
                        )
                    )

            # Duplicate process duties on the same day
            seen_proc_ids: set[int] = set()
            for duty in roster_day.duties:
                if duty.process_id in seen_proc_ids:
                    violations.append(
                        _build_violation(
                            ViolationCode.INVALID_DAY_STATE,
                            ViolationSeverity.HARD,
                            day,
                            f"Employee {emp.id} ({emp.name}) assigned duplicate process {duty.process_id} on {day}",
                            process_id=duty.process_id,
                            employee_ids=(emp.id,),
                            involves_lock=roster_day.locked or duty.locked,
                            scope="duplicate-process",
                        )
                    )
                seen_proc_ids.add(duty.process_id)

            # H1: Approved leave & comp-off validity
            approved_leave = get_approved_leave(emp.id, day, roster_input.leave_requests)
            if approved_leave is not None:
                if roster_day.status == RosterDayStatus.WORKING or roster_day.duties:
                    violations.append(
                        _build_violation(
                            ViolationCode.H1_WORK_ON_LEAVE,
                            ViolationSeverity.HARD,
                            day,
                            (
                                f"H1 violation: Employee {emp.id} ({emp.name}) assigned work on {day} "
                                f"during approved {approved_leave.type.value} leave #{approved_leave.id}"
                            ),
                            employee_ids=(emp.id,),
                            details={"leave_id": approved_leave.id, "leave_type": approved_leave.type.value},
                            involves_lock=day_locked,
                        )
                    )
                elif approved_leave.type == LeaveType.COMP_OFF and roster_day.status != RosterDayStatus.COMP_OFF:
                    violations.append(
                        _build_violation(
                            ViolationCode.INVALID_DAY_STATE,
                            ViolationSeverity.HARD,
                            day,
                            (
                                f"Employee {emp.id} ({emp.name}) has approved comp-off leave #{approved_leave.id} "
                                f"on {day} but roster status is {roster_day.status.value}"
                            ),
                            employee_ids=(emp.id,),
                            involves_lock=day_locked,
                            scope="compoff-status-mismatch",
                        )
                    )

            if roster_day.status == RosterDayStatus.COMP_OFF:
                leave_id = approved_leave.id if (approved_leave and approved_leave.type == LeaveType.COMP_OFF) else None
                if approved_leave is None or approved_leave.type != LeaveType.COMP_OFF:
                    violations.append(
                        _build_violation(
                            ViolationCode.INVALID_COMPOFF_USAGE,
                            ViolationSeverity.HARD,
                            day,
                            f"Employee {emp.id} ({emp.name}) marked COMP_OFF on {day} without approved comp-off leave",
                            employee_ids=(emp.id,),
                            involves_lock=day_locked,
                            scope="compoff-without-leave",
                        )
                    )
                else:
                    # Match one distinct approved unexpired credit for this comp-off day
                    candidate_pool = sorted(
                        credits_by_emp.get(emp.id, []),
                        key=lambda c: (c.expires_on, c.earned_on, c.id),
                    )
                    if approved_leave.compoff_credit_ids:
                        allowed_ids = set(approved_leave.compoff_credit_ids)
                        candidate_pool = [c for c in candidate_pool if c.id in allowed_ids]
                    matched_credit = next(
                        (
                            c
                            for c in candidate_pool
                            if c.id not in consumed_credit_ids_by_emp[emp.id]
                            and is_compoff_credit_valid(c, day, leave_id=leave_id)
                        ),
                        None,
                    )
                    if matched_credit is None:
                        violations.append(
                            _build_violation(
                                ViolationCode.INVALID_COMPOFF_USAGE,
                                ViolationSeverity.HARD,
                                day,
                                f"Employee {emp.id} ({emp.name}) has no valid unexpired comp-off credit on {day}",
                                employee_ids=(emp.id,),
                                involves_lock=day_locked,
                                scope="compoff-no-credit",
                            )
                        )
                    else:
                        consumed_credit_ids_by_emp[emp.id].add(matched_credit.id)

            # H2: Eligibility and active/required process checks
            valid_duties: list[Duty] = []
            day_shifts = []
            for duty in roster_day.duties:
                duty_locked = roster_day.locked or duty.locked
                process = process_by_id.get(duty.process_id)
                if process is None:
                    violations.append(
                        _build_violation(
                            ViolationCode.H2_INELIGIBLE_OR_INACTIVE,
                            ViolationSeverity.HARD,
                            day,
                            f"H2 violation: Unknown process {duty.process_id} assigned to employee {emp.id} on {day}",
                            process_id=duty.process_id,
                            employee_ids=(emp.id,),
                            involves_lock=duty_locked,
                        )
                    )
                    continue

                valid_duties.append(duty)
                brand = brand_by_id.get(process.brand_id)
                if brand is None or not is_process_required(process, brand, day, holiday_dates):  # type: ignore[arg-type]
                    violations.append(
                        _build_violation(
                            ViolationCode.H2_INELIGIBLE_OR_INACTIVE,
                            ViolationSeverity.HARD,
                            day,
                            (
                                f"H2 violation: Process {process.id} ({process.type}) is inactive or not required "
                                f"on {day}, assigned to employee {emp.id} ({emp.name})"
                            ),
                            process_id=process.id,
                            employee_ids=(emp.id,),
                            involves_lock=duty_locked,
                            scope="unrequired-process",
                        )
                    )

                if not is_employee_eligible_for_process(
                    emp.id,
                    process.id,
                    day,
                    roster_input.assignments,
                    emp_by_id,
                ):
                    violations.append(
                        _build_violation(
                            ViolationCode.H2_INELIGIBLE_OR_INACTIVE,
                            ViolationSeverity.HARD,
                            day,
                            (
                                f"H2 violation: Employee {emp.id} ({emp.name}) is not eligible/date-effective "
                                f"for process {process.id} on {day}"
                            ),
                            process_id=process.id,
                            employee_ids=(emp.id,),
                            involves_lock=duty_locked,
                            scope="ineligible-assignment",
                        )
                    )

                shift = shift_by_id.get(process.shift_id)
                if shift is not None:
                    day_shifts.append((duty, process, shift))

            # H3: Same-day shift compatibility (same shift allowed; overlapping distinct shifts blocked)
            for idx, (duty_a, proc_a, shift_a) in enumerate(day_shifts):
                for duty_b, proc_b, shift_b in day_shifts[idx + 1 :]:
                    if not shifts_compatible_same_day(
                        shift_a,  # type: ignore[arg-type]
                        shift_b,  # type: ignore[arg-type]
                        allow_same_shift=config.allow_same_shift_multi_process,
                    ):
                        violations.append(
                            _build_violation(
                                ViolationCode.H3_SHIFT_CONFLICT,
                                ViolationSeverity.HARD,
                                day,
                                (
                                    f"H3 violation: Employee {emp.id} ({emp.name}) has incompatible shifts "
                                    f"on {day} ({shift_a.name} for process {proc_a.id} vs "
                                    f"{shift_b.name} for process {proc_b.id})"
                                ),
                                employee_ids=(emp.id,),
                                details={
                                    "process_ids": (proc_a.id, proc_b.id),
                                    "shift_ids": (shift_a.id, shift_b.id),
                                },
                                involves_lock=roster_day.locked or duty_a.locked or duty_b.locked,
                                scope=f"same-day-{proc_a.id}-{proc_b.id}",
                            )
                        )

            # H3: Consecutive-day rest compatibility (including prior_days -> month_start)
            prev_day = day - timedelta(days=1)
            prev_rd = (
                prior_days.get((emp.id, prev_day))
                if prev_day < roster_input.month_start
                else roster_plan.days.get((emp.id, prev_day))
            )
            if prev_rd is not None and prev_rd.status == RosterDayStatus.WORKING and day_shifts:
                prev_shifts = []
                for prev_duty in prev_rd.duties:
                    prev_proc = process_by_id.get(prev_duty.process_id)
                    if prev_proc is not None and prev_proc.shift_id in shift_by_id:
                        prev_shifts.append((prev_proc, shift_by_id[prev_proc.shift_id]))

                reported_pairs: set[tuple[int, int]] = set()
                for prev_proc, prev_shift in prev_shifts:
                    for curr_duty, curr_proc, curr_shift in day_shifts:
                        pair = (prev_shift.id, curr_shift.id)  # type: ignore[attr-defined]
                        if pair in reported_pairs:
                            continue
                        if not consecutive_shifts_compatible(
                            prev_shift,  # type: ignore[arg-type]
                            curr_shift,  # type: ignore[arg-type]
                            min_rest_minutes=config.min_shift_rest_minutes,
                        ):
                            reported_pairs.add(pair)
                            violations.append(
                                _build_violation(
                                    ViolationCode.H3_SHIFT_CONFLICT,
                                    ViolationSeverity.HARD,
                                    day,
                                    (
                                        f"H3 violation: Employee {emp.id} ({emp.name}) has insufficient rest "
                                        f"between {prev_day} ({prev_shift.name}) and {day} ({curr_shift.name})"
                                    ),
                                    employee_ids=(emp.id,),
                                    details={
                                        "prev_date": prev_day.isoformat(),
                                        "prev_shift_id": prev_shift.id,
                                        "curr_shift_id": curr_shift.id,
                                    },
                                    involves_lock=roster_day.locked or curr_duty.locked or prev_rd.locked,
                                    scope=f"rest-{prev_shift.id}-{curr_shift.id}",
                                )
                            )

            # C4: Authoritative integer daily load vs employee capacity (no 1.25 bump)
            load = sum(process_by_id[d.process_id].load_units for d in valid_duties)
            recomputed_loads[(emp.id, day)] = load
            cap = employee_daily_capacity(emp, config)
            if load > cap:
                violations.append(
                    _build_violation(
                        ViolationCode.C4_CAPACITY_EXCEEDED,
                        ViolationSeverity.BREACH,
                        day,
                        (
                            f"C4 breach: Employee {emp.id} ({emp.name}) assigned {load} load units on {day}, "
                            f"exceeding daily capacity {cap}"
                        ),
                        employee_ids=(emp.id,),
                        details={"load_units": load, "daily_capacity": cap, "excess_units": load - cap},
                        involves_lock=day_locked,
                        overrides=overrides,
                    )
                )

    # Check for stray keys in roster_plan.days belonging to unknown employees or out-of-month dates
    known_emp_ids = set(emp_by_id)
    for (emp_id, day), roster_day in sorted(roster_plan.days.items(), key=lambda item: (item[0][1], item[0][0])):
        if emp_id not in known_emp_ids:
            violations.append(
                _build_violation(
                    ViolationCode.H2_INELIGIBLE_OR_INACTIVE,
                    ViolationSeverity.HARD,
                    day,
                    f"Roster entry exists for unknown employee {emp_id} on {day}",
                    employee_ids=(emp_id,),
                    involves_lock=roster_day.locked,
                    scope="unknown-employee",
                )
            )
        if not (roster_input.month_start <= day <= roster_input.month_end):
            violations.append(
                _build_violation(
                    ViolationCode.INVALID_DAY_STATE,
                    ViolationSeverity.HARD,
                    day,
                    f"Roster entry date {day} for employee {emp_id} is outside roster month",
                    employee_ids=(emp_id,),
                    involves_lock=roster_day.locked,
                    scope="out-of-month-date",
                )
            )

    # H4: Manual locks preserved against expected_locks
    if expected_locks:
        for (emp_id, day), locked_rd in sorted(expected_locks.items(), key=lambda item: (item[0][1], item[0][0])):
            actual_rd = roster_plan.days.get((emp_id, day))
            if locked_rd.locked:
                if (
                    actual_rd is None
                    or actual_rd.status != locked_rd.status
                    or actual_rd.is_weekly_off != locked_rd.is_weekly_off
                    or actual_rd.duties != locked_rd.duties
                    or not actual_rd.locked
                ):
                    violations.append(
                        _build_violation(
                            ViolationCode.H4_LOCK_BROKEN,
                            ViolationSeverity.HARD,
                            day,
                            f"H4 violation: Locked RosterDay for employee {emp_id} on {day} was altered",
                            employee_ids=(emp_id,),
                            involves_lock=True,
                            scope="day-lock",
                        )
                    )
                continue

            locked_duties = [d for d in locked_rd.duties if d.locked]
            if locked_duties:
                actual_by_proc = {d.process_id: d for d in actual_rd.duties} if actual_rd else {}
                for expected_duty in locked_duties:
                    actual_duty = actual_by_proc.get(expected_duty.process_id)
                    if (
                        actual_rd is None
                        or actual_rd.status != RosterDayStatus.WORKING
                        or actual_duty is None
                        or not actual_duty.locked
                    ):
                        violations.append(
                            _build_violation(
                                ViolationCode.H4_LOCK_BROKEN,
                                ViolationSeverity.HARD,
                                day,
                                (
                                    f"H4 violation: Locked duty for employee {emp_id} on process "
                                    f"{expected_duty.process_id} on {day} was removed or unlocked"
                                ),
                                process_id=expected_duty.process_id,
                                employee_ids=(emp_id,),
                                involves_lock=True,
                                scope=f"duty-lock-{expected_duty.process_id}",
                            )
                        )

    return violations, recomputed_loads


def _check_coverage_c1(
    roster_input: RosterInput,
    roster_plan: RosterPlan,
    emp_by_id: Mapping[int, Employee],
    brand_by_id: Mapping[int, object],
    holiday_dates: set[date],
    overrides: Mapping[str, BreachOverride] | None,
) -> tuple[list[Violation], dict[tuple[int, date], int]]:
    """Independently recompute eligible active coverage for every required (process, date)."""
    violations: list[Violation] = []
    recomputed_coverage: dict[tuple[int, date], int] = {}

    demand = build_demand_map(
        roster_input.month_start,
        roster_input.month_end,
        brand_by_id,  # type: ignore[arg-type]
        roster_input.processes,
        roster_input.coverage_rules,
        holiday_dates,
    )

    for (process_id, day), min_staff in sorted(demand.items(), key=lambda item: (item[0][1], item[0][0])):
        assigned_valid_ids: list[int] = []
        for emp in roster_input.employees:
            if not is_employee_active(emp, day):
                continue
            if get_approved_leave(emp.id, day, roster_input.leave_requests) is not None:
                continue
            roster_day = roster_plan.days.get((emp.id, day))
            if roster_day is None or roster_day.status != RosterDayStatus.WORKING:
                continue
            if not any(d.process_id == process_id for d in roster_day.duties):
                continue
            if not is_employee_eligible_for_process(
                emp.id,
                process_id,
                day,
                roster_input.assignments,
                emp_by_id,
            ):
                continue
            assigned_valid_ids.append(emp.id)

        actual_count = len(assigned_valid_ids)
        recomputed_coverage[(process_id, day)] = actual_count

        if actual_count < min_staff:
            eligible_candidates = tuple(
                dict.fromkeys(
                    a.employee_id
                    for a in eligible_assignments(process_id, day, roster_input.assignments, emp_by_id)
                    if get_approved_leave(a.employee_id, day, roster_input.leave_requests) is None
                    and a.employee_id not in assigned_valid_ids
                )
            )
            shortfall = min_staff - actual_count
            violations.append(
                _build_violation(
                    ViolationCode.C1_COVERAGE_SHORTFALL,
                    ViolationSeverity.BREACH,
                    day,
                    (
                        f"C1 breach: Process {process_id} on {day} requires {min_staff} staff, "
                        f"has {actual_count} eligible active staff (shortfall {shortfall})"
                    ),
                    process_id=process_id,
                    employee_ids=tuple(assigned_valid_ids),
                    details={
                        "required": min_staff,
                        "actual": actual_count,
                        "shortfall": shortfall,
                        "candidate_replacements": eligible_candidates,
                    },
                    overrides=overrides,
                )
            )

    return violations, recomputed_coverage


def _check_weekly_offs_c2_and_consecutive_c3(
    roster_input: RosterInput,
    roster_plan: RosterPlan,
    prior_days: Mapping[tuple[int, date], RosterDay],
    overrides: Mapping[str, BreachOverride] | None,
) -> tuple[list[Violation], list[PendingCheck], dict[tuple[int, date], int]]:
    """Independently check C2 (with month-end pending deferral) and C3 (continuous)."""
    violations: list[Violation] = []
    pending_checks: list[PendingCheck] = []
    recomputed_weekly_offs: dict[tuple[int, date], int] = {}

    month_weeks = classify_month_weeks(
        roster_input.month_start,
        roster_input.month_end,
        roster_input.config.week_start_weekday,
    )

    # C2: Evaluate only Mon-Sun weeks whose Sunday falls inside the roster month.
    for week in month_weeks.evaluable_weeks:
        for emp in roster_input.employees:
            if not is_full_employment_week(emp, week):
                continue

            off_count = 0
            missing_carry_in: list[str] = []
            involves_lock = False
            for d in week.dates:
                if d < roster_input.month_start:
                    rd = prior_days.get((emp.id, d))
                    if rd is None:
                        missing_carry_in.append(d.isoformat())
                else:
                    rd = roster_plan.days.get((emp.id, d))
                if rd is not None:
                    if rd.locked:
                        involves_lock = True
                    if satisfies_weekly_off(rd):
                        off_count += 1

            recomputed_weekly_offs[(emp.id, week.week_start)] = off_count
            if off_count < emp.weekly_offs:
                violations.append(
                    _build_violation(
                        ViolationCode.C2_WEEKLY_OFF_SHORTFALL,
                        ViolationSeverity.BREACH,
                        week.week_end,
                        (
                            f"C2 breach: Employee {emp.id} ({emp.name}) has {off_count} weekly off(s) "
                            f"in Mon-Sun week {week.week_start}..{week.week_end}, requires {emp.weekly_offs}"
                        ),
                        employee_ids=(emp.id,),
                        details={
                            "week_start": week.week_start.isoformat(),
                            "week_end": week.week_end.isoformat(),
                            "required_weekly_offs": emp.weekly_offs,
                            "actual_weekly_offs": off_count,
                            "missing_carry_in_dates": tuple(missing_carry_in),
                        },
                        involves_lock=involves_lock,
                        scope=f"week-{week.week_start.isoformat()}",
                        overrides=overrides,
                    )
                )

    # Deferred C2 weeks (Sunday falls in the following month) are marked pending, never passed.
    for week in month_weeks.deferred_weeks:
        for emp in roster_input.employees:
            if is_full_employment_week(emp, week):
                pending_checks.append(
                    PendingCheck(
                        code=ViolationCode.C2_WEEKLY_OFF_SHORTFALL,
                        employee_id=emp.id,
                        week_start=week.week_start,
                        week_end=week.week_end,
                        status="pending",
                        reason=(
                            f"Week {week.week_start}..{week.week_end} ends in the following month; "
                            "C2 evaluation deferred until that month's roster"
                        ),
                    )
                )

    # C3: Continuous consecutive working days across all month boundaries.
    all_days = month_dates(roster_input.month_start, roster_input.month_end)
    for emp in roster_input.employees:
        streak = 0
        cursor = roster_input.month_start - timedelta(days=1)
        while True:
            prior_rd = prior_days.get((emp.id, cursor))
            if prior_rd is not None and prior_rd.status == RosterDayStatus.WORKING:
                streak += 1
                cursor -= timedelta(days=1)
            else:
                break

        for day in all_days:
            rd = roster_plan.days.get((emp.id, day))
            if rd is not None and rd.status == RosterDayStatus.WORKING:
                streak += 1
                if streak > emp.max_consecutive_days:
                    violations.append(
                        _build_violation(
                            ViolationCode.C3_MAX_CONSECUTIVE_DAYS,
                            ViolationSeverity.BREACH,
                            day,
                            (
                                f"C3 breach: Employee {emp.id} ({emp.name}) reached {streak} consecutive "
                                f"working days on {day}, exceeding limit {emp.max_consecutive_days}"
                            ),
                            employee_ids=(emp.id,),
                            details={
                                "streak": streak,
                                "max_consecutive_days": emp.max_consecutive_days,
                            },
                            involves_lock=rd.locked,
                            overrides=overrides,
                        )
                    )
            else:
                streak = 0

    return violations, pending_checks, recomputed_weekly_offs


def _check_preferences(
    roster_input: RosterInput,
    roster_plan: RosterPlan,
    prior_days: Mapping[tuple[int, date], RosterDay],
    emp_by_id: Mapping[int, Employee],
    process_by_id: Mapping[int, Process],
    shift_by_id: Mapping[int, object],
    recomputed_loads: Mapping[tuple[int, date], int],
    published_baseline: RosterPlan | None,
) -> list[Violation]:
    """Evaluate S1-S3 and S5 soft preferences (never block publishing)."""
    violations: list[Violation] = []
    all_days = month_dates(roster_input.month_start, roster_input.month_end)

    # S1: Preferred weekly-off weekday unmet
    prefs_by_emp: dict[int, list[int]] = defaultdict(list)
    for pref in roster_input.preferences:
        prefs_by_emp[pref.employee_id].append(pref.weekday)

    for emp in roster_input.employees:
        preferred_weekdays = set(prefs_by_emp.get(emp.id, ()))
        if not preferred_weekdays:
            continue
        for day in all_days:
            if day.weekday() not in preferred_weekdays:
                continue
            rd = roster_plan.days.get((emp.id, day))
            if rd is not None and rd.status == RosterDayStatus.WORKING:
                violations.append(
                    _build_violation(
                        ViolationCode.S1_PREFERRED_OFF_UNMET,
                        ViolationSeverity.PREFERENCE,
                        day,
                        f"S1 preference: Employee {emp.id} ({emp.name}) worked on preferred off weekday on {day}",
                        employee_ids=(emp.id,),
                        details={"weekday": day.weekday()},
                    )
                )

    # S2: Backup used while an eligible active primary had capacity and compatible shift
    role_map: dict[tuple[int, int, date], AssignmentRole] = {}
    for day in all_days:
        for proc in roster_input.processes:
            for assignment in eligible_assignments(proc.id, day, roster_input.assignments, emp_by_id):
                key = (assignment.employee_id, proc.id, day)
                if key not in role_map or assignment.role == AssignmentRole.PRIMARY:
                    role_map[key] = assignment.role

    for day in all_days:
        for proc in roster_input.processes:
            backup_emp_ids = []
            for emp in roster_input.employees:
                rd = roster_plan.days.get((emp.id, day))
                if rd is None or rd.status != RosterDayStatus.WORKING:
                    continue
                if not any(d.process_id == proc.id for d in rd.duties):
                    continue
                if role_map.get((emp.id, proc.id, day)) == AssignmentRole.BACKUP:
                    backup_emp_ids.append(emp.id)

            if not backup_emp_ids:
                continue

            free_primary_ids = []
            for assignment in eligible_assignments(proc.id, day, roster_input.assignments, emp_by_id):
                if assignment.role != AssignmentRole.PRIMARY:
                    continue
                p_emp = emp_by_id[assignment.employee_id]
                if get_approved_leave(p_emp.id, day, roster_input.leave_requests) is not None:
                    continue
                p_rd = roster_plan.days.get((p_emp.id, day))
                if p_rd is None or p_rd.status != RosterDayStatus.WORKING:
                    continue
                if any(d.process_id == proc.id for d in p_rd.duties):
                    continue
                curr_load = recomputed_loads.get((p_emp.id, day), 0)
                if curr_load + proc.load_units > employee_daily_capacity(p_emp, roster_input.config):
                    continue
                proc_shift = shift_by_id.get(proc.shift_id)
                if proc_shift is None:
                    continue
                compatible = all(
                    shifts_compatible_same_day(
                        shift_by_id[process_by_id[d.process_id].shift_id],  # type: ignore[arg-type]
                        proc_shift,  # type: ignore[arg-type]
                        allow_same_shift=roster_input.config.allow_same_shift_multi_process,
                    )
                    for d in p_rd.duties
                    if d.process_id in process_by_id and process_by_id[d.process_id].shift_id in shift_by_id
                )
                if compatible:
                    free_primary_ids.append(p_emp.id)

            if free_primary_ids:
                violations.append(
                    _build_violation(
                        ViolationCode.S2_BACKUP_USED_WITH_AVAILABLE_PRIMARY,
                        ViolationSeverity.PREFERENCE,
                        day,
                        (
                            f"S2 preference: Backup(s) {tuple(backup_emp_ids)} assigned to process {proc.id} "
                            f"on {day} while primary(ies) {tuple(free_primary_ids)} had capacity"
                        ),
                        process_id=proc.id,
                        employee_ids=tuple(backup_emp_ids),
                        details={"available_primaries": tuple(free_primary_ids)},
                    )
                )

    # S3: Unstable weekly-off weekday pattern across consecutive evaluable weeks
    month_weeks = classify_month_weeks(
        roster_input.month_start,
        roster_input.month_end,
        roster_input.config.week_start_weekday,
    )
    for emp in roster_input.employees:
        prev_off_weekdays: set[int] | None = None
        for week in month_weeks.evaluable_weeks:
            if not is_full_employment_week(emp, week):
                prev_off_weekdays = None
                continue
            off_weekdays: set[int] = set()
            for d in week.dates:
                rd = (
                    prior_days.get((emp.id, d))
                    if d < roster_input.month_start
                    else roster_plan.days.get((emp.id, d))
                )
                if rd is not None and satisfies_weekly_off(rd):
                    off_weekdays.add(d.weekday())
            if prev_off_weekdays is not None and off_weekdays != prev_off_weekdays:
                violations.append(
                    _build_violation(
                        ViolationCode.S3_UNSTABLE_WEEKOFF_PATTERN,
                        ViolationSeverity.PREFERENCE,
                        week.week_end,
                        (
                            f"S3 preference: Employee {emp.id} ({emp.name}) weekly-off weekday changed "
                            f"from {sorted(prev_off_weekdays)} to {sorted(off_weekdays)}"
                        ),
                        employee_ids=(emp.id,),
                        details={
                            "prev_weekdays": tuple(sorted(prev_off_weekdays)),
                            "curr_weekdays": tuple(sorted(off_weekdays)),
                        },
                        scope=f"week-{week.week_start.isoformat()}",
                    )
                )
            prev_off_weekdays = off_weekdays

    # S5: Minimal change from published baseline
    if published_baseline is not None:
        for emp in roster_input.employees:
            for day in all_days:
                base_rd = published_baseline.days.get((emp.id, day))
                curr_rd = roster_plan.days.get((emp.id, day))
                if base_rd is None and curr_rd is None:
                    continue
                base_sig = (
                    None
                    if base_rd is None
                    else (
                        base_rd.status,
                        base_rd.is_weekly_off,
                        tuple(sorted(d.process_id for d in base_rd.duties)),
                    )
                )
                curr_sig = (
                    None
                    if curr_rd is None
                    else (
                        curr_rd.status,
                        curr_rd.is_weekly_off,
                        tuple(sorted(d.process_id for d in curr_rd.duties)),
                    )
                )
                if base_sig != curr_sig:
                    violations.append(
                        _build_violation(
                            ViolationCode.S5_PUBLISHED_PLAN_CHANGED,
                            ViolationSeverity.PREFERENCE,
                            day,
                            f"S5 preference: Employee {emp.id} ({emp.name}) assignment changed from published plan on {day}",
                            employee_ids=(emp.id,),
                        )
                    )

    return violations


def validate_roster(
    roster_input: RosterInput,
    roster_plan: RosterPlan,
    *,
    published_baseline: RosterPlan | None = None,
    expected_locks: Mapping[tuple[int, date], RosterDay] | None = None,
    overrides: Mapping[str, BreachOverride] | None = None,
    claimed_solver_status: SolverStatus | None = None,
) -> ValidationResult:
    """Independently validate an entire monthly roster and compute publishing gate.

    Never trusts solver statuses, cached totals, or stored flags. Accumulates all
    HARD, BREACH, and PREFERENCE violations across the entire month and records
    deferred month-end C2 checks as pending rather than passed.
    """
    prior_days = _merge_prior_days(roster_input, roster_plan)
    emp_by_id = {e.id: e for e in roster_input.employees}
    brand_by_id = {b.id: b for b in roster_input.brands}
    process_by_id = {p.id: p for p in roster_input.processes}
    shift_by_id = {s.id: s for s in roster_input.shifts}
    holiday_dates = {h.on_date for h in roster_input.holidays}

    all_violations: list[Violation] = []

    if (
        roster_plan.month_start != roster_input.month_start
        or roster_plan.month_end != roster_input.month_end
    ):
        all_violations.append(
            _build_violation(
                ViolationCode.INVALID_DAY_STATE,
                ViolationSeverity.HARD,
                roster_input.month_start,
                (
                    f"RosterPlan bounds ({roster_plan.month_start}..{roster_plan.month_end}) "
                    f"do not match RosterInput ({roster_input.month_start}..{roster_input.month_end})"
                ),
                scope="month-bounds-mismatch",
            )
        )

    day_violations, recomputed_loads = _check_day_state_and_hard_rules(
        roster_input,
        roster_plan,
        prior_days,
        emp_by_id,
        brand_by_id,
        process_by_id,
        shift_by_id,
        holiday_dates,
        expected_locks,
        overrides,
    )
    all_violations.extend(day_violations)

    c1_violations, recomputed_coverage = _check_coverage_c1(
        roster_input,
        roster_plan,
        emp_by_id,
        brand_by_id,
        holiday_dates,
        overrides,
    )
    all_violations.extend(c1_violations)

    c2_c3_violations, pending_checks, recomputed_weekly_offs = _check_weekly_offs_c2_and_consecutive_c3(
        roster_input,
        roster_plan,
        prior_days,
        overrides,
    )
    all_violations.extend(c2_c3_violations)

    pref_violations = _check_preferences(
        roster_input,
        roster_plan,
        prior_days,
        emp_by_id,
        process_by_id,
        shift_by_id,
        recomputed_loads,
        published_baseline,
    )
    all_violations.extend(pref_violations)

    severity_rank = {
        ViolationSeverity.HARD: 0,
        ViolationSeverity.BREACH: 1,
        ViolationSeverity.PREFERENCE: 2,
    }
    all_violations.sort(
        key=lambda v: (
            severity_rank[v.severity],
            v.on_date,
            v.code.value,
            v.process_id if v.process_id is not None else -1,
            v.employee_ids,
            v.violation_key,
        )
    )

    has_hard = any(v.severity == ViolationSeverity.HARD for v in all_violations)
    has_unacknowledged_breach = any(
        v.severity == ViolationSeverity.BREACH and not v.is_overridden
        for v in all_violations
    )
    can_publish = (not has_hard) and (not has_unacknowledged_breach)

    return ValidationResult(
        violations=tuple(all_violations),
        pending_checks=tuple(pending_checks),
        recomputed_coverage=recomputed_coverage,
        recomputed_daily_loads=recomputed_loads,
        recomputed_weekly_offs=recomputed_weekly_offs,
        can_publish=can_publish,
        claimed_solver_status=claimed_solver_status,
    )
