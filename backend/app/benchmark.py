"""Shared read-only January 2027 CP-SAT benchmark helper (single-worker, 15s cap)."""

from __future__ import annotations

import sys
import tracemalloc
from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.repository import load_roster_input_from_db
from roster_core.solver import SolveOptions, solve_roster

try:
    import resource
except ImportError:  # Windows does not ship the POSIX resource module.
    resource = None  # type: ignore[assignment]


@dataclass(frozen=True)
class BenchmarkMetrics:
    """Observed single-worker solver benchmark output."""

    cp_sat_status: str
    roster_outcome: str
    elapsed_seconds: float
    coverage_gap_count: int
    total_shortfall: int
    peak_memory_mb: float | None
    os_max_rss_mb: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def run_january_benchmark(
    db: Session,
    *,
    year: int = 2027,
    month: int = 1,
    time_limit_seconds: float = 15.0,
) -> BenchmarkMetrics:
    """Load DB state read-only and execute a 1-worker CP-SAT solve."""
    roster_input = load_roster_input_from_db(db, year, month)
    options = SolveOptions(
        time_limit_seconds=time_limit_seconds,
        num_search_workers=1,
        random_seed=42,
    )

    was_tracing = tracemalloc.is_tracing()
    if not was_tracing:
        tracemalloc.start()
    else:
        tracemalloc.reset_peak()

    try:
        result = solve_roster(roster_input, options)
        _, peak_bytes = tracemalloc.get_traced_memory()
    finally:
        if not was_tracing:
            tracemalloc.stop()

    os_max_rss_mb: float | None = None
    if resource is not None:
        max_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        divisor = 1024.0 * 1024.0 if sys.platform == "darwin" else 1024.0
        os_max_rss_mb = round(max_rss / divisor, 2)

    if result.validation_result is not None:
        gap_count = sum(
            1
            for v in result.validation_result.violations
            if v.code.value == "C1_COVERAGE_SHORTFALL"
        )
    else:
        gap_count = len(result.coverage_gaps)

    return BenchmarkMetrics(
        cp_sat_status=result.cp_sat_status_name,
        roster_outcome=result.solver_status.value,
        elapsed_seconds=round(result.elapsed_seconds, 4),
        coverage_gap_count=gap_count,
        total_shortfall=result.total_shortfall,
        peak_memory_mb=round(peak_bytes / (1024.0 * 1024.0), 2),
        os_max_rss_mb=os_max_rss_mb,
    )
