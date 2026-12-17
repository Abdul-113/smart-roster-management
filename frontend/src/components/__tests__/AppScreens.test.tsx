import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { PrototypeDataset } from "../../types/roster";
import { AppShell } from "../AppShell";
import { ConflictCenterScreen } from "../ConflictCenterScreen";
import { GenerateRosterScreen } from "../GenerateRosterScreen";
import { RepairPreviewScreen } from "../RepairPreviewScreen";
import { SetupScreen } from "../SetupScreen";
import { rosterClient } from "../../api/rosterClient";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function buildMinimalDataset(): PrototypeDataset {
  const gap = {
    violation_key: "C1_COVERAGE_SHORTFALL|2027-01-20|101",
    brand_id: 10,
    brand_name: "Acme Care",
    process_id: 101,
    process_type: "CS",
    on_date: "2027-01-20",
    required: 1,
    eligible: 1,
    actual: 0,
    shortfall: 1,
    reason: "Asha Mehta on approved leave.",
    replacement_candidates: [],
    cannot_cover_reasons: [
      {
        employee_id: 1,
        employee_name: "Asha Mehta",
        pod_name: "Pod Alpha",
        role: "primary" as const,
        reason: "Approved leave",
      },
    ],
  };

  const payload = {
    cp_sat_status: "OPTIMAL",
    solver_status: "PARTIAL_WITH_GAPS" as const,
    elapsed_seconds: 1.25,
    total_shortfall: 1,
    has_usable_solution: true,
    can_publish: false,
    violation_counts_by_severity: { HARD: 0, BREACH: 1, PREFERENCE: 2 },
    violation_counts_by_code: { C1_COVERAGE_SHORTFALL: 1, S1_PREFERRED_OFF: 2 },
    pending_checks: [],
    days: [
      {
        employee_id: 1,
        on_date: "2027-01-20",
        status: "leave" as const,
        is_weekly_off: false,
        locked: false,
        load_units: 0,
        daily_capacity: 100,
        duties: [],
      },
    ],
    daily_summary: [
      {
        on_date: "2027-01-20",
        holiday_name: null,
        required_process_count: 1,
        covered_process_count: 0,
        gap_count: 1,
        total_shortfall: 1,
        working_employee_ids: [],
        weekly_off_employee_ids: [],
        holiday_employee_ids: [],
        leave_employee_ids: [1],
        comp_off_employee_ids: [],
        gaps: [gap],
      },
    ],
    coverage_gaps: [gap],
    violations: [
      {
        violation_key: "S1_PREFERRED_OFF|2027-01-20|1",
        code: "S1_PREFERRED_OFF",
        severity: "PREFERENCE" as const,
        on_date: "2027-01-20",
        process_id: null,
        process_type: null,
        brand_id: null,
        brand_name: null,
        employee_ids: [1],
        employee_names: ["Asha Mehta"],
        message: "Preferred weekly off shifted.",
        involves_lock: false,
        eligible_count: null,
        details: {},
        replacement_candidates: [],
        cannot_cover_reasons: [],
      },
    ],
    override_history: [],
  };

  return {
    generated_at: "2027-01-01T00:00:00Z",
    month: "2027-01",
    month_start: "2027-01-18",
    month_end: "2027-01-24",
    default_week_start: "2027-01-18",
    default_week_end: "2027-01-24",
    master_data: {
      pods: [{ id: 1, name: "Pod Alpha", lead_employee_id: 1 }],
      employees: [
        {
          id: 1,
          pod_id: 1,
          pod_name: "Pod Alpha",
          name: "Asha Mehta",
          daily_capacity: 100,
          weekly_offs: 1,
          max_consecutive_days: 6,
        },
      ],
      brands: [{ id: 10, name: "Acme Care" }],
      processes: [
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
      ],
      holidays: [],
      leaves: [],
      assignments: [],
    },
    primary_roster: payload,
    repair_example: {
      effective_from: "2027-01-20",
      baseline_label: "Test",
      baseline_note: "Test",
      trigger_summary: "Test",
      unchanged_count: 0,
      unchanged_past_count: 0,
      changed_assignments: [],
      newly_created_gaps: [],
      original_roster: payload,
      repaired_roster: payload,
    },
    simulation_scenarios: {
      valid: payload,
      partial_with_gaps: payload,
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

describe("Application shell and operational screens", () => {
  it("renders AppShell navigation groups and active roster context", () => {
    const onSelect = vi.fn();
    render(
      <AppShell
        activeScreen="conflicts"
        onSelectScreen={onSelect}
        gapCount={2}
        breachCount={2}
        activeRosterLabel="2027-01 · v1"
        activeRosterStatus="draft"
      >
        <div>Body content</div>
      </AppShell>,
    );

    expect(screen.getByText("Smart Roster")).toBeInTheDocument();
    expect(screen.getByText("2027-01 · v1")).toBeInTheDocument();
    expect(screen.getByText("2")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Setup" }));
    expect(onSelect).toHaveBeenCalledWith("setup");
  });

  it("renders ConflictCenterScreen with gaps first, filters, and collapsed preferences", () => {
    const dataset = buildMinimalDataset();
    render(
      <ConflictCenterScreen
        dataset={dataset}
        rosterId={1}
        revision={0}
        rosterStatus="draft"
        rosterVersion={1}
        publishedAt={null}
        onJumpToDay={vi.fn()}
        onRosterUpdated={vi.fn(async () => {})}
      />,
    );

    expect(screen.getByText("Conflict center")).toBeInTheDocument();
    expect(screen.getByText("Coverage gap")).toBeInTheDocument();
    expect(screen.getByText("Asha Mehta on approved leave.")).toBeInTheDocument();

    // Preferences collapsed by default
    expect(screen.queryByText("Preferred weekly off shifted.")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Unmet preferences/i }));
    expect(screen.getByText("Preferred weekly off shifted.")).toBeInTheDocument();
  });

  it("renders GenerateRosterScreen with 3 sections and collapsed secondary configuration", () => {
    const dataset = buildMinimalDataset();
    render(
      <GenerateRosterScreen
        dataset={dataset}
        rosterVersion={2}
        rosterStatus="draft"
        onOpenGrid={vi.fn()}
        onOpenConflicts={vi.fn()}
        onGenerationComplete={vi.fn(async () => {})}
      />,
    );

    expect(screen.getByText("Generation controls")).toBeInTheDocument();
    expect(screen.getByText("Generation progress")).toBeInTheDocument();
    expect(screen.getByText("Latest roster result")).toBeInTheDocument();
    expect(screen.getByText("January 2027 · v2 (draft)")).toBeInTheDocument();

    // Advanced settings collapsed by default
    expect(screen.queryByText("1 worker (locked)")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Advanced settings/i }));
    expect(screen.getByText("1 worker (locked)")).toBeInTheDocument();

    // Validation diagnostics collapsed by default
    expect(screen.queryByText("Hard violations (H1–H4)")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Validation diagnostics/i }));
    expect(screen.getByText("Hard violations (H1–H4)")).toBeInTheDocument();
  });

  it("renders RepairPreviewScreen empty state cleanly without crashing", () => {
    const dataset = buildMinimalDataset();
    render(
      <RepairPreviewScreen
        dataset={dataset}
        rosterVersions={[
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
            day_count: 1,
            coverage_gap_count: 1,
          },
        ]}
        selectedRosterId={1}
        onRepairComplete={vi.fn(async () => {})}
      />,
    );

    expect(screen.getByText("Repair preview")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve leave & run repair" })).toBeInTheDocument();
  });

  it("renders SetupScreen all 7 tabs and unified drawer controls", async () => {
    vi.spyOn(rosterClient, "listSetupShifts").mockResolvedValue([
      { id: 1, name: "General", starts_at: "09:00:00", ends_at: "18:00:00", active: true },
    ]);
    vi.spyOn(rosterClient, "listSetupPods").mockResolvedValue([
      {
        id: 1,
        name: "Pod Alpha",
        lead_employee_id: 1,
        lead_employee_name: "Asha Mehta",
        employee_count: 1,
        active_employee_count: 1,
        employee_ids: [1],
        employee_names: ["Asha Mehta"],
        active: true,
      },
    ]);
    vi.spyOn(rosterClient, "listSetupEmployees").mockResolvedValue([
      {
        id: 1,
        employee_code: "EMP-001",
        name: "Asha Mehta",
        pod_id: 1,
        pod_name: "Pod Alpha",
        daily_capacity: 100,
        weekly_offs: 1,
        max_consecutive_days: 6,
        joined_on: null,
        left_on: null,
        active: true,
      },
    ]);
    vi.spyOn(rosterClient, "listSetupBrands").mockResolvedValue([
      {
        id: 10,
        name: "Acme Care",
        active: true,
        process_count: 0,
        processes: [],
        assigned_employees: [],
        referenced_by_rosters: true,
      },
    ]);
    vi.spyOn(rosterClient, "listSetupProcesses").mockResolvedValue([]);
    vi.spyOn(rosterClient, "listSetupAssignments").mockResolvedValue([]);
    vi.spyOn(rosterClient, "listSetupCoverageRules").mockResolvedValue([]);
    vi.spyOn(rosterClient, "listSetupHolidays").mockResolvedValue([
      { id: 1, on_date: "2027-01-26", name: "Republic Day", used_in_snapshots: true },
    ]);

    render(
      <SetupScreen
        masterDataChanged={false}
        onMasterDataChanged={vi.fn(async () => {})}
        onNavigateGenerate={vi.fn()}
      />,
    );

    expect(await screen.findByText("Asha Mehta")).toBeInTheDocument();

    // Open Add employee drawer and verify sticky Cancel/Save footer
    fireEvent.click(screen.getByRole("button", { name: "Add employee" }));
    expect(screen.getByRole("dialog", { name: "Add employee" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save employee" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    // Switch across remaining tabs cleanly
    fireEvent.click(screen.getByRole("tab", { name: /Pods/i }));
    expect(screen.getByRole("button", { name: "Add pod" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: /Brands/i }));
    expect(screen.getByText("Acme Care")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: /Holidays/i }));
    expect(screen.getByText("Republic Day")).toBeInTheDocument();
  });
});
