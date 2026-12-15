"""JSON snapshot serialization and reconstruction for immutable roster inputs."""

from __future__ import annotations

from datetime import date, time
from typing import Any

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
    Shift,
    WeekOffPreference,
)

SNAPSHOT_SCHEMA_VERSION = 1

_REQUIRED_TOP_LEVEL_KEYS = (
    "schema_version",
    "month_start",
    "month_end",
    "pods",
    "employees",
    "brands",
    "processes",
    "shifts",
    "coverage_rules",
    "assignments",
)


class MissingInputSnapshotError(RuntimeError):
    """Raised when a persisted roster lacks a valid immutable input snapshot."""


def _date_to_iso(value: date | None) -> str | None:
    return value.isoformat() if value is not None else None


def _iso_to_date(value: str | None) -> date | None:
    if value is None:
        return None
    return date.fromisoformat(value)


def _time_to_iso(value: time) -> str:
    return value.isoformat()


def _iso_to_time(value: str) -> time:
    return time.fromisoformat(value)


def has_valid_input_snapshot(snapshot: dict[str, Any] | None) -> bool:
    """Return True only when a persisted input_snapshot carries full domain input data."""
    if not isinstance(snapshot, dict):
        return False
    if snapshot.get("schema_version") != SNAPSHOT_SCHEMA_VERSION:
        return False
    return all(key in snapshot for key in _REQUIRED_TOP_LEVEL_KEYS)


def roster_input_to_snapshot(roster_input: RosterInput) -> dict[str, Any]:
    """Serialize an M1 RosterInput into a self-contained JSON-safe dictionary."""
    cfg = roster_input.config
    return {
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "month_start": roster_input.month_start.isoformat(),
        "month_end": roster_input.month_end.isoformat(),
        "config": {
            "default_daily_capacity": cfg.default_daily_capacity,
            "default_weekly_offs": cfg.default_weekly_offs,
            "default_max_consecutive_days": cfg.default_max_consecutive_days,
            "compoff_expiry_days": cfg.compoff_expiry_days,
            "min_shift_rest_minutes": cfg.min_shift_rest_minutes,
            "week_start_weekday": cfg.week_start_weekday,
            "allow_same_shift_multi_process": cfg.allow_same_shift_multi_process,
        },
        "pods": [
            {
                "id": p.id,
                "name": p.name,
                "lead_employee_id": p.lead_employee_id,
                "active": p.active,
            }
            for p in roster_input.pods
        ],
        "employees": [
            {
                "id": e.id,
                "pod_id": e.pod_id,
                "name": e.name,
                "daily_capacity": e.daily_capacity,
                "weekly_offs": e.weekly_offs,
                "max_consecutive_days": e.max_consecutive_days,
                "joined_on": _date_to_iso(e.joined_on),
                "left_on": _date_to_iso(e.left_on),
                "active": e.active,
            }
            for e in roster_input.employees
        ],
        "brands": [
            {"id": b.id, "name": b.name, "active": b.active}
            for b in roster_input.brands
        ],
        "shifts": [
            {
                "id": s.id,
                "name": s.name,
                "starts_at": _time_to_iso(s.starts_at),
                "ends_at": _time_to_iso(s.ends_at),
                "active": s.active,
            }
            for s in roster_input.shifts
        ],
        "processes": [
            {
                "id": proc.id,
                "brand_id": proc.brand_id,
                "shift_id": proc.shift_id,
                "type": proc.type,
                "operating_weekdays": sorted(proc.operating_weekdays),
                "closed_on_holidays": proc.closed_on_holidays,
                "load_units": proc.load_units,
                "active": proc.active,
            }
            for proc in roster_input.processes
        ],
        "coverage_rules": [
            {
                "id": r.id,
                "process_id": r.process_id,
                "min_staff": r.min_staff,
                "weekday": r.weekday,
                "on_date": _date_to_iso(r.on_date),
                "effective_from": _date_to_iso(r.effective_from),
                "effective_to": _date_to_iso(r.effective_to),
                "active": r.active,
            }
            for r in roster_input.coverage_rules
        ],
        "assignments": [
            {
                "id": a.id,
                "employee_id": a.employee_id,
                "process_id": a.process_id,
                "role": a.role.value,
                "priority": a.priority,
                "effective_from": _date_to_iso(a.effective_from),
                "effective_to": _date_to_iso(a.effective_to),
                "active": a.active,
            }
            for a in roster_input.assignments
        ],
        "holidays": [
            {
                "id": h.id,
                "on_date": h.on_date.isoformat(),
                "name": h.name,
            }
            for h in roster_input.holidays
        ],
        "leave_requests": [
            {
                "id": lr.id,
                "employee_id": lr.employee_id,
                "starts_on": lr.starts_on.isoformat(),
                "ends_on": lr.ends_on.isoformat(),
                "type": lr.type.value,
                "status": lr.status.value,
                "compoff_credit_ids": list(lr.compoff_credit_ids),
            }
            for lr in roster_input.leave_requests
        ],
        "compoff_credits": [
            {
                "id": c.id,
                "employee_id": c.employee_id,
                "earned_on": c.earned_on.isoformat(),
                "expires_on": c.expires_on.isoformat(),
                "status": c.status.value,
                "approved_by": c.approved_by,
                "used_leave_id": c.used_leave_id,
            }
            for c in roster_input.compoff_credits
        ],
        "preferences": [
            {
                "id": pref.id,
                "employee_id": pref.employee_id,
                "weekday": pref.weekday,
                "weight": pref.weight,
            }
            for pref in roster_input.preferences
        ],
        "prior_days": [
            {
                "employee_id": rd.employee_id,
                "on_date": rd.on_date.isoformat(),
                "status": rd.status.value,
                "is_weekly_off": rd.is_weekly_off,
                "locked": rd.locked,
                "duties": [
                    {
                        "process_id": d.process_id,
                        "is_cover": d.is_cover,
                        "locked": d.locked,
                    }
                    for d in rd.duties
                ],
            }
            for (_, _), rd in sorted(
                roster_input.prior_days.items(), key=lambda item: (item[0][1], item[0][0])
            )
        ],
    }


def roster_input_from_snapshot(snapshot: dict[str, Any] | None) -> RosterInput:
    """Reconstruct an authoritative M1 RosterInput strictly from a saved snapshot."""
    if not has_valid_input_snapshot(snapshot):
        raise MissingInputSnapshotError(
            "Roster version has no valid input_snapshot. Cannot validate or render "
            "without silently falling back to current master data."
        )

    assert snapshot is not None
    raw_cfg = snapshot.get("config") or {}
    config = DomainConfig(
        default_daily_capacity=int(raw_cfg.get("default_daily_capacity", 100)),
        default_weekly_offs=int(raw_cfg.get("default_weekly_offs", 1)),
        default_max_consecutive_days=int(raw_cfg.get("default_max_consecutive_days", 6)),
        compoff_expiry_days=int(raw_cfg.get("compoff_expiry_days", 60)),
        min_shift_rest_minutes=int(raw_cfg.get("min_shift_rest_minutes", 480)),
        week_start_weekday=int(raw_cfg.get("week_start_weekday", 0)),
        allow_same_shift_multi_process=bool(
            raw_cfg.get("allow_same_shift_multi_process", True)
        ),
    )

    pods = tuple(
        Pod(
            id=int(p["id"]),
            name=str(p["name"]),
            lead_employee_id=(
                int(p["lead_employee_id"]) if p.get("lead_employee_id") is not None else None
            ),
            active=bool(p.get("active", True)),
        )
        for p in snapshot["pods"]
    )
    employees = tuple(
        Employee(
            id=int(e["id"]),
            pod_id=int(e["pod_id"]),
            name=str(e["name"]),
            daily_capacity=int(e["daily_capacity"]),
            weekly_offs=int(e["weekly_offs"]),
            max_consecutive_days=int(e["max_consecutive_days"]),
            joined_on=_iso_to_date(e.get("joined_on")),
            left_on=_iso_to_date(e.get("left_on")),
            active=bool(e.get("active", True)),
        )
        for e in snapshot["employees"]
    )
    brands = tuple(
        Brand(
            id=int(b["id"]),
            name=str(b["name"]),
            active=bool(b.get("active", True)),
        )
        for b in snapshot["brands"]
    )
    shifts = tuple(
        Shift(
            id=int(s["id"]),
            name=str(s["name"]),
            starts_at=_iso_to_time(s["starts_at"]),
            ends_at=_iso_to_time(s["ends_at"]),
            active=bool(s.get("active", True)),
        )
        for s in snapshot["shifts"]
    )
    processes = tuple(
        Process(
            id=int(p["id"]),
            brand_id=int(p["brand_id"]),
            shift_id=int(p["shift_id"]),
            type=str(p["type"]),
            operating_weekdays=frozenset(int(wd) for wd in p["operating_weekdays"]),
            closed_on_holidays=bool(p["closed_on_holidays"]),
            load_units=int(p["load_units"]),
            active=bool(p.get("active", True)),
        )
        for p in snapshot["processes"]
    )
    coverage_rules = tuple(
        CoverageRule(
            id=int(r["id"]),
            process_id=int(r["process_id"]),
            min_staff=int(r["min_staff"]),
            weekday=int(r["weekday"]) if r.get("weekday") is not None else None,
            on_date=_iso_to_date(r.get("on_date")),
            effective_from=_iso_to_date(r.get("effective_from")),
            effective_to=_iso_to_date(r.get("effective_to")),
            active=bool(r.get("active", True)),
        )
        for r in snapshot["coverage_rules"]
    )
    assignments = tuple(
        Assignment(
            id=int(a["id"]),
            employee_id=int(a["employee_id"]),
            process_id=int(a["process_id"]),
            role=AssignmentRole(a["role"]),
            priority=int(a.get("priority", 1)),
            effective_from=_iso_to_date(a.get("effective_from")),
            effective_to=_iso_to_date(a.get("effective_to")),
            active=bool(a.get("active", True)),
        )
        for a in snapshot["assignments"]
    )
    holidays = tuple(
        Holiday(
            id=int(h["id"]),
            on_date=date.fromisoformat(h["on_date"]),
            name=str(h["name"]),
        )
        for h in snapshot.get("holidays", [])
    )
    leave_requests = tuple(
        LeaveRequest(
            id=int(lr["id"]),
            employee_id=int(lr["employee_id"]),
            starts_on=date.fromisoformat(lr["starts_on"]),
            ends_on=date.fromisoformat(lr["ends_on"]),
            type=LeaveType(lr["type"]),
            status=LeaveStatus(lr["status"]),
            compoff_credit_ids=tuple(int(cid) for cid in lr.get("compoff_credit_ids", [])),
        )
        for lr in snapshot.get("leave_requests", [])
    )
    compoff_credits = tuple(
        CompOffCredit(
            id=int(c["id"]),
            employee_id=int(c["employee_id"]),
            earned_on=date.fromisoformat(c["earned_on"]),
            expires_on=date.fromisoformat(c["expires_on"]),
            status=CompOffStatus(c["status"]),
            approved_by=int(c["approved_by"]) if c.get("approved_by") is not None else None,
            used_leave_id=int(c["used_leave_id"]) if c.get("used_leave_id") is not None else None,
        )
        for c in snapshot.get("compoff_credits", [])
    )
    preferences = tuple(
        WeekOffPreference(
            id=int(pref["id"]),
            employee_id=int(pref["employee_id"]),
            weekday=int(pref["weekday"]),
            weight=int(pref.get("weight", 1)),
        )
        for pref in snapshot.get("preferences", [])
    )

    prior_days: dict[tuple[int, date], RosterDay] = {}
    for item in snapshot.get("prior_days", []):
        emp_id = int(item["employee_id"])
        on_date = date.fromisoformat(item["on_date"])
        duties = tuple(
            Duty(
                process_id=int(d["process_id"]),
                is_cover=bool(d.get("is_cover", False)),
                locked=bool(d.get("locked", False)),
            )
            for d in item.get("duties", [])
        )
        prior_days[(emp_id, on_date)] = RosterDay(
            employee_id=emp_id,
            on_date=on_date,
            status=RosterDayStatus(item["status"]),
            duties=duties,
            is_weekly_off=bool(item.get("is_weekly_off", False)),
            locked=bool(item.get("locked", False)),
        )

    return RosterInput(
        month_start=date.fromisoformat(snapshot["month_start"]),
        month_end=date.fromisoformat(snapshot["month_end"]),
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
        config=config,
    )
