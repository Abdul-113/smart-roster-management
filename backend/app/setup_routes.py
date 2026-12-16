"""FastAPI router exposing /api/setup/* CRUD endpoints for master data."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_db
from app.setup_service import (
    SetupConflictError,
    SetupNotFoundError,
    SetupValidationError,
    create_assignment,
    create_brand,
    create_coverage_rule,
    create_employee,
    create_holiday,
    create_pod,
    create_process,
    deactivate_assignment,
    delete_brand,
    delete_coverage_rule,
    delete_holiday,
    list_assignments,
    list_brands,
    list_coverage_rules,
    list_employees,
    list_holidays,
    list_pods,
    list_processes,
    list_shifts,
    resolve_effective_coverage,
    update_assignment,
    update_brand,
    update_coverage_rule,
    update_employee,
    update_holiday,
    update_pod,
    update_process,
)

router = APIRouter(prefix="/api/setup", tags=["setup"])


def _handle_setup_error(exc: Exception) -> HTTPException:
    if isinstance(exc, SetupNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, SetupConflictError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    if isinstance(exc, SetupValidationError):
        return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


# ---------------------------------------------------------------------------
# Request schemas
# ---------------------------------------------------------------------------


class PodWriteRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    lead_employee_id: int | None = None
    employee_ids: list[int] | None = None
    active: bool = True


class EmployeeWriteRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    employee_code: str | None = Field(default=None, max_length=40)
    pod_id: int
    daily_capacity: int = Field(default=100, ge=0)
    weekly_offs: int = Field(default=1, ge=0)
    max_consecutive_days: int = Field(default=6, ge=1)
    joined_on: date | None = None
    left_on: date | None = None
    active: bool = True


class BrandWriteRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    active: bool = True


class ProcessWriteRequest(BaseModel):
    brand_id: int
    shift_id: int
    type: str = Field(min_length=1, max_length=80)
    operating_weekdays: list[int] = Field(min_length=1)
    closed_on_holidays: bool = False
    load_units: int = Field(default=50, ge=0)
    active: bool = True


class AssignmentWriteRequest(BaseModel):
    employee_id: int
    process_id: int
    role: str = Field(default="primary")
    priority: int = Field(default=1, ge=1)
    effective_from: date | None = None
    effective_to: date | None = None
    active: bool = True


class CoverageRuleWriteRequest(BaseModel):
    process_id: int
    rule_type: str = Field(default="default")
    weekday: int | None = None
    on_date: date | None = None
    min_staff: int = Field(ge=0)
    effective_from: date | None = None
    effective_to: date | None = None
    active: bool = True


class HolidayWriteRequest(BaseModel):
    on_date: date
    name: str = Field(min_length=1, max_length=160)


# ---------------------------------------------------------------------------
# Shifts
# ---------------------------------------------------------------------------


@router.get("/shifts")
def api_list_shifts(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {"shifts": list_shifts(db)}


# ---------------------------------------------------------------------------
# Pods
# ---------------------------------------------------------------------------


@router.get("/pods")
def api_list_pods(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {"pods": list_pods(db)}


@router.post("/pods", status_code=status.HTTP_201_CREATED)
def api_create_pod(payload: PodWriteRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        item = create_pod(
            db,
            name=payload.name,
            lead_employee_id=payload.lead_employee_id,
            employee_ids=payload.employee_ids,
            active=payload.active,
        )
        return {"item": item, "master_data_changed": True}
    except (SetupNotFoundError, SetupConflictError, SetupValidationError) as exc:
        raise _handle_setup_error(exc) from exc


@router.put("/pods/{pod_id}")
def api_update_pod(
    pod_id: int,
    payload: PodWriteRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        item = update_pod(
            db,
            pod_id,
            name=payload.name,
            lead_employee_id=payload.lead_employee_id,
            employee_ids=payload.employee_ids,
            active=payload.active,
        )
        return {"item": item, "master_data_changed": True}
    except (SetupNotFoundError, SetupConflictError, SetupValidationError) as exc:
        raise _handle_setup_error(exc) from exc


# ---------------------------------------------------------------------------
# Employees
# ---------------------------------------------------------------------------


@router.get("/employees")
def api_list_employees(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {"employees": list_employees(db)}


@router.post("/employees", status_code=status.HTTP_201_CREATED)
def api_create_employee(
    payload: EmployeeWriteRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        item = create_employee(
            db,
            name=payload.name,
            employee_code=payload.employee_code,
            pod_id=payload.pod_id,
            daily_capacity=payload.daily_capacity,
            weekly_offs=payload.weekly_offs,
            max_consecutive_days=payload.max_consecutive_days,
            joined_on=payload.joined_on,
            left_on=payload.left_on,
            active=payload.active,
        )
        return {"item": item, "master_data_changed": True}
    except (SetupNotFoundError, SetupConflictError, SetupValidationError) as exc:
        raise _handle_setup_error(exc) from exc


@router.put("/employees/{employee_id}")
def api_update_employee(
    employee_id: int,
    payload: EmployeeWriteRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        item = update_employee(
            db,
            employee_id,
            name=payload.name,
            employee_code=payload.employee_code,
            pod_id=payload.pod_id,
            daily_capacity=payload.daily_capacity,
            weekly_offs=payload.weekly_offs,
            max_consecutive_days=payload.max_consecutive_days,
            joined_on=payload.joined_on,
            left_on=payload.left_on,
            active=payload.active,
        )
        return {"item": item, "master_data_changed": True}
    except (SetupNotFoundError, SetupConflictError, SetupValidationError) as exc:
        raise _handle_setup_error(exc) from exc


# ---------------------------------------------------------------------------
# Brands
# ---------------------------------------------------------------------------


@router.get("/brands")
def api_list_brands(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {"brands": list_brands(db)}


@router.post("/brands", status_code=status.HTTP_201_CREATED)
def api_create_brand(payload: BrandWriteRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        item = create_brand(db, name=payload.name, active=payload.active)
        return {"item": item, "master_data_changed": True}
    except (SetupNotFoundError, SetupConflictError, SetupValidationError) as exc:
        raise _handle_setup_error(exc) from exc


@router.put("/brands/{brand_id}")
def api_update_brand(
    brand_id: int,
    payload: BrandWriteRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        item = update_brand(db, brand_id, name=payload.name, active=payload.active)
        return {"item": item, "master_data_changed": True}
    except (SetupNotFoundError, SetupConflictError, SetupValidationError) as exc:
        raise _handle_setup_error(exc) from exc


@router.delete("/brands/{brand_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_delete_brand(brand_id: int, db: Session = Depends(get_db)) -> Response:
    try:
        delete_brand(db, brand_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except (SetupNotFoundError, SetupConflictError, SetupValidationError) as exc:
        raise _handle_setup_error(exc) from exc


# ---------------------------------------------------------------------------
# Processes
# ---------------------------------------------------------------------------


@router.get("/processes")
def api_list_processes(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {"processes": list_processes(db)}


@router.post("/processes", status_code=status.HTTP_201_CREATED)
def api_create_process(
    payload: ProcessWriteRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        item = create_process(
            db,
            brand_id=payload.brand_id,
            shift_id=payload.shift_id,
            process_type=payload.type,
            operating_weekdays=payload.operating_weekdays,
            closed_on_holidays=payload.closed_on_holidays,
            load_units=payload.load_units,
            active=payload.active,
        )
        return {"item": item, "master_data_changed": True}
    except (SetupNotFoundError, SetupConflictError, SetupValidationError) as exc:
        raise _handle_setup_error(exc) from exc


@router.put("/processes/{process_id}")
def api_update_process(
    process_id: int,
    payload: ProcessWriteRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        item = update_process(
            db,
            process_id,
            brand_id=payload.brand_id,
            shift_id=payload.shift_id,
            process_type=payload.type,
            operating_weekdays=payload.operating_weekdays,
            closed_on_holidays=payload.closed_on_holidays,
            load_units=payload.load_units,
            active=payload.active,
        )
        return {"item": item, "master_data_changed": True}
    except (SetupNotFoundError, SetupConflictError, SetupValidationError) as exc:
        raise _handle_setup_error(exc) from exc


# ---------------------------------------------------------------------------
# Assignments
# ---------------------------------------------------------------------------


@router.get("/assignments")
def api_list_assignments(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {"assignments": list_assignments(db)}


@router.post("/assignments", status_code=status.HTTP_201_CREATED)
def api_create_assignment(
    payload: AssignmentWriteRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        item = create_assignment(
            db,
            employee_id=payload.employee_id,
            process_id=payload.process_id,
            role=payload.role,
            priority=payload.priority,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
            active=payload.active,
        )
        return {"item": item, "master_data_changed": True}
    except (SetupNotFoundError, SetupConflictError, SetupValidationError) as exc:
        raise _handle_setup_error(exc) from exc


@router.put("/assignments/{assignment_id}")
def api_update_assignment(
    assignment_id: int,
    payload: AssignmentWriteRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        item = update_assignment(
            db,
            assignment_id,
            employee_id=payload.employee_id,
            process_id=payload.process_id,
            role=payload.role,
            priority=payload.priority,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
            active=payload.active,
        )
        return {"item": item, "master_data_changed": True}
    except (SetupNotFoundError, SetupConflictError, SetupValidationError) as exc:
        raise _handle_setup_error(exc) from exc


@router.post("/assignments/{assignment_id}/deactivate")
def api_deactivate_assignment(
    assignment_id: int,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        item = deactivate_assignment(db, assignment_id)
        return {"item": item, "master_data_changed": True}
    except (SetupNotFoundError, SetupConflictError, SetupValidationError) as exc:
        raise _handle_setup_error(exc) from exc


# ---------------------------------------------------------------------------
# Coverage Rules
# ---------------------------------------------------------------------------


@router.get("/coverage-rules")
def api_list_coverage_rules(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {"coverage_rules": list_coverage_rules(db)}


@router.get("/coverage-rules/resolve")
def api_resolve_coverage_rule(
    process_id: int = Query(...),
    on_date: date = Query(...),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return resolve_effective_coverage(db, process_id=process_id, on_date=on_date)
    except (SetupNotFoundError, SetupConflictError, SetupValidationError) as exc:
        raise _handle_setup_error(exc) from exc


@router.post("/coverage-rules", status_code=status.HTTP_201_CREATED)
def api_create_coverage_rule(
    payload: CoverageRuleWriteRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        item = create_coverage_rule(
            db,
            process_id=payload.process_id,
            rule_type=payload.rule_type,
            weekday=payload.weekday,
            on_date=payload.on_date,
            min_staff=payload.min_staff,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
            active=payload.active,
        )
        return {"item": item, "master_data_changed": True}
    except (SetupNotFoundError, SetupConflictError, SetupValidationError) as exc:
        raise _handle_setup_error(exc) from exc


@router.put("/coverage-rules/{rule_id}")
def api_update_coverage_rule(
    rule_id: int,
    payload: CoverageRuleWriteRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        item = update_coverage_rule(
            db,
            rule_id,
            process_id=payload.process_id,
            rule_type=payload.rule_type,
            weekday=payload.weekday,
            on_date=payload.on_date,
            min_staff=payload.min_staff,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
            active=payload.active,
        )
        return {"item": item, "master_data_changed": True}
    except (SetupNotFoundError, SetupConflictError, SetupValidationError) as exc:
        raise _handle_setup_error(exc) from exc


@router.delete("/coverage-rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_delete_coverage_rule(rule_id: int, db: Session = Depends(get_db)) -> Response:
    try:
        delete_coverage_rule(db, rule_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except (SetupNotFoundError, SetupConflictError, SetupValidationError) as exc:
        raise _handle_setup_error(exc) from exc


# ---------------------------------------------------------------------------
# Public Holidays
# ---------------------------------------------------------------------------


@router.get("/holidays")
def api_list_holidays(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {"holidays": list_holidays(db)}


@router.post("/holidays", status_code=status.HTTP_201_CREATED)
def api_create_holiday(payload: HolidayWriteRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        item = create_holiday(db, on_date=payload.on_date, name=payload.name)
        return {"item": item, "master_data_changed": True}
    except (SetupNotFoundError, SetupConflictError, SetupValidationError) as exc:
        raise _handle_setup_error(exc) from exc


@router.put("/holidays/{holiday_id}")
def api_update_holiday(
    holiday_id: int,
    payload: HolidayWriteRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        item = update_holiday(db, holiday_id, on_date=payload.on_date, name=payload.name)
        return {"item": item, "master_data_changed": True}
    except (SetupNotFoundError, SetupConflictError, SetupValidationError) as exc:
        raise _handle_setup_error(exc) from exc


@router.delete("/holidays/{holiday_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_delete_holiday(holiday_id: int, db: Session = Depends(get_db)) -> Response:
    try:
        delete_holiday(db, holiday_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except (SetupNotFoundError, SetupConflictError, SetupValidationError) as exc:
        raise _handle_setup_error(exc) from exc
