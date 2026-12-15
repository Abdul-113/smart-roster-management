"""Read-model serializers and live M1/M2 violation recomputation from persisted snapshots."""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Any

from roster_core.models import (
    AssignmentRole,
    Duty,
    RosterDay,
    RosterDayStatus,
    RosterInput,
    RosterPlan,
)
from roster_core.rules import (
    build_demand_map,
    eligible_assignments,
    employee_daily_capacity,
    get_approved_leave,
    is_employee_active,
    month_dates,
)
from roster_core.validator import ValidationResult, Violation, validate_roster

from app.models import RosterModel
from app.snapshots import roster_input_from_snapshot

WEEKDAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _fmt_date(on_date: date) -> str:
    return f"{on_date.strftime('%a')} {on_date.day} {on_date.strftime('%b')}"


def roster_plan_from_model(roster_row: RosterModel, roster_input: RosterInput) -> RosterPlan:
    """Reconstruct an M1 RosterPlan strictly from persisted RosterDay and Duty records."""
    days: dict[tuple[int, date], RosterDay] = {}
    for rd in roster_row.roster_days:
        duties = tuple(
            Duty(
                process_id=d.process_id,
                is_cover=d.is_cover,
                locked=d.locked,
            )
            for d in sorted(rd.duties, key=lambda item: item.process_id)
        )
        days[(rd.employee_id, rd.on_date)] = RosterDay(
            employee_id=rd.employee_id,
            on_date=rd.on_date,
            status=RosterDayStatus(rd.status),
            duties=duties,
            is_weekly_off=rd.is_weekly_off,
            locked=rd.locked,
        )
    return RosterPlan(
        month_start=roster_input.month_start,
        month_end=roster_input.month_end,
        days=days,
        prior_days=roster_input.prior_days,
    )


def _humanize_gap_reason(
    roster_input: RosterInput,
    process_id: int,
    on_date: date,
    required: int,
    actual: int,
) -> str:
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
    v: Violation,
    brand_name: str | None,
    proc_type: str | None,
    emp_names: list[str],
) -> str:
    date_str = _fmt_date(v.on_date)
    if v.code.value == "C1_COVERAGE_SHORTFALL" and brand_name and proc_type:
        req = v.details.get("required", "?")
        act = v.details.get("actual", "?")
        sf = v.details.get("shortfall", "?")
        return f"{brand_name} {proc_type} on {date_str}: {req} staff required, {act} assigned (short {sf})"
    if v.code.value == "S1_PREFERRED_OFF_UNMET" and emp_names:
        return f"{', '.join(emp_names)} worked on preferred weekly-off weekday ({date_str})"
    if v.code.value == "S3_UNSTABLE_WEEKOFF_PATTERN" and emp_names:
        prev_wds = v.details.get("prev_weekdays", ())
        curr_wds = v.details.get("curr_weekdays", ())
        prev_lbl = ", ".join(WEEKDAY_NAMES[int(w)] for w in prev_wds) if prev_wds else "none"
        curr_lbl = ", ".join(WEEKDAY_NAMES[int(w)] for w in curr_wds) if curr_wds else "none"
        return f"{', '.join(emp_names)} weekly-off weekday changed from {prev_lbl} to {curr_lbl}"
    return v.message


def _replacement_analysis(
    roster_input: RosterInput,
    plan: RosterPlan,
    recomputed_loads: dict[tuple[int, date], int],
    process_id: int,
    on_date: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    emp_by_id = {e.id: e for e in roster_input.employees}
    pod_by_id = {p.id: p.name for p in roster_input.pods}
    proc = next(p for p in roster_input.processes if p.id == process_id)

    candidates: list[dict[str, Any]] = []
    cannot_cover: list[dict[str, Any]] = []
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


def recompute_roster_validation(
    roster_row: RosterModel,
) -> tuple[RosterInput, RosterPlan, ValidationResult, dict[str, Any]]:
    """Recompute M2 validation strictly from persisted roster days and its own input snapshot."""
    roster_input = roster_input_from_snapshot(roster_row.input_snapshot)
    plan = roster_plan_from_model(roster_row, roster_input)
    val = validate_roster(roster_input, plan)

    emp_by_id = {e.id: e for e in roster_input.employees}
    brand_by_id = {b.id: b for b in roster_input.brands}
    proc_by_id = {p.id: p for p in roster_input.processes}

    coverage_gaps: list[dict[str, Any]] = []
    violations_payload: list[dict[str, Any]] = []

    for v in val.violations:
        proc = proc_by_id.get(v.process_id) if v.process_id is not None else None
        brand = brand_by_id.get(proc.brand_id) if proc is not None else None
        emp_names = [emp_by_id[eid].name for eid in v.employee_ids if eid in emp_by_id]

        candidates: list[dict[str, Any]] = []
        cannot_cover: list[dict[str, Any]] = []
        eligible_count: int | None = None

        if v.process_id is not None:
            eligible_list = eligible_assignments(
                v.process_id, v.on_date, roster_input.assignments, emp_by_id
            )
            eligible_count = len({a.employee_id for a in eligible_list})
            candidates, cannot_cover = _replacement_analysis(
                roster_input, plan, val.recomputed_daily_loads, v.process_id, v.on_date
            )

        if v.code.value == "C1_COVERAGE_SHORTFALL" and proc is not None and brand is not None:
            required = int(v.details.get("required", 0))
            actual = int(v.details.get("actual", 0))
            shortfall = int(v.details.get("shortfall", max(0, required - actual)))
            reason = _humanize_gap_reason(roster_input, proc.id, v.on_date, required, actual)
            coverage_gaps.append(
                {
                    "brand_id": brand.id,
                    "brand_name": brand.name,
                    "process_id": proc.id,
                    "process_type": proc.type,
                    "on_date": v.on_date.isoformat(),
                    "required": required,
                    "eligible": eligible_count or 0,
                    "actual": actual,
                    "shortfall": shortfall,
                    "reason": reason,
                    "replacement_candidates": candidates,
                    "cannot_cover_reasons": cannot_cover,
                }
            )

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
                    v,
                    brand.name if brand else None,
                    proc.type if proc else None,
                    emp_names,
                ),
                "involves_lock": v.involves_lock,
                "eligible_count": eligible_count,
                "details": {
                    k: list(val_item) if isinstance(val_item, tuple) else val_item
                    for k, val_item in v.details.items()
                },
                "replacement_candidates": candidates,
                "cannot_cover_reasons": cannot_cover,
            }
        )

    sev_counts = Counter(v.severity.value for v in val.violations)
    code_counts = Counter(v.code.value for v in val.violations)
    pending_checks = [
        {
            "code": pc.code.value,
            "employee_id": pc.employee_id,
            "week_start": pc.week_start.isoformat(),
            "week_end": pc.week_end.isoformat(),
            "status": pc.status,
            "reason": pc.reason,
        }
        for pc in val.pending_checks
    ]

    total_shortfall = sum(g["shortfall"] for g in coverage_gaps)

    bundle = {
        "roster_id": roster_row.id,
        "month": roster_row.month.strftime("%Y-%m"),
        "version": roster_row.version,
        "status": roster_row.status,
        "solver_status": roster_row.solver_status,
        "can_publish": val.can_publish,
        "total_shortfall": total_shortfall,
        "violation_counts_by_severity": dict(sev_counts),
        "violation_counts_by_code": dict(code_counts),
        "pending_checks": pending_checks,
        "coverage_gaps": coverage_gaps,
        "violations": violations_payload,
    }
    return roster_input, plan, val, bundle


def serialize_snapshot_master_data(roster_input: RosterInput) -> dict[str, Any]:
    """Serialize snapshot master data cleanly into frontend PodItem/EmployeeItem/ProcessItem shapes."""
    pod_by_id = {p.id: p.name for p in roster_input.pods}
    brand_by_id = {b.id: b.name for b in roster_input.brands}
    shift_by_id = {s.id: s.name for s in roster_input.shifts}

    return {
        "pods": [
            {
                "id": p.id,
                "name": p.name,
                "lead_employee_id": p.lead_employee_id,
            }
            for p in roster_input.pods
        ],
        "employees": [
            {
                "id": e.id,
                "pod_id": e.pod_id,
                "pod_name": pod_by_id.get(e.pod_id, f"Pod {e.pod_id}"),
                "name": e.name,
                "daily_capacity": e.daily_capacity,
                "weekly_offs": e.weekly_offs,
                "max_consecutive_days": e.max_consecutive_days,
            }
            for e in roster_input.employees
        ],
        "brands": [{"id": b.id, "name": b.name} for b in roster_input.brands],
        "processes": [
            {
                "id": proc.id,
                "brand_id": proc.brand_id,
                "brand_name": brand_by_id.get(proc.brand_id, f"Brand {proc.brand_id}"),
                "shift_id": proc.shift_id,
                "shift_name": shift_by_id.get(proc.shift_id, f"Shift {proc.shift_id}"),
                "type": proc.type,
                "operating_weekdays": sorted(proc.operating_weekdays),
                "closed_on_holidays": proc.closed_on_holidays,
                "load_units": proc.load_units,
            }
            for proc in roster_input.processes
        ],
        "holidays": [
            {
                "id": h.id,
                "on_date": h.on_date.isoformat(),
                "name": h.name,
            }
            for h in roster_input.holidays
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
            for lr in roster_input.leave_requests
        ],
    }


def build_roster_detail_payload(roster_row: RosterModel) -> dict[str, Any]:
    """Serialize full roster grid, daily coverage summary, and recomputed M2 validation."""
    roster_input, plan, val, val_bundle = recompute_roster_validation(roster_row)

    emp_by_id = {e.id: e for e in roster_input.employees}
    brand_by_id = {b.id: b for b in roster_input.brands}
    proc_by_id = {p.id: p for p in roster_input.processes}
    holiday_by_date = {h.on_date: h.name for h in roster_input.holidays}
    holiday_dates = set(holiday_by_date)
    all_days = month_dates(roster_input.month_start, roster_input.month_end)

    role_lookup: dict[tuple[int, int, date], str] = {}
    for day in all_days:
        for proc in roster_input.processes:
            for assignment in eligible_assignments(
                proc.id, day, roster_input.assignments, emp_by_id
            ):
                k = (assignment.employee_id, proc.id, day)
                if k not in role_lookup or assignment.role == AssignmentRole.PRIMARY:
                    role_lookup[k] = assignment.role.value

    days_payload: list[dict[str, Any]] = []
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
                        "role": role_lookup.get(
                            (emp.id, proc.id, day),
                            "backup" if duty.is_cover else "primary",
                        ),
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

    gaps_by_date: dict[str, list[dict[str, Any]]] = {}
    for gap_obj in val_bundle["coverage_gaps"]:
        gaps_by_date.setdefault(str(gap_obj["on_date"]), []).append(gap_obj)

    demand = build_demand_map(
        roster_input.month_start,
        roster_input.month_end,
        brand_by_id,
        roster_input.processes,
        roster_input.coverage_rules,
        holiday_dates,
    )

    daily_summary: list[dict[str, Any]] = []
    for day in all_days:
        req_procs = [pid for (pid, d), min_s in demand.items() if d == day and min_s > 0]
        covered_procs = [
            pid
            for pid in req_procs
            if val.recomputed_coverage.get((pid, day), 0) >= demand[(pid, day)]
        ]
        day_gaps = gaps_by_date.get(day.isoformat(), [])
        working_ids: list[int] = []
        weekly_off_ids: list[int] = []
        holiday_ids: list[int] = []
        leave_ids: list[int] = []
        compoff_ids: list[int] = []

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
                "total_shortfall": sum(int(g["shortfall"]) for g in day_gaps),
                "working_employee_ids": working_ids,
                "weekly_off_employee_ids": weekly_off_ids,
                "holiday_employee_ids": holiday_ids,
                "leave_employee_ids": leave_ids,
                "comp_off_employee_ids": compoff_ids,
                "gaps": day_gaps,
            }
        )

    snapshot_meta = (
        roster_row.input_snapshot.get("metadata", {})
        if isinstance(roster_row.input_snapshot, dict)
        else {}
    )
    elapsed_seconds = float(snapshot_meta.get("elapsed_seconds", 0.0) or 0.0)

    return {
        "id": roster_row.id,
        "month": roster_row.month.strftime("%Y-%m"),
        "month_start": roster_input.month_start.isoformat(),
        "month_end": roster_input.month_end.isoformat(),
        "version": roster_row.version,
        "parent_id": roster_row.parent_id,
        "status": roster_row.status,
        "solver_status": roster_row.solver_status,
        "master_data": serialize_snapshot_master_data(roster_input),
        "roster": {
            "cp_sat_status": roster_row.solver_status,
            "solver_status": roster_row.solver_status,
            "elapsed_seconds": elapsed_seconds,
            "total_shortfall": val_bundle["total_shortfall"],
            "has_usable_solution": True,
            "can_publish": val_bundle["can_publish"],
            "violation_counts_by_severity": val_bundle["violation_counts_by_severity"],
            "violation_counts_by_code": val_bundle["violation_counts_by_code"],
            "pending_checks": val_bundle["pending_checks"],
            "days": days_payload,
            "daily_summary": daily_summary,
            "coverage_gaps": val_bundle["coverage_gaps"],
            "violations": val_bundle["violations"],
        },
    }
