"""OR-Tools CP-SAT scheduling engine (M3).

Generates complete monthly rosters from M1 domain inputs using two-phase
optimization: Phase 1 minimizes C1 coverage shortfall strictly first; Phase 2
fixes the Phase 1 shortfall bound and optimizes S2 (primary before backup),
S1 (preferred weekly-off day), S3 (stable weekly-off pattern), and S5 (minimal
change during repair). Advanced fairness (S4) remains deferred.

Every generated or repaired roster is independently validated by M2.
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
    num_search_workers: int = 1
    random_seed: int | None = 42
    locks: Mapping[tuple[int, date], RosterDay] = field(default_factory=dict)
    frozen_days: Mapping[tuple[int, date], RosterDay] = field(default_factory=dict)
    published_baseline: RosterPlan | None = None
    overrides: Mapping[str, BreachOverride] = field(default_factory=dict)
    enable_preference_optimization: bool = True
    primary_duty_cost: int = 0
    backup_duty_cost: int = 10
    s1_preferred_off_weight: int = 5
    s3_stability_weight: int = 10
    off_on_holiday_or_leave_penalty: int = 1
    repair_day_change_penalty: int = 20
    repair_duty_change_penalty: int = 10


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


@dataclass(frozen=True)
class AssignmentChange:
    """Single employee-date diff between published roster and repaired draft."""

    employee_id: int
    on_date: date
    previous_status: RosterDayStatus | None
    new_status: RosterDayStatus
    previous_is_weekly_off: bool | None
    new_is_weekly_off: bool
    previous_process_ids: tuple[int, ...]
    new_process_ids: tuple[int, ...]


@dataclass(frozen=True)
class RepairResult:
    """Outcome of repairing a published roster under updated availability/rules."""

    original_published_plan: RosterPlan
    repaired_draft_plan: RosterPlan | None
    effective_from: date
    solve_result: SolveResult
    changed_assignments: tuple[AssignmentChange, ...]
    unchanged_assignments: tuple[tuple[int, date], ...]
    newly_created_gaps: tuple[CoverageGap, ...]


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


def _merge_constraints_map(
    locks: Mapping[tuple[int, date], RosterDay],
    frozen_days: Mapping[tuple[int, date], RosterDay],
) -> dict[tuple[int, date], tuple[RosterDay, bool]]:
    """Combine manual locks and frozen historical days into (RosterDay, is_full_day_fixed)."""
    merged: dict[tuple[int, date], tuple[RosterDay, bool]] = {}
    for key, rd in frozen_days.items():
        merged[key] = (rd, True)
    for key, rd in locks.items():
        merged[key] = (rd, bool(rd.locked))
    return merged


def solve_roster(
    roster_input: RosterInput,
    options: SolveOptions | None = None,
) -> SolveResult:
    """Solve a monthly roster with two-phase OR-Tools CP-SAT and validate with M2."""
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

    fixed_map = _merge_constraints_map(opts.locks, opts.frozen_days)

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

            fixed_entry = fixed_map.get((emp.id, day))
            fixed_rd = fixed_entry[0] if fixed_entry is not None else None
            full_day_fixed = fixed_entry[1] if fixed_entry is not None else False

            w_var = model.NewBoolVar(f"w_{emp.id}_{day.isoformat()}")
            wo_var = model.NewBoolVar(f"wo_{emp.id}_{day.isoformat()}")
            work[(emp.id, day)] = w_var
            is_wo[(emp.id, day)] = wo_var

            if not active:
                model.Add(w_var == 0)
                model.Add(wo_var == 0)
                if full_day_fixed and fixed_rd is not None and (
                    fixed_rd.status != RosterDayStatus.INACTIVE
                    or fixed_rd.duties
                    or fixed_rd.is_weekly_off
                ):
                    model.Add(w_var == 1)
                continue

            if approved_leave is not None or holiday_off:
                model.Add(w_var == 0)

            if not (
                full_day_fixed
                and fixed_rd is not None
                and fixed_rd.status == RosterDayStatus.WORKING
                and fixed_rd.is_weekly_off
            ):
                model.Add(w_var + wo_var <= 1)

            if full_day_fixed and fixed_rd is not None:
                if fixed_rd.status == RosterDayStatus.WORKING:
                    model.Add(w_var == 1)
                    if not fixed_rd.duties:
                        model.Add(w_var == 0)
                else:
                    model.Add(w_var == 0)
                model.Add(wo_var == (1 if fixed_rd.is_weekly_off else 0))

            emp_day_vars: list[cp_model.IntVar] = []
            locked_duty_procs = (
                {d.process_id for d in fixed_rd.duties if full_day_fixed or d.locked}
                if fixed_rd is not None
                else set()
            )
            all_fixed_day_procs = (
                {d.process_id for d in fixed_rd.duties}
                if (full_day_fixed and fixed_rd is not None)
                else set()
            )

            for proc in roster_input.processes:
                brand = brand_by_id.get(proc.brand_id)
                if brand is None or not is_process_required(proc, brand, day, holiday_dates):
                    continue
                eligible = eligible_assignments(proc.id, day, roster_input.assignments, emp_by_id)
                emp_eligible = [a for a in eligible if a.employee_id == emp.id]
                if not emp_eligible or approved_leave is not None:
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

                if fixed_rd is not None:
                    if full_day_fixed:
                        if fixed_rd.status == RosterDayStatus.WORKING:
                            model.Add(a_var == (1 if proc.id in all_fixed_day_procs else 0))
                        else:
                            model.Add(a_var == 0)
                    elif proc.id in locked_duty_procs:
                        model.Add(a_var == 1)
                        model.Add(w_var == 1)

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
                    for proc, a_var in eligible_proc_vars:
                        if proc.id not in locked_duty_procs:
                            model.Add(a_var == 0)
                else:
                    model.Add(
                        sum(proc.load_units * a_var for proc, a_var in eligible_proc_vars) <= cap
                    )

            # H3: Same-day shift compatibility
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

    # H3: Consecutive-day shift rest compatibility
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
                    fixed_entry = fixed_map.get((emp.id, d))
                    if fixed_entry is not None:
                        fixed_rd, full_fixed = fixed_entry
                        if full_fixed:
                            if fixed_rd.is_weekly_off:
                                max_possible_in_month_offs += 1
                        elif any(duty.locked for duty in fixed_rd.duties):
                            pass
                        else:
                            max_possible_in_month_offs += 1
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
                    fixed_entry = fixed_map.get((emp.id, wd))
                    if fixed_entry is not None:
                        fixed_rd, full_fixed = fixed_entry
                        if (full_fixed and fixed_rd.status == RosterDayStatus.WORKING) or any(
                            duty.locked for duty in fixed_rd.duties
                        ):
                            forced_in_month += 1

            forced_total = prior_working + forced_in_month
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
        fixed_on_proc_day = sum(
            1
            for emp in roster_input.employees
            if (emp.id, day) in fixed_map
            and any(
                d.process_id == proc_id and (fixed_map[(emp.id, day)][1] or d.locked)
                for d in fixed_map[(emp.id, day)][0].duties
            )
        )
        if min_staff == 0:
            if eligible_vars:
                model.Add(sum(eligible_vars) <= fixed_on_proc_day)
            continue

        sf_var = model.NewIntVar(0, min_staff, f"sf_{proc_id}_{day.isoformat()}")
        shortfall_vars[(proc_id, day)] = sf_var
        if eligible_vars:
            model.Add(sum(eligible_vars) + sf_var >= min_staff)
            model.Add(sum(eligible_vars) <= max(min_staff, fixed_on_proc_day))
        else:
            model.Add(sf_var == min_staff)

    # Phase 1: Minimize total C1 coverage shortfall strictly first.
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

    best_shortfall = sum(int(solver.Value(sf)) for sf in shortfall_vars.values())
    saved_work = {k: solver.BooleanValue(v) for k, v in work.items()}
    saved_wo = {k: solver.BooleanValue(v) for k, v in is_wo.items()}
    saved_assign = {k: solver.BooleanValue(v) for k, v in assign_var.items()}
    phase1_optimal = cp_status == cp_model.OPTIMAL

    # Phase 2: Fix optimal/best Phase 1 coverage shortfall, then optimize S2, S1, S3, and S5.
    preference_terms: list[cp_model.LinearExpr] = []
    if opts.enable_preference_optimization:
        # S2: Primary before backup
        for (emp_id, proc_id, day), a_var in assign_var.items():
            role = assign_role_map[(emp_id, proc_id, day)]
            weight = opts.primary_duty_cost if role == AssignmentRole.PRIMARY else opts.backup_duty_cost
            if weight:
                preference_terms.append(weight * a_var)

        # S1: Preferred weekly-off weekday
        if opts.s1_preferred_off_weight > 0:
            pref_weight_by_emp_wd: dict[tuple[int, int], int] = {}
            for pref in roster_input.preferences:
                key = (pref.employee_id, pref.weekday)
                pref_weight_by_emp_wd[key] = max(pref_weight_by_emp_wd.get(key, 0), pref.weight)

            for emp in roster_input.employees:
                for day in all_days:
                    pref_w = pref_weight_by_emp_wd.get((emp.id, day.weekday()), 0)
                    if pref_w > 0 and active_map[(emp.id, day)]:
                        preference_terms.append(
                            (opts.s1_preferred_off_weight * pref_w) * work[(emp.id, day)]
                        )

        # S3: Stable weekly-off weekday pattern across consecutive full-employment evaluable weeks
        if opts.s3_stability_weight > 0:
            for emp in roster_input.employees:
                prev_full_week = None
                for week in month_weeks.evaluable_weeks:
                    if not is_full_employment_week(emp, week):
                        prev_full_week = None
                        continue
                    if prev_full_week is not None:
                        pattern_changed = model.NewBoolVar(
                            f"s3_chg_{emp.id}_{week.week_start.isoformat()}"
                        )
                        prev_by_wd = {d.weekday(): d for d in prev_full_week.dates}
                        curr_by_wd = {d.weekday(): d for d in week.dates}

                        for wd in range(7):
                            pd = prev_by_wd[wd]
                            cd = curr_by_wd[wd]
                            prev_expr: cp_model.LinearExpr | int = (
                                (1 if (roster_input.prior_days.get((emp.id, pd)) and roster_input.prior_days[(emp.id, pd)].is_weekly_off) else 0)
                                if pd < roster_input.month_start
                                else is_wo[(emp.id, pd)]
                            )
                            curr_expr: cp_model.LinearExpr | int = (
                                (1 if (roster_input.prior_days.get((emp.id, cd)) and roster_input.prior_days[(emp.id, cd)].is_weekly_off) else 0)
                                if cd < roster_input.month_start
                                else is_wo[(emp.id, cd)]
                            )
                            if isinstance(prev_expr, int) and isinstance(curr_expr, int):
                                if prev_expr != curr_expr:
                                    model.Add(pattern_changed == 1)
                            else:
                                diff_wd = model.NewBoolVar(
                                    f"s3_diff_{emp.id}_{week.week_start.isoformat()}_{wd}"
                                )
                                model.Add(diff_wd >= prev_expr - curr_expr)
                                model.Add(diff_wd >= curr_expr - prev_expr)
                                model.Add(pattern_changed >= diff_wd)

                        preference_terms.append(opts.s3_stability_weight * pattern_changed)
                    prev_full_week = week

        # Optional holiday/leave WO tie-breaker + S5 minimal change from published baseline
        for emp in roster_input.employees:
            for day in all_days:
                if (
                    opts.off_on_holiday_or_leave_penalty > 0
                    and (leave_map[(emp.id, day)] is not None or holiday_off_map[(emp.id, day)])
                ):
                    preference_terms.append(
                        opts.off_on_holiday_or_leave_penalty * is_wo[(emp.id, day)]
                    )

                if opts.published_baseline is not None:
                    base_rd = opts.published_baseline.days.get((emp.id, day))
                    if base_rd is not None:
                        if opts.repair_day_change_penalty > 0:
                            base_working = 1 if base_rd.status == RosterDayStatus.WORKING else 0
                            if base_working == 1:
                                preference_terms.append(
                                    opts.repair_day_change_penalty * (1 - work[(emp.id, day)])
                                )
                            else:
                                preference_terms.append(
                                    opts.repair_day_change_penalty * work[(emp.id, day)]
                                )
                            base_wo = 1 if base_rd.is_weekly_off else 0
                            if base_wo == 1:
                                preference_terms.append(
                                    opts.repair_day_change_penalty * (1 - is_wo[(emp.id, day)])
                                )
                            else:
                                preference_terms.append(
                                    opts.repair_day_change_penalty * is_wo[(emp.id, day)]
                                )

                        if opts.repair_duty_change_penalty > 0:
                            base_procs = {d.process_id for d in base_rd.duties}
                            for proc in roster_input.processes:
                                a_var = assign_var.get((emp.id, proc.id, day))
                                if a_var is None:
                                    continue
                                if proc.id in base_procs:
                                    preference_terms.append(
                                        opts.repair_duty_change_penalty * (1 - a_var)
                                    )
                                else:
                                    preference_terms.append(
                                        opts.repair_duty_change_penalty * a_var
                                    )

    remaining_budget = total_budget - (time_module.perf_counter() - start_time)
    if preference_terms and remaining_budget > 0.05:
        if shortfall_vars:
            if phase1_optimal:
                model.Add(sum(shortfall_vars.values()) == best_shortfall)
            else:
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
            cp_status = cp_model.FEASIBLE
            cp_status_name = _cp_status_name(cp_status)

    elapsed = time_module.perf_counter() - start_time

    # Materialize RosterPlan from saved assignment
    days: dict[tuple[int, date], RosterDay] = {}
    for emp in roster_input.employees:
        for day in all_days:
            lock_rd = opts.locks.get((emp.id, day))
            frozen_rd = opts.frozen_days.get((emp.id, day))
            if not active_map[(emp.id, day)]:
                days[(emp.id, day)] = RosterDay(
                    employee_id=emp.id,
                    on_date=day,
                    status=RosterDayStatus.INACTIVE,
                    is_weekly_off=False,
                    locked=bool((lock_rd and lock_rd.locked) or (frozen_rd and frozen_rd.locked)),
                )
                continue

            is_working = saved_work[(emp.id, day)]
            wo_flag = saved_wo[(emp.id, day)]
            day_locked = bool((lock_rd and lock_rd.locked) or (frozen_rd and frozen_rd.locked))
            locked_duty_pids: set[int] = set()
            if lock_rd is not None:
                locked_duty_pids.update(d.process_id for d in lock_rd.duties if d.locked)
            if frozen_rd is not None:
                locked_duty_pids.update(d.process_id for d in frozen_rd.duties if d.locked)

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


def repair_roster(
    published_plan: RosterPlan,
    updated_input: RosterInput,
    *,
    effective_from: date | None = None,
    locks: Mapping[tuple[int, date], RosterDay] | None = None,
    options: SolveOptions | None = None,
) -> RepairResult:
    """Repair a published roster from effective_from onward, preserving past dates and locks.

    Never modifies published_plan. Returns a RepairResult containing a proposed new draft
    RosterPlan, M2 validation result, diff of changed/unchanged assignments, and newly
    created coverage gaps.
    """
    repair_start = effective_from or updated_input.month_start
    base_opts = options or SolveOptions()

    frozen_past: dict[tuple[int, date], RosterDay] = {}
    preserved_locks: dict[tuple[int, date], RosterDay] = {}

    for key, rd in published_plan.days.items():
        _, day = key
        if day < repair_start:
            frozen_past[key] = rd
            if rd.locked or any(d.locked for d in rd.duties):
                preserved_locks[key] = rd
        elif rd.locked or any(d.locked for d in rd.duties):
            preserved_locks[key] = rd

    for key, rd in base_opts.locks.items():
        preserved_locks[key] = rd
    if locks:
        for key, rd in locks.items():
            preserved_locks[key] = rd

    repair_opts = SolveOptions(
        time_limit_seconds=base_opts.time_limit_seconds,
        num_search_workers=base_opts.num_search_workers,
        random_seed=base_opts.random_seed,
        locks=preserved_locks,
        frozen_days=frozen_past,
        published_baseline=published_plan,
        overrides=base_opts.overrides,
        enable_preference_optimization=base_opts.enable_preference_optimization,
        primary_duty_cost=base_opts.primary_duty_cost,
        backup_duty_cost=base_opts.backup_duty_cost,
        s1_preferred_off_weight=base_opts.s1_preferred_off_weight,
        s3_stability_weight=base_opts.s3_stability_weight,
        off_on_holiday_or_leave_penalty=base_opts.off_on_holiday_or_leave_penalty,
        repair_day_change_penalty=base_opts.repair_day_change_penalty,
        repair_duty_change_penalty=base_opts.repair_duty_change_penalty,
    )

    solve_result = solve_roster(updated_input, repair_opts)
    repaired_plan = solve_result.roster_plan
    if repaired_plan is None:
        return RepairResult(
            original_published_plan=published_plan,
            repaired_draft_plan=None,
            effective_from=repair_start,
            solve_result=solve_result,
            changed_assignments=(),
            unchanged_assignments=(),
            newly_created_gaps=(),
        )

    changed: list[AssignmentChange] = []
    unchanged: list[tuple[int, date]] = []
    for emp in updated_input.employees:
        for day in month_dates(updated_input.month_start, updated_input.month_end):
            key = (emp.id, day)
            prev_rd = published_plan.days.get(key)
            curr_rd = repaired_plan.days.get(key)
            if curr_rd is None:
                continue
            prev_procs = tuple(sorted(d.process_id for d in prev_rd.duties)) if prev_rd else ()
            curr_procs = tuple(sorted(d.process_id for d in curr_rd.duties))
            if (
                prev_rd is None
                or prev_rd.status != curr_rd.status
                or prev_rd.is_weekly_off != curr_rd.is_weekly_off
                or prev_procs != curr_procs
            ):
                changed.append(
                    AssignmentChange(
                        employee_id=emp.id,
                        on_date=day,
                        previous_status=prev_rd.status if prev_rd else None,
                        new_status=curr_rd.status,
                        previous_is_weekly_off=prev_rd.is_weekly_off if prev_rd else None,
                        new_is_weekly_off=curr_rd.is_weekly_off,
                        previous_process_ids=prev_procs,
                        new_process_ids=curr_procs,
                    )
                )
            else:
                unchanged.append(key)

    # Identify coverage gaps newly created compared to the original published roster's staffing.
    newly_created: list[CoverageGap] = []
    for gap in solve_result.coverage_gaps:
        orig_assigned = sum(
            1
            for emp in updated_input.employees
            if (emp.id, gap.on_date) in published_plan.days
            and published_plan.days[(emp.id, gap.on_date)].status == RosterDayStatus.WORKING
            and any(d.process_id == gap.process_id for d in published_plan.days[(emp.id, gap.on_date)].duties)
        )
        if gap.shortfall > max(0, gap.required - orig_assigned):
            newly_created.append(gap)

    return RepairResult(
        original_published_plan=published_plan,
        repaired_draft_plan=repaired_plan,
        effective_from=repair_start,
        solve_result=solve_result,
        changed_assignments=tuple(changed),
        unchanged_assignments=tuple(unchanged),
        newly_created_gaps=tuple(newly_created),
    )
