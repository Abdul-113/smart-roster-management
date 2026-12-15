"""Deterministic, reusable sample dataset builder (34 employees, 4 pods, 25 brands).

Shared by M3 solver tests and M4 database seeding so sample data is defined in one place.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time, timedelta

from roster_core.models import (
    Assignment,
    AssignmentRole,
    Brand,
    CompOffCredit,
    CompOffStatus,
    CoverageRule,
    DomainConfig,
    Duty,
    Employee,
    Holiday,
    LeaveRequest,
    LeaveStatus,
    LeaveType,
    Pod,
    Process,
    RosterDay,
    RosterDayStatus,
    RosterInput,
    Shift,
    WeekOffPreference,
)
from roster_core.rules import compute_compoff_expiry, month_bounds

ALL_WEEKDAYS = frozenset(range(7))
MON_TO_SAT = frozenset(range(6))
MON_TO_FRI = frozenset(range(5))


@dataclass(frozen=True)
class PlantedConflict:
    """Metadata describing a deliberately planted coverage gap in the sample dataset."""

    brand_name: str
    process_id: int
    process_type: str
    on_date: date
    expected_shortfall: int
    reason: str


@dataclass(frozen=True)
class SampleDataset:
    """Bundle of RosterInput plus metadata describing deliberately planted conflicts."""

    roster_input: RosterInput
    planted_conflicts: tuple[PlantedConflict, ...]


def build_sample_dataset(
    year: int = 2027,
    month: int = 1,
    *,
    include_deliberate_conflicts: bool = True,
) -> SampleDataset:
    """Build a deterministic 34-employee, 4-pod, 25-brand dataset for the given month."""
    month_start, month_end = month_bounds(year, month)
    if (year, month) != (2027, 1):
        # Keep deterministic conflict/holiday dates anchored to the requested month if reused.
        holiday_date = month_start + timedelta(days=25)
        conflict_1_date = month_start + timedelta(days=18)
        conflict_2_date = month_start + timedelta(days=21)
        normal_leave_date = month_start + timedelta(days=12)
        compoff_leave_start = month_start + timedelta(days=13)
        compoff_leave_end = month_start + timedelta(days=14)
    else:
        holiday_date = date(2027, 1, 26)
        conflict_1_date = date(2027, 1, 19)
        conflict_2_date = date(2027, 1, 22)
        normal_leave_date = date(2027, 1, 13)
        compoff_leave_start = date(2027, 1, 14)
        compoff_leave_end = date(2027, 1, 15)

    shifts = (
        Shift(id=1, name="General Shift", starts_at=time(9, 0), ends_at=time(18, 0)),
    )

    pods = (
        Pod(id=1, name="Pod Alpha", lead_employee_id=1),
        Pod(id=2, name="Pod Beta", lead_employee_id=10),
        Pod(id=3, name="Pod Gamma", lead_employee_id=19),
        Pod(id=4, name="Pod Delta", lead_employee_id=27),
    )

    # 34 employees across 4 pods:
    # - Employees 1..20: dedicated primaries for single-primary Brands 1..20
    # - Employees 21..28: primaries on multi-resource Brands 21..25 (plus multi-brand emp 27)
    # - Employees 29..34: floaters / primary-backup specialists (spare capacity for cover)
    emp_pod_map = {
        **{i: 1 for i in range(1, 6)},
        **{i: 2 for i in range(6, 11)},
        **{i: 3 for i in range(11, 16)},
        **{i: 4 for i in range(16, 21)},
        21: 1,
        22: 1,
        23: 2,
        24: 2,
        25: 2,
        26: 3,
        27: 4,
        28: 4,
        29: 1,
        30: 2,
        31: 3,
        32: 4,
        33: 3,
        34: 4,
    }
    emp_names = {
        1: "Aarav Sharma",
        2: "Bhavna Nair",
        3: "Chirag Patel",
        4: "Divya Iyer",
        5: "Eshan Verma",
        6: "Farah Khan",
        7: "Gaurav Mehta",
        8: "Hina Desai",
        9: "Ishaan Gupta",
        10: "Jaya Reddy",
        11: "Kabir Malhotra",
        12: "Lavanya Rao",
        13: "Manav Joshi",
        14: "Neha Kulkarni",
        15: "Omkar Singh",
        16: "Priya Menon",
        17: "Qasim Ali",
        18: "Riya Kapoor",
        19: "Sahil Bansal",
        20: "Tanvi Sinha",
        21: "Uday Chatterjee",
        22: "Varsha Pillai",
        23: "Wasim Sheikh",
        24: "Xena Dsouza",
        25: "Yash Tiwari",
        26: "Zoya Mirza",
        27: "Ananya Roy",
        28: "Bharat Kumar",
        29: "Chetan Das",
        30: "Deepa Saxena",
        31: "Ekta Bhatia",
        32: "Faisal Qureshi",
        33: "Geeta Nambiar",
        34: "Harsh Vardhan",
    }
    employees = tuple(
        Employee(
            id=eid,
            pod_id=emp_pod_map[eid],
            name=emp_names[eid],
            daily_capacity=100,
            weekly_offs=1,
            max_consecutive_days=6,
        )
        for eid in range(1, 35)
    )

    brand_names = (
        "Velora Skin",
        "Kaya Botanics",
        "Noor Apparel",
        "Veda Brews",
        "Zest Nutrition",
        "Aura Living",
        "Solis Footwear",
        "Mera Organics",
        "Tara Home",
        "Loom Craft",
        "Pebble Kids",
        "Drift Eyewear",
        "Kora Jewels",
        "Hearth Pantry",
        "Saffron Trails",
        "Nova Gear",
        "Dune Carry",
        "Blush Studio",
        "Cedar Roast",
        "Iris Bath",
        "Onyx Athletics",
        "Pulse Audio",
        "Amber Threads",
        "Peak Supplements",
        "Riverstone Care",
    )
    brands = tuple(Brand(id=idx, name=name) for idx, name in enumerate(brand_names, start=1))

    processes: list[Process] = []
    coverage_rules: list[CoverageRule] = []
    assignments: list[Assignment] = []

    proc_id = 1
    rule_id = 1
    assign_id = 1

    # Floaters per pod (used as primary-specific backups for single-primary brands)
    pod_floaters = {1: 29, 2: 30, 3: 31, 4: 32}
    secondary_floaters = {1: 33, 2: 34, 3: 33, 4: 34}

    # Brands 1..20 (80%): single-primary brands, 50 total load units each
    for brand_idx in range(1, 21):
        primary_emp_id = brand_idx
        pod_id = emp_pod_map[primary_emp_id]
        # Alternate backups across pod floaters and cross-pod floaters
        backup_main = pod_floaters[pod_id]
        backup_alt = secondary_floaters[pod_id]

        if brand_idx <= 8:
            # 7-day open on holidays (single process CS, load=50)
            processes.append(
                Process(
                    id=proc_id,
                    brand_id=brand_idx,
                    shift_id=1,
                    type="CS",
                    operating_weekdays=ALL_WEEKDAYS,
                    closed_on_holidays=False,
                    load_units=50,
                )
            )
            coverage_rules.append(CoverageRule(id=rule_id, process_id=proc_id, min_staff=1))
            assignments.append(
                Assignment(id=assign_id, employee_id=primary_emp_id, process_id=proc_id, role=AssignmentRole.PRIMARY)
            )
            assign_id += 1
            # Brand 1 intentionally has ONLY backup_main (Emp 29) so conflict 1 can make both unavailable.
            assignments.append(
                Assignment(id=assign_id, employee_id=backup_main, process_id=proc_id, role=AssignmentRole.BACKUP, priority=1)
            )
            assign_id += 1
            if brand_idx not in (1, 2):
                assignments.append(
                    Assignment(id=assign_id, employee_id=backup_alt, process_id=proc_id, role=AssignmentRole.BACKUP, priority=2)
                )
                assign_id += 1
            proc_id += 1
            rule_id += 1
        elif brand_idx <= 14:
            # 7-day closed on holidays (split into CS=30 and NDR=20, same single primary)
            for p_type, load in (("CS", 30), ("NDR", 20)):
                processes.append(
                    Process(
                        id=proc_id,
                        brand_id=brand_idx,
                        shift_id=1,
                        type=p_type,
                        operating_weekdays=ALL_WEEKDAYS,
                        closed_on_holidays=True,
                        load_units=load,
                    )
                )
                coverage_rules.append(CoverageRule(id=rule_id, process_id=proc_id, min_staff=1))
                assignments.append(
                    Assignment(id=assign_id, employee_id=primary_emp_id, process_id=proc_id, role=AssignmentRole.PRIMARY)
                )
                assign_id += 1
                assignments.append(
                    Assignment(id=assign_id, employee_id=backup_main, process_id=proc_id, role=AssignmentRole.BACKUP, priority=1)
                )
                assign_id += 1
                assignments.append(
                    Assignment(id=assign_id, employee_id=backup_alt, process_id=proc_id, role=AssignmentRole.BACKUP, priority=2)
                )
                assign_id += 1
                proc_id += 1
                rule_id += 1
        elif brand_idx <= 18:
            # Mon-Sat closed on holidays (split CS=30, ACC=20)
            for p_type, load in (("CS", 30), ("ACC", 20)):
                processes.append(
                    Process(
                        id=proc_id,
                        brand_id=brand_idx,
                        shift_id=1,
                        type=p_type,
                        operating_weekdays=MON_TO_SAT,
                        closed_on_holidays=True,
                        load_units=load,
                    )
                )
                coverage_rules.append(CoverageRule(id=rule_id, process_id=proc_id, min_staff=1))
                assignments.append(
                    Assignment(id=assign_id, employee_id=primary_emp_id, process_id=proc_id, role=AssignmentRole.PRIMARY)
                )
                assign_id += 1
                assignments.append(
                    Assignment(id=assign_id, employee_id=backup_main, process_id=proc_id, role=AssignmentRole.BACKUP, priority=1)
                )
                assign_id += 1
                proc_id += 1
                rule_id += 1
        else:
            # Brands 19..20: Mon-Fri closed on holidays (CS=50)
            processes.append(
                Process(
                    id=proc_id,
                    brand_id=brand_idx,
                    shift_id=1,
                    type="CS",
                    operating_weekdays=MON_TO_FRI,
                    closed_on_holidays=True,
                    load_units=50,
                )
            )
            coverage_rules.append(CoverageRule(id=rule_id, process_id=proc_id, min_staff=1))
            assignments.append(
                Assignment(id=assign_id, employee_id=primary_emp_id, process_id=proc_id, role=AssignmentRole.PRIMARY)
            )
            assign_id += 1
            assignments.append(
                Assignment(id=assign_id, employee_id=backup_alt, process_id=proc_id, role=AssignmentRole.BACKUP, priority=1)
            )
            assign_id += 1
            proc_id += 1
            rule_id += 1

    # Helper to append process + default rule + assignments cleanly
    def add_multi_process(
        brand_id: int,
        p_type: str,
        weekdays: frozenset[int],
        closed_on_holidays: bool,
        load_units: int,
        min_staff: int,
        primary_ids: tuple[int, ...],
        backup_ids: tuple[int, ...] = (),
    ) -> int:
        nonlocal proc_id, rule_id, assign_id
        pid = proc_id
        processes.append(
            Process(
                id=pid,
                brand_id=brand_id,
                shift_id=1,
                type=p_type,
                operating_weekdays=weekdays,
                closed_on_holidays=closed_on_holidays,
                load_units=load_units,
            )
        )
        coverage_rules.append(CoverageRule(id=rule_id, process_id=pid, min_staff=min_staff))
        for p_idx, eid in enumerate(primary_ids, start=1):
            assignments.append(
                Assignment(id=assign_id, employee_id=eid, process_id=pid, role=AssignmentRole.PRIMARY, priority=p_idx)
            )
            assign_id += 1
        for b_idx, eid in enumerate(backup_ids, start=1):
            assignments.append(
                Assignment(id=assign_id, employee_id=eid, process_id=pid, role=AssignmentRole.BACKUP, priority=b_idx)
            )
            assign_id += 1
        proc_id += 1
        rule_id += 1
        return pid

    # Brand 21 (2 employees: Emp 21 & Emp 22, split processes with cross-backups)
    add_multi_process(21, "CS", ALL_WEEKDAYS, False, 50, 1, (21,), (22, 33))
    add_multi_process(21, "ACC", MON_TO_SAT, True, 40, 1, (22,), (21, 33))

    # Brand 22 (3 employees: Emp 23, 24, 25, split CS/ACC/NDR)
    add_multi_process(22, "CS", MON_TO_SAT, True, 40, 1, (23,), (24,))
    add_multi_process(22, "ACC", MON_TO_FRI, True, 30, 1, (24,), (25,))
    add_multi_process(22, "NDR", MON_TO_SAT, True, 30, 1, (25,), (23,))

    # Brand 23 (2 employees: Emp 26 & 27, shared 7-day CS with NO separate backup!)
    add_multi_process(23, "CS", ALL_WEEKDAYS, False, 50, 1, (26, 27), ())
    # Multi-brand allocation: Emp 27 also handles Retention on Brand 23 (25 units)
    add_multi_process(23, "Retention", MON_TO_FRI, True, 25, 1, (27,), (26,))

    # Brand 24 (3 employees: Emp 27, 28, 34; shared CS needing min_staff=2 on Mon-Sat)
    add_multi_process(24, "CS", MON_TO_SAT, True, 30, 2, (27, 28, 34), (32,))
    add_multi_process(24, "NDR", MON_TO_FRI, True, 30, 1, (28,), (34,))

    # Brand 25 (3 employees: Emp 31, 32, 33; shared 7-day CS + Mon-Fri ACC)
    add_multi_process(25, "CS", ALL_WEEKDAYS, False, 30, 1, (31, 32), ())
    add_multi_process(25, "ACC", MON_TO_FRI, True, 20, 1, (33,), (32,))

    if (year, month) == (2027, 1):
        holidays = (
            Holiday(id=1, on_date=date(2027, 1, 1), name="New Year's Day"),
            Holiday(id=2, on_date=date(2027, 1, 15), name="Pongal / Makar Sankranti"),
            Holiday(id=3, on_date=holiday_date, name="Republic Day"),
        )
    else:
        holidays = (Holiday(id=1, on_date=holiday_date, name="Republic Day"),)

    # Normal leaves + comp-off credits (all cleanly coverable)
    compoff_earned = month_start - timedelta(days=20)
    compoff_credits = (
        CompOffCredit(
            id=1,
            employee_id=5,
            earned_on=compoff_earned,
            expires_on=compute_compoff_expiry(compoff_earned, 60),
            status=CompOffStatus.APPROVED,
            approved_by=1,
            used_leave_id=2,
        ),
        CompOffCredit(
            id=2,
            employee_id=5,
            earned_on=compoff_earned + timedelta(days=1),
            expires_on=compute_compoff_expiry(compoff_earned + timedelta(days=1), 60),
            status=CompOffStatus.APPROVED,
            approved_by=1,
            used_leave_id=2,
        ),
    )
    leaves: list[LeaveRequest] = [
        LeaveRequest(
            id=1,
            employee_id=3,
            starts_on=normal_leave_date,
            ends_on=normal_leave_date,
            type=LeaveType.PLANNED,
            status=LeaveStatus.APPROVED,
        ),
        LeaveRequest(
            id=2,
            employee_id=5,
            starts_on=compoff_leave_start,
            ends_on=compoff_leave_end,
            type=LeaveType.COMP_OFF,
            status=LeaveStatus.APPROVED,
            compoff_credit_ids=(1, 2),
        ),
    ]

    planted_conflicts: list[PlantedConflict] = []
    if include_deliberate_conflicts:
        # Conflict 1: Brand 1 (process 1) primary (Emp 1) and sole backup (Emp 29) both on leave.
        leaves.append(
            LeaveRequest(
                id=3,
                employee_id=1,
                starts_on=conflict_1_date,
                ends_on=conflict_1_date,
                type=LeaveType.UNPLANNED,
                status=LeaveStatus.APPROVED,
            )
        )
        leaves.append(
            LeaveRequest(
                id=4,
                employee_id=29,
                starts_on=conflict_1_date,
                ends_on=conflict_1_date,
                type=LeaveType.PLANNED,
                status=LeaveStatus.APPROVED,
            )
        )
        planted_conflicts.append(
            PlantedConflict(
                brand_name="Velora Skin",
                process_id=1,
                process_type="CS",
                on_date=conflict_1_date,
                expected_shortfall=1,
                reason="Sole primary (Emp 1) and only eligible backup (Emp 29) both on approved leave",
            )
        )

        # Conflict 2: Brand 2 (process 2) date override requires min_staff=3, only 2 eligible exist.
        coverage_rules.append(
            CoverageRule(
                id=rule_id,
                process_id=2,
                min_staff=3,
                on_date=conflict_2_date,
            )
        )
        rule_id += 1
        planted_conflicts.append(
            PlantedConflict(
                brand_name="Kaya Botanics",
                process_id=2,
                process_type="CS",
                on_date=conflict_2_date,
                expected_shortfall=1,
                reason="Date override requires 3 staff on Brand 2 CS, but only 2 eligible employees exist",
            )
        )

    # Weekly-off preferences (soft S1)
    preferences = tuple(
        WeekOffPreference(id=eid, employee_id=eid, weekday=(eid % 7), weight=1)
        for eid in range(1, 35)
    )

    # Prior days: 2026-12-26 .. 2026-12-31 (staggered offs so C2 & C3 carry smoothly into Jan)
    # Give every employee a weekly off in Dec 28..30 OR let them take Jan 1..3 off,
    # while keeping consecutive streaks <= 4 entering month_start.
    prior_days: dict[tuple[int, date], RosterDay] = {}
    first_proc_by_emp: dict[int, int] = {}
    for assignment in assignments:
        if assignment.role == AssignmentRole.PRIMARY and assignment.employee_id not in first_proc_by_emp:
            first_proc_by_emp[assignment.employee_id] = assignment.process_id
    for assignment in assignments:
        if assignment.employee_id not in first_proc_by_emp:
            first_proc_by_emp[assignment.employee_id] = assignment.process_id

    for eid in range(1, 35):
        # Give half the team Dec 28 (Mon) or Dec 29 (Tue) off, others work Dec 28..31 (4 days)
        # after taking Dec 27 (Sun) off -> max streak entering Jan 1 is 4 <= 6!
        off_dec_day = date(2026, 12, 27) if (eid % 2 == 0) else date(2026, 12, 28)
        if (year, month) != (2027, 1):
            off_dec_day = month_start - timedelta(days=4 if eid % 2 == 0 else 5)
        for offset in range(6, 0, -1):
            d = month_start - timedelta(days=offset)
            if d == off_dec_day:
                prior_days[(eid, d)] = RosterDay(
                    employee_id=eid,
                    on_date=d,
                    status=RosterDayStatus.WEEKLY_OFF,
                    is_weekly_off=True,
                )
            else:
                pid = first_proc_by_emp[eid]
                prior_days[(eid, d)] = RosterDay(
                    employee_id=eid,
                    on_date=d,
                    status=RosterDayStatus.WORKING,
                    duties=(Duty(process_id=pid),),
                )

    roster_input = RosterInput(
        month_start=month_start,
        month_end=month_end,
        pods=pods,
        employees=employees,
        brands=brands,
        processes=tuple(processes),
        shifts=shifts,
        coverage_rules=tuple(coverage_rules),
        assignments=tuple(assignments),
        holidays=holidays,
        leave_requests=tuple(leaves),
        compoff_credits=compoff_credits,
        preferences=preferences,
        prior_days=prior_days,
        config=DomainConfig(),
    )
    return SampleDataset(
        roster_input=roster_input,
        planted_conflicts=tuple(planted_conflicts),
    )
