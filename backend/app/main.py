"""FastAPI application serving read APIs, persistent generation jobs, health check, and SPA."""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Any, Literal, Union

from fastapi import Depends, FastAPI, HTTPException, Response, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.config import ROOT_DIR, load_root_env
from app.db import check_db_connectivity, get_db, get_session_factory
from app.jobs import (
    DEFAULT_JOB_TIME_LIMIT_SECONDS,
    DEFAULT_JOB_WORKERS,
    ActiveGenerationJobConflictError,
    create_generation_job,
    create_repair_job,
    mark_abandoned_generation_jobs,
    parse_month_str,
    serialize_job,
    start_generation_job_thread,
    start_repair_job_thread,
)
from app.leave_service import (
    LeaveConflictError,
    LeaveNotFoundError,
    LeaveValidationError,
    create_approved_leave_request,
)
from app.models import (
    BrandModel,
    EmployeeModel,
    GenerationJobModel,
    LeaveRequestModel,
    PodModel,
    ProcessModel,
    RosterDayModel,
    RosterModel,
    ShiftModel,
    ViolationModel,
)
from app.roster_views import (
    build_repair_diff_payload,
    build_roster_detail_payload,
    recompute_roster_validation,
)
from app.roster_service import (
    DutyEditSpec,
    InvalidRosterEditError,
    PublishBlockedError,
    RevisionMismatchError,
    RosterNotFoundError,
    RosterPublishedError,
    ViolationKeyNotFoundError,
    add_violation_override,
    edit_roster_day,
    publish_roster,
)
from app.setup_routes import router as setup_router
from app.snapshots import MissingInputSnapshotError, has_valid_input_snapshot
from roster_core.rules import month_bounds, parse_operating_weekdays

logger = logging.getLogger(__name__)


class GenerateRosterRequest(BaseModel):
    """Public request payload for starting a persistent roster generation job."""

    month: str = Field(default="2027-01", pattern=r"^\d{4}-\d{2}$")


class CreateLeaveRequest(BaseModel):
    """Request payload for creating and approving an employee leave."""

    employee_id: int
    starts_on: date
    ends_on: date
    type: str = Field(pattern=r"^(planned|unplanned|comp_off)$")


class RepairRosterRequest(BaseModel):
    """Request payload for triggering a persisted repair job from a source roster."""

    leave_request_id: int


class DutyPatchItem(BaseModel):
    """Structured duty entry for PATCH /api/rosters/{id}/days."""

    process_id: int
    is_cover: bool = False
    locked: bool | None = None


class PatchRosterDayRequest(BaseModel):
    """Manual cell edit request requiring optimistic expected_revision."""

    employee_id: int
    on_date: date
    status: Literal["working", "weekly_off", "holiday", "leave", "comp_off", "inactive"]
    duties: list[Union[int, DutyPatchItem]] | None = None
    locked: bool | None = None
    is_weekly_off: bool | None = None
    expected_revision: int


class CreateOverrideRequest(BaseModel):
    """Append-only manager override request for a single BREACH violation key."""

    violation_key: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    expected_revision: int


class PublishRosterRequest(BaseModel):
    """Publish gate request requiring optimistic expected_revision."""

    expected_revision: int


def _cleanup_abandoned_jobs_on_startup(fastapi_app: FastAPI) -> None:
    """Detect and fail any generation jobs orphaned by a previous server restart."""
    if os.getenv("SKIP_STARTUP_JOB_CLEANUP") == "1":
        return

    load_root_env()
    if get_db in fastapi_app.dependency_overrides:
        override_gen = fastapi_app.dependency_overrides[get_db]()
        try:
            db = next(override_gen)
            mark_abandoned_generation_jobs(db)
        except Exception:
            logger.exception("Failed to mark abandoned generation jobs using overridden DB session")
        finally:
            try:
                override_gen.close()
            except Exception:
                pass
        return

    if not os.getenv("DATABASE_URL", "").strip():
        return

    try:
        session_local = get_session_factory()
        with session_local() as db:
            mark_abandoned_generation_jobs(db)
    except Exception:
        logger.exception("Startup cleanup of abandoned generation jobs failed")


@asynccontextmanager
async def lifespan(fastapi_app: FastAPI):
    _cleanup_abandoned_jobs_on_startup(fastapi_app)
    yield


app = FastAPI(title="Smart Roster Management API", version="0.3.0", lifespan=lifespan)
app.include_router(setup_router)


def _resolve_frontend_dist_dir() -> Path:
    configured = os.getenv("FRONTEND_DIST_DIR", "").strip()
    if configured:
        return Path(configured)
    return ROOT_DIR / "frontend" / "dist"


def _load_roster_with_days(db: Session, roster_id: int) -> RosterModel:
    roster = db.scalar(
        select(RosterModel)
        .options(
            selectinload(RosterModel.roster_days).selectinload(RosterDayModel.duties),
            selectinload(RosterModel.violation_overrides),
        )
        .where(RosterModel.id == roster_id)
    )
    if roster is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Roster {roster_id} not found.",
        )
    return roster


@app.get("/health")
def health(response: Response, db: Session = Depends(get_db)) -> dict[str, str]:
    """Verify live database reachability via SELECT 1."""
    try:
        ok = check_db_connectivity(db)
    except Exception:
        ok = False

    if not ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "error", "database": "unreachable"}

    return {"status": "ok", "database": "reachable"}


@app.get("/api/roster/summary")
def get_january_roster_summary(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return persisted summary metrics for the latest January 2027 roster."""
    jan_month = date(2027, 1, 1)
    roster = db.scalar(
        select(RosterModel)
        .where(RosterModel.month == jan_month)
        .order_by(RosterModel.version.desc())
        .limit(1)
    )
    if roster is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="January 2027 roster not found.",
        )

    employee_count = int(
        db.scalar(select(func.count(EmployeeModel.id)).where(EmployeeModel.active.is_(True))) or 0
    )
    brand_count = int(
        db.scalar(select(func.count(BrandModel.id)).where(BrandModel.active.is_(True))) or 0
    )
    coverage_gap_count = int(
        db.scalar(
            select(func.count(ViolationModel.id)).where(
                ViolationModel.roster_id == roster.id,
                ViolationModel.code == "C1_COVERAGE_SHORTFALL",
            )
        )
        or 0
    )

    return {
        "roster_id": roster.id,
        "month": roster.month.strftime("%Y-%m"),
        "version": roster.version,
        "status": roster.status,
        "solver_status": roster.solver_status,
        "employee_count": employee_count,
        "brand_count": brand_count,
        "coverage_gap_count": coverage_gap_count,
    }


@app.get("/api/meta")
def get_meta(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return active pods, brands, shifts, and processes for frontend filters."""
    pods = db.scalars(
        select(PodModel).where(PodModel.active.is_(True)).order_by(PodModel.id)
    ).all()
    brands = db.scalars(
        select(BrandModel).where(BrandModel.active.is_(True)).order_by(BrandModel.id)
    ).all()
    shifts = db.scalars(
        select(ShiftModel).where(ShiftModel.active.is_(True)).order_by(ShiftModel.id)
    ).all()
    processes = db.scalars(
        select(ProcessModel).where(ProcessModel.active.is_(True)).order_by(ProcessModel.id)
    ).all()
    employees = db.scalars(
        select(EmployeeModel).where(EmployeeModel.active.is_(True)).order_by(EmployeeModel.id)
    ).all()

    pod_by_id = {p.id: p.name for p in pods}
    brand_by_id = {b.id: b.name for b in brands}
    shift_by_id = {s.id: s.name for s in shifts}

    return {
        "pods": [
            {
                "id": p.id,
                "name": p.name,
                "lead_employee_id": p.lead_employee_id,
            }
            for p in pods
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
            for e in employees
        ],
        "brands": [{"id": b.id, "name": b.name} for b in brands],
        "shifts": [
            {
                "id": s.id,
                "name": s.name,
                "starts_at": s.starts_at.isoformat(),
                "ends_at": s.ends_at.isoformat(),
            }
            for s in shifts
        ],
        "processes": [
            {
                "id": proc.id,
                "brand_id": proc.brand_id,
                "brand_name": brand_by_id.get(proc.brand_id, f"Brand {proc.brand_id}"),
                "shift_id": proc.shift_id,
                "shift_name": shift_by_id.get(proc.shift_id, f"Shift {proc.shift_id}"),
                "type": proc.type,
                "operating_weekdays": sorted(parse_operating_weekdays(proc.operating_weekdays)),
                "closed_on_holidays": proc.closed_on_holidays,
                "load_units": proc.load_units,
            }
            for proc in processes
        ],
    }


@app.get("/api/rosters")
def list_rosters(db: Session = Depends(get_db)) -> dict[str, Any]:
    """List available persisted roster months and versions."""
    rosters = db.scalars(
        select(RosterModel).order_by(RosterModel.month.desc(), RosterModel.version.desc())
    ).all()

    gap_counts = {
        rid: int(cnt)
        for rid, cnt in db.execute(
            select(ViolationModel.roster_id, func.count(ViolationModel.id))
            .where(ViolationModel.code == "C1_COVERAGE_SHORTFALL")
            .group_by(ViolationModel.roster_id)
        ).all()
    }
    day_counts = {
        rid: int(cnt)
        for rid, cnt in db.execute(
            select(RosterDayModel.roster_id, func.count(RosterDayModel.id)).group_by(
                RosterDayModel.roster_id
            )
        ).all()
    }

    items: list[dict[str, Any]] = []
    for r in rosters:
        m_start, m_end = month_bounds(r.month.year, r.month.month)
        snap_meta = (
            r.input_snapshot.get("metadata", {})
            if isinstance(r.input_snapshot, dict)
            else {}
        )
        items.append(
            {
                "id": r.id,
                "month": r.month.strftime("%Y-%m"),
                "month_start": m_start.isoformat(),
                "month_end": m_end.isoformat(),
                "version": r.version,
                "parent_id": r.parent_id,
                "status": r.status,
                "revision": r.revision,
                "published_at": r.published_at.isoformat() if r.published_at else None,
                "solver_status": r.solver_status,
                "has_input_snapshot": has_valid_input_snapshot(r.input_snapshot),
                "day_count": day_counts.get(r.id, 0),
                "coverage_gap_count": gap_counts.get(r.id, 0),
                "source": snap_meta.get("source"),
            }
        )

    return {"rosters": items}


@app.get("/api/rosters/{roster_id}")
def get_roster_detail(roster_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return full roster grid, daily coverage summary, and snapshot-recomputed validation."""
    roster = _load_roster_with_days(db, roster_id)
    try:
        return build_roster_detail_payload(roster)
    except MissingInputSnapshotError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@app.get("/api/rosters/{roster_id}/violations")
def get_roster_violations(roster_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Recompute all M1/M2 violations directly from persisted roster and its original input_snapshot."""
    roster = _load_roster_with_days(db, roster_id)
    try:
        _, _, _, bundle = recompute_roster_validation(roster)
        return bundle
    except MissingInputSnapshotError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@app.post("/api/rosters/generate", status_code=status.HTTP_202_ACCEPTED)
def generate_roster_job(
    payload: GenerateRosterRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a persistent generation job and launch M3 in a background worker thread."""
    try:
        year, month, _ = parse_month_str(payload.month)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    try:
        job = create_generation_job(db, year=year, month=month)
    except ActiveGenerationJobConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    session_factory = sessionmaker(
        bind=db.get_bind(),
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )
    start_generation_job_thread(
        job.id,
        session_factory,
        year=year,
        month=month,
        time_limit_seconds=DEFAULT_JOB_TIME_LIMIT_SECONDS,
        workers=DEFAULT_JOB_WORKERS,
    )
    return serialize_job(job)


@app.post("/api/leave-requests", status_code=status.HTTP_201_CREATED)
def post_leave_request(
    payload: CreateLeaveRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Approve and persist a leave request atomically (validating overlaps and comp-off credits)."""
    try:
        return create_approved_leave_request(
            db,
            employee_id=payload.employee_id,
            starts_on=payload.starts_on,
            ends_on=payload.ends_on,
            leave_type=payload.type,
        )
    except LeaveNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except LeaveValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except LeaveConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@app.post("/api/rosters/{roster_id}/repair", status_code=status.HTTP_202_ACCEPTED)
def repair_roster_job(
    roster_id: int,
    payload: RepairRosterRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Start a persistent background repair job from a source roster snapshot and approved leave."""
    source_roster = db.get(RosterModel, roster_id)
    if source_roster is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Source roster {roster_id} not found.",
        )
    if not has_valid_input_snapshot(source_roster.input_snapshot):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Source roster has no valid input_snapshot. Cannot repair without silently falling back to current master data.",
        )

    leave_row = db.get(LeaveRequestModel, payload.leave_request_id)
    if leave_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Leave request {payload.leave_request_id} not found.",
        )
    if leave_row.status != "approved":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Leave request {leave_row.id} is {leave_row.status}, expected approved.",
        )

    snap_emp_ids = {
        int(e["id"]) for e in (source_roster.input_snapshot or {}).get("employees", [])
    }
    if leave_row.employee_id not in snap_emp_ids:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Employee {leave_row.employee_id} does not belong to roster {roster_id}'s snapshot.",
        )

    try:
        job = create_repair_job(
            db,
            source_roster=source_roster,
            leave_request_id=leave_row.id,
        )
    except ActiveGenerationJobConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    session_factory = sessionmaker(
        bind=db.get_bind(),
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )
    start_repair_job_thread(
        job.id,
        session_factory,
        source_roster_id=source_roster.id,
        leave_request_id=leave_row.id,
        time_limit_seconds=DEFAULT_JOB_TIME_LIMIT_SECONDS,
        workers=DEFAULT_JOB_WORKERS,
    )
    return serialize_job(job)


@app.get("/api/rosters/{roster_id}/repair-diff")
def get_roster_repair_diff(
    roster_id: int,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compare a repaired child roster against its parent strictly from persisted data & snapshots."""
    child_row = _load_roster_with_days(db, roster_id)
    if child_row.parent_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Roster {roster_id} has no parent version to compare.",
        )
    parent_row = _load_roster_with_days(db, child_row.parent_id)
    try:
        return build_repair_diff_payload(child_row, parent_row)
    except MissingInputSnapshotError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@app.patch("/api/rosters/{roster_id}/days")
def patch_roster_day(
    roster_id: int,
    payload: PatchRosterDayRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Edit/lock/unlock one employee-date cell on a draft roster and revalidate with M2."""
    duty_specs: list[DutyEditSpec] | None = None
    if payload.duties is not None:
        duty_specs = []
        for item in payload.duties:
            if isinstance(item, int):
                duty_specs.append(DutyEditSpec(process_id=item))
            else:
                duty_specs.append(
                    DutyEditSpec(
                        process_id=item.process_id,
                        is_cover=item.is_cover,
                        locked=item.locked,
                    )
                )

    try:
        return edit_roster_day(
            db,
            roster_id,
            employee_id=payload.employee_id,
            on_date=payload.on_date,
            status_str=payload.status,
            duties=duty_specs,
            locked=payload.locked,
            is_weekly_off=payload.is_weekly_off,
            expected_revision=payload.expected_revision,
        )
    except RosterNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (RosterPublishedError, RevisionMismatchError, MissingInputSnapshotError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except InvalidRosterEditError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc


@app.post("/api/rosters/{roster_id}/overrides")
def post_roster_override(
    roster_id: int,
    payload: CreateOverrideRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Record an append-only manager override for one exact BREACH violation_key."""
    try:
        return add_violation_override(
            db,
            roster_id,
            violation_key=payload.violation_key,
            reason=payload.reason,
            expected_revision=payload.expected_revision,
        )
    except (RosterNotFoundError, ViolationKeyNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (RosterPublishedError, RevisionMismatchError, MissingInputSnapshotError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except InvalidRosterEditError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc


@app.post("/api/rosters/{roster_id}/publish")
def post_publish_roster(
    roster_id: int,
    payload: PublishRosterRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Revalidate with overrides and publish a draft roster atomically."""
    try:
        return publish_roster(
            db,
            roster_id,
            expected_revision=payload.expected_revision,
        )
    except RosterNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (
        RosterPublishedError,
        RevisionMismatchError,
        PublishBlockedError,
        MissingInputSnapshotError,
    ) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@app.get("/api/jobs/{job_id}")
def get_generation_job(job_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return persistent status, stage, actual elapsed time, and outcome for a generation job."""
    job = db.get(GenerationJobModel, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Generation job {job_id} not found.",
        )
    return serialize_job(job)


@app.get("/", include_in_schema=False)
@app.get("/{full_path:path}", include_in_schema=False)
def serve_frontend(full_path: str = "") -> FileResponse:
    """Serve built SPA assets and fallback to index.html without intercepting API or health routes."""
    normalized = full_path.lstrip("/")
    if normalized == "health" or normalized == "api" or normalized.startswith("api/"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")

    dist_dir = _resolve_frontend_dist_dir().resolve()
    index_file = dist_dir / "index.html"
    if not index_file.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Frontend build output not found.",
        )

    if normalized:
        candidate = (dist_dir / normalized).resolve()
        if candidate.is_relative_to(dist_dir) and candidate.is_file():
            return FileResponse(candidate)

    return FileResponse(index_file)
