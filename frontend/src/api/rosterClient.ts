import type {
  DailyCoverageSummary,
  PrototypeDataset,
  RosterDayEntry,
  ViolationItem,
} from "../types/roster";

const PROTOTYPE_DATA_URL = "/data/roster-prototype.json";

let cachedDataset: PrototypeDataset | null = null;

export interface RosterDataClient {
  loadPrototypeDataset(): Promise<PrototypeDataset>;
}

/**
 * Single data-access layer wrapping the exported M1/M2/M3 JSON snapshot.
 * Can be swapped for live FastAPI endpoints without touching UI components.
 */
export const rosterClient: RosterDataClient = {
  async loadPrototypeDataset(): Promise<PrototypeDataset> {
    if (cachedDataset !== null) {
      return cachedDataset;
    }

    const response = await fetch(PROTOTYPE_DATA_URL, {
      headers: { Accept: "application/json" },
    });
    if (!response.ok) {
      throw new Error(`Failed to load roster snapshot (HTTP ${response.status})`);
    }
    const payload = (await response.json()) as PrototypeDataset;
    cachedDataset = payload;
    return payload;
  },
};

export function resetRosterClientCache(): void {
  cachedDataset = null;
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
