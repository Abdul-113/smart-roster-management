"""Master-data setup CRUD and domain integrity service for /api/setup/."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.models import (
    AssignmentModel,
    BrandModel,
    CoverageRuleModel,
    DutyModel,
    EmployeeModel,
    HolidayModel,
    PodModel,
    ProcessModel,
    RosterModel,
    ShiftModel,
    ViolationModel,
)
from roster_core.models import AssignmentRole, CoverageRule
from roster_core.rules import parse_operating_weekdays, required_headcount


class SetupNotFoundError(LookupError):
    """Raised when a target master-data entity does not exist."""


class SetupConflictError(RuntimeError):
    """Raised on uniqueness violations, overlapping rules, or protected historical records."""


class SetupValidationError(ValueError):
    """Raised on invalid domain inputs or broken relationship invariants."""


def _validate_date_bounds(
    start: date | None,
    end: date | None,
    start_label: str,
    end_label: str,
) -> None:
    if start is not None and end is not None and start > end:
        raise SetupValidationError(
            f"{start_label} ({start.isoformat()}) cannot be after {end_label} ({end.isoformat()})."
        )


def _ranges_overlap(
    start_a: date | None,
    end_a: date | None,
    start_b: date | None,
    end_b: date | None,
) -> bool:
    eff_start_a = start_a or date.min
    eff_end_a = end_a or date.max
    eff_start_b = start_b or date.min
    eff_end_b = end_b or date.max
    return eff_start_a <= eff_end_b and eff_start_b <= eff_end_a


def _next_employee_code(db: Session) -> str:
    existing_codes = db.scalars(select(EmployeeModel.employee_code)).all()
    max_num = 0
    for code in existing_codes:
        if code.startswith("EMP-"):
            suffix = code[4:]
            if suffix.isdigit():
                max_num = max(max_num, int(suffix))
    return f"EMP-{max_num + 1:03d}"


# ---------------------------------------------------------------------------
# Serializers
# ---------------------------------------------------------------------------


def serialize_pod(pod: PodModel) -> dict[str, Any]:
    members = sorted(pod.employees, key=lambda e: e.id)
    active_count = sum(1 for e in members if e.active)
    lead = pod.lead_employee
    return {
        "id": pod.id,
        "name": pod.name,
        "lead_employee_id": pod.lead_employee_id,
        "lead_employee_name": lead.name if lead else None,
        "active": pod.active,
        "employee_count": len(members),
        "active_employee_count": active_count,
        "employee_ids": [e.id for e in members],
        "employee_names": [e.name for e in members],
    }


def serialize_employee(emp: EmployeeModel) -> dict[str, Any]:
    return {
        "id": emp.id,
        "employee_code": emp.employee_code,
        "pod_id": emp.pod_id,
        "pod_name": emp.pod.name if emp.pod else f"Pod {emp.pod_id}",
        "name": emp.name,
        "daily_capacity": emp.daily_capacity,
        "weekly_offs": emp.weekly_offs,
        "max_consecutive_days": emp.max_consecutive_days,
        "joined_on": emp.joined_on.isoformat() if emp.joined_on else None,
        "left_on": emp.left_on.isoformat() if emp.left_on else None,
        "active": emp.active,
    }


def _brand_roster_usage_ids(db: Session, brand: BrandModel) -> set[int]:
    proc_ids = {p.id for p in brand.processes}
    if not proc_ids:
        return set()
    used_ids: set[int] = set()
    duty_rows = db.execute(
        select(DutyModel.process_id).where(DutyModel.process_id.in_(proc_ids)).limit(1)
    ).all()
    if duty_rows:
        used_ids.update(r[0] for r in duty_rows)
    viol_rows = db.execute(
        select(ViolationModel.process_id)
        .where(ViolationModel.process_id.in_(proc_ids))
        .limit(1)
    ).all()
    if viol_rows:
        used_ids.update(r[0] for r in viol_rows)
    if not used_ids:
        for r in db.scalars(select(RosterModel)).all():
            snap_procs = (r.input_snapshot or {}).get("processes", [])
            if any(int(sp.get("brand_id", -1)) == brand.id for sp in snap_procs):
                used_ids.update(proc_ids)
                break
    return used_ids


def serialize_brand(brand: BrandModel, *, referenced_by_rosters: bool = False) -> dict[str, Any]:
    procs = sorted(brand.processes, key=lambda p: p.id)
    emp_map: dict[int, dict[str, Any]] = {}
    for proc in procs:
        for assign in proc.assignments:
            if assign.employee is None:
                continue
            eid = assign.employee.id
            entry = emp_map.setdefault(
                eid,
                {
                    "employee_id": eid,
                    "employee_name": assign.employee.name,
                    "active": assign.employee.active,
                    "roles": [],
                },
            )
            entry["roles"].append(
                {
                    "process_id": proc.id,
                    "process_type": proc.type,
                    "role": assign.role,
                    "assignment_active": assign.active,
                }
            )
    return {
        "id": brand.id,
        "name": brand.name,
        "active": brand.active,
        "referenced_by_rosters": referenced_by_rosters,
        "process_count": len(procs),
        "processes": [
            {
                "id": p.id,
                "type": p.type,
                "operating_weekdays": sorted(parse_operating_weekdays(p.operating_weekdays)),
                "closed_on_holidays": p.closed_on_holidays,
                "load_units": p.load_units,
                "shift_id": p.shift_id,
                "shift_name": p.shift.name if p.shift else f"Shift {p.shift_id}",
                "active": p.active,
            }
            for p in procs
        ],
        "assigned_employees": sorted(emp_map.values(), key=lambda x: x["employee_name"]),
    }


def serialize_process(proc: ProcessModel) -> dict[str, Any]:
    return {
        "id": proc.id,
        "brand_id": proc.brand_id,
        "brand_name": proc.brand.name if proc.brand else f"Brand {proc.brand_id}",
        "shift_id": proc.shift_id,
        "shift_name": proc.shift.name if proc.shift else f"Shift {proc.shift_id}",
        "type": proc.type,
        "operating_weekdays": sorted(parse_operating_weekdays(proc.operating_weekdays)),
        "closed_on_holidays": proc.closed_on_holidays,
        "load_units": proc.load_units,
        "active": proc.active,
        "assignment_count": len(proc.assignments),
        "coverage_rule_count": len(proc.coverage_rules),
    }


def serialize_assignment(assign: AssignmentModel) -> dict[str, Any]:
    emp = assign.employee
    proc = assign.process
    brand = proc.brand if proc else None
    return {
        "id": assign.id,
        "employee_id": assign.employee_id,
        "employee_name": emp.name if emp else f"Employee {assign.employee_id}",
        "employee_code": emp.employee_code if emp else "",
        "pod_name": emp.pod.name if (emp and emp.pod) else "",
        "brand_id": brand.id if brand else (proc.brand_id if proc else None),
        "brand_name": brand.name if brand else "",
        "process_id": assign.process_id,
        "process_type": proc.type if proc else f"Process {assign.process_id}",
        "role": assign.role,
        "priority": assign.priority,
        "effective_from": assign.effective_from.isoformat() if assign.effective_from else None,
        "effective_to": assign.effective_to.isoformat() if assign.effective_to else None,
        "active": assign.active,
    }


def _coverage_rule_type(rule: CoverageRuleModel) -> str:
    if rule.on_date is not None:
        return "date"
    if rule.weekday is not None:
        return "weekday"
    return "default"


def serialize_coverage_rule(rule: CoverageRuleModel) -> dict[str, Any]:
    proc = rule.process
    brand = proc.brand if proc else None
    return {
        "id": rule.id,
        "process_id": rule.process_id,
        "brand_id": brand.id if brand else (proc.brand_id if proc else None),
        "brand_name": brand.name if brand else "",
        "process_type": proc.type if proc else f"Process {rule.process_id}",
        "rule_type": _coverage_rule_type(rule),
        "weekday": rule.weekday,
        "on_date": rule.on_date.isoformat() if rule.on_date else None,
        "min_staff": rule.min_staff,
        "effective_from": rule.effective_from.isoformat() if rule.effective_from else None,
        "effective_to": rule.effective_to.isoformat() if rule.effective_to else None,
        "active": rule.active,
    }


def serialize_holiday(holiday: HolidayModel, *, snapshot_dates: set[str]) -> dict[str, Any]:
    iso = holiday.on_date.isoformat()
    return {
        "id": holiday.id,
        "on_date": iso,
        "name": holiday.name,
        "used_in_snapshots": iso in snapshot_dates,
    }


# ---------------------------------------------------------------------------
# Pods CRUD
# ---------------------------------------------------------------------------


def list_pods(db: Session) -> list[dict[str, Any]]:
    pods = db.scalars(
        select(PodModel)
        .options(selectinload(PodModel.employees), selectinload(PodModel.lead_employee))
        .order_by(PodModel.id)
    ).all()
    return [serialize_pod(p) for p in pods]


def create_pod(
    db: Session,
    *,
    name: str,
    lead_employee_id: int | None = None,
    employee_ids: list[int] | None = None,
    active: bool = True,
) -> dict[str, Any]:
    cleaned_name = name.strip()
    if not cleaned_name:
        raise SetupValidationError("Pod name is required.")
    if db.scalar(select(PodModel).where(PodModel.name == cleaned_name)) is not None:
        raise SetupConflictError(f"A pod named {cleaned_name!r} already exists.")

    pod = PodModel(name=cleaned_name, lead_employee_id=None, active=active)
    db.add(pod)
    db.flush()

    if employee_ids is not None:
        _assign_employees_to_pod(db, pod, employee_ids)

    if lead_employee_id is not None:
        _validate_and_set_pod_lead(db, pod, lead_employee_id)

    db.commit()
    return get_pod_by_id(db, pod.id)


def update_pod(
    db: Session,
    pod_id: int,
    *,
    name: str,
    lead_employee_id: int | None,
    employee_ids: list[int] | None,
    active: bool,
) -> dict[str, Any]:
    pod = db.scalar(
        select(PodModel)
        .options(selectinload(PodModel.employees), selectinload(PodModel.lead_employee))
        .where(PodModel.id == pod_id)
    )
    if pod is None:
        raise SetupNotFoundError(f"Pod {pod_id} not found.")

    cleaned_name = name.strip()
    if not cleaned_name:
        raise SetupValidationError("Pod name is required.")
    duplicate = db.scalar(
        select(PodModel).where(PodModel.name == cleaned_name, PodModel.id != pod_id)
    )
    if duplicate is not None:
        raise SetupConflictError(f"A pod named {cleaned_name!r} already exists.")

    pod.name = cleaned_name
    pod.active = active

    if employee_ids is not None:
        _assign_employees_to_pod(db, pod, employee_ids)
        db.flush()

    if lead_employee_id is not None:
        _validate_and_set_pod_lead(db, pod, lead_employee_id)
    else:
        pod.lead_employee_id = None

    db.commit()
    return get_pod_by_id(db, pod.id)


def get_pod_by_id(db: Session, pod_id: int) -> dict[str, Any]:
    pod = db.scalar(
        select(PodModel)
        .options(selectinload(PodModel.employees), selectinload(PodModel.lead_employee))
        .where(PodModel.id == pod_id)
    )
    if pod is None:
        raise SetupNotFoundError(f"Pod {pod_id} not found.")
    return serialize_pod(pod)


def _assign_employees_to_pod(db: Session, pod: PodModel, employee_ids: list[int]) -> None:
    for eid in employee_ids:
        emp = db.get(EmployeeModel, eid)
        if emp is None:
            raise SetupNotFoundError(f"Employee {eid} not found.")
        if emp.pod_id != pod.id:
            leading_other = db.scalar(
                select(PodModel).where(
                    PodModel.lead_employee_id == emp.id,
                    PodModel.id != pod.id,
                )
            )
            if leading_other is not None:
                raise SetupConflictError(
                    f"Cannot move {emp.name} to {pod.name}: currently lead of pod {leading_other.name!r}. "
                    "Reassign that pod's lead first."
                )
            emp.pod_id = pod.id


def _validate_and_set_pod_lead(db: Session, pod: PodModel, lead_employee_id: int) -> None:
    lead = db.get(EmployeeModel, lead_employee_id)
    if lead is None:
        raise SetupNotFoundError(f"Lead employee {lead_employee_id} not found.")
    if lead.pod_id != pod.id:
        raise SetupValidationError(
            f"Invalid pod lead: {lead.name} belongs to another pod, not {pod.name}."
        )
    if not lead.active:
        raise SetupValidationError(
            f"Invalid pod lead: {lead.name} is inactive."
        )
    pod.lead_employee_id = lead.id


# ---------------------------------------------------------------------------
# Employees CRUD
# ---------------------------------------------------------------------------


def list_employees(db: Session) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(EmployeeModel).options(selectinload(EmployeeModel.pod)).order_by(EmployeeModel.id)
    ).all()
    return [serialize_employee(e) for e in rows]


def create_employee(
    db: Session,
    *,
    name: str,
    employee_code: str | None,
    pod_id: int,
    daily_capacity: int,
    weekly_offs: int,
    max_consecutive_days: int,
    joined_on: date | None,
    left_on: date | None,
    active: bool,
) -> dict[str, Any]:
    cleaned_name = name.strip()
    if not cleaned_name:
        raise SetupValidationError("Employee name is required.")
    _validate_employee_fields(
        daily_capacity=daily_capacity,
        weekly_offs=weekly_offs,
        max_consecutive_days=max_consecutive_days,
        joined_on=joined_on,
        left_on=left_on,
    )
    pod = db.get(PodModel, pod_id)
    if pod is None:
        raise SetupValidationError(f"Pod {pod_id} does not exist.")
    if not pod.active:
        raise SetupValidationError(f"Pod {pod.name!r} is inactive.")

    code = (employee_code or "").strip() or _next_employee_code(db)
    if db.scalar(select(EmployeeModel).where(EmployeeModel.employee_code == code)) is not None:
        raise SetupConflictError(f"Employee code {code!r} already exists.")

    emp = EmployeeModel(
        employee_code=code,
        pod_id=pod_id,
        name=cleaned_name,
        daily_capacity=daily_capacity,
        weekly_offs=weekly_offs,
        max_consecutive_days=max_consecutive_days,
        joined_on=joined_on,
        left_on=left_on,
        active=active,
    )
    db.add(emp)
    db.commit()
    return get_employee_by_id(db, emp.id)


def update_employee(
    db: Session,
    employee_id: int,
    *,
    name: str,
    employee_code: str | None,
    pod_id: int,
    daily_capacity: int,
    weekly_offs: int,
    max_consecutive_days: int,
    joined_on: date | None,
    left_on: date | None,
    active: bool,
) -> dict[str, Any]:
    emp = db.get(EmployeeModel, employee_id)
    if emp is None:
        raise SetupNotFoundError(f"Employee {employee_id} not found.")

    cleaned_name = name.strip()
    if not cleaned_name:
        raise SetupValidationError("Employee name is required.")
    _validate_employee_fields(
        daily_capacity=daily_capacity,
        weekly_offs=weekly_offs,
        max_consecutive_days=max_consecutive_days,
        joined_on=joined_on,
        left_on=left_on,
    )
    pod = db.get(PodModel, pod_id)
    if pod is None:
        raise SetupValidationError(f"Pod {pod_id} does not exist.")

    code = (employee_code or "").strip() or emp.employee_code
    dup = db.scalar(
        select(EmployeeModel).where(
            EmployeeModel.employee_code == code, EmployeeModel.id != employee_id
        )
    )
    if dup is not None:
        raise SetupConflictError(f"Employee code {code!r} already exists.")

    leading_pod = db.scalar(
        select(PodModel).where(PodModel.lead_employee_id == emp.id)
    )
    if leading_pod is not None:
        if pod_id != leading_pod.id:
            raise SetupConflictError(
                f"Cannot move {emp.name} out of {leading_pod.name}: employee is the pod lead. "
                "Reassign the pod lead first."
            )
        if not active:
            raise SetupConflictError(
                f"Cannot deactivate {emp.name}: employee is the active lead of {leading_pod.name}. "
                "Reassign the pod lead first."
            )

    emp.employee_code = code
    emp.pod_id = pod_id
    emp.name = cleaned_name
    emp.daily_capacity = daily_capacity
    emp.weekly_offs = weekly_offs
    emp.max_consecutive_days = max_consecutive_days
    emp.joined_on = joined_on
    emp.left_on = left_on
    emp.active = active
    db.commit()
    return get_employee_by_id(db, emp.id)


def get_employee_by_id(db: Session, employee_id: int) -> dict[str, Any]:
    emp = db.scalar(
        select(EmployeeModel)
        .options(selectinload(EmployeeModel.pod))
        .where(EmployeeModel.id == employee_id)
    )
    if emp is None:
        raise SetupNotFoundError(f"Employee {employee_id} not found.")
    return serialize_employee(emp)


def _validate_employee_fields(
    *,
    daily_capacity: int,
    weekly_offs: int,
    max_consecutive_days: int,
    joined_on: date | None,
    left_on: date | None,
) -> None:
    if daily_capacity < 0:
        raise SetupValidationError("daily_capacity cannot be negative.")
    if weekly_offs < 0:
        raise SetupValidationError("weekly_offs cannot be negative.")
    if max_consecutive_days < 1:
        raise SetupValidationError("max_consecutive_days must be at least 1.")
    _validate_date_bounds(joined_on, left_on, "joined_on", "left_on")


# ---------------------------------------------------------------------------
# Brands CRUD
# ---------------------------------------------------------------------------


def list_brands(db: Session) -> list[dict[str, Any]]:
    brands = db.scalars(
        select(BrandModel)
        .options(
            selectinload(BrandModel.processes).selectinload(ProcessModel.shift),
            selectinload(BrandModel.processes)
            .selectinload(ProcessModel.assignments)
            .selectinload(AssignmentModel.employee),
        )
        .order_by(BrandModel.id)
    ).all()
    rosters = db.scalars(select(RosterModel)).all()
    snapshot_brand_ids: set[int] = set()
    for r in rosters:
        for sp in (r.input_snapshot or {}).get("processes", []):
            if "brand_id" in sp:
                snapshot_brand_ids.add(int(sp["brand_id"]))

    duty_proc_ids = {pid for pid in db.scalars(select(DutyModel.process_id).distinct()).all()}
    viol_proc_ids = {
        pid
        for pid in db.scalars(select(ViolationModel.process_id).distinct()).all()
        if pid is not None
    }
    used_proc_ids = duty_proc_ids | viol_proc_ids

    return [
        serialize_brand(
            b,
            referenced_by_rosters=(
                b.id in snapshot_brand_ids
                or any(p.id in used_proc_ids for p in b.processes)
            ),
        )
        for b in brands
    ]


def create_brand(db: Session, *, name: str, active: bool = True) -> dict[str, Any]:
    cleaned_name = name.strip()
    if not cleaned_name:
        raise SetupValidationError("Brand name is required.")
    if db.scalar(select(BrandModel).where(BrandModel.name == cleaned_name)) is not None:
        raise SetupConflictError(f"A brand named {cleaned_name!r} already exists.")

    brand = BrandModel(name=cleaned_name, active=active)
    db.add(brand)
    db.commit()
    return get_brand_by_id(db, brand.id)


def update_brand(db: Session, brand_id: int, *, name: str, active: bool) -> dict[str, Any]:
    brand = db.get(BrandModel, brand_id)
    if brand is None:
        raise SetupNotFoundError(f"Brand {brand_id} not found.")

    cleaned_name = name.strip()
    if not cleaned_name:
        raise SetupValidationError("Brand name is required.")
    dup = db.scalar(
        select(BrandModel).where(BrandModel.name == cleaned_name, BrandModel.id != brand_id)
    )
    if dup is not None:
        raise SetupConflictError(f"A brand named {cleaned_name!r} already exists.")

    brand.name = cleaned_name
    brand.active = active
    db.commit()
    return get_brand_by_id(db, brand.id)


def delete_brand(db: Session, brand_id: int) -> None:
    brand = db.scalar(
        select(BrandModel)
        .options(selectinload(BrandModel.processes))
        .where(BrandModel.id == brand_id)
    )
    if brand is None:
        raise SetupNotFoundError(f"Brand {brand_id} not found.")

    if _brand_roster_usage_ids(db, brand):
        raise SetupConflictError(
            f"Brand {brand.name!r} is referenced by existing rosters and cannot be deleted; "
            "deactivate it instead."
        )
    db.delete(brand)
    db.commit()


def get_brand_by_id(db: Session, brand_id: int) -> dict[str, Any]:
    brand = db.scalar(
        select(BrandModel)
        .options(
            selectinload(BrandModel.processes).selectinload(ProcessModel.shift),
            selectinload(BrandModel.processes)
            .selectinload(ProcessModel.assignments)
            .selectinload(AssignmentModel.employee),
        )
        .where(BrandModel.id == brand_id)
    )
    if brand is None:
        raise SetupNotFoundError(f"Brand {brand_id} not found.")
    return serialize_brand(brand, referenced_by_rosters=bool(_brand_roster_usage_ids(db, brand)))


# ---------------------------------------------------------------------------
# Processes & Shifts
# ---------------------------------------------------------------------------


def list_shifts(db: Session) -> list[dict[str, Any]]:
    shifts = db.scalars(select(ShiftModel).order_by(ShiftModel.id)).all()
    return [
        {
            "id": s.id,
            "name": s.name,
            "starts_at": s.starts_at.isoformat(),
            "ends_at": s.ends_at.isoformat(),
            "active": s.active,
        }
        for s in shifts
    ]


def list_processes(db: Session) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(ProcessModel)
        .options(
            selectinload(ProcessModel.brand),
            selectinload(ProcessModel.shift),
            selectinload(ProcessModel.assignments),
            selectinload(ProcessModel.coverage_rules),
        )
        .order_by(ProcessModel.id)
    ).all()
    return [serialize_process(p) for p in rows]


def _normalize_weekdays(operating_weekdays: list[int]) -> str:
    if not operating_weekdays:
        raise SetupValidationError("Select at least one operating weekday (0=Mon..6=Sun).")
    cleaned: list[int] = []
    for wd in operating_weekdays:
        if isinstance(wd, bool) or not (0 <= int(wd) <= 6):
            raise SetupValidationError(f"Invalid weekday {wd!r}; expected integers 0..6.")
        cleaned.append(int(wd))
    return ",".join(str(wd) for wd in sorted(set(cleaned)))


def create_process(
    db: Session,
    *,
    brand_id: int,
    shift_id: int,
    process_type: str,
    operating_weekdays: list[int],
    closed_on_holidays: bool,
    load_units: int,
    active: bool,
) -> dict[str, Any]:
    cleaned_type = process_type.strip()
    if not cleaned_type:
        raise SetupValidationError("Process type is required.")
    if load_units < 0:
        raise SetupValidationError("load_units cannot be negative.")
    wd_str = _normalize_weekdays(operating_weekdays)

    if db.get(BrandModel, brand_id) is None:
        raise SetupValidationError(f"Brand {brand_id} does not exist.")
    shift = db.get(ShiftModel, shift_id)
    if shift is None:
        raise SetupValidationError(f"Shift {shift_id} does not exist.")
    if not shift.active:
        raise SetupValidationError(f"Shift {shift.name!r} is inactive.")

    dup = db.scalar(
        select(ProcessModel).where(
            ProcessModel.brand_id == brand_id,
            ProcessModel.type == cleaned_type,
        )
    )
    if dup is not None:
        raise SetupConflictError(
            f"Brand already has a process of type {cleaned_type!r}."
        )

    proc = ProcessModel(
        brand_id=brand_id,
        shift_id=shift_id,
        type=cleaned_type,
        operating_weekdays=wd_str,
        closed_on_holidays=closed_on_holidays,
        load_units=load_units,
        active=active,
    )
    db.add(proc)
    db.commit()
    return get_process_by_id(db, proc.id)


def update_process(
    db: Session,
    process_id: int,
    *,
    brand_id: int,
    shift_id: int,
    process_type: str,
    operating_weekdays: list[int],
    closed_on_holidays: bool,
    load_units: int,
    active: bool,
) -> dict[str, Any]:
    proc = db.get(ProcessModel, process_id)
    if proc is None:
        raise SetupNotFoundError(f"Process {process_id} not found.")

    cleaned_type = process_type.strip()
    if not cleaned_type:
        raise SetupValidationError("Process type is required.")
    if load_units < 0:
        raise SetupValidationError("load_units cannot be negative.")
    wd_str = _normalize_weekdays(operating_weekdays)

    if db.get(BrandModel, brand_id) is None:
        raise SetupValidationError(f"Brand {brand_id} does not exist.")
    if db.get(ShiftModel, shift_id) is None:
        raise SetupValidationError(f"Shift {shift_id} does not exist.")

    dup = db.scalar(
        select(ProcessModel).where(
            ProcessModel.brand_id == brand_id,
            ProcessModel.type == cleaned_type,
            ProcessModel.id != process_id,
        )
    )
    if dup is not None:
        raise SetupConflictError(
            f"Brand already has a process of type {cleaned_type!r}."
        )

    proc.brand_id = brand_id
    proc.shift_id = shift_id
    proc.type = cleaned_type
    proc.operating_weekdays = wd_str
    proc.closed_on_holidays = closed_on_holidays
    proc.load_units = load_units
    proc.active = active
    db.commit()
    return get_process_by_id(db, proc.id)


def get_process_by_id(db: Session, process_id: int) -> dict[str, Any]:
    proc = db.scalar(
        select(ProcessModel)
        .options(
            selectinload(ProcessModel.brand),
            selectinload(ProcessModel.shift),
            selectinload(ProcessModel.assignments),
            selectinload(ProcessModel.coverage_rules),
        )
        .where(ProcessModel.id == process_id)
    )
    if proc is None:
        raise SetupNotFoundError(f"Process {process_id} not found.")
    return serialize_process(proc)


# ---------------------------------------------------------------------------
# Assignments CRUD
# ---------------------------------------------------------------------------


def list_assignments(db: Session) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(AssignmentModel)
        .options(
            selectinload(AssignmentModel.employee).selectinload(EmployeeModel.pod),
            selectinload(AssignmentModel.process).selectinload(ProcessModel.brand),
        )
        .order_by(AssignmentModel.id)
    ).all()
    return [serialize_assignment(a) for a in rows]


def create_assignment(
    db: Session,
    *,
    employee_id: int,
    process_id: int,
    role: str,
    priority: int,
    effective_from: date | None,
    effective_to: date | None,
    active: bool,
) -> dict[str, Any]:
    role_norm = _validate_assignment_fields(
        role=role,
        priority=priority,
        effective_from=effective_from,
        effective_to=effective_to,
    )
    if db.get(EmployeeModel, employee_id) is None:
        raise SetupValidationError(f"Employee {employee_id} does not exist.")
    if db.get(ProcessModel, process_id) is None:
        raise SetupValidationError(f"Process {process_id} does not exist.")

    row = AssignmentModel(
        employee_id=employee_id,
        process_id=process_id,
        role=role_norm,
        priority=priority,
        effective_from=effective_from,
        effective_to=effective_to,
        active=active,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise SetupConflictError(
            "An assignment for this employee, process, and effective_from date already exists."
        ) from exc
    return get_assignment_by_id(db, row.id)


def update_assignment(
    db: Session,
    assignment_id: int,
    *,
    employee_id: int,
    process_id: int,
    role: str,
    priority: int,
    effective_from: date | None,
    effective_to: date | None,
    active: bool,
) -> dict[str, Any]:
    row = db.get(AssignmentModel, assignment_id)
    if row is None:
        raise SetupNotFoundError(f"Assignment {assignment_id} not found.")

    role_norm = _validate_assignment_fields(
        role=role,
        priority=priority,
        effective_from=effective_from,
        effective_to=effective_to,
    )
    if db.get(EmployeeModel, employee_id) is None:
        raise SetupValidationError(f"Employee {employee_id} does not exist.")
    if db.get(ProcessModel, process_id) is None:
        raise SetupValidationError(f"Process {process_id} does not exist.")

    row.employee_id = employee_id
    row.process_id = process_id
    row.role = role_norm
    row.priority = priority
    row.effective_from = effective_from
    row.effective_to = effective_to
    row.active = active
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise SetupConflictError(
            "Another assignment for this employee, process, and effective_from date already exists."
        ) from exc
    return get_assignment_by_id(db, row.id)


def deactivate_assignment(db: Session, assignment_id: int) -> dict[str, Any]:
    row = db.get(AssignmentModel, assignment_id)
    if row is None:
        raise SetupNotFoundError(f"Assignment {assignment_id} not found.")
    row.active = False
    db.commit()
    return get_assignment_by_id(db, row.id)


def get_assignment_by_id(db: Session, assignment_id: int) -> dict[str, Any]:
    row = db.scalar(
        select(AssignmentModel)
        .options(
            selectinload(AssignmentModel.employee).selectinload(EmployeeModel.pod),
            selectinload(AssignmentModel.process).selectinload(ProcessModel.brand),
        )
        .where(AssignmentModel.id == assignment_id)
    )
    if row is None:
        raise SetupNotFoundError(f"Assignment {assignment_id} not found.")
    return serialize_assignment(row)


def _validate_assignment_fields(
    *,
    role: str,
    priority: int,
    effective_from: date | None,
    effective_to: date | None,
) -> str:
    try:
        role_enum = AssignmentRole(role.strip().lower())
    except ValueError as exc:
        raise SetupValidationError(
            f"Invalid role {role!r}; expected 'primary' or 'backup'."
        ) from exc
    if priority < 1:
        raise SetupValidationError("priority must be at least 1.")
    _validate_date_bounds(effective_from, effective_to, "effective_from", "effective_to")
    return role_enum.value


# ---------------------------------------------------------------------------
# Coverage Rules CRUD & Precedence Resolution
# ---------------------------------------------------------------------------


def list_coverage_rules(db: Session) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(CoverageRuleModel)
        .options(selectinload(CoverageRuleModel.process).selectinload(ProcessModel.brand))
        .order_by(CoverageRuleModel.id)
    ).all()
    return [serialize_coverage_rule(r) for r in rows]


def _normalize_coverage_rule_fields(
    *,
    rule_type: str,
    weekday: int | None,
    on_date: date | None,
    min_staff: int,
    effective_from: date | None,
    effective_to: date | None,
) -> tuple[int | None, date | None]:
    rt = rule_type.strip().lower()
    if rt not in ("default", "weekday", "date"):
        raise SetupValidationError(
            f"Invalid rule_type {rule_type!r}; expected 'default', 'weekday', or 'date'."
        )
    if min_staff < 0:
        raise SetupValidationError("min_staff must be a non-negative integer.")
    _validate_date_bounds(effective_from, effective_to, "effective_from", "effective_to")

    if rt == "default":
        return None, None
    if rt == "weekday":
        if weekday is None or isinstance(weekday, bool) or not (0 <= weekday <= 6):
            raise SetupValidationError("Weekday rule requires weekday between 0 (Mon) and 6 (Sun).")
        return int(weekday), None

    # rt == "date"
    if on_date is None:
        raise SetupValidationError("Specific-date rule requires on_date.")
    if effective_from is not None and on_date < effective_from:
        raise SetupValidationError("Specific-date on_date cannot be before effective_from.")
    if effective_to is not None and on_date > effective_to:
        raise SetupValidationError("Specific-date on_date cannot be after effective_to.")
    return None, on_date


def _check_coverage_rule_overlap(
    db: Session,
    *,
    process_id: int,
    norm_weekday: int | None,
    norm_on_date: date | None,
    effective_from: date | None,
    effective_to: date | None,
    active: bool,
    exclude_rule_id: int | None = None,
) -> None:
    if not active:
        return

    siblings = db.scalars(
        select(CoverageRuleModel).where(
            CoverageRuleModel.process_id == process_id,
            CoverageRuleModel.active.is_(True),
        )
    ).all()

    for other in siblings:
        if exclude_rule_id is not None and other.id == exclude_rule_id:
            continue
        if other.weekday != norm_weekday or other.on_date != norm_on_date:
            continue

        if norm_on_date is not None:
            # Two active specific-date rules for the exact same date always collide.
            raise SetupConflictError(
                f"Overlapping specific-date coverage rule already exists for process {process_id} "
                f"on {norm_on_date.isoformat()} (rule #{other.id})."
            )

        if _ranges_overlap(
            effective_from, effective_to, other.effective_from, other.effective_to
        ):
            spec_label = (
                f"weekday {norm_weekday}" if norm_weekday is not None else "default"
            )
            raise SetupConflictError(
                f"Overlapping {spec_label} coverage rule already exists for process {process_id} "
                f"(conflicts with rule #{other.id})."
            )


def create_coverage_rule(
    db: Session,
    *,
    process_id: int,
    rule_type: str,
    weekday: int | None,
    on_date: date | None,
    min_staff: int,
    effective_from: date | None,
    effective_to: date | None,
    active: bool,
) -> dict[str, Any]:
    if db.get(ProcessModel, process_id) is None:
        raise SetupValidationError(f"Process {process_id} does not exist.")

    norm_wd, norm_date = _normalize_coverage_rule_fields(
        rule_type=rule_type,
        weekday=weekday,
        on_date=on_date,
        min_staff=min_staff,
        effective_from=effective_from,
        effective_to=effective_to,
    )
    _check_coverage_rule_overlap(
        db,
        process_id=process_id,
        norm_weekday=norm_wd,
        norm_on_date=norm_date,
        effective_from=effective_from,
        effective_to=effective_to,
        active=active,
    )

    row = CoverageRuleModel(
        process_id=process_id,
        weekday=norm_wd,
        on_date=norm_date,
        min_staff=min_staff,
        effective_from=effective_from,
        effective_to=effective_to,
        active=active,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise SetupConflictError(
            "A conflicting coverage rule with these specificity bounds already exists."
        ) from exc
    return get_coverage_rule_by_id(db, row.id)


def update_coverage_rule(
    db: Session,
    rule_id: int,
    *,
    process_id: int,
    rule_type: str,
    weekday: int | None,
    on_date: date | None,
    min_staff: int,
    effective_from: date | None,
    effective_to: date | None,
    active: bool,
) -> dict[str, Any]:
    row = db.get(CoverageRuleModel, rule_id)
    if row is None:
        raise SetupNotFoundError(f"Coverage rule {rule_id} not found.")
    if db.get(ProcessModel, process_id) is None:
        raise SetupValidationError(f"Process {process_id} does not exist.")

    norm_wd, norm_date = _normalize_coverage_rule_fields(
        rule_type=rule_type,
        weekday=weekday,
        on_date=on_date,
        min_staff=min_staff,
        effective_from=effective_from,
        effective_to=effective_to,
    )
    _check_coverage_rule_overlap(
        db,
        process_id=process_id,
        norm_weekday=norm_wd,
        norm_on_date=norm_date,
        effective_from=effective_from,
        effective_to=effective_to,
        active=active,
        exclude_rule_id=rule_id,
    )

    row.process_id = process_id
    row.weekday = norm_wd
    row.on_date = norm_date
    row.min_staff = min_staff
    row.effective_from = effective_from
    row.effective_to = effective_to
    row.active = active
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise SetupConflictError(
            "Another coverage rule with these specificity bounds already exists."
        ) from exc
    return get_coverage_rule_by_id(db, row.id)


def delete_coverage_rule(db: Session, rule_id: int) -> None:
    row = db.get(CoverageRuleModel, rule_id)
    if row is None:
        raise SetupNotFoundError(f"Coverage rule {rule_id} not found.")
    db.delete(row)
    db.commit()


def get_coverage_rule_by_id(db: Session, rule_id: int) -> dict[str, Any]:
    row = db.scalar(
        select(CoverageRuleModel)
        .options(selectinload(CoverageRuleModel.process).selectinload(ProcessModel.brand))
        .where(CoverageRuleModel.id == rule_id)
    )
    if row is None:
        raise SetupNotFoundError(f"Coverage rule {rule_id} not found.")
    return serialize_coverage_rule(row)


def resolve_effective_coverage(
    db: Session,
    *,
    process_id: int,
    on_date: date,
) -> dict[str, Any]:
    """Compute effective minimum staff on a date via M1 precedence (date > weekday > default)."""
    if db.get(ProcessModel, process_id) is None:
        raise SetupNotFoundError(f"Process {process_id} does not exist.")
    rows = db.scalars(
        select(CoverageRuleModel).where(CoverageRuleModel.process_id == process_id)
    ).all()
    domain_rules = [
        CoverageRule(
            id=r.id,
            process_id=r.process_id,
            min_staff=r.min_staff,
            weekday=r.weekday,
            on_date=r.on_date,
            effective_from=r.effective_from,
            effective_to=r.effective_to,
            active=r.active,
        )
        for r in rows
    ]
    try:
        min_staff = required_headcount(process_id, domain_rules, on_date)
    except ValueError as exc:
        raise SetupNotFoundError(str(exc)) from exc
    return {"process_id": process_id, "on_date": on_date.isoformat(), "min_staff": min_staff}


# ---------------------------------------------------------------------------
# Holidays CRUD
# ---------------------------------------------------------------------------


def _snapshot_holiday_dates(db: Session) -> set[str]:
    dates: set[str] = set()
    for r in db.scalars(select(RosterModel)).all():
        for h in (r.input_snapshot or {}).get("holidays", []):
            if "on_date" in h:
                dates.add(str(h["on_date"]))
    return dates


def list_holidays(db: Session) -> list[dict[str, Any]]:
    snapshot_dates = _snapshot_holiday_dates(db)
    rows = db.scalars(select(HolidayModel).order_by(HolidayModel.on_date)).all()
    return [serialize_holiday(h, snapshot_dates=snapshot_dates) for h in rows]


def create_holiday(db: Session, *, on_date: date, name: str) -> dict[str, Any]:
    cleaned_name = name.strip()
    if not cleaned_name:
        raise SetupValidationError("Holiday name is required.")
    if db.scalar(select(HolidayModel).where(HolidayModel.on_date == on_date)) is not None:
        raise SetupConflictError(
            f"A public holiday already exists on {on_date.isoformat()}."
        )
    row = HolidayModel(on_date=on_date, name=cleaned_name)
    db.add(row)
    db.commit()
    db.refresh(row)
    return serialize_holiday(row, snapshot_dates=_snapshot_holiday_dates(db))


def update_holiday(db: Session, holiday_id: int, *, on_date: date, name: str) -> dict[str, Any]:
    row = db.get(HolidayModel, holiday_id)
    if row is None:
        raise SetupNotFoundError(f"Holiday {holiday_id} not found.")
    cleaned_name = name.strip()
    if not cleaned_name:
        raise SetupValidationError("Holiday name is required.")

    dup = db.scalar(
        select(HolidayModel).where(HolidayModel.on_date == on_date, HolidayModel.id != holiday_id)
    )
    if dup is not None:
        raise SetupConflictError(
            f"Another public holiday already exists on {on_date.isoformat()}."
        )

    row.on_date = on_date
    row.name = cleaned_name
    db.commit()
    db.refresh(row)
    return serialize_holiday(row, snapshot_dates=_snapshot_holiday_dates(db))


def delete_holiday(db: Session, holiday_id: int) -> None:
    row = db.get(HolidayModel, holiday_id)
    if row is None:
        raise SetupNotFoundError(f"Holiday {holiday_id} not found.")
    db.delete(row)
    db.commit()
