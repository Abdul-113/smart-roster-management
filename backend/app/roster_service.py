"""Service layer for manual edits, append-only overrides, optimistic locking, and publishing."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, selectinload

from app.models import (
    DutyModel,
    RosterDayModel,
    RosterModel,
    ViolationModel,
    ViolationOverrideModel,
)
from app.roster_views import canonical_violation_key, recompute_roster_validation
from app.snapshots import MissingInputSnapshotError, has_valid_input_snapshot
from roster_core.models import RosterDayStatus
from roster_core.rules import employee_daily_capacity, month_dates
from roster_core.validator import ValidationResult


class RosterNotFoundError(LookupError):
    """Raised when the requested roster does not exist."""


class RosterPublishedError(RuntimeError):
    """Raised when attempting any write on an already published roster."""


class RevisionMismatchError(RuntimeError):
    """Raised when expected_revision does not match the current database revision."""


class InvalidRosterEditError(ValueError):
    """Raised on malformed manual edits or non-overridable violations."""


class ViolationKeyNotFoundError(LookupError):
    """Raised when overriding a violation key absent from current M2 validation."""


class PublishBlockedError(RuntimeError):
    """Raised when attempting to publish while HARD or un-overridden BREACH violations exist."""


@dataclass(frozen=True)
class DutyEditSpec:
    """Normalized duty specification passed to manual cell edits."""

    process_id: int
    is_cover: bool = False
    locked: bool | None = None


def _load_locked_roster(db: Session, roster_id: int) -> RosterModel:
    roster = db.scalar(
        select(RosterModel)
        .options(
            selectinload(RosterModel.roster_days).selectinload(RosterDayModel.duties),
            selectinload(RosterModel.violation_overrides),
        )
        .where(RosterModel.id == roster_id)
    )
    if roster is None:
        raise RosterNotFoundError(f"Roster {roster_id} not found.")
    if roster.status == "published":
        raise RosterPublishedError(
            f"Roster {roster.month.strftime('%Y-%m')} v{roster.version} is already published and immutable."
        )
    if not has_valid_input_snapshot(roster.input_snapshot):
        raise MissingInputSnapshotError(
            "Roster has no valid input_snapshot. Cannot validate or modify without a snapshot."
        )
    return roster


def _atomic_bump_revision(
    db: Session,
    roster_id: int,
    expected_revision: int,
    *,
    extra_values: dict[str, Any] | None = None,
) -> int:
    """Atomically increment roster.revision only if status != 'published' and revision matches."""
    values: dict[str, Any] = {"revision": RosterModel.revision + 1}
    if extra_values:
        values.update(extra_values)

    result = db.execute(
        update(RosterModel)
        .where(
            RosterModel.id == roster_id,
            RosterModel.revision == expected_revision,
            RosterModel.status != "published",
        )
        .values(**values)
    )
    if result.rowcount != 1:
        db.rollback()
        current = db.get(RosterModel, roster_id)
        if current is None:
            raise RosterNotFoundError(f"Roster {roster_id} not found.")
        if current.status == "published":
            raise RosterPublishedError(
                f"Roster {current.month.strftime('%Y-%m')} v{current.version} is already published and immutable."
            )
        raise RevisionMismatchError(
            f"Stale revision for roster {roster_id}: expected {expected_revision}, "
            f"current is {current.revision}. Reload before retrying."
        )
    return expected_revision + 1


def _sync_persisted_violations(
    db: Session,
    roster_id: int,
    val: ValidationResult,
    bundle: dict[str, Any],
) -> None:
    """Persist recomputed M2 violations and any active override metadata onto ViolationModel rows."""
    db.execute(delete(ViolationModel).where(ViolationModel.roster_id == roster_id))
    by_key = {item["violation_key"]: item for item in bundle["violations"]}

    for v in val.violations:
        ckey = canonical_violation_key(v)
        item = by_key.get(ckey, {})
        active_ov = item.get("override")
        ov_reason = active_ov["reason"] if active_ov else None
        ov_at = (
            datetime.fromisoformat(active_ov["override_at"])
            if active_ov and active_ov.get("override_at")
            else None
        )
        details_payload: dict[str, Any] = {
            "violation_key": ckey,
            "message": item.get("message", v.message),
            "employee_ids": list(v.employee_ids),
            **{
                k: list(val_item) if isinstance(val_item, tuple) else val_item
                for k, val_item in v.details.items()
            },
        }
        if active_ov:
            details_payload["override_by_name"] = active_ov["override_by"]

        db.add(
            ViolationModel(
                roster_id=roster_id,
                process_id=v.process_id,
                code=v.code.value,
                severity=v.severity.value,
                on_date=v.on_date,
                details=details_payload,
                involves_lock=v.involves_lock,
                override_reason=ov_reason,
                override_by=None,
                override_at=ov_at,
            )
        )


def edit_roster_day(
    db: Session,
    roster_id: int,
    *,
    employee_id: int,
    on_date: date,
    status_str: str,
    duties: list[DutyEditSpec] | None,
    locked: bool | None,
    is_weekly_off: bool | None,
    expected_revision: int,
) -> dict[str, Any]:
    """Edit one employee-date cell in a draft roster, lock it, and revalidate with M2."""
    roster = _load_locked_roster(db, roster_id)
    if roster.revision != expected_revision:
        raise RevisionMismatchError(
            f"Stale revision for roster {roster_id}: expected {expected_revision}, "
            f"current is {roster.revision}. Reload before retrying."
        )

    try:
        day_status = RosterDayStatus(status_str)
    except ValueError as exc:
        raise InvalidRosterEditError(f"Invalid roster day status {status_str!r}.") from exc

    before_input, _, _, before_bundle = recompute_roster_validation(roster)
    valid_emp_ids = {e.id for e in before_input.employees}
    if employee_id not in valid_emp_ids:
        raise InvalidRosterEditError(
            f"Employee {employee_id} does not belong to roster {roster_id}'s snapshot."
        )

    valid_dates = set(month_dates(before_input.month_start, before_input.month_end))
    if on_date not in valid_dates:
        raise InvalidRosterEditError(
            f"Date {on_date.isoformat()} is outside roster month {roster.month.strftime('%Y-%m')}."
        )

    proc_by_id = {p.id: p for p in before_input.processes}
    brand_by_id = {b.id: b for b in before_input.brands}
    if duties is not None:
        seen_pids: set[int] = set()
        for spec in duties:
            if spec.process_id not in proc_by_id:
                raise InvalidRosterEditError(
                    f"Process {spec.process_id} does not belong to roster {roster_id}'s snapshot."
                )
            if spec.process_id in seen_pids:
                raise InvalidRosterEditError(
                    f"Duplicate process_id {spec.process_id} in duties payload."
                )
            seen_pids.add(spec.process_id)

    day_row = next(
        (rd for rd in roster.roster_days if rd.employee_id == employee_id and rd.on_date == on_date),
        None,
    )
    target_locked = True if locked is None else bool(locked)

    if day_row is None:
        target_wo = (
            bool(is_weekly_off)
            if is_weekly_off is not None
            else (day_status == RosterDayStatus.WEEKLY_OFF)
        )
        day_row = RosterDayModel(
            roster_id=roster.id,
            employee_id=employee_id,
            on_date=on_date,
            status=day_status.value,
            is_weekly_off=target_wo,
            locked=target_locked,
        )
        db.add(day_row)
        db.flush()
        roster.roster_days.append(day_row)
    else:
        day_row.status = day_status.value
        day_row.locked = target_locked
        if is_weekly_off is not None:
            day_row.is_weekly_off = bool(is_weekly_off)
        elif day_status == RosterDayStatus.WEEKLY_OFF:
            day_row.is_weekly_off = True

    if duties is not None:
        # Explicit empty list [] removes all duties; non-empty replaces them cleanly.
        for existing_duty in list(day_row.duties):
            db.delete(existing_duty)
        day_row.duties.clear()
        db.flush()
        for spec in duties:
            duty_locked = target_locked if spec.locked is None else bool(spec.locked)
            new_duty = DutyModel(
                roster_day_id=day_row.id,
                process_id=spec.process_id,
                is_cover=bool(spec.is_cover),
                locked=duty_locked,
            )
            db.add(new_duty)
            day_row.duties.append(new_duty)

    db.flush()

    _, _, after_val, after_bundle = recompute_roster_validation(roster)
    _sync_persisted_violations(db, roster.id, after_val, after_bundle)

    new_revision = _atomic_bump_revision(db, roster.id, expected_revision)
    db.commit()

    before_non_pref = {
        v["violation_key"]: v
        for v in before_bundle["violations"]
        if v["severity"] != "PREFERENCE"
    }
    after_non_pref = {
        v["violation_key"]: v
        for v in after_bundle["violations"]
        if v["severity"] != "PREFERENCE"
    }
    added = [
        v for k, v in after_non_pref.items() if k not in before_non_pref
    ]
    resolved = [
        v for k, v in before_non_pref.items() if k not in after_non_pref
    ]

    emp = next(e for e in before_input.employees if e.id == employee_id)
    serialized_duties = []
    for d in sorted(day_row.duties, key=lambda item: item.process_id):
        proc = proc_by_id[d.process_id]
        brand = brand_by_id[proc.brand_id]
        serialized_duties.append(
            {
                "process_id": proc.id,
                "brand_id": brand.id,
                "brand_name": brand.name,
                "process_type": proc.type,
                "load_units": proc.load_units,
                "is_cover": d.is_cover,
                "locked": d.locked,
                "role": "backup" if d.is_cover else "primary",
            }
        )

    return {
        "roster_id": roster.id,
        "revision": new_revision,
        "status": roster.status,
        "can_publish": after_bundle["can_publish"],
        "day": {
            "employee_id": day_row.employee_id,
            "on_date": day_row.on_date.isoformat(),
            "status": day_row.status,
            "is_weekly_off": day_row.is_weekly_off,
            "locked": day_row.locked,
            "load_units": after_val.recomputed_daily_loads.get((employee_id, on_date), 0),
            "daily_capacity": employee_daily_capacity(emp, before_input.config),
            "duties": serialized_duties,
        },
        "delta": {
            "added": added,
            "resolved": resolved,
            "added_count": len(added),
            "resolved_count": len(resolved),
        },
        "hard_violations_count": after_bundle["hard_violations_count"],
        "unacknowledged_breaches_count": after_bundle["unacknowledged_breaches_count"],
        "total_shortfall": after_bundle["total_shortfall"],
        "violation_counts_by_severity": after_bundle["violation_counts_by_severity"],
        "violation_counts_by_code": after_bundle["violation_counts_by_code"],
        "coverage_gaps": after_bundle["coverage_gaps"],
        "violations": after_bundle["violations"],
        "override_history": after_bundle["override_history"],
    }


def add_violation_override(
    db: Session,
    roster_id: int,
    *,
    violation_key: str,
    reason: str,
    expected_revision: int,
) -> dict[str, Any]:
    """Append an immutable BREACH override for one exact violation_key on a draft roster."""
    cleaned_reason = reason.strip()
    if not cleaned_reason:
        raise InvalidRosterEditError("Override reason cannot be empty.")

    roster = _load_locked_roster(db, roster_id)
    if roster.revision != expected_revision:
        raise RevisionMismatchError(
            f"Stale revision for roster {roster_id}: expected {expected_revision}, "
            f"current is {roster.revision}. Reload before retrying."
        )

    _, _, _, current_bundle = recompute_roster_validation(roster)
    target = next(
        (v for v in current_bundle["violations"] if v["violation_key"] == violation_key),
        None,
    )
    if target is None:
        raise ViolationKeyNotFoundError(
            f"Violation key {violation_key!r} is not present in the latest M2 validation of roster {roster_id}."
        )
    if target["severity"] == "HARD":
        raise InvalidRosterEditError("HARD violations can never be overridden.")
    if target["severity"] != "BREACH":
        raise InvalidRosterEditError(
            f"Only BREACH violations can be overridden (got {target['severity']})."
        )

    now = datetime.now(timezone.utc)
    ov_row = ViolationOverrideModel(
        roster_id=roster.id,
        violation_key=violation_key,
        code=target["code"],
        on_date=date.fromisoformat(target["on_date"]),
        reason=cleaned_reason,
        override_by="Operations Manager",
        override_at=now,
    )
    db.add(ov_row)
    db.flush()
    roster.violation_overrides.append(ov_row)

    new_revision = _atomic_bump_revision(db, roster.id, expected_revision)

    _, _, updated_val, updated_bundle = recompute_roster_validation(roster)
    _sync_persisted_violations(db, roster.id, updated_val, updated_bundle)
    db.commit()

    return {
        "roster_id": roster.id,
        "revision": new_revision,
        "status": roster.status,
        "override": {
            "id": ov_row.id,
            "violation_key": ov_row.violation_key,
            "code": ov_row.code,
            "on_date": ov_row.on_date.isoformat(),
            "reason": ov_row.reason,
            "override_by": ov_row.override_by,
            "override_at": ov_row.override_at.isoformat(),
        },
        "can_publish": updated_bundle["can_publish"],
        "hard_violations_count": updated_bundle["hard_violations_count"],
        "unacknowledged_breaches_count": updated_bundle["unacknowledged_breaches_count"],
        "coverage_gaps": updated_bundle["coverage_gaps"],
        "violations": updated_bundle["violations"],
        "override_history": updated_bundle["override_history"],
    }


def publish_roster(
    db: Session,
    roster_id: int,
    *,
    expected_revision: int,
) -> dict[str, Any]:
    """Revalidate a draft roster with overrides and atomically transition to published."""
    roster = _load_locked_roster(db, roster_id)
    if roster.revision != expected_revision:
        raise RevisionMismatchError(
            f"Stale revision for roster {roster_id}: expected {expected_revision}, "
            f"current is {roster.revision}. Reload before retrying."
        )

    _, _, val, bundle = recompute_roster_validation(roster)
    if not val.can_publish:
        raise PublishBlockedError(
            f"Cannot publish roster {roster_id}: {len(val.hard_violations)} HARD violation(s) "
            f"and {len(val.unacknowledged_breaches)} un-overridden BREACH violation(s) remain."
        )

    published_at = datetime.now(timezone.utc)
    _sync_persisted_violations(db, roster.id, val, bundle)
    new_revision = _atomic_bump_revision(
        db,
        roster.id,
        expected_revision,
        extra_values={
            "status": "published",
            "published_at": published_at,
        },
    )
    db.commit()

    return {
        "roster_id": roster.id,
        "month": roster.month.strftime("%Y-%m"),
        "version": roster.version,
        "status": "published",
        "revision": new_revision,
        "published_at": published_at.isoformat(),
        "can_publish": True,
        "total_shortfall": bundle["total_shortfall"],
        "violation_counts_by_severity": bundle["violation_counts_by_severity"],
        "override_history": bundle["override_history"],
    }


def update_roster_snapshot(
    db: Session,
    roster_id: int,
    *,
    input_snapshot: dict[str, Any],
    expected_revision: int,
) -> int:
    """Service-layer guarded snapshot update rejecting published rosters and stale revisions."""
    roster = _load_locked_roster(db, roster_id)
    if roster.revision != expected_revision:
        raise RevisionMismatchError(
            f"Stale revision for roster {roster_id}: expected {expected_revision}, "
            f"current is {roster.revision}."
        )
    new_revision = _atomic_bump_revision(
        db,
        roster.id,
        expected_revision,
        extra_values={"input_snapshot": input_snapshot},
    )
    db.commit()
    return new_revision


def replace_roster_violations(
    db: Session,
    roster_id: int,
    *,
    expected_revision: int,
) -> int:
    """Service-layer guarded violation persistence rejecting published rosters and stale revisions."""
    roster = _load_locked_roster(db, roster_id)
    if roster.revision != expected_revision:
        raise RevisionMismatchError(
            f"Stale revision for roster {roster_id}: expected {expected_revision}, "
            f"current is {roster.revision}."
        )
    _, _, val, bundle = recompute_roster_validation(roster)
    _sync_persisted_violations(db, roster.id, val, bundle)
    new_revision = _atomic_bump_revision(db, roster.id, expected_revision)
    db.commit()
    return new_revision
