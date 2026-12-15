"""M4 database, migration, seed, health endpoint, and equivalence tests."""

from __future__ import annotations

import sys
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import (  # noqa: E402
    get_test_database_url,
    normalize_psycopg_url,
    validate_reset_target_url,
    validate_test_database_url,
)
from app.db import check_db_connectivity, create_app_engine, get_db, get_session_factory  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    AssignmentModel,
    BrandModel,
    CompOffCreditModel,
    CoverageRuleModel,
    DutyModel,
    EmployeeModel,
    HolidayModel,
    LeaveRequestModel,
    PodModel,
    ProcessModel,
    RosterDayModel,
    RosterModel,
    ShiftModel,
    ViolationModel,
    WeekOffPreferenceModel,
)
from app.repository import load_roster_input_from_db, save_roster_version  # noqa: E402
from app.seed import ALL_MODELS, reset_database_data, seed_database  # noqa: E402
from roster_core.sample_data import build_sample_dataset  # noqa: E402
from roster_core.solver import SolveOptions, solve_roster  # noqa: E402

EXPECTED_TABLES = {
    "pods",
    "employees",
    "brands",
    "processes",
    "shifts",
    "coverage_rules",
    "assignments",
    "holidays",
    "leave_requests",
    "compoff_credits",
    "weekoff_preferences",
    "rosters",
    "roster_days",
    "duties",
    "violations",
}


# ---------------------------------------------------------------------------
# 1. URL normalization & test-database safety guards
# ---------------------------------------------------------------------------


def test_normalize_psycopg_url_uses_psycopg3_and_ssl() -> None:
    assert (
        normalize_psycopg_url("postgres://u:p@host.neon.tech/neondb")
        == "postgresql+psycopg://u:p@host.neon.tech/neondb?sslmode=require"
    )
    assert (
        normalize_psycopg_url("postgresql://u:p@host.neon.tech/neondb?channel_binding=require")
        == "postgresql+psycopg://u:p@host.neon.tech/neondb?channel_binding=require&sslmode=require"
    )


def test_test_database_safety_guards_refuse_unsafe_urls() -> None:
    with pytest.raises(RuntimeError, match="TEST_DATABASE_URL is not set"):
        validate_test_database_url(None, "postgresql://u:p@h/neondb", None)

    with pytest.raises(RuntimeError, match="matches DATABASE_URL"):
        validate_test_database_url(
            "postgresql+psycopg://u:p@h/neondb_test?sslmode=require",
            "postgres://u:p@h/neondb_test",
            None,
        )

    with pytest.raises(RuntimeError, match="matches DIRECT_URL"):
        validate_test_database_url(
            "postgresql+psycopg://u:p@h/neondb_test?sslmode=require",
            "postgresql+psycopg://u:p@h/neondb",
            "postgresql://u:p@h/neondb_test",
        )

    with pytest.raises(RuntimeError, match="must contain 'test'"):
        validate_test_database_url(
            "postgresql+psycopg://u:p@h/staging_db?sslmode=require",
            "postgresql+psycopg://u:p@h/neondb",
            None,
        )

    with pytest.raises(RuntimeError, match="test database"):
        validate_reset_target_url(
            "postgresql+psycopg://u:p@h/neondb_test?sslmode=require",
            "postgresql+psycopg://u:p@h/neondb_test?sslmode=require",
        )


# ---------------------------------------------------------------------------
# 2. Isolated live database fixtures (Neon test branch / test database)
# ---------------------------------------------------------------------------


def _alembic_config() -> Config:
    __tracebackhide__ = True
    cfg = Config(str(ROOT_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT_DIR / "backend" / "alembic"))
    cfg.set_main_option("prepend_sys_path", str(ROOT_DIR / "backend"))
    cfg.set_main_option("sqlalchemy.url", get_test_database_url())
    return cfg


@pytest.fixture(scope="module")
def test_engine():
    __tracebackhide__ = True
    test_url = get_test_database_url()
    cfg = _alembic_config()
    command.upgrade(cfg, "head")
    engine = create_app_engine(test_url)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture()
def db_session(test_engine):
    SessionLocal = get_session_factory(test_engine)
    with SessionLocal() as session:
        reset_database_data(session)
        yield session
        session.rollback()


# ---------------------------------------------------------------------------
# 3. Migration lifecycle, connectivity, constraints, seed, health & equivalence
# ---------------------------------------------------------------------------


def test_alembic_upgrade_downgrade_upgrade_cycle() -> None:
    cfg = _alembic_config()
    command.upgrade(cfg, "head")
    engine = create_app_engine(get_test_database_url())
    try:
        assert EXPECTED_TABLES.issubset(set(inspect(engine).get_table_names()))
        command.downgrade(cfg, "base")
        remaining = set(inspect(engine).get_table_names())
        assert EXPECTED_TABLES.isdisjoint(remaining)
        command.upgrade(cfg, "head")
        assert EXPECTED_TABLES.issubset(set(inspect(engine).get_table_names()))
    finally:
        engine.dispose()


def test_db_connectivity_and_health_endpoint(db_session) -> None:
    assert check_db_connectivity(db_session) is True

    def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    try:
        client = TestClient(app)
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok", "database": "reachable"}
    finally:
        app.dependency_overrides.clear()

    def _broken_db():
        class _Broken:
            def execute(self, *_args, **_kwargs):
                raise RuntimeError("Simulated DB outage")

        yield _Broken()

    app.dependency_overrides[get_db] = _broken_db
    try:
        client = TestClient(app)
        resp = client.get("/health")
        assert resp.status_code == 503
        assert resp.json() == {"status": "error", "database": "unreachable"}
    finally:
        app.dependency_overrides.clear()


def test_model_relationships_unique_constraints_and_foreign_keys(db_session) -> None:
    shift = ShiftModel(name="General", starts_at=datetime(2027, 1, 1, 9, 0).time(), ends_at=datetime(2027, 1, 1, 18, 0).time())
    pod = PodModel(name="Pod-1")
    brand = BrandModel(name="Brand-1")
    db_session.add_all([shift, pod, brand])
    db_session.flush()

    emp = EmployeeModel(employee_code="EMP-901", pod_id=pod.id, name="Test User")
    proc = ProcessModel(brand_id=brand.id, shift_id=shift.id, type="CS", operating_weekdays="0,1,2,3,4,5,6", closed_on_holidays=False, load_units=50)
    db_session.add_all([emp, proc])
    db_session.flush()

    pod.lead_employee_id = emp.id
    db_session.flush()
    assert pod.lead_employee is not None and pod.lead_employee.id == emp.id

    # Unique constraint with NULL effective_from on assignments
    db_session.add(AssignmentModel(employee_id=emp.id, process_id=proc.id, role="primary", priority=1))
    db_session.flush()
    with pytest.raises(IntegrityError):
        db_session.add(AssignmentModel(employee_id=emp.id, process_id=proc.id, role="backup", priority=2))
        db_session.flush()
    db_session.rollback()

    # Foreign key constraint rejects unknown pod_id
    with pytest.raises(IntegrityError):
        db_session.add(EmployeeModel(employee_code="EMP-902", pod_id=999999, name="Bad FK"))
        db_session.flush()
    db_session.rollback()

    # Re-create base entities after rollback to test roster version lineage + unique keys
    shift = ShiftModel(name="General-2", starts_at=datetime(2027, 1, 1, 9, 0).time(), ends_at=datetime(2027, 1, 1, 18, 0).time())
    pod = PodModel(name="Pod-2")
    brand = BrandModel(name="Brand-2")
    db_session.add_all([shift, pod, brand])
    db_session.flush()
    emp = EmployeeModel(employee_code="EMP-903", pod_id=pod.id, name="Version User")
    proc = ProcessModel(brand_id=brand.id, shift_id=shift.id, type="CS", operating_weekdays="0,1,2,3,4,5,6", closed_on_holidays=False, load_units=50)
    db_session.add_all([emp, proc])
    db_session.flush()

    r1 = RosterModel(month=date(2027, 1, 1), version=1, status="published", solver_status="OPTIMAL", input_snapshot={})
    db_session.add(r1)
    db_session.flush()
    r2 = RosterModel(month=date(2027, 1, 1), version=2, parent_id=r1.id, status="draft", solver_status="PARTIAL_WITH_GAPS", input_snapshot={})
    db_session.add(r2)
    db_session.flush()
    assert r2.parent is not None and r2.parent.id == r1.id

    rd = RosterDayModel(roster_id=r2.id, employee_id=emp.id, on_date=date(2027, 1, 5), status="working", is_weekly_off=False, locked=False)
    db_session.add(rd)
    db_session.flush()
    db_session.add(DutyModel(roster_day_id=rd.id, process_id=proc.id, is_cover=False, locked=False))
    db_session.add(
        ViolationModel(
            roster_id=r2.id,
            process_id=proc.id,
            code="C1_COVERAGE_SHORTFALL",
            severity="BREACH",
            on_date=date(2027, 1, 5),
            details={"shortfall": 1},
            involves_lock=False,
            override_reason="Approved",
            override_by=1,
            override_at=datetime(2027, 1, 4, 12, 0, tzinfo=timezone.utc),
        )
    )
    db_session.flush()

    with pytest.raises(IntegrityError):
        db_session.add(DutyModel(roster_day_id=rd.id, process_id=proc.id, is_cover=True, locked=False))
        db_session.flush()
    db_session.rollback()


def test_seed_is_idempotent_and_safe_with_repeated_migrations(db_session) -> None:
    expected = build_sample_dataset(2027, 1, include_deliberate_conflicts=True).roster_input
    counts_first = seed_database(db_session)
    assert counts_first["pods"] == len(expected.pods)
    assert counts_first["employees"] == len(expected.employees)
    assert counts_first["brands"] == len(expected.brands)
    assert counts_first["processes"] == len(expected.processes)
    assert counts_first["shifts"] == len(expected.shifts)
    assert counts_first["holidays"] == len(expected.holidays)
    assert counts_first["leave_requests"] == len(expected.leave_requests)
    assert counts_first["compoff_credits"] == len(expected.compoff_credits)
    assert counts_first["weekoff_preferences"] == len(expected.preferences)
    assert counts_first["rosters"] == 1
    assert counts_first["roster_days"] == len(expected.prior_days)

    counts_second = seed_database(db_session)
    assert counts_second == counts_first

    # Re-running alembic upgrade head preserves all seeded data intact
    command.upgrade(_alembic_config(), "head")
    db_session.expire_all()
    emp_count = len(db_session.scalars(select(EmployeeModel.id)).all())
    assert emp_count == len(expected.employees)


def test_db_loaded_january_2027_solve_matches_in_memory_sample_data(db_session) -> None:
    seed_database(db_session)

    mem_input = build_sample_dataset(2027, 1, include_deliberate_conflicts=True).roster_input
    db_input = load_roster_input_from_db(db_session, 2027, 1)

    opts = SolveOptions(time_limit_seconds=20.0, num_search_workers=4, random_seed=42)
    mem_res = solve_roster(mem_input, opts)
    db_res = solve_roster(db_input, opts)

    assert mem_res.roster_plan is not None and mem_res.validation_result is not None
    assert db_res.roster_plan is not None and db_res.validation_result is not None

    # 1. Same total shortfall
    assert db_res.total_shortfall == mem_res.total_shortfall == 2
    assert db_res.solver_status == mem_res.solver_status

    # 2. Same two coverage gaps
    mem_gaps = {(g.brand_name, g.process_type, g.on_date, g.shortfall) for g in mem_res.coverage_gaps}
    db_gaps = {(g.brand_name, g.process_type, g.on_date, g.shortfall) for g in db_res.coverage_gaps}
    assert db_gaps == mem_gaps
    assert len(db_gaps) == 2

    # 3. Same violation counts by severity and code
    mem_counts = Counter((v.severity, v.code) for v in mem_res.validation_result.violations)
    db_counts = Counter((v.severity, v.code) for v in db_res.validation_result.violations)
    assert db_counts == mem_counts

    # 4. Persisting the solved roster round-trips cleanly
    saved = save_roster_version(
        db_session,
        db_res.roster_plan,
        db_res.validation_result,
        version=1,
        status="draft",
        solver_status=db_res.solver_status.value,
        input_snapshot={"month": "2027-01"},
    )
    db_session.commit()
    assert saved.id is not None
    assert len(db_session.scalars(select(RosterDayModel.id).where(RosterDayModel.roster_id == saved.id)).all()) == 34 * 31
