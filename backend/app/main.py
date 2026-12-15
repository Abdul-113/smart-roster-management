"""FastAPI application for health checks, database summary, temporary benchmark, and SPA serving."""

from __future__ import annotations

import hmac
import os
import threading
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Response, status
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.benchmark import run_january_benchmark
from app.config import ROOT_DIR, load_root_env
from app.db import check_db_connectivity, get_db
from app.models import BrandModel, EmployeeModel, RosterModel, ViolationModel

app = FastAPI(title="Smart Roster Management API", version="0.2.0")

# Guard against concurrent solver benchmarks on constrained Free-tier compute.
_benchmark_lock = threading.Lock()


def _resolve_frontend_dist_dir() -> Path:
    """Resolve built frontend distribution directory."""
    configured = os.getenv("FRONTEND_DIST_DIR", "").strip()
    if configured:
        return Path(configured)
    return ROOT_DIR / "frontend" / "dist"


def _extract_benchmark_token(
    authorization: str | None,
    x_benchmark_token: str | None,
) -> str | None:
    """Extract benchmark token from Authorization: Bearer or X-Benchmark-Token header."""
    if authorization:
        scheme, _, value = authorization.partition(" ")
        if scheme.lower() == "bearer" and value.strip():
            return value.strip()
    if x_benchmark_token and x_benchmark_token.strip():
        return x_benchmark_token.strip()
    return None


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
    """Return persisted summary metrics for the January 2027 roster."""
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


# TEMPORARY BENCHMARK ENDPOINT — remove before production launch (see docs/DEPLOYMENT.md).
@app.post("/api/benchmark")
def benchmark_january_solver(
    authorization: str | None = Header(default=None),
    x_benchmark_token: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Run read-only 1-worker benchmark for January 2027 (plain def for worker-thread execution)."""
    load_root_env()
    expected_token = os.getenv("BENCHMARK_TOKEN", "").strip()
    if not expected_token:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Benchmark endpoint is disabled.",
        )

    provided_token = _extract_benchmark_token(authorization, x_benchmark_token)
    if provided_token is None or not hmac.compare_digest(
        provided_token.encode("utf-8"),
        expected_token.encode("utf-8"),
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing benchmark token.",
        )

    if not _benchmark_lock.acquire(blocking=False):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A benchmark run is already in progress.",
        )

    try:
        metrics = run_january_benchmark(db, year=2027, month=1, time_limit_seconds=15.0)
        return metrics.to_dict()
    finally:
        db.rollback()
        _benchmark_lock.release()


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
