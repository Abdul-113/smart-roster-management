import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type {
  DailyCoverageSummary,
  EmployeeItem,
  ProcessItem,
  PrototypeDataset,
  RosterDayEntry,
  RosterVersionSummary,
} from "../../types/roster";
import {
  filterGapsForView,
  getBrandRosterScope,
  getPodProcessIds,
  getProcessEligibleEmployees,
  indexProcessCoverage,
  resolveProcessDayCoverage,
  summarizeEmployeeMonth,
} from "../../utils/rosterViewUtils";
import { RosterGridScreen } from "../RosterGridScreen";

afterEach(() => {
  cleanup();
});

function buildTestDataset(): PrototypeDataset {
  const pods = [
    { id: 1, name: "Pod Alpha", lead_employee_id: 1 },
    { id: 2, name: "Pod Beta", lead_employee_id: 3 },
  ];

  const employees: EmployeeItem[] = [
    {
      id: 1,
      pod_id: 1,
      pod_name: "Pod Alpha",
      name: "Asha Mehta",
      daily_capacity: 100,
      weekly_offs: 1,
      max_consecutive_days: 6,
    },
    {
      id: 2,
      pod_id: 1,
      pod_name: "Pod Alpha",
      name: "Ravi Verma",
      daily_capacity: 100,
      weekly_offs: 1,
      max_consecutive_days: 6,
    },
    {
      id: 3,
      pod_id: 2,
      pod_name: "Pod Beta",
      name: "Kavita Nair",
      daily_capacity: 100,
      weekly_offs: 1,
      max_consecutive_days: 6,
    },
  ];

  const brands = [
    { id: 10, name: "Acme Care" },
    { id: 20, name: "Zephyr Retail" },
  ];

  const processes: ProcessItem[] = [
    {
      id: 101,
      brand_id: 10,
      brand_name: "Acme Care",
      shift_id: 1,
      shift_name: "General",
      type: "CS",
      operating_weekdays: [0, 1, 2, 3, 4, 5, 6],
      closed_on_holidays: false,
      load_units: 60,
    },
    {
      id: 102,
      brand_id: 10,
      brand_name: "Acme Care",
      shift_id: 1,
      shift_name: "General",
      type: "ACC",
      operating_weekdays: [0, 2, 3, 4, 5],
      closed_on_holidays: true,
      load_units: 40,
    },
    {
      id: 201,
      brand_id: 20,
      brand_name: "Zephyr Retail",
      shift_id: 1,
      shift_name: "General",
      type: "NDR",
      operating_weekdays: [0, 1, 2, 3, 4, 5, 6],
      closed_on_holidays: false,
      load_units: 100,
    },
  ];

  const assignments = [
    {
      id: 1,
      employee_id: 1,
      process_id: 101,
      role: "primary" as const,
      priority: 1,
      effective_from: null,
      effective_to: null,
      active: true,
    },
    {
      id: 2,
      employee_id: 2,
      process_id: 101,
      role: "backup" as const,
      priority: 2,
      effective_from: null,
      effective_to: null,
      active: true,
    },
    {
      id: 3,
      employee_id: 2,
      process_id: 102,
      role: "primary" as const,
      priority: 1,
      effective_from: null,
      effective_to: null,
      active: true,
    },
    {
      id: 4,
      employee_id: 3,
      process_id: 201,
      role: "primary" as const,
      priority: 1,
      effective_from: null,
      effective_to: null,
      active: true,
    },
  ];

  // Week 18-24 Jan 2027 (7 days) inside January 2027
  const weekDates = [
    "2027-01-18",
    "2027-01-19",
    "2027-01-20",
    "2027-01-21",
    "2027-01-22",
    "2027-01-23",
    "2027-01-24",
  ];

  const days: RosterDayEntry[] = [];
  for (const iso of weekDates) {
    // Asha Mehta (id 1): leave on 2027-01-20, weekly off on 2027-01-24, comp off on 2027-01-22, otherwise working Acme CS
    if (iso === "2027-01-20") {
      days.push({
        employee_id: 1,
        on_date: iso,
        status: "leave",
        is_weekly_off: false,
        locked: false,
        load_units: 0,
        daily_capacity: 100,
        duties: [],
      });
    } else if (iso === "2027-01-22") {
      days.push({
        employee_id: 1,
        on_date: iso,
        status: "comp_off",
        is_weekly_off: false,
        locked: false,
        load_units: 0,
        daily_capacity: 100,
        duties: [],
      });
    } else if (iso === "2027-01-24") {
      days.push({
        employee_id: 1,
        on_date: iso,
        status: "weekly_off",
        is_weekly_off: true,
        locked: false,
        load_units: 0,
        daily_capacity: 100,
        duties: [],
      });
    } else {
      days.push({
        employee_id: 1,
        on_date: iso,
        status: "working",
        is_weekly_off: false,
        locked: false,
        load_units: 60,
        daily_capacity: 100,
        duties: [
          {
            process_id: 101,
            brand_id: 10,
            brand_name: "Acme Care",
            process_type: "CS",
            load_units: 60,
            is_cover: false,
            locked: false,
            role: "primary",
          },
        ],
      });
    }

    // Ravi Verma (id 2): holiday on 2027-01-21, leave on 2027-01-20 (causing Acme CS gap), otherwise working Acme ACC (+ cover CS when needed)
    if (iso === "2027-01-20") {
      days.push({
        employee_id: 2,
        on_date: iso,
        status: "leave",
        is_weekly_off: false,
        locked: false,
        load_units: 0,
        daily_capacity: 100,
        duties: [],
      });
    } else if (iso === "2027-01-21") {
      days.push({
        employee_id: 2,
        on_date: iso,
        status: "holiday",
        is_weekly_off: false,
        locked: false,
        load_units: 0,
        daily_capacity: 100,
        duties: [],
      });
    } else if (iso === "2027-01-24") {
      days.push({
        employee_id: 2,
        on_date: iso,
        status: "working",
        is_weekly_off: false,
        locked: false,
        load_units: 60,
        daily_capacity: 100,
        duties: [
          {
            process_id: 101,
            brand_id: 10,
            brand_name: "Acme Care",
            process_type: "CS",
            load_units: 60,
            is_cover: true,
            locked: false,
            role: "backup",
          },
        ],
      });
    } else {
      days.push({
        employee_id: 2,
        on_date: iso,
        status: "working",
        is_weekly_off: false,
        locked: false,
        load_units: iso === "2027-01-22" ? 100 : 40,
        daily_capacity: 100,
        duties:
          iso === "2027-01-22"
            ? [
                {
                  process_id: 102,
                  brand_id: 10,
                  brand_name: "Acme Care",
                  process_type: "ACC",
                  load_units: 40,
                  is_cover: false,
                  locked: false,
                  role: "primary",
                },
                {
                  process_id: 101,
                  brand_id: 10,
                  brand_name: "Acme Care",
                  process_type: "CS",
                  load_units: 60,
                  is_cover: true,
                  locked: false,
                  role: "backup",
                },
              ]
            : [
                {
                  process_id: 102,
                  brand_id: 10,
                  brand_name: "Acme Care",
                  process_type: "ACC",
                  load_units: 40,
                  is_cover: false,
                  locked: false,
                  role: "primary",
                },
              ],
      });
    }

    // Kavita Nair (id 3): weekly_off on 2027-01-23 (creating Zephyr NDR gap), working other days
    if (iso === "2027-01-23") {
      days.push({
        employee_id: 3,
        on_date: iso,
        status: "weekly_off",
        is_weekly_off: true,
        locked: false,
        load_units: 0,
        daily_capacity: 100,
        duties: [],
      });
    } else {
      days.push({
        employee_id: 3,
        on_date: iso,
        status: "working",
        is_weekly_off: false,
        locked: false,
        load_units: 100,
        daily_capacity: 100,
        duties: [
          {
            process_id: 201,
            brand_id: 20,
            brand_name: "Zephyr Retail",
            process_type: "NDR",
            load_units: 100,
            is_cover: false,
            locked: false,
            role: "primary",
          },
        ],
      });
    }
  }

  const gapAcme = {
    violation_key: "C1_COVERAGE_SHORTFALL|2027-01-20|101",
    brand_id: 10,
    brand_name: "Acme Care",
    process_id: 101,
    process_type: "CS",
    on_date: "2027-01-20",
    required: 1,
    eligible: 2,
    actual: 0,
    shortfall: 1,
    reason: "Both Asha Mehta and Ravi Verma are on approved leave.",
    replacement_candidates: [],
    cannot_cover_reasons: [
      {
        employee_id: 1,
        employee_name: "Asha Mehta",
        pod_name: "Pod Alpha",
        role: "primary" as const,
        reason: "Approved leave on 2027-01-20",
      },
      {
        employee_id: 2,
        employee_name: "Ravi Verma",
        pod_name: "Pod Alpha",
        role: "backup" as const,
        reason: "Approved leave on 2027-01-20",
      },
    ],
  };

  const gapZephyr = {
    violation_key: "C1_COVERAGE_SHORTFALL|2027-01-23|201",
    brand_id: 20,
    brand_name: "Zephyr Retail",
    process_id: 201,
    process_type: "NDR",
    on_date: "2027-01-23",
    required: 1,
    eligible: 1,
    actual: 0,
    shortfall: 1,
    reason: "Kavita Nair is scheduled for weekly off.",
    replacement_candidates: [],
    cannot_cover_reasons: [
      {
        employee_id: 3,
        employee_name: "Kavita Nair",
        pod_name: "Pod Beta",
        role: "primary" as const,
        reason: "Weekly off on 2027-01-23",
      },
    ],
  };

  const dailySummary: DailyCoverageSummary[] = weekDates.map((iso) => {
    const gapsForDay =
      iso === "2027-01-20"
        ? [gapAcme]
        : iso === "2027-01-23"
          ? [gapZephyr]
          : [];
    return {
      on_date: iso,
      holiday_name: iso === "2027-01-21" ? "Special Test Holiday" : null,
      required_process_count: iso === "2027-01-24" ? 2 : 3,
      covered_process_count:
        iso === "2027-01-24" ? 2 : gapsForDay.length > 0 ? 2 : 3,
      gap_count: gapsForDay.length,
      total_shortfall: gapsForDay.reduce((s, g) => s + g.shortfall, 0),
      working_employee_ids: days
        .filter((d) => d.on_date === iso && d.status === "working")
        .map((d) => d.employee_id),
      weekly_off_employee_ids: days
        .filter((d) => d.on_date === iso && d.status === "weekly_off")
        .map((d) => d.employee_id),
      holiday_employee_ids: days
        .filter((d) => d.on_date === iso && d.status === "holiday")
        .map((d) => d.employee_id),
      leave_employee_ids: days
        .filter((d) => d.on_date === iso && d.status === "leave")
        .map((d) => d.employee_id),
      comp_off_employee_ids: days
        .filter((d) => d.on_date === iso && d.status === "comp_off")
        .map((d) => d.employee_id),
      gaps: gapsForDay,
    };
  });

  const processCoverage = [
    ...weekDates.map((iso) => ({
      process_id: 101,
      brand_id: 10,
      on_date: iso,
      is_required: true,
      closed_reason: null,
      required: 1,
      actual: iso === "2027-01-20" ? 0 : 1,
      shortfall: iso === "2027-01-20" ? 1 : 0,
      eligible_employee_ids: [1, 2],
      assigned_employee_ids:
        iso === "2027-01-20"
          ? []
          : iso === "2027-01-22" || iso === "2027-01-24"
            ? [2]
            : [1],
      unavailable_employees:
        iso === "2027-01-20"
          ? [
              {
                employee_id: 1,
                employee_name: "Asha Mehta",
                role: "primary" as const,
                reason: "On leave",
              },
              {
                employee_id: 2,
                employee_name: "Ravi Verma",
                role: "backup" as const,
                reason: "On leave",
              },
            ]
          : iso === "2027-01-22"
            ? [
                {
                  employee_id: 1,
                  employee_name: "Asha Mehta",
                  role: "primary" as const,
                  reason: "On comp off",
                },
              ]
            : [],
    })),
    ...weekDates.map((iso) => ({
      process_id: 102,
      brand_id: 10,
      on_date: iso,
      is_required:
        iso !== "2027-01-24" && iso !== "2027-01-21" && iso !== "2027-01-20",
      closed_reason:
        iso === "2027-01-24"
          ? "Sunday off"
          : iso === "2027-01-21"
            ? "Holiday closed"
            : iso === "2027-01-20"
              ? "Non-operating day"
              : null,
      required:
        iso !== "2027-01-24" && iso !== "2027-01-21" && iso !== "2027-01-20"
          ? 1
          : 0,
      actual:
        iso !== "2027-01-24" && iso !== "2027-01-21" && iso !== "2027-01-20"
          ? 1
          : 0,
      shortfall: 0,
      eligible_employee_ids: [2],
      assigned_employee_ids:
        iso !== "2027-01-24" && iso !== "2027-01-21" && iso !== "2027-01-20"
          ? [2]
          : [],
      unavailable_employees:
        iso === "2027-01-20"
          ? [
              {
                employee_id: 2,
                employee_name: "Ravi Verma",
                role: "primary" as const,
                reason: "On leave",
              },
            ]
          : [],
    })),
    ...weekDates.map((iso) => ({
      process_id: 201,
      brand_id: 20,
      on_date: iso,
      is_required: true,
      closed_reason: null,
      required: 1,
      actual: iso === "2027-01-23" ? 0 : 1,
      shortfall: iso === "2027-01-23" ? 1 : 0,
      eligible_employee_ids: [3],
      assigned_employee_ids: iso === "2027-01-23" ? [] : [3],
      unavailable_employees:
        iso === "2027-01-23"
          ? [
              {
                employee_id: 3,
                employee_name: "Kavita Nair",
                role: "primary" as const,
                reason: "Scheduled weekly off",
              },
            ]
          : [],
    })),
  ];

  const solvedPayload = {
    cp_sat_status: "OPTIMAL",
    solver_status: "PARTIAL_WITH_GAPS" as const,
    elapsed_seconds: 0.4,
    total_shortfall: 2,
    has_usable_solution: true,
    can_publish: false,
    violation_counts_by_severity: { BREACH: 2 },
    violation_counts_by_code: { C1_COVERAGE_SHORTFALL: 2 },
    pending_checks: [],
    days,
    daily_summary: dailySummary,
    process_coverage: processCoverage,
    coverage_gaps: [gapAcme, gapZephyr],
    violations: [],
  };

  return {
    generated_at: "2027-01-01T00:00:00Z",
    month: "2027-01",
    month_start: "2027-01-18",
    month_end: "2027-01-24",
    default_week_start: "2027-01-18",
    default_week_end: "2027-01-24",
    master_data: {
      pods,
      employees,
      brands,
      processes,
      holidays: [{ id: 1, on_date: "2027-01-21", name: "Special Test Holiday" }],
      leaves: [
        {
          id: 1,
          employee_id: 1,
          starts_on: "2027-01-20",
          ends_on: "2027-01-20",
          type: "planned",
          status: "approved",
        },
        {
          id: 2,
          employee_id: 2,
          starts_on: "2027-01-20",
          ends_on: "2027-01-20",
          type: "planned",
          status: "approved",
        },
      ],
      assignments,
    },
    primary_roster: solvedPayload,
    repair_example: {
      effective_from: "2027-01-20",
      baseline_label: "Test",
      baseline_note: "Test",
      trigger_summary: "Test",
      unchanged_count: 0,
      unchanged_past_count: 0,
      changed_assignments: [],
      newly_created_gaps: [],
      original_roster: solvedPayload,
      repaired_roster: solvedPayload,
    },
    simulation_scenarios: {
      valid: solvedPayload,
      partial_with_gaps: solvedPayload,
      infeasible: {
        cp_sat_status: "INFEASIBLE",
        solver_status: "INFEASIBLE",
        elapsed_seconds: 0.1,
        total_shortfall: 0,
        has_usable_solution: false,
        can_publish: false,
        reason: "Test",
      },
      timed_out: {
        cp_sat_status: "UNKNOWN",
        solver_status: "UNKNOWN",
        elapsed_seconds: 5,
        total_shortfall: 0,
        has_usable_solution: false,
        can_publish: false,
        reason: "Test",
      },
    },
  };
}

describe("rosterViewUtils", () => {
  it("computes required vs actual coverage, eligible staff, and employee monthly summary", () => {
    const dataset = buildTestDataset();
    const covMap = indexProcessCoverage(dataset.primary_roster.process_coverage);
    const procCS = dataset.master_data.processes[0];

    const covGap = resolveProcessDayCoverage(
      procCS,
      "2027-01-20",
      covMap,
      dataset.primary_roster.days,
      dataset.primary_roster.coverage_gaps,
    );
    expect(covGap.required).toBe(1);
    expect(covGap.actual).toBe(0);
    expect(covGap.shortfall).toBe(1);
    expect(covGap.unavailable_employees.map((u) => u.employee_name)).toEqual([
      "Asha Mehta",
      "Ravi Verma",
    ]);

    const covOk = resolveProcessDayCoverage(
      procCS,
      "2027-01-22",
      covMap,
      dataset.primary_roster.days,
      dataset.primary_roster.coverage_gaps,
    );
    expect(covOk.required).toBe(1);
    expect(covOk.actual).toBe(1);
    expect(covOk.shortfall).toBe(0);

    const eligibleCS = getProcessEligibleEmployees(101, dataset);
    expect(eligibleCS.map((e) => `${e.employee.name}:${e.role}`)).toEqual([
      "Asha Mehta:primary",
      "Ravi Verma:backup",
    ]);

    const acmeScope = getBrandRosterScope(10, dataset);
    expect(acmeScope.processes.map((p) => p.type)).toEqual(["CS", "ACC"]);
    expect(acmeScope.assignedEmployees.map((e) => e.employee.name)).toEqual([
      "Asha Mehta",
      "Ravi Verma",
    ]);

    const ashaSummary = summarizeEmployeeMonth(1, dataset);
    expect(ashaSummary.workingDays).toBe(4);
    expect(ashaSummary.leaves).toBe(1);
    expect(ashaSummary.compOffs).toBe(1);
    expect(ashaSummary.weeklyOffs).toBe(1);

    const raviSummary = summarizeEmployeeMonth(2, dataset);
    expect(raviSummary.holidays).toBe(1);
    expect(raviSummary.leaves).toBe(1);
    expect(raviSummary.workingDays).toBe(5);
  });

  it("filters coverage gaps cleanly per pod, brand, process, or employee", () => {
    const dataset = buildTestDataset();
    const gaps = dataset.primary_roster.coverage_gaps;
    const pod2Procs = getPodProcessIds(2, dataset);
    const emp1Procs = new Set(summarizeEmployeeMonth(1, dataset).assignedProcessIds);
    const baseParams = {
      podFilter: "all",
      brandFilter: "all",
      processFilter: "all",
      selectedPodId: null,
      selectedBrandId: null,
      selectedProcessId: null,
      selectedEmployeeId: null,
      podProcessIds: pod2Procs,
      employeeProcessIds: emp1Procs,
    };

    expect(filterGapsForView(gaps, { ...baseParams, viewScope: "company" })).toHaveLength(2);
    expect(
      filterGapsForView(gaps, { ...baseParams, viewScope: "pod", selectedPodId: 2 }).map(
        (g) => g.brand_name,
      ),
    ).toEqual(["Zephyr Retail"]);
    expect(
      filterGapsForView(gaps, { ...baseParams, viewScope: "brand", selectedBrandId: 10 }).map(
        (g) => g.process_type,
      ),
    ).toEqual(["CS"]);
    expect(
      filterGapsForView(gaps, { ...baseParams, viewScope: "process", selectedProcessId: 201 }).map(
        (g) => g.on_date,
      ),
    ).toEqual(["2027-01-23"]);
    expect(
      filterGapsForView(gaps, { ...baseParams, viewScope: "employee", selectedEmployeeId: 1 }).map(
        (g) => g.brand_name,
      ),
    ).toEqual(["Acme Care"]);
  });
});

describe("RosterGridScreen five view modes", () => {
  const versions: RosterVersionSummary[] = [
    {
      id: 1,
      month: "2027-01",
      month_start: "2027-01-18",
      month_end: "2027-01-24",
      version: 1,
      parent_id: null,
      status: "draft",
      revision: 0,
      solver_status: "PARTIAL_WITH_GAPS",
      has_input_snapshot: true,
      day_count: 21,
      coverage_gap_count: 2,
    },
    {
      id: 2,
      month: "2027-01",
      month_start: "2027-01-18",
      month_end: "2027-01-24",
      version: 2,
      parent_id: 1,
      status: "draft",
      revision: 1,
      solver_status: "PARTIAL_WITH_GAPS",
      has_input_snapshot: true,
      day_count: 21,
      coverage_gap_count: 2,
    },
  ];

  it("switches across all 5 views, applies filters, shows coverage & gaps, and preserves selected version", () => {
    const dataset = buildTestDataset();
    const onSelectRoster = vi.fn();

    render(
      <RosterGridScreen
        dataset={dataset}
        selectedDate={null}
        onSelectDate={vi.fn()}
        focusDate="2027-01-18"
        onNavigateConflicts={vi.fn()}
        rosterVersions={versions}
        selectedRosterId={2}
        selectedRevision={1}
        selectedRosterStatus="draft"
        onSelectRoster={onSelectRoster}
      />,
    );

    const versionSelect = screen.getByLabelText("Select roster version") as HTMLSelectElement;
    expect(versionSelect.value).toBe("2");

    // 1. Company view default: all 3 employees + both gaps visible in Coverage row
    expect(screen.getByText("Asha Mehta")).toBeInTheDocument();
    expect(screen.getByText("Ravi Verma")).toBeInTheDocument();
    expect(screen.getByText("Kavita Nair")).toBeInTheDocument();
    expect(screen.getByText("Acme Care CS, short 1")).toBeInTheDocument();
    expect(screen.getByText("Zephyr Retail NDR, short 1")).toBeInTheDocument();

    // 2. Pod view: select Pod Beta -> shows pod lead Kavita Nair and Zephyr gap, hides Pod Alpha employees
    fireEvent.click(screen.getByRole("button", { name: "Pod" }));
    const podSelect = screen.getByLabelText("Select pod") as HTMLSelectElement;
    fireEvent.change(podSelect, { target: { value: "2" } });

    expect(screen.getByText(/Pod lead:/i)).toBeInTheDocument();
    expect(screen.getByText("Lead")).toBeInTheDocument();
    expect(screen.getByText("1 coverage gap in pod")).toBeInTheDocument();
    expect(screen.getByText("Zephyr Retail NDR, short 1")).toBeInTheDocument();
    expect(screen.queryByText("Asha Mehta")).not.toBeInTheDocument();
    expect(versionSelect.value).toBe("2");

    // 3. Brand view: Acme Care -> shows CS & ACC required vs actual and 1 uncovered slot
    fireEvent.click(screen.getByRole("button", { name: "Brand" }));
    expect(screen.getByText("1 uncovered slot")).toBeInTheDocument();
    expect(screen.getByText("Daily process staffing (required vs actual)")).toBeInTheDocument();
    expect(screen.getByText("0 / 1")).toBeInTheDocument();
    expect(screen.getByText("-1")).toBeInTheDocument();

    // Switch brand to Zephyr Retail -> shows NDR gap instead
    const brandSelect = screen.getByLabelText("Select brand") as HTMLSelectElement;
    fireEvent.change(brandSelect, { target: { value: "20" } });
    expect(screen.getByText("Kavita Nair (Primary)")).toBeInTheDocument();
    expect(screen.getByText("1 uncovered slot")).toBeInTheDocument();
    expect(versionSelect.value).toBe("2");

    // 4. Process view: select Acme Care -> CS -> shows Req vs Actual, Unavailable staff reasons, and gap badge
    fireEvent.click(screen.getByRole("button", { name: "Process" }));
    const procBrandSelect = screen.getByLabelText(
      "Select process brand",
    ) as HTMLSelectElement;
    fireEvent.change(procBrandSelect, { target: { value: "10" } });
    const procSelect = screen.getByLabelText("Select process") as HTMLSelectElement;
    fireEvent.change(procSelect, { target: { value: "101" } });

    expect(screen.getByText("1 uncovered operational day")).toBeInTheDocument();
    expect(screen.getByText("0 / 1 (short 1)")).toBeInTheDocument();
    expect(
      screen.getByText("Asha Mehta (On leave); Ravi Verma (On leave)"),
    ).toBeInTheDocument();
    expect(screen.getByText("Pod Alpha · Primary")).toBeInTheDocument();
    expect(screen.getByText("Pod Alpha · Backup")).toBeInTheDocument();
    expect(versionSelect.value).toBe("2");

    // 5. Employee view: Asha Mehta & Ravi Verma -> shows working days, weekly offs, holidays, leaves, comp offs, allocations, and gaps
    fireEvent.click(screen.getByRole("button", { name: "Employee" }));
    const empSelect = screen.getByLabelText("Select employee") as HTMLSelectElement;
    fireEvent.change(empSelect, { target: { value: "1" } });

    expect(screen.getByText("Working: 4")).toBeInTheDocument();
    expect(screen.getByText("Weekly offs: 1")).toBeInTheDocument();
    expect(screen.getByText("Leaves: 1")).toBeInTheDocument();
    expect(screen.getByText("Comp offs: 1")).toBeInTheDocument();
    expect(screen.getByText("1 assigned process gap")).toBeInTheDocument();

    // Switch employee to Ravi Verma (employee 2) to check Holiday status and multi-allocation day
    fireEvent.change(empSelect, { target: { value: "2" } });
    expect(screen.getByText("Holidays: 1")).toBeInTheDocument();
    expect(screen.getAllByText("Acme Care · CS (60u, Cover)")).toHaveLength(2);

    // Switch employee to Kavita Nair (employee 3) and confirm roster version still unchanged
    fireEvent.change(empSelect, { target: { value: "3" } });
    const table = screen.getByRole("table");
    expect(within(table).getByText("Zephyr Retail NDR, short 1")).toBeInTheDocument();
    expect(versionSelect.value).toBe("2");
    expect(onSelectRoster).not.toHaveBeenCalled();
  });
});
