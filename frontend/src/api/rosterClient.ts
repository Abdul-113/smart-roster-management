import type {
  CreateLeavePayload,
  CreateOverridePayload,
  CreateOverrideResponse,
  DailyCoverageSummary,
  GenerationJobResponse,
  LeaveRequestResponse,
  MetaResponse,
  PatchRosterDayPayload,
  PatchRosterDayResponse,
  PrototypeDataset,
  PublishRosterResponse,
  RepairDiffResponse,
  RepairExamplePayload,
  RosterDayEntry,
  RosterDetailResponse,
  RosterVersionSummary,
  ViolationItem,
  ViolationsResponse,
} from "../types/roster";

const PROTOTYPE_DATA_URL = "/data/roster-prototype.json";

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function readApiJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    ...init,
    headers: {
      Accept: "application/json",
      ...(init?.headers ?? {}),
    },
  });
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const errBody = (await response.json()) as { detail?: string };
      if (errBody?.detail) {
        detail = errBody.detail;
      }
    } catch {
      // Ignore non-JSON error payloads.
    }
    throw new ApiError(response.status, detail);
  }
  return (await response.json()) as T;
}

export interface LiveWorkspaceBundle {
  dataset: PrototypeDataset;
  meta: MetaResponse;
  rosters: RosterVersionSummary[];
  activeRoster: RosterVersionSummary;
}

export interface RosterDataClient {
  fetchMeta(): Promise<MetaResponse>;
  listRosters(): Promise<RosterVersionSummary[]>;
  fetchRosterDetail(rosterId: number): Promise<RosterDetailResponse>;
  fetchRosterViolations(rosterId: number): Promise<ViolationsResponse>;
  startRosterGeneration(month: string): Promise<GenerationJobResponse>;
  createLeaveRequest(payload: CreateLeavePayload): Promise<LeaveRequestResponse>;
  startRosterRepair(
    rosterId: number,
    leaveRequestId: number,
  ): Promise<GenerationJobResponse>;
  fetchRepairDiff(rosterId: number): Promise<RepairDiffResponse>;
  fetchGenerationJob(jobId: number): Promise<GenerationJobResponse>;
  patchRosterDay(
    rosterId: number,
    payload: PatchRosterDayPayload,
  ): Promise<PatchRosterDayResponse>;
  createOverride(
    rosterId: number,
    payload: CreateOverridePayload,
  ): Promise<CreateOverrideResponse>;
  publishRoster(
    rosterId: number,
    expectedRevision: number,
  ): Promise<PublishRosterResponse>;
  loadRepairBaseline(): Promise<{
    repair_example: RepairExamplePayload;
    master_data: PrototypeDataset["master_data"];
    month_start: string;
    month_end: string;
  } | null>;
}

/**
 * Single data-access layer connected to FastAPI / Neon APIs, plus the
 * isolated static repair baseline for the Repair Preview screen.
 */
export const rosterClient: RosterDataClient = {
  async fetchMeta(): Promise<MetaResponse> {
    return readApiJson<MetaResponse>("/api/meta");
  },

  async listRosters(): Promise<RosterVersionSummary[]> {
    const data = await readApiJson<{ rosters: RosterVersionSummary[] }>("/api/rosters");
    return data.rosters;
  },

  async fetchRosterDetail(rosterId: number): Promise<RosterDetailResponse> {
    return readApiJson<RosterDetailResponse>(`/api/rosters/${rosterId}`);
  },

  async fetchRosterViolations(rosterId: number): Promise<ViolationsResponse> {
    return readApiJson<ViolationsResponse>(`/api/rosters/${rosterId}/violations`);
  },

  async startRosterGeneration(month: string): Promise<GenerationJobResponse> {
    return readApiJson<GenerationJobResponse>("/api/rosters/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ month }),
    });
  },

  async createLeaveRequest(
    payload: CreateLeavePayload,
  ): Promise<LeaveRequestResponse> {
    return readApiJson<LeaveRequestResponse>("/api/leave-requests", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  },

  async startRosterRepair(
    rosterId: number,
    leaveRequestId: number,
  ): Promise<GenerationJobResponse> {
    return readApiJson<GenerationJobResponse>(`/api/rosters/${rosterId}/repair`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ leave_request_id: leaveRequestId }),
    });
  },

  async fetchRepairDiff(rosterId: number): Promise<RepairDiffResponse> {
    return readApiJson<RepairDiffResponse>(`/api/rosters/${rosterId}/repair-diff`);
  },

  async fetchGenerationJob(jobId: number): Promise<GenerationJobResponse> {
    return readApiJson<GenerationJobResponse>(`/api/jobs/${jobId}`);
  },

  async patchRosterDay(
    rosterId: number,
    payload: PatchRosterDayPayload,
  ): Promise<PatchRosterDayResponse> {
    return readApiJson<PatchRosterDayResponse>(`/api/rosters/${rosterId}/days`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  },

  async createOverride(
    rosterId: number,
    payload: CreateOverridePayload,
  ): Promise<CreateOverrideResponse> {
    return readApiJson<CreateOverrideResponse>(`/api/rosters/${rosterId}/overrides`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  },

  async publishRoster(
    rosterId: number,
    expectedRevision: number,
  ): Promise<PublishRosterResponse> {
    return readApiJson<PublishRosterResponse>(`/api/rosters/${rosterId}/publish`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ expected_revision: expectedRevision }),
    });
  },

  async loadRepairBaseline() {
    try {
      const resp = await fetch(PROTOTYPE_DATA_URL, {
        headers: { Accept: "application/json" },
      });
      if (!resp.ok) {
        return null;
      }
      const payload = (await resp.json()) as PrototypeDataset;
      return {
        repair_example: payload.repair_example,
        master_data: payload.master_data,
        month_start: payload.month_start,
        month_end: payload.month_end,
      };
    } catch {
      return null;
    }
  },
};

export function pickDefaultRosterVersion(
  rosters: RosterVersionSummary[],
): RosterVersionSummary | null {
  const usable = rosters.filter((r) => r.has_input_snapshot);
  const janDraft = usable.find((r) => r.month === "2027-01");
  return janDraft ?? usable[0] ?? null;
}

export function buildDatasetFromLiveRoster(
  detail: RosterDetailResponse,
  violations: ViolationsResponse,
  meta: MetaResponse,
  repairExample: RepairExamplePayload | null,
): PrototypeDataset {
  const defaultWeekStart = detail.month === "2027-01" ? "2027-01-18" : detail.month_start;
  const defaultWeekEnd = detail.month === "2027-01" ? "2027-01-24" : detail.month_end;

  const mergedRoster = {
    ...detail.roster,
    solver_status: violations.solver_status,
    can_publish: violations.can_publish,
    hard_violations_count: violations.hard_violations_count,
    unacknowledged_breaches_count: violations.unacknowledged_breaches_count,
    total_shortfall: violations.total_shortfall,
    violation_counts_by_severity: violations.violation_counts_by_severity,
    violation_counts_by_code: violations.violation_counts_by_code,
    pending_checks: violations.pending_checks,
    coverage_gaps: violations.coverage_gaps,
    violations: violations.violations,
    override_history: violations.override_history,
  };

  const fallbackRepair: RepairExamplePayload = repairExample ?? {
    effective_from: detail.month_start,
    baseline_label: "Separate clean baseline (unavailable)",
    baseline_note: "Static repair baseline could not be loaded.",
    trigger_summary: "Unavailable",
    unchanged_count: 0,
    unchanged_past_count: 0,
    changed_assignments: [],
    newly_created_gaps: [],
    original_roster: mergedRoster,
    repaired_roster: mergedRoster,
  };

  return {
    generated_at: new Date().toISOString(),
    month: detail.month,
    month_start: detail.month_start,
    month_end: detail.month_end,
    default_week_start: defaultWeekStart,
    default_week_end: defaultWeekEnd,
    master_data: {
      pods: meta.pods.length > 0 ? meta.pods : detail.master_data.pods,
      employees: detail.master_data.employees,
      brands: meta.brands.length > 0 ? meta.brands : detail.master_data.brands,
      processes: meta.processes.length > 0 ? meta.processes : detail.master_data.processes,
      holidays: detail.master_data.holidays,
      leaves: detail.master_data.leaves,
    },
    primary_roster: mergedRoster,
    repair_example: fallbackRepair,
    simulation_scenarios: {
      valid: mergedRoster,
      partial_with_gaps: mergedRoster,
      infeasible: {
        cp_sat_status: "INFEASIBLE",
        solver_status: "INFEASIBLE",
        elapsed_seconds: 0,
        total_shortfall: 0,
        has_usable_solution: false,
        can_publish: false,
        reason: "Unavailable",
      },
      timed_out: {
        cp_sat_status: "UNKNOWN",
        solver_status: "UNKNOWN",
        elapsed_seconds: 0,
        total_shortfall: 0,
        has_usable_solution: false,
        can_publish: false,
        reason: "Unavailable",
      },
    },
  };
}

export function indexRosterDays(
  days: RosterDayEntry[],
): Map<string, RosterDayEntry> {
  const map = new Map<string, RosterDayEntry>();
  for (const entry of days) {
    map.set(`${entry.employee_id}|${entry.on_date}`, entry);
  }
  return map;
}

export function indexDailySummary(
  summaries: DailyCoverageSummary[],
): Map<string, DailyCoverageSummary> {
  const map = new Map<string, DailyCoverageSummary>();
  for (const item of summaries) {
    map.set(item.on_date, item);
  }
  return map;
}

export function indexViolationsByEmployeeDate(
  violations: ViolationItem[],
): Map<string, ViolationItem[]> {
  const map = new Map<string, ViolationItem[]>();
  for (const violation of violations) {
    for (const empId of violation.employee_ids) {
      const key = `${empId}|${violation.on_date}`;
      const existing = map.get(key) ?? [];
      existing.push(violation);
      map.set(key, existing);
    }
  }
  return map;
}
