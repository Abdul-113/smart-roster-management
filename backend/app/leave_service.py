"""Transactional leave approval and comp-off credit validation/consumption service."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CompOffCreditModel, EmployeeModel, LeaveRequestModel
from roster_core.models import CompOffCredit, CompOffStatus, LeaveRequest, LeaveStatus, LeaveType
from roster_core.rules import (
    find_overlapping_leave_requests,
    is_compoff_credit_valid,
    required_compoff_credits_for_leave,
)


class LeaveNotFoundError(LookupError):
    """Raised when employee is missing."""


class LeaveValidationError(ValueError):
    """Raised on invalid leave payload."""


class LeaveConflictError(RuntimeError):
    """Raised on overlapping leave or insufficient/unapproved/expired comp-off credits."""


def create_approved_leave_request(
    db: Session,
    *,
    employee_id: int,
    starts_on: date,
    ends_on: date,
    leave_type: str,
) -> dict[str, Any]:
    """Approve and persist a leave request atomically, consuming comp-off credits if COMP_OFF."""
    if starts_on > ends_on:
        raise LeaveValidationError(
            f"starts_on ({starts_on.isoformat()}) cannot be after ends_on ({ends_on.isoformat()})."
        )

    try:
        lt_enum = LeaveType(leave_type.strip().lower())
    except ValueError as exc:
        raise LeaveValidationError(
            f"Unsupported leave type {leave_type!r}; expected planned, unplanned, or comp_off."
        ) from exc

    emp = db.get(EmployeeModel, employee_id)
    if emp is None:
        raise LeaveNotFoundError(f"Employee {employee_id} not found.")
    if not emp.active:
        raise LeaveConflictError(f"Employee {emp.name} is inactive.")

    existing_rows = db.scalars(
        select(LeaveRequestModel).where(LeaveRequestModel.employee_id == employee_id)
    ).all()
    existing_domain = [
        LeaveRequest(
            id=row.id,
            employee_id=row.employee_id,
            starts_on=row.starts_on,
            ends_on=row.ends_on,
            type=LeaveType(row.type),
            status=LeaveStatus(row.status),
        )
        for row in existing_rows
    ]
    candidate_domain = LeaveRequest(
        id=0,
        employee_id=employee_id,
        starts_on=starts_on,
        ends_on=ends_on,
        type=lt_enum,
        status=LeaveStatus.APPROVED,
    )
    overlaps = find_overlapping_leave_requests([*existing_domain, candidate_domain])
    if any(first.id == 0 or second.id == 0 for first, second in overlaps):
        raise LeaveConflictError(
            f"Overlapping leave already exists for {emp.name} between "
            f"{starts_on.isoformat()} and {ends_on.isoformat()}."
        )

    matched_credit_rows: list[CompOffCreditModel] = []
    if lt_enum == LeaveType.COMP_OFF:
        needed_days = required_compoff_credits_for_leave(candidate_domain)
        credit_rows = db.scalars(
            select(CompOffCreditModel)
            .where(CompOffCreditModel.employee_id == employee_id)
            .order_by(
                CompOffCreditModel.expires_on,
                CompOffCreditModel.earned_on,
                CompOffCreditModel.id,
            )
            .with_for_update()
        ).all()

        leave_days = [starts_on + timedelta(days=offset) for offset in range(needed_days)]
        used_credit_ids: set[int] = set()
        for day in leave_days:
            chosen: CompOffCreditModel | None = None
            for row in credit_rows:
                if row.id in used_credit_ids or row.used_leave_id is not None:
                    continue
                domain_credit = CompOffCredit(
                    id=row.id,
                    employee_id=row.employee_id,
                    earned_on=row.earned_on,
                    expires_on=row.expires_on,
                    status=CompOffStatus(row.status),
                    approved_by=row.approved_by,
                    used_leave_id=row.used_leave_id,
                )
                if is_compoff_credit_valid(domain_credit, day, leave_id=None):
                    chosen = row
                    break
            if chosen is None:
                raise LeaveConflictError(
                    f"No approved, unexpired, unused comp-off credit covers {day.isoformat()} "
                    f"for {emp.name} (requires {needed_days} credit(s))."
                )
            used_credit_ids.add(chosen.id)
            matched_credit_rows.append(chosen)

    approved_at = datetime.now(timezone.utc)
    leave_row = LeaveRequestModel(
        employee_id=employee_id,
        starts_on=starts_on,
        ends_on=ends_on,
        type=lt_enum.value,
        status=LeaveStatus.APPROVED.value,
        approved_at=approved_at,
    )
    db.add(leave_row)
    db.flush()

    for credit_row in matched_credit_rows:
        if credit_row.used_leave_id is not None:
            raise LeaveConflictError(
                f"Comp-off credit {credit_row.id} was already consumed."
            )
        credit_row.used_leave_id = leave_row.id

    db.commit()
    db.refresh(leave_row)

    return {
        "id": leave_row.id,
        "employee_id": leave_row.employee_id,
        "employee_name": emp.name,
        "starts_on": leave_row.starts_on.isoformat(),
        "ends_on": leave_row.ends_on.isoformat(),
        "type": leave_row.type,
        "status": leave_row.status,
        "approved_at": leave_row.approved_at.isoformat() if leave_row.approved_at else None,
        "consumed_credit_ids": [c.id for c in matched_credit_rows],
    }
