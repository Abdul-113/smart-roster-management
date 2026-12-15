"""Export real M1/M2/M3 solver and repair outputs to JSON for the frontend prototype."""

from __future__ import annotations

import json
import sys
from collections import Counter
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from roster_core.models import (  # noqa: E402
    AssignmentRole,
    Duty,
    LeaveRequest,
    LeaveStatus,
    LeaveType,
    RosterDay,
    RosterDayStatus,
    RosterInput,
    RosterPlan,
)
from roster_core.rules import (  # noqa: E402
    build_demand_map,
    eligible_assignments,
    employee_daily_capacity,
    get_approved_leave,
    is_employee_active,
    month_dates,
)
from roster_core.sample_data import build_sample_dataset  # noqa: E402
from roster_core.solver import (  # noqa: E402
    SolveOptions,
    SolveResult,
    repair_roster,
    solve_roster,
)


WEEKDAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _fmt_date(on_date: date) -> str:
    """Format date consistently as e.g. 'Tue 19 Jan'."""
    return f"{on_date.strftime('%a')} {on_date.day} {on_date.strftime('%b')}"


def _humanize_gap_reason(
    roster_input: RosterInput,
    process_id: int,
    on_date: date,
    required: int,
    actual: int,
) -> str:
    """Build a human-readable gap reason using employee and brand/process names (no raw IDs)."""
    emp_by_id = {e.id: e for e in roster_input.employees}
    eligible = eligible_assignments(process_id, on_date, roster_input.assignments, emp_by_id)
    eligible_ids = tuple(dict.fromkeys(a.employee_id for a in eligible))
    eligible_names = [emp_by_id[eid].name for eid in eligible_ids]

    if len(eligible_ids) < required:
        names_text = ", ".join(eligible_names) if eligible_names else "none"
        return (
            f"{required} staff required, but only {len(eligible_ids)} eligible active "
            f"employee(s) exist ({names_text})"
        )

    on_leave_names = [
        emp_by_id[eid].name
        for eid in eligible_ids
        if get_approved_leave(eid, on_date, roster_input.leave_requests) is not None
    ]
    if len(eligible_ids) - len(on_leave_names) < required:
        return (
            f"{required} staff required; eligible employee(s) {', '.join(on_leave_names)} "
            "are on approved leave"
        )

    return (
        f"{required} staff required, {actual} assigned; remaining eligible employee(s) "
        f"({', '.join(eligible_names)}) constrained by rest or capacity rules"
    )


def _humanize_violation_message(
    v_code: str,
    raw_message: str,
    on_date: date,
    brand_name: str | None,
    proc_type: str | None,
    emp_names: list[str],
    details: dict[str, object],
) -> str:
    """Format violation messages using employee/brand names and 'Tue 19 Jan' dates."""
    date_str = _fmt_date(on_date)
    if v_code == "C1_COVERAGE_SHORTFALL" and brand_name and proc_type:
        req = details.get("required", "?")
        act = details.get("actual", "?")
        sf = details.get("shortfall", "?")
        return f"{brand_name} {proc_type} on {date_str}: {req} staff required, {act} assigned (short {sf})"
    if v_code == "S1_PREFERRED_OFF_UNMET" and emp_names:
        return f"{', '.join(emp_names)} worked on preferred weekly-off weekday ({date_str})"
    if v_code == "S3_UNSTABLE_WEEKOFF_PATTERN" and emp_names:
        prev_wds = details.get("prev_weekdays", ())
        curr_wds = details.get("curr_weekdays", ())
        prev_lbl = ", ".join(WEEKDAY_NAMES[int(w)] for w in prev_wds) if prev_wds else "none"
        curr_lbl = ", ".join(WEEKDAY_NAMES[int(w)] for w in curr_wds) if curr_wds else "none"
        return f"{', '.join(emp_names)} weekly-off weekday changed from {prev_lbl} to {curr_lbl}"
    return raw_message


def _replacement_analysis(
    roster_input: RosterInput,
    plan: RosterPlan,
    recomputed_loads: dict[tuple[int, date], int],
    process_id: int,
    on_date: date,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Compute replacement candidates and why other eligible employees cannot cover using M1 rules."""
    emp_by_id = {e.id: e for e in roster_input.employees}
    pod_by_id = {p.id: p.name for p in roster_input.pods}
    proc_by_id = {p.id: p for p in roster_input.processes}
    proc = proc_by_id[process_id]

    candidates: list[dict[str, object]] = []
    cannot_cover: list[dict[str, object]] = []
    seen_emp: set[int] = set()

    for assignment in eligible_assignments(process_id, on_date, roster_input.assignments, emp_by_id):
        eid = assignment.employee_id
        if eid in seen_emp:
            continue
        seen_emp.add(eid)
        emp = emp_by_id[eid]
        pod_name = pod_by_id.get(emp.pod_id, f"Pod {emp.pod_id}")
        rd = plan.days.get((eid, on_date))
        curr_load = recomputed_loads.get((eid, on_date), 0)
        cap = employee_daily_capacity(emp, roster_input.config)
        rem_cap = cap - curr_load

        approved_leave = get_approved_leave(eid, on_date, roster_input.leave_requests)
        if approved_leave is not None:
            cannot_cover.append(
                {
                    "employee_id": eid,
                    "employee_name": emp.name,
                    "pod_name": pod_name,
                    "role": assignment.role.value,
                    "reason": f"On approved {approved_leave.type.value} leave",
                }
            )
            continue

        if rd is not None and any(d.process_id == process_id for d in rd.duties):
            cannot_cover.append(
                {
                    "employee_id": eid,
                    "employee_name": emp.name,
                    "pod_name": pod_name,
                    "role": assignment.role.value,
                    "reason": "Already assigned to this process",
                }
            )
            continue

        if rd is not None and rd.status == RosterDayStatus.HOLIDAY:
            cannot_cover.append(
                {
                    "employee_id": eid,
                    "employee_name": emp.name,
                    "pod_name": pod_name,
                    "role": assignment.role.value,
                    "reason": "Off on public holiday",
                }
            )
            continue

        if rd is not None and rd.is_weekly_off:
            cannot_cover.append(
                {
                    "employee_id": eid,
                    "employee_name": emp.name,
                    "pod_name": pod_name,
                    "role": assignment.role.value,
                    "reason": "Scheduled weekly off (C2/C3 requires rest)",
                }
            )
            continue

        if rem_cap < proc.load_units:
            cannot_cover.append(
                {
                    "employee_id": eid,
                    "employee_name": emp.name,
                    "pod_name": pod_name,
                    "role": assignment.role.value,
                    "reason": f"At capacity ({curr_load}/{cap} units; process requires {proc.load_units})",
                }
            )
            continue

        candidates.append(
            {
                "employee_id": eid,
                "employee_name": emp.name,
                "pod_name": pod_name,
                "role": assignment.role.value,
                "current_load": curr_load,
                "daily_capacity": cap,
                "remaining_capacity": rem_cap,
            }
        )

    return candidates, cannot_cover


def _serialize_solve_result(
    roster_input: RosterInput,
    result: SolveResult,
) -> dict[str, object]:
    """Serialize a full SolveResult (plan, coverage summary, violations, gaps)."""
    brand_by_id = {b.id: b for b in roster_input.brands}
    proc_by_id = {p.id: p for p in roster_input.processes}
    emp_by_id = {e.id: e for e in roster_input.employees}
    holiday_by_date = {h.on_date: h.name for h in roster_input.holidays}
    holiday_dates = set(holiday_by_date)
    all_days = month_dates(roster_input.month_start, roster_input.month_end)

    role_lookup: dict[tuple[int, int, date], str] = {}
    for day in all_days:
        for proc in roster_input.processes:
            for assignment in eligible_assignments(proc.id, day, roster_input.assignments, emp_by_id):
                k = (assignment.employee_id, proc.id, day)
                if k not in role_lookup or assignment.role == AssignmentRole.PRIMARY:
                    role_lookup[k] = assignment.role.value

    val = result.validation_result
    plan = result.roster_plan
    days_payload: list[dict[str, object]] = []
    daily_summary: list[dict[str, object]] = []
    violations_payload: list[dict[str, object]] = []
    gaps_payload: list[dict[str, object]] = []

    if plan is not None and val is not None:
        for emp in roster_input.employees:
            for day in all_days:
                rd = plan.days.get((emp.id, day))
                if rd is None:
                    continue
                duties_list = []
                for duty in rd.duties:
                    proc = proc_by_id[duty.process_id]
                    brand = brand_by_id[proc.brand_id]
                    duties_list.append(
                        {
                            "process_id": proc.id,
                            "brand_id": brand.id,
                            "brand_name": brand.name,
                            "process_type": proc.type,
                            "load_units": proc.load_units,
                            "is_cover": duty.is_cover,
                            "locked": duty.locked,
                            "role": role_lookup.get((emp.id, proc.id, day), "backup" if duty.is_cover else "primary"),
                        }
                    )
                days_payload.append(
                    {
                        "employee_id": emp.id,
                        "on_date": day.isoformat(),
                        "status": rd.status.value,
                        "is_weekly_off": rd.is_weekly_off,
                        "locked": rd.locked,
                        "load_units": val.recomputed_daily_loads.get((emp.id, day), 0),
                        "daily_capacity": employee_daily_capacity(emp, roster_input.config),
                        "duties": duties_list,
                    }
                )

        demand = build_demand_map(
            roster_input.month_start,
            roster_input.month_end,
            brand_by_id,
            roster_input.processes,
            roster_input.coverage_rules,
            holiday_dates,
        )
        gaps_by_date: dict[date, list[dict[str, object]]] = {}
        for gap in result.coverage_gaps:
            candidates, cannot_cover = _replacement_analysis(
                roster_input, plan, val.recomputed_daily_loads, gap.process_id, gap.on_date
            )
            eligible_count = len(
                {
                    a.employee_id
                    for a in eligible_assignments(gap.process_id, gap.on_date, roster_input.assignments, emp_by_id)
                }
            )
            gap_obj = {
                "brand_id": gap.brand_id,
                "brand_name": gap.brand_name,
                "process_id": gap.process_id,
                "process_type": gap.process_type,
                "on_date": gap.on_date.isoformat(),
                "required": gap.required,
                "eligible": eligible_count,
                "actual": gap.actual,
                "shortfall": gap.shortfall,
                "reason": _humanize_gap_reason(
                    roster_input, gap.process_id, gap.on_date, gap.required, gap.actual
                ),
                "replacement_candidates": candidates,
                "cannot_cover_reasons": cannot_cover,
            }
            gaps_payload.append(gap_obj)
            gaps_by_date.setdefault(gap.on_date, []).append(gap_obj)

        for day in all_days:
            req_procs = [pid for (pid, d), min_s in demand.items() if d == day and min_s > 0]
            covered_procs = [
                pid
                for pid in req_procs
                if val.recomputed_coverage.get((pid, day), 0) >= demand[(pid, day)]
            ]
            day_gaps = gaps_by_date.get(day, [])
            working_ids = []
            weekly_off_ids = []
            holiday_ids = []
            leave_ids = []
            compoff_ids = []
            for emp in roster_input.employees:
                if not is_employee_active(emp, day):
                    continue
                rd = plan.days.get((emp.id, day))
                if rd is None:
                    continue
                if rd.status == RosterDayStatus.WORKING:
                    working_ids.append(emp.id)
                elif rd.status == RosterDayStatus.WEEKLY_OFF:
                    weekly_off_ids.append(emp.id)
                elif rd.status == RosterDayStatus.HOLIDAY:
                    holiday_ids.append(emp.id)
                elif rd.status == RosterDayStatus.LEAVE:
                    leave_ids.append(emp.id)
                elif rd.status == RosterDayStatus.COMP_OFF:
                    compoff_ids.append(emp.id)

            daily_summary.append(
                {
                    "on_date": day.isoformat(),
                    "holiday_name": holiday_by_date.get(day),
                    "required_process_count": len(req_procs),
                    "covered_process_count": len(covered_procs),
                    "gap_count": len(day_gaps),
                    "total_shortfall": sum(g["shortfall"] for g in day_gaps),
                    "working_employee_ids": working_ids,
                    "weekly_off_employee_ids": weekly_off_ids,
                    "holiday_employee_ids": holiday_ids,
                    "leave_employee_ids": leave_ids,
                    "comp_off_employee_ids": compoff_ids,
                    "gaps": day_gaps,
                }
            )

        for v in val.violations:
            proc = proc_by_id.get(v.process_id) if v.process_id is not None else None
            brand = brand_by_id.get(proc.brand_id) if proc is not None else None
            candidates = []
            cannot_cover = []
            eligible_count = None
            if v.code.value == "C1_COVERAGE_SHORTFALL" and v.process_id is not None:
                candidates, cannot_cover = _replacement_analysis(
                    roster_input, plan, val.recomputed_daily_loads, v.process_id, v.on_date
                )
                eligible_count = len(
                    {
                        a.employee_id
                        for a in eligible_assignments(
                            v.process_id, v.on_date, roster_input.assignments, emp_by_id
                        )
                    }
                )
            emp_names = [emp_by_id[eid].name for eid in v.employee_ids if eid in emp_by_id]
            clean_details = {
                k: list(val_item) if isinstance(val_item, tuple) else val_item
                for k, val_item in v.details.items()
            }
            violations_payload.append(
                {
                    "violation_key": v.violation_key,
                    "code": v.code.value,
                    "severity": v.severity.value,
                    "on_date": v.on_date.isoformat(),
                    "process_id": v.process_id,
                    "process_type": proc.type if proc is not None else None,
                    "brand_id": brand.id if brand is not None else None,
                    "brand_name": brand.name if brand is not None else None,
                    "employee_ids": list(v.employee_ids),
                    "employee_names": emp_names,
                    "message": _humanize_violation_message(
                        v.code.value,
                        v.message,
                        v.on_date,
                        brand.name if brand is not None else None,
                        proc.type if proc is not None else None,
                        emp_names,
                        clean_details,
                    ),
                    "involves_lock": v.involves_lock,
                    "eligible_count": eligible_count,
                    "details": clean_details,
                    "replacement_candidates": candidates,
                    "cannot_cover_reasons": cannot_cover,
                }
            )

    sev_counts = dict(Counter(v["severity"] for v in violations_payload))
    code_counts = dict(Counter(v["code"] for v in violations_payload))

    return {
        "cp_sat_status": result.cp_sat_status_name,
        "solver_status": result.solver_status.value,
        "elapsed_seconds": round(result.elapsed_seconds, 4),
        "total_shortfall": result.total_shortfall,
        "has_usable_solution": result.has_usable_solution,
        "can_publish": val.can_publish if val is not None else False,
        "violation_counts_by_severity": sev_counts,
        "violation_counts_by_code": code_counts,
        "pending_checks": [
            {
                "code": pc.code.value,
                "employee_id": pc.employee_id,
                "week_start": pc.week_start.isoformat(),
                "week_end": pc.week_end.isoformat(),
                "status": pc.status,
                "reason": pc.reason,
            }
            for pc in (val.pending_checks if val is not None else ())
        ],
        "days": days_payload,
        "daily_summary": daily_summary,
        "coverage_gaps": gaps_payload,
        "violations": violations_payload,
    }


def main() -> None:
    ds_conflict = build_sample_dataset(2027, 1, include_deliberate_conflicts=True)
    ri = ds_conflict.roster_input

    # 1. Primary January 2027 solve (default dataset with 2 deliberate conflicts)
    primary_res = solve_roster(ri, SolveOptions(time_limit_seconds=20.0, num_search_workers=4))

    # 2. Clean January 2027 solve + real M3 repair example
    ds_clean = build_sample_dataset(2027, 1, include_deliberate_conflicts=False)
    clean_res = solve_roster(
        ds_clean.roster_input, SolveOptions(time_limit_seconds=20.0, num_search_workers=4)
    )
    assert clean_res.roster_plan is not None

    # Plant a realistic mid-month unplanned leave effective 2027-01-18:
    # - Emp 4 (Divya Iyer, sole primary of Brand 4 Veda Brews) takes unplanned leave on 2027-01-20
    #   (covered cleanly by backup Emp 32).
    # - Emp 1 (Aarav Sharma, sole primary of Brand 1 Velora Skin) AND Emp 29 (Chetan Das, sole backup)
    #   are unavailable on 2027-01-21 (creates a real newly created gap on Brand 1 CS).
    repair_leaves = ds_clean.roster_input.leave_requests + (
        LeaveRequest(
            id=101,
            employee_id=4,
            starts_on=date(2027, 1, 20),
            ends_on=date(2027, 1, 20),
            type=LeaveType.UNPLANNED,
            status=LeaveStatus.APPROVED,
        ),
        LeaveRequest(
            id=102,
            employee_id=1,
            starts_on=date(2027, 1, 21),
            ends_on=date(2027, 1, 21),
            type=LeaveType.UNPLANNED,
            status=LeaveStatus.APPROVED,
        ),
        LeaveRequest(
            id=103,
            employee_id=29,
            starts_on=date(2027, 1, 21),
            ends_on=date(2027, 1, 21),
            type=LeaveType.PLANNED,
            status=LeaveStatus.APPROVED,
        ),
    )
    updated_input = replace(ds_clean.roster_input, leave_requests=repair_leaves)
    repair_res = repair_roster(
        clean_res.roster_plan,
        updated_input,
        effective_from=date(2027, 1, 18),
        options=SolveOptions(time_limit_seconds=15.0, num_search_workers=4),
    )

    # 3. Real solver simulation scenarios for Screen 3
    infeasible_lock = {
        (3, date(2027, 1, 13)): RosterDay(
            employee_id=3,
            on_date=date(2027, 1, 13),
            status=RosterDayStatus.WORKING,
            duties=(Duty(process_id=3, locked=True),),
            locked=True,
        )
    }
    infeasible_res = solve_roster(
        ri, SolveOptions(time_limit_seconds=5.0, num_search_workers=1, locks=infeasible_lock)
    )
    timeout_res = solve_roster(
        ds_clean.roster_input, SolveOptions(time_limit_seconds=0.0, num_search_workers=1)
    )

    pod_by_id = {p.id: p.name for p in ri.pods}
    brand_by_id = {b.id: b.name for b in ri.brands}
    shift_by_id = {s.id: s for s in ri.shifts}

    payload = {
        "generated_at": "2027-01-01T00:00:00Z",
        "month": "2027-01",
        "month_start": ri.month_start.isoformat(),
        "month_end": ri.month_end.isoformat(),
        "default_week_start": "2027-01-18",
        "default_week_end": "2027-01-24",
        "master_data": {
            "pods": [
                {"id": p.id, "name": p.name, "lead_employee_id": p.lead_employee_id}
                for p in ri.pods
            ],
            "employees": [
                {
                    "id": e.id,
                    "pod_id": e.pod_id,
                    "pod_name": pod_by_id[e.pod_id],
                    "name": e.name,
                    "daily_capacity": e.daily_capacity,
                    "weekly_offs": e.weekly_offs,
                    "max_consecutive_days": e.max_consecutive_days,
                }
                for e in ri.employees
            ],
            "brands": [{"id": b.id, "name": b.name} for b in ri.brands],
            "processes": [
                {
                    "id": p.id,
                    "brand_id": p.brand_id,
                    "brand_name": brand_by_id[p.brand_id],
                    "shift_id": p.shift_id,
                    "shift_name": shift_by_id[p.shift_id].name,
                    "type": p.type,
                    "operating_weekdays": sorted(p.operating_weekdays),
                    "closed_on_holidays": p.closed_on_holidays,
                    "load_units": p.load_units,
                }
                for p in ri.processes
            ],
            "holidays": [
                {"id": h.id, "on_date": h.on_date.isoformat(), "name": h.name}
                for h in ri.holidays
            ],
            "leaves": [
                {
                    "id": lr.id,
                    "employee_id": lr.employee_id,
                    "starts_on": lr.starts_on.isoformat(),
                    "ends_on": lr.ends_on.isoformat(),
                    "type": lr.type.value,
                    "status": lr.status.value,
                }
                for lr in ri.leave_requests
            ],
        },
        "primary_roster": _serialize_solve_result(ri, primary_res),
        "repair_example": {
            "effective_from": repair_res.effective_from.isoformat(),
            "baseline_label": "Clean January 2027 scenario (no planted gaps)",
            "baseline_note": (
                "Uses a separate valid January 2027 baseline without the main Roster grid's "
                "two planted conflicts so you can isolate the impact of new mid-month leave."
            ),
            "trigger_summary": (
                "Approved unplanned leave for Divya Iyer (Veda Brews) on Wed 20 Jan, "
                "and Aarav Sharma (Velora Skin) plus backup Chetan Das on Thu 21 Jan."
            ),
            "unchanged_count": len(repair_res.unchanged_assignments),
            "unchanged_past_count": sum(
                1 for _, d in repair_res.unchanged_assignments if d < repair_res.effective_from
            ),
            "changed_assignments": [
                {
                    "employee_id": c.employee_id,
                    "on_date": c.on_date.isoformat(),
                    "previous_status": c.previous_status.value if c.previous_status else None,
                    "new_status": c.new_status.value,
                    "previous_is_weekly_off": c.previous_is_weekly_off,
                    "new_is_weekly_off": c.new_is_weekly_off,
                    "previous_process_ids": list(c.previous_process_ids),
                    "new_process_ids": list(c.new_process_ids),
                }
                for c in repair_res.changed_assignments
            ],
            "newly_created_gaps": [
                {
                    "brand_id": g.brand_id,
                    "brand_name": g.brand_name,
                    "process_id": g.process_id,
                    "process_type": g.process_type,
                    "on_date": g.on_date.isoformat(),
                    "required": g.required,
                    "actual": g.actual,
                    "shortfall": g.shortfall,
                    "reason": _humanize_gap_reason(
                        updated_input, g.process_id, g.on_date, g.required, g.actual
                    ),
                }
                for g in repair_res.newly_created_gaps
            ],
            "original_roster": _serialize_solve_result(ds_clean.roster_input, clean_res),
            "repaired_roster": _serialize_solve_result(updated_input, repair_res.solve_result),
        },
        "simulation_scenarios": {
            "valid": _serialize_solve_result(ds_clean.roster_input, clean_res),
            "partial_with_gaps": _serialize_solve_result(ri, primary_res),
            "infeasible": {
                "cp_sat_status": infeasible_res.cp_sat_status_name,
                "solver_status": infeasible_res.solver_status.value,
                "elapsed_seconds": round(infeasible_res.elapsed_seconds, 4),
                "total_shortfall": infeasible_res.total_shortfall,
                "has_usable_solution": infeasible_res.has_usable_solution,
                "can_publish": False,
                "reason": "Manual lock on Chirag Patel (Wed 13 Jan) conflicts with approved leave (H1 vs H4).",
            },
            "timed_out": {
                "cp_sat_status": timeout_res.cp_sat_status_name,
                "solver_status": timeout_res.solver_status.value,
                "elapsed_seconds": round(timeout_res.elapsed_seconds, 4),
                "total_shortfall": timeout_res.total_shortfall,
                "has_usable_solution": timeout_res.has_usable_solution,
                "can_publish": False,
                "reason": "CP-SAT reached 0.0 s time limit before finding an incumbent solution.",
            },
        },
    }

    out_path = ROOT_DIR / "frontend" / "public" / "data" / "roster-prototype.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Exported prototype JSON to {out_path} ({out_path.stat().st_size} bytes)")
    print(
        f"Primary roster: {primary_res.solver_status.value}, "
        f"gaps={len(primary_res.coverage_gaps)}, "
        f"repair_changes={len(repair_res.changed_assignments)}, "
        f"repair_new_gaps={len(repair_res.newly_created_gaps)}"
    )


if __name__ == "__main__":
    main()
