"""OR-Tools CP-SAT scheduling engine (M3).

Generates complete monthly rosters from M1 domain inputs while enforcing H1-H4,
C2-C4 (with explicit lock-forced breach isolation), and C1 shortfall minimization
followed by S2 primary-before-backup preference. Every generated roster is
independently validated by the M2 validator.
"""

from __future__ import annotations

import time as time_module
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Mapping

from ortools.sat.python import cp_model

from roster_core.models import (
    AssignmentRole,
    Duty,
    Employee,
    Process,
    RosterDay,
    RosterDayStatus,
    RosterInput,
    RosterPlan,
    SolverStatus,
)
from roster_core.rules import (
    build_demand_map,
    classify_month_weeks,
    consecutive_shifts_compatible,
    eligible_assignments,
    employee_daily_capacity,
    get_approved_leave,
    is_employee_active,
    is_full_employment_week,
    is_holiday_off_for_employee,
    is_process_required,
    month_dates,
    shifts_compatible_same_day,
)
from roster_core.validator import (
    BreachOverride,
    ValidationResult,
    Violation,
    precheck_feasibility,
    validate_roster,
)


@dataclass(frozen=True)
class SolveOptions:
    """Configurable CP-SAT solver parameters and preference weights."""

    time_limit_seconds: float = 15.0
    num_search_workers: int = 4
    random_seed: int | None = 42
    locks: Mapping[tuple[int, date], RosterDay] = field(default_factory=dict)
    published_baseline: RosterPlan | None = None
    overrides: Mapping[str, BreachOverride] = field(default_factory=dict)
    primary_duty_cost: int = 0
    backup_duty_cost: int = 10
    off_on_holiday_or_leave_penalty: int = 0
    repair_change_penalty: int = 5


@dataclass(frozen=True)
class CoverageGap:
    """Human-readable coverage shortfall item naming brand, process, date, and reason."""

    brand_id: int
    brand_name: str
    process_id: int
    process_type: str
    on_date: date
    required: int
    actual: int
    shortfall: int
    reason: str


@dataclass(frozen=True)
class SolveResult:
    """Full solver result pairing CP-SAT status, roster outcome, and M2 validation."""

    cp_sat_status: int
    cp_sat_status_name: str
    solver_status: SolverStatus
    roster_plan: RosterPlan | None
    validation_result: ValidationResult | None
    precheck_violations: tuple[Violation, ...]
    elapsed_seconds: float
    total_shortfall: int
    coverage_gaps: tuple[CoverageGap, ...]
    has_usable_solution: bool


def _cp_status_name(cp_status: int) -> str:
    names = {
        cp_model.OPTIMAL: "OPTIMAL",
        cp_model.FEASIBLE: "FEASIBLE",
        cp_model.INFEASIBLE: "INFEASIBLE",
        cp_model.MODEL_INVALID: "MODEL_INVALID",
        cp_model.UNKNOWN: "UNKNOWN",
    }
    return names.get(cp_status, f"STATUS_{cp_status}")


def _explain_gap(
    process_id: int,
    on_date: date,
    required: int,
    actual: int,
    roster_input: RosterInput,
    emp_by_id: Mapping[int, Employee],
) -> str:
    eligible = eligible_assignments(process_id, on_date, roster_input.assignments, emp_by_id)
    eligible_ids = tuple(dict.fromkeys(a.employee_id for a in eligible))
    if len(eligible_ids) < required:
        return (
            f"Required {required} staff, but only {len(eligible_ids)} eligible active employee(s) "
            f"exist ({eligible_ids})"
        )
    on_leave = [
        eid
        for eid in eligible_ids
        if get_approved_leave(eid, on_date, roster_input.leave_requests) is not None
    ]
    if len(eligible_ids) - len(on_leave) < required:
        return (
            f"Required {required} staff; eligible employee(s) {tuple(on_leave)} are on approved leave"
        )
    return (
        f"Required {required} staff, {actual} assigned; remaining eligible employee(s) {eligible_ids} "
        "constrained by weekly offs, max consecutive days, shift rest, or daily capacity"
    )


def solve_roster(
    roster_input: RosterInput,
    options: SolveOptions | None = None,
) -> SolveResult:
    """Solve a monthly roster with OR-Tools CP-SAT and validate with M2."""
    opts = options or SolveOptions()
    start_time = time_module.perf_counter()

    precheck = precheck_feasibility(roster_input)
    emp_by_id = {e.id: e for e in roster_input.employees}
    brand_by_id = {b.id: b for b in roster_input.brands}
    process_by_id = {p.id: p for p in roster_input.processes}
    shift_by_id = {s.id: s for s in roster_input.shifts}
    holiday_dates = {h.on_date for h in roster_input.holidays}
    all_days = month_dates(roster_input.month_start, roster_input.month_end)
    config = roster_input.config

    demand = build_demand_map(
        roster_input.month_start,
        roster_input.month_end,
        brand_by_id,
        roster_input.processes,
        roster_input.coverage_rules,
        holiday_dates,
    )

    model = cp_model.CpModel()
    work: dict[tuple[int, date], cp_model.IntVar] = {}
    is_wo: dict[tuple[int, date], cp_model.IntVar] = {}
    assign_var: dict[tuple[int, int, date], cp_model.IntVar] = {}
    assign_role_map: dict[tuple[int, int, date], AssignmentRole] = {}

    # Precompute daily employee eligibility & status constraints (H1, H2, H4)
    active_map: dict[tuple[int, date], bool] = {}
    leave_map: dict[tuple[int, date], object] = {}
    holiday_off_map: dict[tuple[int, date], bool] = {}

    for emp in roster_input.employees:
        for day in all_days:
            active = is_employee_active(emp, day)
            approved_leave = get_approved_leave(emp.id, day, roster_input.leave_requests)
            holiday_off = is_holiday_off_for_employee(
                emp, day, roster_input.assignments, process_by_id, brand_by_id, holiday_dates
            )
            active_map[(emp.id, day)] = active
            leave_map[(emp.id, day)] = approved_leave
            holiday_off_map[(emp.id, day)] = holiday_off

            lock_rd = opts.locks.get((emp.id, day))
            w_var = model.NewBoolVar(f"w_{emp.id}_{day.isoformat()}")
            wo_var = model.NewBoolVar(f"wo_{emp.id}_{day.isoformat()}")
            work[(emp.id, day)] = w_var
            is_wo[(emp.id, day)] = wo_var

            if not active:
                model.Add(w_var == 0)
                model.Add(wo_var == 0)
                if lock_rd is not None and lock_rd.locked and (
                    lock_rd.status != RosterDayStatus.INACTIVE or lock_rd.duties or lock_rd.is_weekly_off
                ):
                    # Locked active state on inactive employee violates H2 -> infeasible
                    model.Add(w_var == 1)
                continue

            if approved_leave is not None or holiday_off:
                # H1 & H2: cannot work on approved leave/comp-off or when holiday-off
                model.Add(w_var == 0)

            # A day cannot normally be both WORKING and is_weekly_off unless a manual lock forces both.
            if not (
                lock_rd is not None
                and lock_rd.locked
                and lock_rd.status == RosterDayStatus.WORKING
                and lock_rd.is_weekly_off
            ):
                model.Add(w_var + wo_var <= 1)

            # Enforce immutable manual day locks (H4)
            if lock_rd is not None and lock_rd.locked:
                if lock_rd.status == RosterDayStatus.WORKING:
                    model.Add(w_var == 1)
                    if not lock_rd.duties:
                        # Locked WORKING with zero duties violates day state -> infeasible
                        model.Add(w_var == 0)
                else:
                    model.Add(w_var == 0)
                model.Add(wo_var == (1 if lock_rd.is_weekly_off else 0))

            # Eligible assignment variables for this (emp, day)
            emp_day_vars: list[cp_model.IntVar] = []
            locked_duty_procs = (
                {d.process_id for d in lock_rd.duties if lock_rd.locked or d.locked}
                if lock_rd is not None
                else set()
            )
            all_locked_day_procs = (
                {d.process_id for d in lock_rd.duties}
                if (lock_rd is not None and lock_rd.locked)
                else set()
            )

            for proc in roster_input.processes:
                brand = brand_by_id.get(proc.brand_id)
                if brand is None or not is_process_required(proc, brand, day, holiday_dates):
                    continue
                eligible = eligible_assignments(proc.id, day, roster_input.assignments, emp_by_id)
                emp_eligible = [a for a in eligible if a.employee_id == emp.id]
                if not emp_eligible:
                    continue
                if approved_leave is not None:
                    continue

                best_role = (
                    AssignmentRole.PRIMARY
                    if any(a.role == AssignmentRole.PRIMARY for a in emp_eligible)
                    else AssignmentRole.BACKUP
                )
                a_var = model.NewBoolVar(f"a_{emp.id}_{proc.id}_{day.isoformat()}")
                assign_var[(emp.id, proc.id, day)] = a_var
                assign_role_map[(emp.id, proc.id, day)] = best_role
                emp_day_vars.append(a_var)
                model.Add(a_var <= w_var)

                if lock_rd is not None:
                    if lock_rd.locked:
                        if lock_rd.status == RosterDayStatus.WORKING:
                            model.Add(a_var == (1 if proc.id in all_locked_day_procs else 0))
                        else:
                            model.Add(a_var == 0)
                    elif proc.id in locked_duty_procs:
                        model.Add(a_var == 1)
                        model.Add(w_var == 1)

            # If a manual lock requires a process that has no eligible assign_var, model is H1/H2 infeasible!
            for locked_pid in locked_duty_procs:
                if (emp.id, locked_pid, day) not in assign_var:
                    model.Add(w_var == 1)
                    model.Add(w_var == 0)

            if emp_day_vars:
                model.Add(w_var <= sum(emp_day_vars))
            else:
                model.Add(w_var == 0)

            # C4: Daily integer load capacity (no 1.25 backup bump), isolating lock-forced excess only
            if emp_day_vars:
                eligible_proc_vars = [
                    (proc, assign_var[(emp.id, proc.id, day)])
                    for proc in roster_input.processes
                    if (emp.id, proc.id, day) in assign_var
                ]
                locked_load = sum(
                    process_by_id[pid].load_units
                    for pid in locked_duty_procs
                    if pid in process_by_id
                )
                cap = employee_daily_capacity(emp, config)
                if locked_load > cap:
                    # Only the locked duties are allowed; solver cannot add any unlocked duty.
                    for proc, a_var in eligible_proc_vars:
                        if proc.id not in locked_duty_procs:
                            model.Add(a_var == 0)
                else:
                    model.Add(
                        sum(proc.load_units * a_var for proc, a_var in eligible_proc_vars) <= cap
                    )

            # H3: Same-day shift compatibility (same shift allowed; distinct overlapping shifts forbidden)
            day_procs = [p for p in roster_input.processes if (emp.id, p.id, day) in assign_var]
            for idx, proc_a in enumerate(day_procs):
                shift_a = shift_by_id.get(proc_a.shift_id)
                if shift_a is None:
                    continue
                for proc_b in day_procs[idx + 1 :]:
                    shift_b = shift_by_id.get(proc_b.shift_id)
                    if shift_b is None:
                        continue
                    if not shifts_compatible_same_day(
                        shift_a,
                        shift_b,
                        allow_same_shift=config.allow_same_shift_multi_process,
                    ):
                        model.Add(
                            assign_var[(emp.id, proc_a.id, day)]
                            + assign_var[(emp.id, proc_b.id, day)]
                            <= 1
                        )

    # H3: Consecutive-day shift rest compatibility (including prior_days -> month_start)
    for emp in roster_input.employees:
        for day in all_days:
            prev_day = day - timedelta(days=1)
            curr_procs = [p for p in roster_input.processes if (emp.id, p.id, day) in assign_var]
            if not curr_procs:
                continue

            if prev_day < roster_input.month_start:
                prev_rd = roster_input.prior_days.get((emp.id, prev_day))
                if prev_rd is not None and prev_rd.status == RosterDayStatus.WORKING:
                    for prev_duty in prev_rd.duties:
                        prev_proc = process_by_id.get(prev_duty.process_id)
                        if prev_proc is None or prev_proc.shift_id not in shift_by_id:
                            continue
                        prev_shift = shift_by_id[prev_proc.shift_id]
                        for curr_proc in curr_procs:
                            curr_shift = shift_by_id.get(curr_proc.shift_id)
                            if curr_shift is not None and not consecutive_shifts_compatible(
                                prev_shift, curr_shift, config.min_shift_rest_minutes
                            ):
                                model.Add(assign_var[(emp.id, curr_proc.id, day)] == 0)
            else:
                prev_procs = [
                    p for p in roster_input.processes if (emp.id, p.id, prev_day) in assign_var
                ]
                for prev_proc in prev_procs:
                    prev_shift = shift_by_id.get(prev_proc.shift_id)
                    if prev_shift is None:
                        continue
                    for curr_proc in curr_procs:
                        curr_shift = shift_by_id.get(curr_proc.shift_id)
                        if curr_shift is not None and not consecutive_shifts_compatible(
                            prev_shift, curr_shift, config.min_shift_rest_minutes
                        ):
                            model.Add(
                                assign_var[(emp.id, prev_proc.id, prev_day)]
                                + assign_var[(emp.id, curr_proc.id, day)]
                                <= 1
                            )

    # C2: Weekly offs per full Mon-Sun employment week whose Sunday falls in the roster month
    month_weeks = classify_month_weeks(
        roster_input.month_start,
        roster_input.month_end,
        config.week_start_weekday,
    )
    for week in month_weeks.evaluable_weeks:
        for emp in roster_input.employees:
            if not is_full_employment_week(emp, week):
                continue

            prior_offs = 0
            in_month_wo_vars: list[cp_model.IntVar] = []
            max_possible_in_month_offs = 0

            for d in week.dates:
                if d < roster_input.month_start:
                    prior_rd = roster_input.prior_days.get((emp.id, d))
                    if prior_rd is not None and prior_rd.is_weekly_off:
                        prior_offs += 1
                else:
                    in_month_wo_vars.append(is_wo[(emp.id, d)])
                    lock_rd = opts.locks.get((emp.id, d))
                    if lock_rd is not None and lock_rd.locked:
                        if lock_rd.is_weekly_off:
                            max_possible_in_month_offs += 1
                    elif lock_rd is not None and any(duty.locked for duty in lock_rd.duties):
                        # Locked working duty blocks weekly off on that day.
                        pass
                    else:
                        max_possible_in_month_offs += 1

            required_offs = min(emp.weekly_offs, prior_offs + max_possible_in_month_offs)
            if in_month_wo_vars:
                model.Add(prior_offs + sum(in_month_wo_vars) >= required_offs)

    # C3: Max consecutive working days continuously across month boundaries
    for emp in roster_input.employees:
        limit = emp.max_consecutive_days
        window_size = limit + 1
        for day in all_days:
            window_dates = [day - timedelta(days=offset) for offset in range(limit, -1, -1)]
            prior_working = 0
            forced_in_month = 0
            in_month_work_vars: list[cp_model.IntVar] = []

            for wd in window_dates:
                if wd < roster_input.month_start:
                    prior_rd = roster_input.prior_days.get((emp.id, wd))
                    if prior_rd is not None and prior_rd.status == RosterDayStatus.WORKING:
                        prior_working += 1
                else:
                    in_month_work_vars.append(work[(emp.id, wd)])
                    lock_rd = opts.locks.get((emp.id, wd))
                    if lock_rd is not None and (
                        (lock_rd.locked and lock_rd.status == RosterDayStatus.WORKING)
                        or any(duty.locked for duty in lock_rd.duties)
                    ):
                        forced_in_month += 1

            forced_total = prior_working + forced_in_month
            # Allow > limit ONLY when locks + prior days force every day in this exact window.
            effective_limit = max(limit, min(window_size, forced_total))
            if in_month_work_vars:
                model.Add(prior_working + sum(in_month_work_vars) <= effective_limit)

    # C1: Coverage requirements with shortfall variables and upper bound preventing redundant load
    shortfall_vars: dict[tuple[int, date], cp_model.IntVar] = {}
    for (proc_id, day), min_staff in sorted(demand.items(), key=lambda item: (item[0][1], item[0][0])):
        eligible_vars = [
            assign_var[(emp.id, proc_id, day)]
            for emp in roster_input.employees
            if (emp.id, proc_id, day) in assign_var
        ]
        locked_on_proc_day = sum(
            1
            for emp in roster_input.employees
            if (emp.id, day) in opts.locks
            and any(
                d.process_id == proc_id and (opts.locks[(emp.id, day)].locked or d.locked)
                for d in opts.locks[(emp.id, day)].duties
            )
        )
        if min_staff == 0:
            if eligible_vars:
                model.Add(sum(eligible_vars) <= locked_on_proc_day)
            continue

        sf_var = model.NewIntVar(0, min_staff, f"sf_{proc_id}_{day.isoformat()}")
        shortfall_vars[(proc_id, day)] = sf_var
        if eligible_vars:
            model.Add(sum(eligible_vars) + sf_var >= min_staff)
            model.Add(sum(eligible_vars) <= max(min_staff, locked_on_proc_day))
        else:
            model.Add(sf_var == min_staff)

    # Phase 1: Minimize total C1 coverage shortfall strictly first (unit weights, no big-M).
    total_sf_expr = sum(shortfall_vars.values()) if shortfall_vars else 0
    model.Minimize(total_sf_expr)

    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = max(1, int(opts.num_search_workers))
    if opts.random_seed is not None:
        solver.parameters.random_seed = int(opts.random_seed)

    total_budget = max(0.0, float(opts.time_limit_seconds))
    solver.parameters.max_time_in_seconds = total_budget

    cp_status = solver.Solve(model)
    cp_status_name = _cp_status_name(cp_status)

    if cp_status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        elapsed = time_module.perf_counter() - start_time
        app_status = (
            SolverStatus.INFEASIBLE
            if cp_status in (cp_model.INFEASIBLE, cp_model.MODEL_INVALID)
            else SolverStatus.UNKNOWN
        )
        return SolveResult(
            cp_sat_status=cp_status,
            cp_sat_status_name=cp_status_name,
            solver_status=app_status,
            roster_plan=None,
            validation_result=None,
            precheck_violations=precheck,
            elapsed_seconds=elapsed,
            total_shortfall=0,
            coverage_gaps=(),
            has_usable_solution=False,
        )

    # Save Phase 1 solution so we never lose a usable incumbent even if Phase 2 times out.
    best_shortfall = sum(int(solver.Value(sf)) for sf in shortfall_vars.values())
    saved_work = {k: solver.BooleanValue(v) for k, v in work.items()}
    saved_wo = {k: solver.BooleanValue(v) for k, v in is_wo.items()}
    saved_assign = {k: solver.BooleanValue(v) for k, v in assign_var.items()}
    phase1_optimal = cp_status == cp_model.OPTIMAL

    # Phase 2: Optimize S2 (primary before backup) & minimal tie-breakers within shortfall bound.
    preference_terms: list[cp_model.LinearExpr] = []
    for (emp_id, proc_id, day), a_var in assign_var.items():
        role = assign_role_map[(emp_id, proc_id, day)]
        weight = opts.primary_duty_cost if role == AssignmentRole.PRIMARY else opts.backup_duty_cost
        if weight:
            preference_terms.append(weight * a_var)

    for emp in roster_input.employees:
        for day in all_days:
            if leave_map[(emp.id, day)] is not None or holiday_off_map[(emp.id, day)]:
                if opts.off_on_holiday_or_leave_penalty:
                    preference_terms.append(opts.off_on_holiday_or_leave_penalty * is_wo[(emp.id, day)])

            if opts.published_baseline is not None and opts.repair_change_penalty:
                base_rd = opts.published_baseline.days.get((emp.id, day))
                if base_rd is not None:
                    base_working = 1 if base_rd.status == RosterDayStatus.WORKING else 0
                    if base_working == 1:
                        preference_terms.append(opts.repair_change_penalty * (1 - work[(emp.id, day)]))
                    else:
                        preference_terms.append(opts.repair_change_penalty * work[(emp.id, day)])

    remaining_budget = total_budget - (time_module.perf_counter() - start_time)
    if preference_terms and remaining_budget > 0.05:
        if shortfall_vars:
            model.Add(sum(shortfall_vars.values()) <= best_shortfall)
        for k, v in work.items():
            model.AddHint(v, 1 if saved_work[k] else 0)
        for k, v in is_wo.items():
            model.AddHint(v, 1 if saved_wo[k] else 0)
        for k, v in assign_var.items():
            model.AddHint(v, 1 if saved_assign[k] else 0)

        model.Minimize(sum(preference_terms))
        solver2 = cp_model.CpSolver()
        solver2.parameters.num_search_workers = max(1, int(opts.num_search_workers))
        if opts.random_seed is not None:
            solver2.parameters.random_seed = int(opts.random_seed)
        solver2.parameters.max_time_in_seconds = remaining_budget

        cp_status_2 = solver2.Solve(model)
        if cp_status_2 in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            saved_work = {k: solver2.BooleanValue(v) for k, v in work.items()}
            saved_wo = {k: solver2.BooleanValue(v) for k, v in is_wo.items()}
            saved_assign = {k: solver2.BooleanValue(v) for k, v in assign_var.items()}
            best_shortfall = sum(int(solver2.Value(sf)) for sf in shortfall_vars.values())
            if phase1_optimal and cp_status_2 == cp_model.OPTIMAL:
                cp_status = cp_model.OPTIMAL
            else:
                cp_status = cp_model.FEASIBLE
            cp_status_name = _cp_status_name(cp_status)
        else:
            # Phase 2 timed out without improving on the hinted incumbent -> keep Phase 1 incumbent.
            cp_status = cp_model.FEASIBLE
            cp_status_name = _cp_status_name(cp_status)

    elapsed = time_module.perf_counter() - start_time

    # Materialize RosterPlan from saved assignment
    days: dict[tuple[int, date], RosterDay] = {}
    for emp in roster_input.employees:
        for day in all_days:
            lock_rd = opts.locks.get((emp.id, day))
            if not active_map[(emp.id, day)]:
                days[(emp.id, day)] = RosterDay(
                    employee_id=emp.id,
                    on_date=day,
                    status=RosterDayStatus.INACTIVE,
                    is_weekly_off=False,
                    locked=bool(lock_rd and lock_rd.locked),
                )
                continue

            is_working = saved_work[(emp.id, day)]
            wo_flag = saved_wo[(emp.id, day)]
            day_locked = bool(lock_rd and lock_rd.locked)
            locked_duty_pids = (
                {d.process_id for d in lock_rd.duties if d.locked}
                if lock_rd is not None
                else set()
            )

            if is_working:
                duties: list[Duty] = []
                for proc in roster_input.processes:
                    if (emp.id, proc.id, day) in saved_assign and saved_assign[(emp.id, proc.id, day)]:
                        role = assign_role_map[(emp.id, proc.id, day)]
                        duties.append(
                            Duty(
                                process_id=proc.id,
                                is_cover=(role == AssignmentRole.BACKUP),
                                locked=(proc.id in locked_duty_pids) or day_locked,
                            )
                        )
                days[(emp.id, day)] = RosterDay(
                    employee_id=emp.id,
                    on_date=day,
                    status=RosterDayStatus.WORKING,
                    duties=tuple(duties),
                    is_weekly_off=wo_flag,
                    locked=day_locked,
                )
            else:
                approved_leave = leave_map[(emp.id, day)]
                if approved_leave is not None:
                    status = (
                        RosterDayStatus.COMP_OFF
                        if approved_leave.type.value == "comp_off"
                        else RosterDayStatus.LEAVE
                    )
                elif holiday_off_map[(emp.id, day)]:
                    status = RosterDayStatus.HOLIDAY
                elif wo_flag:
                    status = RosterDayStatus.WEEKLY_OFF
                else:
                    # Non-working off day (neither approved leave nor holiday-off)
                    status = RosterDayStatus.WEEKLY_OFF
                    wo_flag = True

                days[(emp.id, day)] = RosterDay(
                    employee_id=emp.id,
                    on_date=day,
                    status=status,
                    duties=(),
                    is_weekly_off=wo_flag,
                    locked=day_locked,
                )

    roster_plan = RosterPlan(
        month_start=roster_input.month_start,
        month_end=roster_input.month_end,
        days=days,
        prior_days=dict(roster_input.prior_days),
    )

    # Compute application-level solver status & gaps from M2 independent validation!
    claimed_status = (
        SolverStatus.PARTIAL_WITH_GAPS
        if best_shortfall > 0
        else (SolverStatus.OPTIMAL if cp_status == cp_model.OPTIMAL else SolverStatus.FEASIBLE)
    )

    validation_result = validate_roster(
        roster_input,
        roster_plan,
        published_baseline=opts.published_baseline,
        expected_locks=opts.locks or None,
        overrides=opts.overrides or None,
        claimed_solver_status=claimed_status,
    )

    # Derive authoritative coverage gaps from M2 recomputed coverage & C1 breaches!
    gaps: list[CoverageGap] = []
    for (proc_id, day), min_staff in sorted(demand.items(), key=lambda item: (item[0][1], item[0][0])):
        actual = validation_result.recomputed_coverage.get((proc_id, day), 0)
        if actual < min_staff:
            proc = process_by_id[proc_id]
            brand = brand_by_id[proc.brand_id]
            gaps.append(
                CoverageGap(
                    brand_id=brand.id,
                    brand_name=brand.name,
                    process_id=proc.id,
                    process_type=proc.type,
                    on_date=day,
                    required=min_staff,
                    actual=actual,
                    shortfall=min_staff - actual,
                    reason=_explain_gap(proc.id, day, min_staff, actual, roster_input, emp_by_id),
                )
            )

    total_shortfall = sum(g.shortfall for g in gaps)
    if total_shortfall > 0:
        final_status = SolverStatus.PARTIAL_WITH_GAPS
    elif cp_status == cp_model.OPTIMAL:
        final_status = SolverStatus.OPTIMAL
    else:
        final_status = SolverStatus.FEASIBLE

    return SolveResult(
        cp_sat_status=cp_status,
        cp_sat_status_name=cp_status_name,
        solver_status=final_status,
        roster_plan=roster_plan,
        validation_result=validation_result,
        precheck_violations=precheck,
        elapsed_seconds=elapsed,
        total_shortfall=total_shortfall,
        coverage_gaps=tuple(gaps),
        has_usable_solution=True,
    )
