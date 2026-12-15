"""Idempotent script to solve and persist the January 2027 roster into PostgreSQL."""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_database_url  # noqa: E402
from app.db import create_app_engine, get_session_factory  # noqa: E402
from app.models import RosterModel, ViolationModel  # noqa: E402
from app.repository import load_roster_input_from_db, save_roster_version  # noqa: E402
from app.snapshots import roster_input_to_snapshot  # noqa: E402
from roster_core.solver import SolveOptions, solve_roster  # noqa: E402


@dataclass(frozen=True)
class PersistRosterSummary:
    """Result summary from idempotent roster persistence."""

    roster_id: int
    month: date
    version: int
    created: bool
    solver_status: str
    coverage_gap_count: int
    total_violations: int


def persist_monthly_roster(
    db: Session,
    year: int = 2027,
    month: int = 1,
    *,
    options: SolveOptions | None = None,
) -> PersistRosterSummary:
    """Persist v1 of the given monthly roster if it does not already exist."""
    month_start = date(year, month, 1)
    existing = db.scalar(
        select(RosterModel).where(
            RosterModel.month == month_start,
            RosterModel.version == 1,
        )
    )
    if existing is not None:
        violations = db.scalars(
            select(ViolationModel).where(ViolationModel.roster_id == existing.id)
        ).all()
        gap_count = sum(1 for v in violations if v.code == "C1_COVERAGE_SHORTFALL")
        return PersistRosterSummary(
            roster_id=existing.id,
            month=existing.month,
            version=existing.version,
            created=False,
            solver_status=existing.solver_status,
            coverage_gap_count=gap_count,
            total_violations=len(violations),
        )

    roster_input = load_roster_input_from_db(db, year, month)
    solve_opts = options or SolveOptions(
        time_limit_seconds=20.0,
        num_search_workers=4,
        random_seed=42,
    )
    result = solve_roster(roster_input, solve_opts)
    if result.roster_plan is None or result.validation_result is None:
        raise RuntimeError(
            f"Solver did not return a usable roster plan (status={result.solver_status.value})."
        )

    snapshot = roster_input_to_snapshot(roster_input)
    snapshot["metadata"] = {
        "source": "persist_january_roster",
        "elapsed_seconds": round(result.elapsed_seconds, 4),
        "total_shortfall": result.total_shortfall,
    }

    roster_row = save_roster_version(
        db,
        result.roster_plan,
        result.validation_result,
        version=1,
        status="draft",
        solver_status=result.solver_status.value,
        input_snapshot=snapshot,
    )
    db.commit()

    gap_count = sum(
        1 for v in result.validation_result.violations if v.code.value == "C1_COVERAGE_SHORTFALL"
    )
    return PersistRosterSummary(
        roster_id=roster_row.id,
        month=roster_row.month,
        version=roster_row.version,
        created=True,
        solver_status=roster_row.solver_status,
        coverage_gap_count=gap_count,
        total_violations=len(result.validation_result.violations),
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Idempotently solve and persist January 2027 roster v1 to PostgreSQL."
    )
    parser.add_argument("--year", type=int, default=2027)
    parser.add_argument("--month", type=int, default=1)
    args = parser.parse_args()

    engine = create_app_engine(get_database_url())
    try:
        session_local = get_session_factory(engine)
        with session_local() as db:
            summary = persist_monthly_roster(db, year=args.year, month=args.month)
    finally:
        engine.dispose()

    print(
        f"month={summary.month.isoformat()} version=v{summary.version} "
        f"created={summary.created} solver_status={summary.solver_status} "
        f"coverage_gaps={summary.coverage_gap_count} total_violations={summary.total_violations}"
    )


if __name__ == "__main__":
    main()
