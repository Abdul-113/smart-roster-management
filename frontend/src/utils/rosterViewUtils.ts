import type {
  CoverageGapItem,
  EmployeeItem,
  ProcessCoverageEntry,
  ProcessItem,
  PrototypeDataset,
  RosterDayEntry,
} from "../types/roster";

export type RosterViewMode =
  | "company"
  | "pod"
  | "brand"
  | "process"
  | "employee";

export interface AssignedEmployeeRoleSummary {
  employee: EmployeeItem;
  role: "primary" | "backup";
  processIds: number[];
}

export interface EmployeeMonthSummary {
  workingDays: number;
  weeklyOffs: number;
  holidays: number;
  leaves: number;
  compOffs: number;
  inactiveDays: number;
  totalLoadUnits: number;
  assignedProcessIds: number[];
  gapDates: string[];
}

export function indexProcessCoverage(
  entries: ProcessCoverageEntry[] | undefined,
): Map<string, ProcessCoverageEntry> {
  const map = new Map<string, ProcessCoverageEntry>();
  if (!entries) return map;
  for (const item of entries) {
    map.set(`${item.process_id}|${item.on_date}`, item);
  }
  return map;
}

/**
 * Derive authoritative required vs actual staffing for a (process, date) cell.
 * Uses backend M1/M2 `process_coverage` when present, falling back to `days` + `coverage_gaps`.
 */
export function resolveProcessDayCoverage(
  process: ProcessItem,
  isoDate: string,
  procCovMap: Map<string, ProcessCoverageEntry>,
  days: RosterDayEntry[],
  gaps: CoverageGapItem[],
): ProcessCoverageEntry {
  const cached = procCovMap.get(`${process.id}|${isoDate}`);
  if (cached) return cached;

  const assignedIds = days
    .filter(
      (d) =>
        d.on_date === isoDate &&
        d.status === "working" &&
        d.duties.some((duty) => duty.process_id === process.id),
    )
    .map((d) => d.employee_id);
  const matchingGap = gaps.find(
    (g) => g.process_id === process.id && g.on_date === isoDate,
  );
  const actual = matchingGap ? matchingGap.actual : assignedIds.length;
  const required = matchingGap
    ? matchingGap.required
    : actual > 0
      ? actual
      : 0;
  return {
    process_id: process.id,
    brand_id: process.brand_id,
    on_date: isoDate,
    is_required: required > 0 || actual > 0,
    closed_reason: required === 0 && actual === 0 ? "Off calendar" : null,
    required,
    actual,
    shortfall: matchingGap ? matchingGap.shortfall : 0,
    eligible_employee_ids: assignedIds,
    assigned_employee_ids: assignedIds,
    unavailable_employees: [],
  };
}

/**
 * Return all employees eligible/assigned for a given process (using snapshot assignments + roster duties + gap metadata),
 * ordered Primaries first, then Backups, then by name.
 */
export function getProcessEligibleEmployees(
  processId: number,
  dataset: PrototypeDataset,
): AssignedEmployeeRoleSummary[] {
  const empById = new Map(
    dataset.master_data.employees.map((e) => [e.id, e]),
  );
  const roleByEmpId = new Map<number, "primary" | "backup">();

  for (const a of dataset.master_data.assignments ?? []) {
    if (a.process_id !== processId || !a.active) continue;
    const prev = roleByEmpId.get(a.employee_id);
    if (!prev || a.role === "primary") {
      roleByEmpId.set(a.employee_id, a.role);
    }
  }

  for (const day of dataset.primary_roster.days) {
    for (const duty of day.duties) {
      if (duty.process_id !== processId) continue;
      if (!roleByEmpId.has(day.employee_id)) {
        roleByEmpId.set(day.employee_id, duty.role);
      }
    }
  }

  for (const gap of dataset.primary_roster.coverage_gaps) {
    if (gap.process_id !== processId) continue;
    for (const item of [
      ...gap.replacement_candidates,
      ...gap.cannot_cover_reasons,
    ]) {
      if (!roleByEmpId.has(item.employee_id)) {
        roleByEmpId.set(item.employee_id, item.role);
      }
    }
  }

  const results: AssignedEmployeeRoleSummary[] = [];
  for (const [eid, role] of roleByEmpId.entries()) {
    const emp = empById.get(eid);
    if (!emp) continue;
    results.push({ employee: emp, role, processIds: [processId] });
  }

  results.sort((a, b) => {
    if (a.role !== b.role) return a.role === "primary" ? -1 : 1;
    return a.employee.name.localeCompare(b.employee.name);
  });
  return results;
}

/**
 * Return all processes and assigned employees for a selected brand.
 */
export function getBrandRosterScope(
  brandId: number,
  dataset: PrototypeDataset,
): {
  processes: ProcessItem[];
  assignedEmployees: AssignedEmployeeRoleSummary[];
} {
  const processes = dataset.master_data.processes.filter(
    (p) => p.brand_id === brandId,
  );
  const empSummary = new Map<
    number,
    { employee: EmployeeItem; role: "primary" | "backup"; procIds: Set<number> }
  >();

  for (const proc of processes) {
    for (const item of getProcessEligibleEmployees(proc.id, dataset)) {
      const existing = empSummary.get(item.employee.id);
      if (!existing) {
        empSummary.set(item.employee.id, {
          employee: item.employee,
          role: item.role,
          procIds: new Set([proc.id]),
        });
      } else {
        if (item.role === "primary") existing.role = "primary";
        existing.procIds.add(proc.id);
      }
    }
  }

  const assignedEmployees = Array.from(empSummary.values())
    .map((x) => ({
      employee: x.employee,
      role: x.role,
      processIds: Array.from(x.procIds),
    }))
    .sort((a, b) => {
      if (a.role !== b.role) return a.role === "primary" ? -1 : 1;
      return a.employee.name.localeCompare(b.employee.name);
    });

  return { processes, assignedEmployees };
}

/**
 * Return process IDs associated with employees of a given pod.
 */
export function getPodProcessIds(
  podId: number,
  dataset: PrototypeDataset,
): Set<number> {
  const podEmpIds = new Set(
    dataset.master_data.employees
      .filter((e) => e.pod_id === podId)
      .map((e) => e.id),
  );
  const procIds = new Set<number>();

  for (const a of dataset.master_data.assignments ?? []) {
    if (a.active && podEmpIds.has(a.employee_id)) {
      procIds.add(a.process_id);
    }
  }
  for (const d of dataset.primary_roster.days) {
    if (podEmpIds.has(d.employee_id)) {
      for (const duty of d.duties) {
        procIds.add(duty.process_id);
      }
    }
  }
  for (const g of dataset.primary_roster.coverage_gaps) {
    const touchesPod = [...g.replacement_candidates, ...g.cannot_cover_reasons].some(
      (x) => podEmpIds.has(x.employee_id),
    );
    if (touchesPod) procIds.add(g.process_id);
  }
  return procIds;
}

/**
 * Summarize an employee's full month schedule counts and assigned processes.
 */
export function summarizeEmployeeMonth(
  employeeId: number,
  dataset: PrototypeDataset,
): EmployeeMonthSummary {
  let workingDays = 0;
  let weeklyOffs = 0;
  let holidays = 0;
  let leaves = 0;
  let compOffs = 0;
  let inactiveDays = 0;
  let totalLoadUnits = 0;
  const procSet = new Set<number>();

  for (const a of dataset.master_data.assignments ?? []) {
    if (a.active && a.employee_id === employeeId) {
      procSet.add(a.process_id);
    }
  }

  for (const entry of dataset.primary_roster.days) {
    if (entry.employee_id !== employeeId) continue;
    if (entry.status === "working") workingDays += 1;
    else if (entry.status === "leave") leaves += 1;
    else if (entry.status === "holiday") holidays += 1;
    else if (entry.status === "comp_off") compOffs += 1;
    else if (entry.status === "weekly_off") weeklyOffs += 1;
    else if (entry.status === "inactive") inactiveDays += 1;

    if (entry.is_weekly_off && entry.status !== "weekly_off") {
      weeklyOffs += 1;
    }
    totalLoadUnits += entry.load_units;
    for (const d of entry.duties) {
      procSet.add(d.process_id);
    }
  }

  const gapDates = Array.from(
    new Set(
      dataset.primary_roster.coverage_gaps
        .filter((g) => procSet.has(g.process_id))
        .map((g) => g.on_date),
    ),
  ).sort();

  return {
    workingDays,
    weeklyOffs,
    holidays,
    leaves,
    compOffs,
    inactiveDays,
    totalLoadUnits,
    assignedProcessIds: Array.from(procSet),
    gapDates,
  };
}

/**
 * Identify gaps visible under the current active view mode and filters.
 */
export function filterGapsForView(
  gaps: CoverageGapItem[],
  params: {
    viewScope: RosterViewMode;
    podFilter: string;
    brandFilter: string;
    processFilter: string;
    selectedPodId: number | null;
    selectedBrandId: number | null;
    selectedProcessId: number | null;
    selectedEmployeeId: number | null;
    podProcessIds: Set<number>;
    employeeProcessIds: Set<number>;
  },
): CoverageGapItem[] {
  const {
    viewScope,
    podFilter,
    brandFilter,
    processFilter,
    selectedBrandId,
    selectedProcessId,
    selectedEmployeeId,
    podProcessIds,
    employeeProcessIds,
  } = params;

  return gaps.filter((g) => {
    if (viewScope === "pod") {
      return podProcessIds.has(g.process_id);
    }
    if (viewScope === "brand") {
      return selectedBrandId === null ? true : g.brand_id === selectedBrandId;
    }
    if (viewScope === "process") {
      return selectedProcessId === null ? true : g.process_id === selectedProcessId;
    }
    if (viewScope === "employee") {
      if (selectedEmployeeId === null) return true;
      return employeeProcessIds.has(g.process_id);
    }
    // Company view respects optional filters
    if (podFilter !== "all" && !podProcessIds.has(g.process_id)) return false;
    if (brandFilter !== "all" && g.brand_id !== Number(brandFilter)) return false;
    if (processFilter !== "all" && g.process_id !== Number(processFilter)) return false;
    return true;
  });
}
