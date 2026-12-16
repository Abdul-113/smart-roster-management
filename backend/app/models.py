"""Relational SQLAlchemy models matching docs/ARCHITECTURE.md."""

from __future__ import annotations

from datetime import date, datetime, time

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Time,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class PodModel(Base):
    __tablename__ = "pods"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    lead_employee_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("employees.id", name="fk_pods_lead_employee_id", use_alter=True, ondelete="SET NULL"),
        nullable=True,
    )
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    employees: Mapped[list[EmployeeModel]] = relationship(
        back_populates="pod",
        foreign_keys="EmployeeModel.pod_id",
    )
    lead_employee: Mapped[EmployeeModel | None] = relationship(
        foreign_keys=[lead_employee_id],
        post_update=True,
    )


class EmployeeModel(Base):
    __tablename__ = "employees"
    __table_args__ = (
        CheckConstraint("daily_capacity >= 0", name="ck_employees_daily_capacity"),
        CheckConstraint("weekly_offs >= 0", name="ck_employees_weekly_offs"),
        CheckConstraint("max_consecutive_days >= 1", name="ck_employees_max_consecutive"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    pod_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("pods.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    daily_capacity: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    weekly_offs: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    max_consecutive_days: Mapped[int] = mapped_column(Integer, nullable=False, default=6)
    joined_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    left_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    pod: Mapped[PodModel] = relationship(
        back_populates="employees",
        foreign_keys=[pod_id],
    )
    assignments: Mapped[list[AssignmentModel]] = relationship(back_populates="employee")
    leave_requests: Mapped[list[LeaveRequestModel]] = relationship(back_populates="employee")
    compoff_credits: Mapped[list[CompOffCreditModel]] = relationship(back_populates="employee")
    weekoff_preferences: Mapped[list[WeekOffPreferenceModel]] = relationship(
        back_populates="employee"
    )
    roster_days: Mapped[list[RosterDayModel]] = relationship(back_populates="employee")


class BrandModel(Base):
    __tablename__ = "brands"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    processes: Mapped[list[ProcessModel]] = relationship(back_populates="brand")


class ShiftModel(Base):
    __tablename__ = "shifts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    starts_at: Mapped[time] = mapped_column(Time, nullable=False)
    ends_at: Mapped[time] = mapped_column(Time, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    processes: Mapped[list[ProcessModel]] = relationship(back_populates="shift")


class ProcessModel(Base):
    __tablename__ = "processes"
    __table_args__ = (
        UniqueConstraint("brand_id", "type", name="uq_processes_brand_type"),
        CheckConstraint("load_units >= 0", name="ck_processes_load_units"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    brand_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("brands.id", ondelete="CASCADE"), nullable=False
    )
    shift_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("shifts.id", ondelete="RESTRICT"), nullable=False
    )
    type: Mapped[str] = mapped_column(String(80), nullable=False)
    operating_weekdays: Mapped[str] = mapped_column(String(32), nullable=False)
    closed_on_holidays: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    load_units: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    brand: Mapped[BrandModel] = relationship(back_populates="processes")
    shift: Mapped[ShiftModel] = relationship(back_populates="processes")
    coverage_rules: Mapped[list[CoverageRuleModel]] = relationship(back_populates="process")
    assignments: Mapped[list[AssignmentModel]] = relationship(back_populates="process")
    duties: Mapped[list[DutyModel]] = relationship(back_populates="process")


class CoverageRuleModel(Base):
    __tablename__ = "coverage_rules"
    __table_args__ = (
        UniqueConstraint(
            "process_id",
            "weekday",
            "on_date",
            "effective_from",
            name="uq_coverage_rules_natural",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint(
            "NOT (weekday IS NOT NULL AND on_date IS NOT NULL)",
            name="ck_coverage_rules_weekday_or_date",
        ),
        CheckConstraint(
            "weekday IS NULL OR (weekday >= 0 AND weekday <= 6)",
            name="ck_coverage_rules_weekday_range",
        ),
        CheckConstraint("min_staff >= 0", name="ck_coverage_rules_min_staff"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    process_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("processes.id", ondelete="CASCADE"), nullable=False
    )
    weekday: Mapped[int | None] = mapped_column(Integer, nullable=True)
    on_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    min_staff: Mapped[int] = mapped_column(Integer, nullable=False)
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    process: Mapped[ProcessModel] = relationship(back_populates="coverage_rules")


class AssignmentModel(Base):
    __tablename__ = "assignments"
    __table_args__ = (
        UniqueConstraint(
            "employee_id",
            "process_id",
            "effective_from",
            name="uq_assignments_emp_proc_eff",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint("role IN ('primary', 'backup')", name="ck_assignments_role"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("employees.id", ondelete="CASCADE"), nullable=False
    )
    process_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("processes.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    employee: Mapped[EmployeeModel] = relationship(back_populates="assignments")
    process: Mapped[ProcessModel] = relationship(back_populates="assignments")


class HolidayModel(Base):
    __tablename__ = "holidays"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    on_date: Mapped[date] = mapped_column(Date, unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)


class LeaveRequestModel(Base):
    __tablename__ = "leave_requests"
    __table_args__ = (
        UniqueConstraint(
            "employee_id",
            "starts_on",
            "ends_on",
            "type",
            name="uq_leave_requests_natural",
        ),
        CheckConstraint("starts_on <= ends_on", name="ck_leave_requests_dates"),
        CheckConstraint("type IN ('planned', 'unplanned', 'comp_off')", name="ck_leave_requests_type"),
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'cancelled')",
            name="ck_leave_requests_status",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("employees.id", ondelete="CASCADE"), nullable=False
    )
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[date] = mapped_column(Date, nullable=False)
    type: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    employee: Mapped[EmployeeModel] = relationship(back_populates="leave_requests")
    consumed_credits: Mapped[list[CompOffCreditModel]] = relationship(
        back_populates="used_leave",
    )


class CompOffCreditModel(Base):
    __tablename__ = "compoff_credits"
    __table_args__ = (
        UniqueConstraint("employee_id", "earned_on", name="uq_compoff_credits_emp_earned"),
        CheckConstraint("earned_on <= expires_on", name="ck_compoff_credits_dates"),
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')",
            name="ck_compoff_credits_status",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("employees.id", ondelete="CASCADE"), nullable=False
    )
    used_leave_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("leave_requests.id", ondelete="SET NULL"), nullable=True
    )
    approved_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="approved")
    earned_on: Mapped[date] = mapped_column(Date, nullable=False)
    expires_on: Mapped[date] = mapped_column(Date, nullable=False)

    employee: Mapped[EmployeeModel] = relationship(back_populates="compoff_credits")
    used_leave: Mapped[LeaveRequestModel | None] = relationship(back_populates="consumed_credits")


class WeekOffPreferenceModel(Base):
    __tablename__ = "weekoff_preferences"
    __table_args__ = (
        UniqueConstraint("employee_id", "weekday", name="uq_weekoff_preferences_emp_wd"),
        CheckConstraint("weekday >= 0 AND weekday <= 6", name="ck_weekoff_preferences_wd"),
        CheckConstraint("weight >= 0", name="ck_weekoff_preferences_weight"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("employees.id", ondelete="CASCADE"), nullable=False
    )
    weekday: Mapped[int] = mapped_column(Integer, nullable=False)
    weight: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    employee: Mapped[EmployeeModel] = relationship(back_populates="weekoff_preferences")


class RosterModel(Base):
    __tablename__ = "rosters"
    __table_args__ = (
        UniqueConstraint("month", "version", name="uq_rosters_month_version"),
        CheckConstraint(
            "status IN ('draft', 'published', 'stale', 'superseded')",
            name="ck_rosters_status",
        ),
        CheckConstraint(
            "solver_status IN ('OPTIMAL', 'FEASIBLE', 'PARTIAL_WITH_GAPS', 'INFEASIBLE', 'UNKNOWN', 'MANUAL')",
            name="ck_rosters_solver_status",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    month: Mapped[date] = mapped_column(Date, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("rosters.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    solver_status: Mapped[str] = mapped_column(String(30), nullable=False, default="MANUAL")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    input_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    parent: Mapped[RosterModel | None] = relationship(remote_side=[id])
    roster_days: Mapped[list[RosterDayModel]] = relationship(
        back_populates="roster", cascade="all, delete-orphan"
    )
    violations: Mapped[list[ViolationModel]] = relationship(
        back_populates="roster", cascade="all, delete-orphan"
    )
    violation_overrides: Mapped[list[ViolationOverrideModel]] = relationship(
        back_populates="roster", cascade="all, delete-orphan"
    )


class RosterDayModel(Base):
    __tablename__ = "roster_days"
    __table_args__ = (
        UniqueConstraint(
            "roster_id", "employee_id", "on_date", name="uq_roster_days_roster_emp_date"
        ),
        CheckConstraint(
            "status IN ('working', 'weekly_off', 'holiday', 'leave', 'comp_off', 'inactive')",
            name="ck_roster_days_status",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    roster_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("rosters.id", ondelete="CASCADE"), nullable=False
    )
    employee_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("employees.id", ondelete="CASCADE"), nullable=False
    )
    on_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    is_weekly_off: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    roster: Mapped[RosterModel] = relationship(back_populates="roster_days")
    employee: Mapped[EmployeeModel] = relationship(back_populates="roster_days")
    duties: Mapped[list[DutyModel]] = relationship(
        back_populates="roster_day", cascade="all, delete-orphan"
    )


class DutyModel(Base):
    __tablename__ = "duties"
    __table_args__ = (
        UniqueConstraint("roster_day_id", "process_id", name="uq_duties_day_proc"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    roster_day_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("roster_days.id", ondelete="CASCADE"), nullable=False
    )
    process_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("processes.id", ondelete="CASCADE"), nullable=False
    )
    is_cover: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    roster_day: Mapped[RosterDayModel] = relationship(back_populates="duties")
    process: Mapped[ProcessModel] = relationship(back_populates="duties")


class ViolationModel(Base):
    __tablename__ = "violations"
    __table_args__ = (
        CheckConstraint(
            "severity IN ('HARD', 'BREACH', 'PREFERENCE')",
            name="ck_violations_severity",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    roster_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("rosters.id", ondelete="CASCADE"), nullable=False
    )
    process_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("processes.id", ondelete="SET NULL"), nullable=True
    )
    code: Mapped[str] = mapped_column(String(60), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False)
    on_date: Mapped[date] = mapped_column(Date, nullable=False)
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    involves_lock: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    override_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    override_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    override_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    roster: Mapped[RosterModel] = relationship(back_populates="violations")
    process: Mapped[ProcessModel | None] = relationship()


class GenerationJobModel(Base):
    """Persistent async generation job tracking with atomic single-active lock."""

    __tablename__ = "generation_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED')",
            name="ck_generation_jobs_status",
        ),
        CheckConstraint(
            "stage IN ('generate', 'optimise', 'validate', 'completed', 'failed')",
            name="ck_generation_jobs_stage",
        ),
        CheckConstraint(
            "job_type IN ('generate', 'repair')",
            name="ck_generation_jobs_type",
        ),
        Index(
            "uq_generation_jobs_single_active",
            text("(1)"),
            unique=True,
            postgresql_where=text("status IN ('PENDING', 'RUNNING')"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    month: Mapped[date] = mapped_column(Date, nullable=False)
    job_type: Mapped[str] = mapped_column(String(20), nullable=False, default="generate")
    source_roster_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("rosters.id", ondelete="SET NULL"), nullable=True
    )
    leave_request_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("leave_requests.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="PENDING")
    stage: Mapped[str] = mapped_column(String(20), nullable=False, default="generate")
    workers: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    time_limit_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=10.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    elapsed_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    result_roster_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("rosters.id", ondelete="SET NULL"), nullable=True
    )
    solver_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    result_roster: Mapped[RosterModel | None] = relationship(foreign_keys=[result_roster_id])
    source_roster: Mapped[RosterModel | None] = relationship(foreign_keys=[source_roster_id])
    leave_request: Mapped[LeaveRequestModel | None] = relationship(foreign_keys=[leave_request_id])


class ViolationOverrideModel(Base):
    """Append-only manager override audit log keyed by (roster_id, violation_key)."""

    __tablename__ = "violation_overrides"
    __table_args__ = (
        Index("ix_violation_overrides_roster_key", "roster_id", "violation_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    roster_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("rosters.id", ondelete="CASCADE"), nullable=False
    )
    violation_key: Mapped[str] = mapped_column(String(255), nullable=False)
    code: Mapped[str] = mapped_column(String(60), nullable=False)
    on_date: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    override_by: Mapped[str] = mapped_column(String(120), nullable=False)
    override_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    roster: Mapped[RosterModel] = relationship(back_populates="violation_overrides")
