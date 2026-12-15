"""Persistent background generation and repair jobs with DB atomic lock and restart recovery."""

from __future__ import annotations

import logging
import threading
from dataclasses import replace
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.models import (
    CompOffCreditModel,
    GenerationJobModel,
    LeaveRequestModel,
    RosterDayModel,
    RosterModel,
)
from app.repository import load_roster_input_from_db, save_roster_version
from app.roster_views import roster_plan_from_model
from app.snapshots import (
    has_valid_input_snapshot,
    roster_input_from_snapshot,
    roster_input_to_snapshot,
)
from roster_core.models import (
    CompOffCredit,
    CompOffStatus,
    LeaveRequest,
    LeaveStatus,
    LeaveType,
    RosterInput,
)
from roster_core.solver import SolveOptions, repair_roster, solve_roster
from roster_core.validator import validate_roster

logger = logging.getLogger(__name__)

# Single shared solver budget (Phase 1 + Phase 2 inside M3) under 60s total wall time.
DEFAULT_JOB_WORKERS = 1
DEFAULT_JOB_TIME_LIMIT_SECONDS = 10.0
ABANDONED_JOB_REASON = (
    "Application restarted while generation job was active; marked FAILED."
)


class ActiveGenerationJobConflictError(RuntimeError):
    """Raised when attempting to enqueue a generation or repair job while one is active."""


def parse_month_str(month_str: str) -> tuple[int, int, date]:
    """Parse 'YYYY-MM' into (year, month, first_day_date)."""
    parts = month_str.strip().split("-")
    if len(parts) != 2:
        raise ValueError("Month must be formatted as YYYY-MM.")
    year = int(parts[0])
    month = int(parts[1])
    if not (1 <= month <= 12):
        raise ValueError("Month number must be between 01 and 12.")
    return year, month, date(year, month, 1)


def mark_abandoned_generation_jobs(db: Session) -> int:
    """Transition any PENDING/RUNNING jobs left from a previous process into FAILED."""
    abandoned = db.scalars(
        select(GenerationJobModel).where(
            GenerationJobModel.status.in_(("PENDING", "RUNNING"))
        )
    ).all()
    if not abandoned:
        return 0

    now = datetime.now(timezone.utc)
    for job in abandoned:
        ref_start = job.started_at or job.created_at
        job.status = "FAILED"
        job.stage = "failed"
        job.finished_at = now
        job.elapsed_seconds = round(max(0.0, (now - ref_start).total_seconds()), 3)
        job.error_message = ABANDONED_JOB_REASON
    db.commit()
    return len(abandoned)


def _insert_locked_job(
    db: Session,
    *,
    month_start: date,
    job_type: str = "generate",
    source_roster_id: int | None = None,
    leave_request_id: int | None = None,
) -> GenerationJobModel:
    now = datetime.now(timezone.utc)
    job = GenerationJobModel(
        month=month_start,
        job_type=job_type,
        source_roster_id=source_roster_id,
        leave_request_id=leave_request_id,
        status="PENDING",
        stage="generate",
        workers=DEFAULT_JOB_WORKERS,
        time_limit_seconds=DEFAULT_JOB_TIME_LIMIT_SECONDS,
        created_at=now,
    )
    db.add(job)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ActiveGenerationJobConflictError(
            "Another roster generation or repair job is already active."
        ) from exc
    db.refresh(job)
    return job


def create_generation_job(db: Session, year: int, month: int) -> GenerationJobModel:
    """Persist a new generation job protected by DB-level single-active unique index."""
    return _insert_locked_job(db, month_start=date(year, month, 1), job_type="generate")


def create_repair_job(
    db: Session,
    *,
    source_roster: RosterModel,
    leave_request_id: int,
) -> GenerationJobModel:
    """Persist a new repair job protected by DB-level single-active unique index."""
    return _insert_locked_job(
        db,
        month_start=source_roster.month,
        job_type="repair",
        source_roster_id=source_roster.id,
        leave_request_id=leave_request_id,
    )


def serialize_job(job: GenerationJobModel) -> dict[str, Any]:
    """Serialize GenerationJobModel for GET /api/jobs/{id} and job creation responses."""
    if job.elapsed_seconds is not None:
        elapsed = round(float(job.elapsed_seconds), 3)
    elif job.started_at is not None:
        now = datetime.now(timezone.utc)
        elapsed = round(max(0.0, (now - job.started_at).total_seconds()), 3)
    else:
        elapsed = 0.0

    return {
        "id": job.id,
        "job_id": job.id,
        "job_type": job.job_type,
        "month": job.month.strftime("%Y-%m"),
        "source_roster_id": job.source_roster_id,
        "leave_request_id": job.leave_request_id,
        "status": job.status,
        "stage": job.stage,
        "workers": job.workers,
        "time_limit_seconds": job.time_limit_seconds,
        "created_at": job.created_at.isoformat(),
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
        "elapsed_seconds": elapsed,
        "result_roster_id": job.result_roster_id,
        "solver_status": job.solver_status,
        "error_message": job.error_message,
    }


def _with_added_leave(
    source_input: RosterInput,
    leave_row: LeaveRequestModel,
    linked_credits: list[CompOffCreditModel],
) -> RosterInput:
    """Return a copy of source_input including leave_row and any consumed comp-off credits."""
    new_leave = LeaveRequest(
        id=leave_row.id,
        employee_id=leave_row.employee_id,
        starts_on=leave_row.starts_on,
        ends_on=leave_row.ends_on,
        type=LeaveType(leave_row.type),
        status=LeaveStatus(leave_row.status),
        compoff_credit_ids=tuple(c.id for c in linked_credits),
    )
    leaves = [lr for lr in source_input.leave_requests if lr.id != new_leave.id]
    leaves.append(new_leave)

    credits_by_id = {c.id: c for c in source_input.compoff_credits}
    for credit_row in linked_credits:
        credits_by_id[credit_row.id] = CompOffCredit(
            id=credit_row.id,
            employee_id=credit_row.employee_id,
            earned_on=credit_row.earned_on,
            expires_on=credit_row.expires_on,
            status=CompOffStatus(credit_row.status),
            approved_by=credit_row.approved_by,
            used_leave_id=credit_row.used_leave_id,
        )

    ordered_credits = tuple(
        credits_by_id[cid] for cid in sorted(credits_by_id)
    )
    return replace(
        source_input,
        leave_requests=tuple(leaves),
        compoff_credits=ordered_credits,
    )


def execute_generation_job(
    job_id: int,
    session_factory: sessionmaker[Session],
    *,
    year: int,
    month: int,
    time_limit_seconds: float = DEFAULT_JOB_TIME_LIMIT_SECONDS,
    workers: int = DEFAULT_JOB_WORKERS,
) -> None:
    """Execute real M3 generation in worker thread, updating persistent job stages and draft version."""
    month_start = date(year, month, 1)
    with session_factory() as db:
        job = db.get(GenerationJobModel, job_id)
        if job is None:
            return
        started_at = datetime.now(timezone.utc)
        job.status = "RUNNING"
        job.stage = "generate"
        job.started_at = started_at
        db.commit()

        try:
            roster_input = load_roster_input_from_db(db, year, month)

            job.stage = "optimise"
            db.commit()

            result = solve_roster(
                roster_input,
                SolveOptions(
                    time_limit_seconds=time_limit_seconds,
                    num_search_workers=workers,
                    random_seed=42,
                ),
            )

            job.stage = "validate"
            db.commit()

            if result.roster_plan is not None:
                validation = validate_roster(roster_input, result.roster_plan)
                max_version = db.scalar(
                    select(func.max(RosterModel.version)).where(
                        RosterModel.month == month_start
                    )
                )
                next_version = int(max_version or 0) + 1
                parent_row = db.scalar(
                    select(RosterModel)
                    .where(RosterModel.month == month_start)
                    .order_by(RosterModel.version.desc())
                    .limit(1)
                )

                snapshot = roster_input_to_snapshot(roster_input)
                snapshot["metadata"] = {
                    "source": "generation_job",
                    "job_id": job.id,
                    "workers": workers,
                    "time_limit_seconds": time_limit_seconds,
                    "elapsed_seconds": round(result.elapsed_seconds, 4),
                    "total_shortfall": result.total_shortfall,
                }

                roster_row = save_roster_version(
                    db,
                    result.roster_plan,
                    validation,
                    version=next_version,
                    status="draft",
                    solver_status=result.solver_status.value,
                    parent_id=parent_row.id if parent_row is not None else None,
                    input_snapshot=snapshot,
                )
                job.result_roster_id = roster_row.id
                job.solver_status = result.solver_status.value
                job.error_message = None
            else:
                job.result_roster_id = None
                job.solver_status = result.solver_status.value
                job.error_message = (
                    f"No usable roster produced (solver outcome: {result.solver_status.value})."
                )

            finished_at = datetime.now(timezone.utc)
            job.status = "COMPLETED"
            job.stage = "completed"
            job.finished_at = finished_at
            job.elapsed_seconds = round(max(0.0, (finished_at - started_at).total_seconds()), 3)
            db.commit()
        except Exception as exc:
            logger.exception("Generation job %s failed", job_id)
            db.rollback()
            failed_job = db.get(GenerationJobModel, job_id)
            if failed_job is not None:
                finished_at = datetime.now(timezone.utc)
                ref_start = failed_job.started_at or started_at
                failed_job.status = "FAILED"
                failed_job.stage = "failed"
                failed_job.finished_at = finished_at
                failed_job.elapsed_seconds = round(
                    max(0.0, (finished_at - ref_start).total_seconds()), 3
                )
                failed_job.error_message = str(exc) or exc.__class__.__name__
                db.commit()


def execute_repair_job(
    job_id: int,
    session_factory: sessionmaker[Session],
    *,
    source_roster_id: int,
    leave_request_id: int,
    time_limit_seconds: float = DEFAULT_JOB_TIME_LIMIT_SECONDS,
    workers: int = DEFAULT_JOB_WORKERS,
) -> None:
    """Execute real M3 repair_roster from source snapshot + leave request, saving a new draft child."""
    with session_factory() as db:
        job = db.get(GenerationJobModel, job_id)
        if job is None:
            return
        started_at = datetime.now(timezone.utc)
        job.status = "RUNNING"
        job.stage = "generate"
        job.started_at = started_at
        db.commit()

        try:
            source_roster = db.scalar(
                select(RosterModel)
                .options(selectinload(RosterModel.roster_days).selectinload(RosterDayModel.duties))
                .where(RosterModel.id == source_roster_id)
            )
            if source_roster is None:
                raise RuntimeError(f"Source roster {source_roster_id} not found.")
            if not has_valid_input_snapshot(source_roster.input_snapshot):
                raise RuntimeError(
                    f"Source roster {source_roster_id} lacks a valid input_snapshot."
                )

            leave_row = db.get(LeaveRequestModel, leave_request_id)
            if leave_row is None:
                raise RuntimeError(f"Leave request {leave_request_id} not found.")

            linked_credits = db.scalars(
                select(CompOffCreditModel).where(
                    CompOffCreditModel.used_leave_id == leave_row.id
                )
            ).all()

            source_input = roster_input_from_snapshot(source_roster.input_snapshot)
            source_plan = roster_plan_from_model(source_roster, source_input)
            updated_input = _with_added_leave(source_input, leave_row, list(linked_credits))
            emp_name = next(
                (e.name for e in updated_input.employees if e.id == leave_row.employee_id),
                f"Employee {leave_row.employee_id}",
            )

            job.stage = "optimise"
            db.commit()

            repair_res = repair_roster(
                source_plan,
                updated_input,
                effective_from=leave_row.starts_on,
                options=SolveOptions(
                    time_limit_seconds=time_limit_seconds,
                    num_search_workers=workers,
                    random_seed=42,
                ),
            )

            job.stage = "validate"
            db.commit()

            solve_res = repair_res.solve_result
            if repair_res.repaired_draft_plan is not None:
                validation = validate_roster(updated_input, repair_res.repaired_draft_plan)
                max_version = db.scalar(
                    select(func.max(RosterModel.version)).where(
                        RosterModel.month == source_roster.month
                    )
                )
                next_version = int(max_version or 0) + 1

                new_snapshot = roster_input_to_snapshot(updated_input)
                new_snapshot["metadata"] = {
                    "source": "repair_job",
                    "job_id": job.id,
                    "source_roster_id": source_roster.id,
                    "source_version": source_roster.version,
                    "source_status": source_roster.status,
                    "leave_request_id": leave_row.id,
                    "leave_employee_id": leave_row.employee_id,
                    "leave_employee_name": emp_name,
                    "leave_starts_on": leave_row.starts_on.isoformat(),
                    "leave_ends_on": leave_row.ends_on.isoformat(),
                    "leave_type": leave_row.type,
                    "effective_from": leave_row.starts_on.isoformat(),
                    "workers": workers,
                    "time_limit_seconds": time_limit_seconds,
                    "elapsed_seconds": round(solve_res.elapsed_seconds, 4),
                    "total_shortfall": solve_res.total_shortfall,
                }

                child_row = save_roster_version(
                    db,
                    repair_res.repaired_draft_plan,
                    validation,
                    version=next_version,
                    status="draft",
                    solver_status=solve_res.solver_status.value,
                    parent_id=source_roster.id,
                    input_snapshot=new_snapshot,
                )
                job.result_roster_id = child_row.id
                job.solver_status = solve_res.solver_status.value
                job.error_message = None
            else:
                job.result_roster_id = None
                job.solver_status = solve_res.solver_status.value
                job.error_message = (
                    f"No usable repaired roster produced (solver outcome: {solve_res.solver_status.value})."
                )

            finished_at = datetime.now(timezone.utc)
            job.status = "COMPLETED"
            job.stage = "completed"
            job.finished_at = finished_at
            job.elapsed_seconds = round(max(0.0, (finished_at - started_at).total_seconds()), 3)
            db.commit()
        except Exception as exc:
            logger.exception("Repair job %s failed", job_id)
            db.rollback()
            failed_job = db.get(GenerationJobModel, job_id)
            if failed_job is not None:
                finished_at = datetime.now(timezone.utc)
                ref_start = failed_job.started_at or started_at
                failed_job.status = "FAILED"
                failed_job.stage = "failed"
                failed_job.finished_at = finished_at
                failed_job.elapsed_seconds = round(
                    max(0.0, (finished_at - ref_start).total_seconds()), 3
                )
                failed_job.error_message = str(exc) or exc.__class__.__name__
                db.commit()


def start_generation_job_thread(
    job_id: int,
    session_factory: sessionmaker[Session],
    *,
    year: int,
    month: int,
    time_limit_seconds: float = DEFAULT_JOB_TIME_LIMIT_SECONDS,
    workers: int = DEFAULT_JOB_WORKERS,
) -> threading.Thread:
    """Spawn a daemon background worker thread executing a full generation job."""
    thread = threading.Thread(
        target=execute_generation_job,
        kwargs={
            "job_id": job_id,
            "session_factory": session_factory,
            "year": year,
            "month": month,
            "time_limit_seconds": time_limit_seconds,
            "workers": workers,
        },
        name=f"roster-gen-job-{job_id}",
        daemon=True,
    )
    thread.start()
    return thread


def start_repair_job_thread(
    job_id: int,
    session_factory: sessionmaker[Session],
    *,
    source_roster_id: int,
    leave_request_id: int,
    time_limit_seconds: float = DEFAULT_JOB_TIME_LIMIT_SECONDS,
    workers: int = DEFAULT_JOB_WORKERS,
) -> threading.Thread:
    """Spawn a daemon background worker thread executing a repair job."""
    thread = threading.Thread(
        target=execute_repair_job,
        kwargs={
            "job_id": job_id,
            "session_factory": session_factory,
            "source_roster_id": source_roster_id,
            "leave_request_id": leave_request_id,
            "time_limit_seconds": time_limit_seconds,
            "workers": workers,
        },
        name=f"roster-repair-job-{job_id}",
        daemon=True,
    )
    thread.start()
    return thread
