"""Pure-Python domain models, enums, and configuration for M1."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, time
from enum import Enum


def _validate_weekday(weekday: int, field_name: str = "weekday") -> None:
    """Validate weekday integer uses 0 = Monday .. 6 = Sunday."""
    if isinstance(weekday, bool) or not isinstance(weekday, int) or not (0 <= weekday <= 6):
        raise ValueError(f"{field_name} must be an integer in 0..6 (0=Monday..6=Sunday), got {weekday!r}")


def _validate_date_range(start: date | None, end: date | None, start_name: str, end_name: str) -> None:
    """Validate inclusive date ranges when both bounds are provided."""
    if start is not None and end is not None and start > end:
        raise ValueError(f"{start_name} ({start}) cannot be after {end_name} ({end})")


def _validate_non_negative_int(value: int, field_name: str) -> None:
    """Validate integer field is non-negative and not a bool."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{field_name} must be a non-negative integer, got {value!r}")


class RosterStatus(str, Enum):
    """Lifecycle status of a monthly roster version."""

    DRAFT = "draft"
    PUBLISHED = "published"
    STALE = "stale"
    SUPERSEDED = "superseded"


class SolverStatus(str, Enum):
    """Execution outcome reported by the solver."""

    OPTIMAL = "OPTIMAL"
    FEASIBLE = "FEASIBLE"
    PARTIAL_WITH_GAPS = "PARTIAL_WITH_GAPS"
    INFEASIBLE = "INFEASIBLE"
    UNKNOWN = "UNKNOWN"
    MANUAL = "MANUAL"


class RosterDayStatus(str, Enum):
    """Primary daily status of an employee in a roster."""

    WORKING = "working"
    WEEKLY_OFF = "weekly_off"
    HOLIDAY = "holiday"
    LEAVE = "leave"
    COMP_OFF = "comp_off"
    INACTIVE = "inactive"


class AssignmentRole(str, Enum):
    """Role of an employee assigned to a process."""

    PRIMARY = "primary"
    BACKUP = "backup"


class LeaveType(str, Enum):
    """Category of employee leave request."""

    PLANNED = "planned"
    UNPLANNED = "unplanned"
    COMP_OFF = "comp_off"


class LeaveStatus(str, Enum):
    """Approval state of a leave request."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class CompOffStatus(str, Enum):
    """Manager-approval status for an earned comp-off credit."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class ViolationSeverity(str, Enum):
    """Publish-gating severity tier for roster violations."""

    HARD = "HARD"
    BREACH = "BREACH"
    PREFERENCE = "PREFERENCE"


class ViolationCode(str, Enum):
    """Canonical validation and pre-check violation codes."""

    H1_WORK_ON_LEAVE = "H1_WORK_ON_LEAVE"
    H2_INELIGIBLE_OR_INACTIVE = "H2_INELIGIBLE_OR_INACTIVE"
    H3_SHIFT_CONFLICT = "H3_SHIFT_CONFLICT"
    H4_LOCK_BROKEN = "H4_LOCK_BROKEN"
    INVALID_DAY_STATE = "INVALID_DAY_STATE"
    INVALID_COMPOFF_USAGE = "INVALID_COMPOFF_USAGE"
    STRUCTURAL_INFEASIBLE = "STRUCTURAL_INFEASIBLE"
    C1_COVERAGE_SHORTFALL = "C1_COVERAGE_SHORTFALL"
    C2_WEEKLY_OFF_SHORTFALL = "C2_WEEKLY_OFF_SHORTFALL"
    C3_MAX_CONSECUTIVE_DAYS = "C3_MAX_CONSECUTIVE_DAYS"
    C4_CAPACITY_EXCEEDED = "C4_CAPACITY_EXCEEDED"
    S1_PREFERRED_OFF_UNMET = "S1_PREFERRED_OFF_UNMET"
    S2_BACKUP_USED_WITH_AVAILABLE_PRIMARY = "S2_BACKUP_USED_WITH_AVAILABLE_PRIMARY"
    S3_UNSTABLE_WEEKOFF_PATTERN = "S3_UNSTABLE_WEEKOFF_PATTERN"
    S4_UNFAIR_DISTRIBUTION = "S4_UNFAIR_DISTRIBUTION"
    S5_PUBLISHED_PLAN_CHANGED = "S5_PUBLISHED_PLAN_CHANGED"


@dataclass(frozen=True)
class DomainConfig:
    """Configurable domain defaults for scheduling and validation."""

    default_daily_capacity: int = 100
    default_weekly_offs: int = 1
    default_max_consecutive_days: int = 6
    compoff_expiry_days: int = 60
    min_shift_rest_minutes: int = 480
    week_start_weekday: int = 0
    allow_same_shift_multi_process: bool = True

    def __post_init__(self) -> None:
        _validate_non_negative_int(self.default_daily_capacity, "default_daily_capacity")
        _validate_non_negative_int(self.default_weekly_offs, "default_weekly_offs")
        _validate_non_negative_int(self.default_max_consecutive_days, "default_max_consecutive_days")
        if self.default_max_consecutive_days < 1:
            raise ValueError("default_max_consecutive_days must be at least 1")
        _validate_non_negative_int(self.compoff_expiry_days, "compoff_expiry_days")
        _validate_non_negative_int(self.min_shift_rest_minutes, "min_shift_rest_minutes")
        _validate_weekday(self.week_start_weekday, "week_start_weekday")


@dataclass(frozen=True)
class Shift:
    """Scheduled shift window for processes."""

    id: int
    name: str
    starts_at: time
    ends_at: time
    active: bool = True


@dataclass(frozen=True)
class Pod:
    """Operational team grouping employees under a pod lead."""

    id: int
    name: str
    lead_employee_id: int | None = None
    active: bool = True


@dataclass(frozen=True)
class Employee:
    """Employee with integer daily capacity, rest limits, and employment dates."""

    id: int
    pod_id: int
    name: str
    daily_capacity: int = 100
    weekly_offs: int = 1
    max_consecutive_days: int = 6
    joined_on: date | None = None
    left_on: date | None = None
    active: bool = True

    def __post_init__(self) -> None:
        _validate_non_negative_int(self.daily_capacity, "daily_capacity")
        _validate_non_negative_int(self.weekly_offs, "weekly_offs")
        _validate_non_negative_int(self.max_consecutive_days, "max_consecutive_days")
        if self.max_consecutive_days < 1:
            raise ValueError("max_consecutive_days must be at least 1")
        _validate_date_range(self.joined_on, self.left_on, "joined_on", "left_on")


@dataclass(frozen=True)
class Brand:
    """Client brand owning operational processes."""

    id: int
    name: str
    active: bool = True


@dataclass(frozen=True)
class Process:
    """Brand process (CS, ACC, NDR, etc.) with operating calendar and integer load."""

    id: int
    brand_id: int
    shift_id: int
    type: str
    operating_weekdays: frozenset[int]
    closed_on_holidays: bool
    load_units: int
    active: bool = True

    def __post_init__(self) -> None:
        _validate_non_negative_int(self.load_units, "load_units")
        for wd in self.operating_weekdays:
            _validate_weekday(wd, "operating_weekdays entry")


@dataclass(frozen=True)
class CoverageRule:
    """Minimum staff rule for a process (default, weekday override, or date override)."""

    id: int
    process_id: int
    min_staff: int
    weekday: int | None = None
    on_date: date | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    active: bool = True

    def __post_init__(self) -> None:
        _validate_non_negative_int(self.min_staff, "min_staff")
        if self.weekday is not None and self.on_date is not None:
            raise ValueError("CoverageRule cannot specify both weekday and on_date")
        if self.weekday is not None:
            _validate_weekday(self.weekday, "weekday")
        _validate_date_range(self.effective_from, self.effective_to, "effective_from", "effective_to")


@dataclass(frozen=True)
class Assignment:
    """Date-bounded employee eligibility for a process as primary or backup."""

    id: int
    employee_id: int
    process_id: int
    role: AssignmentRole
    priority: int = 1
    effective_from: date | None = None
    effective_to: date | None = None
    active: bool = True

    def __post_init__(self) -> None:
        _validate_date_range(self.effective_from, self.effective_to, "effective_from", "effective_to")


@dataclass(frozen=True)
class Holiday:
    """Company-wide public holiday date."""

    id: int
    on_date: date
    name: str


@dataclass(frozen=True)
class LeaveRequest:
    """Employee leave request covering an inclusive date range."""

    id: int
    employee_id: int
    starts_on: date
    ends_on: date
    type: LeaveType
    status: LeaveStatus
    compoff_credit_ids: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        _validate_date_range(self.starts_on, self.ends_on, "starts_on", "ends_on")


@dataclass(frozen=True)
class CompOffCredit:
    """Manager-approved compensatory-off credit earned on a working off/holiday."""

    id: int
    employee_id: int
    earned_on: date
    expires_on: date
    status: CompOffStatus = CompOffStatus.APPROVED
    approved_by: int | None = None
    used_leave_id: int | None = None

    def __post_init__(self) -> None:
        _validate_date_range(self.earned_on, self.expires_on, "earned_on", "expires_on")


@dataclass(frozen=True)
class WeekOffPreference:
    """Soft preference for an employee's weekly-off weekday."""

    id: int
    employee_id: int
    weekday: int
    weight: int = 1

    def __post_init__(self) -> None:
        _validate_weekday(self.weekday, "weekday")
        _validate_non_negative_int(self.weight, "weight")


@dataclass(frozen=True)
class Duty:
    """Process assignment inside an employee's daily roster entry."""

    process_id: int
    is_cover: bool = False
    locked: bool = False


@dataclass(frozen=True)
class RosterDay:
    """Single employee-date roster entry with independent weekly-off flag."""

    employee_id: int
    on_date: date
    status: RosterDayStatus
    duties: tuple[Duty, ...] = ()
    is_weekly_off: bool = False
    locked: bool = False


@dataclass(frozen=True)
class CalendarWeek:
    """Monday-Sunday calendar week partitioned into carry-in and in-month dates."""

    week_start: date
    week_end: date
    dates: tuple[date, ...]
    in_month_dates: tuple[date, ...]
    carry_in_dates: tuple[date, ...]


@dataclass(frozen=True)
class MonthWeeks:
    """Classification of Monday-Sunday weeks touching a roster month."""

    evaluable_weeks: tuple[CalendarWeek, ...]
    deferred_weeks: tuple[CalendarWeek, ...]


@dataclass(frozen=True)
class BackupCheckResult:
    """Outcome of checking 7-weekday process backup / primary coverage sufficiency."""

    process_id: int
    is_seven_day: bool
    satisfied: bool
    reason: str
    on_date: date | None = None
    primary_ids: tuple[int, ...] = ()
    backup_ids: tuple[int, ...] = ()


@dataclass(frozen=True)
class RosterInput:
    """Complete immutable snapshot required to check, validate, or solve a month."""

    month_start: date
    month_end: date
    pods: tuple[Pod, ...]
    employees: tuple[Employee, ...]
    brands: tuple[Brand, ...]
    processes: tuple[Process, ...]
    shifts: tuple[Shift, ...]
    coverage_rules: tuple[CoverageRule, ...]
    assignments: tuple[Assignment, ...]
    holidays: tuple[Holiday, ...] = ()
    leave_requests: tuple[LeaveRequest, ...] = ()
    compoff_credits: tuple[CompOffCredit, ...] = ()
    preferences: tuple[WeekOffPreference, ...] = ()
    prior_days: dict[tuple[int, date], RosterDay] = field(default_factory=dict)
    config: DomainConfig = field(default_factory=DomainConfig)

    def __post_init__(self) -> None:
        _validate_date_range(self.month_start, self.month_end, "month_start", "month_end")


@dataclass(frozen=True)
class RosterPlan:
    """Candidate or published monthly roster plus prior-month carry-in days."""

    month_start: date
    month_end: date
    days: dict[tuple[int, date], RosterDay]
    prior_days: dict[tuple[int, date], RosterDay] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _validate_date_range(self.month_start, self.month_end, "month_start", "month_end")
