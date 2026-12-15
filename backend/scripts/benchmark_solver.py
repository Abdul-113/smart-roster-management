"""Read-only standalone solver benchmark for January 2027 (1 worker, 15s cap)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.benchmark import BenchmarkMetrics, run_january_benchmark  # noqa: E402, F401
from app.config import get_database_url  # noqa: E402
from app.db import create_app_engine, get_session_factory  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run a read-only January 2027 benchmark (1 CP-SAT worker, 15s cap)."
    )
    parser.add_argument("--year", type=int, default=2027)
    parser.add_argument("--month", type=int, default=1)
    parser.add_argument("--time-limit", type=float, default=15.0)
    args = parser.parse_args()

    engine = create_app_engine(get_database_url())
    try:
        session_local = get_session_factory(engine)
        with session_local() as db:
            metrics = run_january_benchmark(
                db,
                year=args.year,
                month=args.month,
                time_limit_seconds=args.time_limit,
            )
            db.rollback()
    finally:
        engine.dispose()

    print(
        f"cp_sat_status={metrics.cp_sat_status} "
        f"roster_outcome={metrics.roster_outcome} "
        f"elapsed_seconds={metrics.elapsed_seconds} "
        f"coverage_gap_count={metrics.coverage_gap_count} "
        f"total_shortfall={metrics.total_shortfall} "
        f"peak_memory_mb={metrics.peak_memory_mb} "
        f"os_max_rss_mb={metrics.os_max_rss_mb}"
    )


if __name__ == "__main__":
    main()
