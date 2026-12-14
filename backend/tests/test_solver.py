"""Comprehensive pytest suite for M3 OR-Tools CP-SAT solver and sample dataset."""

from __future__ import annotations

import sys
from collections import Counter
from datetime import date, time
from pathlib import Path

from ortools.sat.python import cp_model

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
    Shift,
    SolverStatus,
    ViolationCode,
    ViolationSeverity,
    WeekOffPreference,
)
from roster_core.rules import month_dates  # noqa: E402
from roster_core.sample_data import build_sample_dataset  # noqa: E402
from roster_core.solver import SolveOptions, repair_roster, solve_roster  # noqa: E402

ALL_WEEKDAYS = frozenset(range(7))
MON_TO_SAT = frozenset(range(6))
GENERAL_SHIFT = Shift(id=1, name="General", starts_at=time(9, 0), ends_at=time(18, 0))


def _base_input(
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
) -> RosterInput:
    return RosterInput(
        month_start=month_start,
        month_end=month_end,
        pods=(Pod(1, "Pod-1"), Pod(2, "Pod-2")),
        employees=employees,
        brands=(Brand(1, "Brand-1"), Brand(2, "Brand-2")),
        processes=processes,
        shifts=shifts,
        coverage_rules=coverage_rules,
        assignments=assignments,
        holidays=holidays,
        leave_requests=leave_requests,
        compoff_credits=compoff_credits,
        preferences=preferences,
        prior_days=prior_days or {},
        config=DomainConfig(),
    )


# ---------------------------------------------------------------------------
# 1. Pure-Python / non-web / non-DB isolation check
# ---------------------------------------------------------------------------


def test_m3_has_no_web_or_db_imports() -> None:
    forbidden = ("fastapi", "sqlalchemy", "pydantic")
    for fname in ("solver.py", "sample_data.py"):
        source = (BACKEND_DIR / "roster_core" / fname).read_text(encoding="utf-8")
        for pkg in forbidden:
            assert pkg not in source


# ---------------------------------------------------------------------------
# 2. Small deterministic scheduling scenarios
# ---------------------------------------------------------------------------


def test_single_primary_seven_day_brand_uses_backup_only_when_needed() -> None:
    month_start, month_end = date(2027, 1, 4), date(2027, 1, 10)
    e1 = Employee(1, 1, "Primary")
    e2 = Employee(2, 2, "Backup")
    p1 = Process(10, 1, 1, "CS", ALL_WEEKDAYS, False, load_units=50)
    assignments = (
        Assignment(1, 1, 10, AssignmentRole.PRIMARY),
        Assignment(2, 2, 10, AssignmentRole.BACKUP),
    )
    rules = (CoverageRule(1, 10, min_staff=1),)

    res = solve_roster(_base_input(month_start, month_end, (e1, e2), (p1,), assignments, rules))
    assert res.solver_status == SolverStatus.OPTIMAL
    assert res.total_shortfall == 0
    assert res.validation_result is not None
    assert res.validation_result.can_publish is True

    # S2 preference: backup should cover ONLY the 1 day primary is on weekly off.
    backup_work_days = [
        d
        for d in month_dates(month_start, month_end)
        if res.roster_plan.days[(2, d)].status == RosterDayStatus.WORKING
    ]
    assert len(backup_work_days) == 1


def test_multi_primary_seven_day_process_without_backup_and_shared_process() -> None:
    month_start, month_end = date(2027, 1, 4), date(2027, 1, 10)
    e1, e2, e3 = Employee(1, 1, "P1"), Employee(2, 1, "P2"), Employee(3, 1, "P3")
    p_7d = Process(10, 1, 1, "CS", ALL_WEEKDAYS, False, load_units=50)
    p_shared = Process(11, 2, 1, "ACC", MON_TO_SAT, True, load_units=40)
    assignments = (
        Assignment(1, 1, 10, AssignmentRole.PRIMARY),
        Assignment(2, 2, 10, AssignmentRole.PRIMARY),
        Assignment(3, 1, 11, AssignmentRole.PRIMARY),
        Assignment(4, 2, 11, AssignmentRole.PRIMARY),
        Assignment(5, 3, 11, AssignmentRole.PRIMARY),
    )
    rules = (
        CoverageRule(1, 10, min_staff=1),
        CoverageRule(2, 11, min_staff=2),
    )
    res = solve_roster(_base_input(month_start, month_end, (e1, e2, e3), (p_7d, p_shared), assignments, rules))
    assert res.solver_status == SolverStatus.OPTIMAL
    assert res.validation_result is not None
    assert res.validation_result.can_publish is True


def test_approved_leave_compoff_and_multiple_brand_allocations_within_capacity() -> None:
    month_start, month_end = date(2027, 1, 4), date(2027, 1, 10)
    e1 = Employee(1, 1, "Alice", daily_capacity=100)
    e2 = Employee(2, 1, "Bob", daily_capacity=100)
    p1 = Process(10, 1, 1, "CS", ALL_WEEKDAYS, False, load_units=50)
    p2 = Process(11, 2, 1, "ACC", MON_TO_SAT, False, load_units=50)
    assignments = (
        Assignment(1, 1, 10, AssignmentRole.PRIMARY),
        Assignment(2, 1, 11, AssignmentRole.PRIMARY),
        Assignment(3, 2, 10, AssignmentRole.BACKUP),
        Assignment(4, 2, 11, AssignmentRole.BACKUP),
    )
    rules = (CoverageRule(1, 10, 1), CoverageRule(2, 11, 1))
    leaves = (
        LeaveRequest(1, 1, date(2027, 1, 6), date(2027, 1, 6), LeaveType.PLANNED, LeaveStatus.APPROVED),
        LeaveRequest(2, 2, date(2027, 1, 8), date(2027, 1, 8), LeaveType.COMP_OFF, LeaveStatus.APPROVED),
    )
    credits = (
        CompOffCredit(
            id=1,
            employee_id=2,
            earned_on=date(2026, 12, 10),
            expires_on=date(2027, 2, 8),
            status=CompOffStatus.APPROVED,
            approved_by=99,
            used_leave_id=2,
        ),
    )

    res = solve_roster(
        _base_input(
            month_start,
            month_end,
            (e1, e2),
            (p1, p2),
            assignments,
            rules,
            leave_requests=leaves,
            compoff_credits=credits,
        )
    )
    assert res.solver_status == SolverStatus.OPTIMAL
    assert res.validation_result is not None
    assert res.validation_result.can_publish is True
    assert res.roster_plan.days[(1, date(2027, 1, 6))].status == RosterDayStatus.LEAVE
    assert res.roster_plan.days[(2, date(2027, 1, 8))].status == RosterDayStatus.COMP_OFF
    # On Jan 6 Bob covers both Brand-1 (50) and Brand-2 (50) = 100 within capacity.
    assert res.validation_result.recomputed_daily_loads[(2, date(2027, 1, 6))] == 100


def test_capacity_no_125_bump_and_prior_days_month_boundary_rules() -> None:
    # Jan 1..7 2027 with Dec 28..31 all working:
    # Emp 1 worked Dec 28..31 (4 days) after Dec 27 off -> must take an off in Jan 1..3 for C2 AND C3!
    month_start, month_end = date(2027, 1, 1), date(2027, 1, 7)
    e1 = Employee(1, 1, "Alice", daily_capacity=100, max_consecutive_days=6)
    e2 = Employee(2, 1, "Bob", daily_capacity=100, max_consecutive_days=6)
    p1 = Process(10, 1, 1, "CS", ALL_WEEKDAYS, False, load_units=60)
    p2 = Process(11, 2, 1, "ACC", ALL_WEEKDAYS, False, load_units=60)  # 60 + 60 = 120 > 100
    assignments = (
        Assignment(1, 1, 10, AssignmentRole.PRIMARY),
        Assignment(2, 1, 11, AssignmentRole.BACKUP),
        Assignment(3, 2, 11, AssignmentRole.PRIMARY),
    )
    rules = (CoverageRule(1, 10, 1), CoverageRule(2, 11, 1))
    prior_days = {}
    for eid in (1, 2):
        prior_days[(eid, date(2026, 12, 27))] = RosterDay(eid, date(2026, 12, 27), RosterDayStatus.WEEKLY_OFF, is_weekly_off=True)
        for d_off in range(28, 32):
            d = date(2026, 12, d_off)
            prior_days[(eid, d)] = RosterDay(eid, d, RosterDayStatus.WORKING, (Duty(10),))

    res = solve_roster(
        _base_input(
            month_start, month_end, (e1, e2), (p1, p2), assignments, rules, prior_days=prior_days
        )
    )
    # Since 60+60=120 > 100 and e1 has no backup for p1, weekly off / capacity causes PARTIAL_WITH_GAPS,
    # NEVER breaking C2, C3, or C4!
    assert res.solver_status == SolverStatus.PARTIAL_WITH_GAPS
    assert res.validation_result is not None
    assert not any(
        v.code in (ViolationCode.C2_WEEKLY_OFF_SHORTFALL, ViolationCode.C3_MAX_CONSECUTIVE_DAYS, ViolationCode.C4_CAPACITY_EXCEEDED)
        for v in res.validation_result.violations
    )
    # Verify both took an off in Jan 1..3 for the 2026-12-28..2027-01-03 C2 week
    assert res.validation_result.recomputed_weekly_offs[(1, date(2026, 12, 28))] >= 1
    assert res.validation_result.recomputed_weekly_offs[(2, date(2026, 12, 28))] >= 1


def test_manual_locks_isolate_c2_c3_c4_breaches_and_reject_h1_lock() -> None:
    month_start, month_end = date(2027, 1, 4), date(2027, 1, 10)
    e1 = Employee(1, 1, "Alice", daily_capacity=100, max_consecutive_days=6)
    e2 = Employee(2, 1, "Bob", daily_capacity=100)
    p1 = Process(10, 1, 1, "CS", ALL_WEEKDAYS, False, load_units=60)
    p2 = Process(11, 2, 1, "ACC", ALL_WEEKDAYS, False, load_units=60)
    assignments = (
        Assignment(1, 1, 10, AssignmentRole.PRIMARY),
        Assignment(2, 1, 11, AssignmentRole.PRIMARY),
        Assignment(3, 2, 10, AssignmentRole.BACKUP),
        Assignment(4, 2, 11, AssignmentRole.BACKUP),
    )
    rules = (CoverageRule(1, 10, 1), CoverageRule(2, 11, 1))
    roster_in = _base_input(month_start, month_end, (e1, e2), (p1, p2), assignments, rules)

    # 1. Lock forcing C4 (120 > 100) on Jan 4 + C2 & C3 (all 7 days locked WORKING for Alice)
    locks = {
        (1, date(2027, 1, 4)): RosterDay(
            1, date(2027, 1, 4), RosterDayStatus.WORKING, (Duty(10, locked=True), Duty(11, locked=True)), locked=True
        ),
    }
    for d_num in range(5, 11):
        d = date(2027, 1, d_num)
        locks[(1, d)] = RosterDay(1, d, RosterDayStatus.WORKING, (Duty(10, locked=True),), locked=True)

    res = solve_roster(roster_in, SolveOptions(locks=locks))
    assert res.has_usable_solution is True
    assert res.validation_result is not None
    assert res.validation_result.hard_violations == ()
    breach_codes = {v.code for v in res.validation_result.breach_violations}
    assert breach_codes == {
        ViolationCode.C2_WEEKLY_OFF_SHORTFALL,
        ViolationCode.C3_MAX_CONSECUTIVE_DAYS,
        ViolationCode.C4_CAPACITY_EXCEEDED,
    }
    # No unlocked C4/C2/C3 breaches for Bob (Emp 2)
    assert all(v.employee_ids == (1,) and v.involves_lock for v in res.validation_result.breach_violations)

    # 2. Lock forcing H1 (working on approved leave) MUST remain INFEASIBLE (H1 never relaxed)
    leave_input = _base_input(
        month_start,
        month_end,
        (e1, e2),
        (p1, p2),
        assignments,
        rules,
        leave_requests=(
            LeaveRequest(1, 1, date(2027, 1, 5), date(2027, 1, 5), LeaveType.PLANNED, LeaveStatus.APPROVED),
        ),
    )
    h1_lock = {
        (1, date(2027, 1, 5)): RosterDay(
            1, date(2027, 1, 5), RosterDayStatus.WORKING, (Duty(10, locked=True),), locked=True
        )
    }
    res_h1 = solve_roster(leave_input, SolveOptions(locks=h1_lock))
    assert res_h1.solver_status == SolverStatus.INFEASIBLE
    assert res_h1.roster_plan is None


def test_deliberately_infeasible_staffing_and_partial_roster_with_gaps() -> None:
    month_start, month_end = date(2027, 1, 4), date(2027, 1, 10)
    e1 = Employee(1, 1, "Alice")
    e2 = Employee(2, 1, "Bob")
    p1 = Process(10, 1, 1, "CS", ALL_WEEKDAYS, False, load_units=50)
    assignments = (
        Assignment(1, 1, 10, AssignmentRole.PRIMARY),
        Assignment(2, 2, 10, AssignmentRole.BACKUP),
    )
    # Require 3 staff on Jan 7 when only 2 eligible exist, AND both off on leave Jan 8 -> 3 total shortfall
    rules = (
        CoverageRule(1, 10, 1),
        CoverageRule(2, 10, 3, on_date=date(2027, 1, 7)),
    )
    leaves = (
        LeaveRequest(1, 1, date(2027, 1, 8), date(2027, 1, 8), LeaveType.PLANNED, LeaveStatus.APPROVED),
        LeaveRequest(2, 2, date(2027, 1, 8), date(2027, 1, 8), LeaveType.PLANNED, LeaveStatus.APPROVED),
    )
    res = solve_roster(
        _base_input(month_start, month_end, (e1, e2), (p1,), assignments, rules, leave_requests=leaves)
    )
    assert res.solver_status == SolverStatus.PARTIAL_WITH_GAPS
    assert res.total_shortfall == 2  # 1 gap on Jan 7 (2 vs 3) + 1 gap on Jan 8 (0 vs 1)
    assert {(g.on_date, g.shortfall) for g in res.coverage_gaps} == {
        (date(2027, 1, 7), 1),
        (date(2027, 1, 8), 1),
    }
    assert res.validation_result is not None
    assert res.validation_result.can_publish is False
    assert len(res.precheck_violations) > 0


def test_timeout_unknown_without_incumbent_and_feasible_status_handling() -> None:
    sample = build_sample_dataset(2027, 1, include_deliberate_conflicts=False).roster_input
    # 1. Zero time limit prevents CP-SAT from finding an incumbent -> UNKNOWN
    res_unknown = solve_roster(sample, SolveOptions(time_limit_seconds=0.0, num_search_workers=1))
    assert res_unknown.cp_sat_status == cp_model.UNKNOWN
    assert res_unknown.solver_status == SolverStatus.UNKNOWN
    assert res_unknown.has_usable_solution is False
    assert res_unknown.roster_plan is None

    # 2. Tight time limit on 1 worker finds a 0-shortfall incumbent in Phase 1, then times out in Phase 2
    res_feasible = solve_roster(sample, SolveOptions(time_limit_seconds=1.5, num_search_workers=1))
    assert res_feasible.cp_sat_status == cp_model.FEASIBLE
    assert res_feasible.solver_status == SolverStatus.FEASIBLE
    assert res_feasible.has_usable_solution is True
    assert res_feasible.total_shortfall == 0
    assert res_feasible.validation_result is not None
    assert res_feasible.validation_result.can_publish is True


# ---------------------------------------------------------------------------
# 2b. S1 & S3 preference optimization (two-phase) and repair mode (S5)
# ---------------------------------------------------------------------------


def test_preference_optimization_satisfies_s1_and_s3_without_sacrificing_c1() -> None:
    # 4 full Mon-Sun weeks (Jan 4 .. Jan 31, 2027)
    month_start, month_end = date(2027, 1, 4), date(2027, 1, 31)
    e1 = Employee(1, 1, "Primary")
    e2 = Employee(2, 1, "Backup")
    p1 = Process(10, 1, 1, "CS", ALL_WEEKDAYS, False, load_units=50)
    assignments = (
        Assignment(1, 1, 10, AssignmentRole.PRIMARY),
        Assignment(2, 2, 10, AssignmentRole.BACKUP),
    )
    rules = (CoverageRule(1, 10, min_staff=1),)
    # Primary prefers Wednesday (2) off; Backup prefers Saturday (5) off.
    prefs = (
        WeekOffPreference(1, 1, weekday=2, weight=1),
        WeekOffPreference(2, 2, weekday=5, weight=1),
    )
    roster_in = _base_input(
        month_start, month_end, (e1, e2), (p1,), assignments, rules, preferences=prefs
    )

    res = solve_roster(roster_in, SolveOptions(time_limit_seconds=10.0, num_search_workers=1))
    assert res.solver_status == SolverStatus.OPTIMAL
    assert res.total_shortfall == 0
    assert res.validation_result is not None
    assert res.validation_result.can_publish is True

    pref_codes = Counter(v.code for v in res.validation_result.preference_violations)
    assert pref_codes[ViolationCode.S1_PREFERRED_OFF_UNMET] == 0
    assert pref_codes[ViolationCode.S3_UNSTABLE_WEEKOFF_PATTERN] == 0

    # Now verify C1 ALWAYS beats S1: if Backup is on leave on Wednesday Jan 6, Primary MUST work
    # Wednesday Jan 6 (S1 unmet) rather than creating a C1 shortfall!
    backup_leave = (
        LeaveRequest(1, 2, date(2027, 1, 6), date(2027, 1, 6), LeaveType.PLANNED, LeaveStatus.APPROVED),
    )
    tight_in = _base_input(
        month_start,
        month_end,
        (e1, e2),
        (p1,),
        assignments,
        rules,
        leave_requests=backup_leave,
        preferences=prefs,
    )
    tight_res = solve_roster(tight_in, SolveOptions(time_limit_seconds=10.0, num_search_workers=1))
    assert tight_res.solver_status == SolverStatus.OPTIMAL
    assert tight_res.total_shortfall == 0
    assert tight_res.roster_plan.days[(1, date(2027, 1, 6))].status == RosterDayStatus.WORKING


def test_repair_mode_single_resource_brand_leave_preserves_history_and_locks() -> None:
    # 2 full Mon-Sun weeks: Jan 4 .. Jan 17, 2027
    month_start, month_end = date(2027, 1, 4), date(2027, 1, 17)
    # Emp 1 is sole primary on Brand 1 (7-day), backed up by Emp 2 (floater).
    # Emp 3 is primary on Brand 2 (Mon-Sat), unrelated to Emp 1.
    e1 = Employee(1, 1, "SinglePrimary")
    e2 = Employee(2, 1, "FloaterBackup")
    e3 = Employee(3, 2, "UnrelatedPrimary")
    p1 = Process(10, 1, 1, "CS", ALL_WEEKDAYS, False, load_units=50)
    p2 = Process(11, 2, 1, "CS", MON_TO_SAT, False, load_units=50)
    assignments = (
        Assignment(1, 1, 10, AssignmentRole.PRIMARY),
        Assignment(2, 2, 10, AssignmentRole.BACKUP),
        Assignment(3, 3, 11, AssignmentRole.PRIMARY),
    )
    rules = (CoverageRule(1, 10, min_staff=1), CoverageRule(2, 11, min_staff=1))
    initial_in = _base_input(month_start, month_end, (e1, e2, e3), (p1, p2), assignments, rules)

    # Generate and lock a future day (Jan 15) for Emp 3 before "publishing".
    future_lock_day = date(2027, 1, 15)
    initial_lock = {
        (3, future_lock_day): RosterDay(
            3, future_lock_day, RosterDayStatus.WORKING, (Duty(11, locked=True),), locked=True
        )
    }
    pub_res = solve_roster(
        initial_in, SolveOptions(time_limit_seconds=10.0, num_search_workers=1, locks=initial_lock)
    )
    assert pub_res.solver_status == SolverStatus.OPTIMAL
    assert pub_res.roster_plan is not None
    published_plan = pub_res.roster_plan
    published_snapshot = dict(published_plan.days)

    # Mid-month change effective Jan 11: SinglePrimary (Emp 1) gets approved leave on Jan 13..14!
    effective_from = date(2027, 1, 11)
    leave_days = (date(2027, 1, 13), date(2027, 1, 14))
    updated_in = _base_input(
        month_start,
        month_end,
        (e1, e2, e3),
        (p1, p2),
        assignments,
        rules,
        leave_requests=(
            LeaveRequest(
                1, 1, leave_days[0], leave_days[1], LeaveType.UNPLANNED, LeaveStatus.APPROVED
            ),
        ),
    )

    repair_res = repair_roster(
        published_plan,
        updated_in,
        effective_from=effective_from,
        options=SolveOptions(time_limit_seconds=10.0, num_search_workers=1),
    )

    # 1. Original published plan is completely untouched.
    assert published_plan.days == published_snapshot
    assert repair_res.repaired_draft_plan is not None
    repaired = repair_res.repaired_draft_plan
    assert repaired is not published_plan
    assert repair_res.solve_result.validation_result is not None
    assert repair_res.solve_result.validation_result.can_publish is True
    assert repair_res.newly_created_gaps == ()

    # 2. All past dates (< Jan 11) are 100% preserved & listed in unchanged_assignments.
    unchanged_set = set(repair_res.unchanged_assignments)
    for eid in (1, 2, 3):
        for d in month_dates(month_start, date(2027, 1, 10)):
            assert repaired.days[(eid, d)] == published_plan.days[(eid, d)]
            assert (eid, d) in unchanged_set

    # 3. Manual lock on Emp 3 Jan 15 preserved, and Emp 3's schedule has 0 unnecessary changes.
    assert repaired.days[(3, future_lock_day)].locked is True
    assert repaired.days[(3, future_lock_day)].duties == (Duty(11, locked=True),)
    assert not any(c.employee_id == 3 for c in repair_res.changed_assignments)

    # 4. Emp 1 is on LEAVE on Jan 13..14, and FloaterBackup (Emp 2) covers Brand 1.
    for ld in leave_days:
        assert repaired.days[(1, ld)].status == RosterDayStatus.LEAVE
        assert repaired.days[(2, ld)].status == RosterDayStatus.WORKING
        assert any(d.process_id == 10 for d in repaired.days[(2, ld)].duties)


def test_repair_mode_cross_brand_allocations_and_newly_created_gap() -> None:
    # Emp 1 handles Brand 1 (CS, backed up by Emp 2) AND Brand 2 (ACC, NO backup).
    month_start, month_end = date(2027, 1, 4), date(2027, 1, 10)
    e1 = Employee(1, 1, "MultiBrandEmp")
    e2 = Employee(2, 1, "Brand1Backup")
    p_b1 = Process(10, 1, 1, "CS", ALL_WEEKDAYS, False, load_units=50)
    p_b2 = Process(11, 2, 1, "ACC", MON_TO_SAT, False, load_units=40)
    assignments = (
        Assignment(1, 1, 10, AssignmentRole.PRIMARY),
        Assignment(2, 2, 10, AssignmentRole.BACKUP),
        Assignment(3, 1, 11, AssignmentRole.PRIMARY),
    )
    rules = (CoverageRule(1, 10, min_staff=1), CoverageRule(2, 11, min_staff=1))
    initial_in = _base_input(month_start, month_end, (e1, e2), (p_b1, p_b2), assignments, rules)

    pub_res = solve_roster(initial_in, SolveOptions(time_limit_seconds=10.0, num_search_workers=1))
    assert pub_res.roster_plan is not None
    assert pub_res.total_shortfall == 0

    # Emp 1 takes approved leave on Wednesday Jan 6 (affecting BOTH Brand 1 and Brand 2).
    updated_in = _base_input(
        month_start,
        month_end,
        (e1, e2),
        (p_b1, p_b2),
        assignments,
        rules,
        leave_requests=(
            LeaveRequest(1, 1, date(2027, 1, 6), date(2027, 1, 6), LeaveType.UNPLANNED, LeaveStatus.APPROVED),
        ),
    )
    repair_res = repair_roster(
        pub_res.roster_plan,
        updated_in,
        effective_from=date(2027, 1, 6),
        options=SolveOptions(time_limit_seconds=10.0, num_search_workers=1),
    )

    assert repair_res.solve_result.solver_status == SolverStatus.PARTIAL_WITH_GAPS
    assert repair_res.solve_result.validation_result is not None
    assert repair_res.solve_result.validation_result.can_publish is False
    assert repair_res.repaired_draft_plan is not None
    # Brand 1 covered by Emp 2; Brand 2 has a newly created gap on Jan 6!
    assert any(d.process_id == 10 for d in repair_res.repaired_draft_plan.days[(2, date(2027, 1, 6))].duties)
    assert len(repair_res.newly_created_gaps) == 1
    assert repair_res.newly_created_gaps[0].process_id == 11
    assert repair_res.newly_created_gaps[0].on_date == date(2027, 1, 6)
    # Historical Jan 4..5 remained untouched
    for eid in (1, 2):
        for past_d in (date(2027, 1, 4), date(2027, 1, 5)):
            assert (eid, past_d) in set(repair_res.unchanged_assignments)


# ---------------------------------------------------------------------------
# 3. Sample dataset (30+ employees, 4 pods, 25 brands) & January 2027 generation
# ---------------------------------------------------------------------------


def test_sample_dataset_structure_and_january_2027_clean_and_conflict_solves() -> None:
    clean_sample = build_sample_dataset(2027, 1, include_deliberate_conflicts=False)
    clean_in = clean_sample.roster_input
    assert len(clean_in.employees) == 34
    assert len(clean_in.pods) == 4
    assert len(clean_in.brands) == 25

    # Clean dataset (no deliberate conflicts) solves OPTIMAL with zero gaps & can_publish=True
    clean_res = solve_roster(clean_in, SolveOptions(time_limit_seconds=20.0, num_search_workers=4))
    assert clean_res.solver_status == SolverStatus.OPTIMAL
    assert clean_res.total_shortfall == 0
    assert clean_res.coverage_gaps == ()
    assert clean_res.validation_result is not None
    assert clean_res.validation_result.can_publish is True

    # Default dataset with deliberate conflicts produces PARTIAL_WITH_GAPS containing ONLY planted gaps
    conflict_sample = build_sample_dataset(2027, 1, include_deliberate_conflicts=True)
    res = solve_roster(
        conflict_sample.roster_input,
        SolveOptions(time_limit_seconds=20.0, num_search_workers=4),
    )
    assert res.solver_status == SolverStatus.PARTIAL_WITH_GAPS
    assert res.has_usable_solution is True
    assert res.validation_result is not None
    assert res.validation_result.hard_violations == ()
    assert res.validation_result.can_publish is False

    # Confirm ONLY the planted coverage gaps exist, and zero C2/C3/C4 breaches occur
    actual_gap_keys = {(g.process_id, g.on_date, g.shortfall) for g in res.coverage_gaps}
    planted_keys = {
        (pc.process_id, pc.on_date, pc.expected_shortfall)
        for pc in conflict_sample.planted_conflicts
    }
    assert actual_gap_keys == planted_keys

    breach_counts = Counter(v.code for v in res.validation_result.breach_violations)
    assert breach_counts == {ViolationCode.C1_COVERAGE_SHORTFALL: len(planted_keys)}
    assert res.validation_result.violations
    assert all(
        v.severity in (ViolationSeverity.BREACH, ViolationSeverity.PREFERENCE)
        for v in res.validation_result.violations
    )
