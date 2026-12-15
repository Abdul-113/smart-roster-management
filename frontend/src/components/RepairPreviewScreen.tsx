import { useMemo, useState } from "react";
import { indexRosterDays } from "../api/rosterClient";
import type {
  AssignmentChangeItem,
  EmployeeItem,
  ProcessItem,
  PrototypeDataset,
  RosterDayEntry,
} from "../types/roster";
import {
  buildWeekWindows,
  formatDayHeaderParts,
  formatDisplayDate,
} from "../utils/dateUtils";

interface RepairPreviewScreenProps {
  dataset: PrototypeDataset;
  repairBaseline?: {
    repair_example: PrototypeDataset["repair_example"];
    master_data: PrototypeDataset["master_data"];
    month_start: string;
    month_end: string;
  } | null;
}

const OFF_LABELS: Record<RosterDayEntry["status"], string> = {
  working: "Working",
  weekly_off: "Weekly off",
  holiday: "Holiday",
  leave: "Leave",
  comp_off: "Comp off",
  inactive: "Inactive",
};

function summarizeAssignmentText(
  status: RosterDayEntry["status"] | null,
  isWeeklyOff: boolean | null,
  processIds: number[],
  processById: Map<number, ProcessItem>,
): string {
  if (status === null) return "—";
  if (status !== "working") {
    return isWeeklyOff && status !== "weekly_off"
      ? `${OFF_LABELS[status]} · Weekly off`
      : OFF_LABELS[status];
  }
  if (processIds.length === 0) return "Working";
  return processIds
    .map((pid) => {
      const p = processById.get(pid);
      return p ? `${p.brand_name} ${p.type}` : `Process ${pid}`;
    })
    .join(", ");
}

function summarizeEntryCompact(entry: RosterDayEntry | undefined): string {
  if (!entry) return "—";
  if (entry.status !== "working") {
    return entry.is_weekly_off && entry.status !== "weekly_off"
      ? `${OFF_LABELS[entry.status]} · Weekly off`
      : OFF_LABELS[entry.status];
  }
  return entry.duties
    .map((d) => `${d.brand_name} ${d.process_type}${d.is_cover ? " (C)" : ""}`)
    .join(", ");
}

export function RepairPreviewScreen({ dataset, repairBaseline }: RepairPreviewScreenProps) {
  const activeRepairSource = repairBaseline ?? {
    repair_example: dataset.repair_example,
    master_data: dataset.master_data,
    month_start: dataset.month_start,
    month_end: dataset.month_end,
  };
  const { master_data, repair_example } = activeRepairSource;
  const { original_roster, repaired_roster, changed_assignments, newly_created_gaps } =
    repair_example;

  const weekWindows = useMemo(
    () => buildWeekWindows(activeRepairSource.month_start, activeRepairSource.month_end),
    [activeRepairSource.month_start, activeRepairSource.month_end],
  );

  // Default to the week where changes are visible (18–24 January 2027)
  const defaultWeekIdx = useMemo(() => {
    const targetDate = changed_assignments[0]?.on_date ?? repair_example.effective_from;
    const idx = weekWindows.findIndex((w) => w.dates.includes(targetDate));
    return idx >= 0 ? idx : 0;
  }, [weekWindows, changed_assignments, repair_example.effective_from]);

  const [gridView, setGridView] = useState<"proposed" | "original">("proposed");
  const [showChangesOnly, setShowChangesOnly] = useState(false);
  const [weekIndex, setWeekIndex] = useState(defaultWeekIdx);

  const origDaysByKey = useMemo(
    () => indexRosterDays(original_roster.days),
    [original_roster.days],
  );
  const repDaysByKey = useMemo(
    () => indexRosterDays(repaired_roster.days),
    [repaired_roster.days],
  );

  const employeesById = useMemo(() => {
    const map = new Map<number, EmployeeItem>();
    for (const emp of master_data.employees) {
      map.set(emp.id, emp);
    }
    return map;
  }, [master_data.employees]);

  const processById = useMemo(() => {
    const map = new Map<number, ProcessItem>();
    for (const proc of master_data.processes) {
      map.set(proc.id, proc);
    }
    return map;
  }, [master_data.processes]);

  const changedByKey = useMemo(() => {
    const map = new Map<string, AssignmentChangeItem>();
    for (const c of changed_assignments) {
      map.set(`${c.employee_id}|${c.on_date}`, c);
    }
    return map;
  }, [changed_assignments]);

  const changedEmpIds = useMemo(
    () => new Set(changed_assignments.map((c) => c.employee_id)),
    [changed_assignments],
  );

  const visibleEmployees = useMemo(() => {
    if (!showChangesOnly) return master_data.employees;
    return master_data.employees.filter((e) => changedEmpIds.has(e.id));
  }, [master_data.employees, showChangesOnly, changedEmpIds]);

  const visibleDates = useMemo(
    () => weekWindows[weekIndex]?.dates ?? [],
    [weekWindows, weekIndex],
  );

  const activeDaysMap = gridView === "proposed" ? repDaysByKey : origDaysByKey;

  const sortedChanges = useMemo(
    () =>
      [...changed_assignments].sort((a, b) => {
        if (a.on_date !== b.on_date) return a.on_date.localeCompare(b.on_date);
        const nameA = employeesById.get(a.employee_id)?.name ?? "";
        const nameB = employeesById.get(b.employee_id)?.name ?? "";
        return nameA.localeCompare(nameB);
      }),
    [changed_assignments, employeesById],
  );

  const focusDateWeek = (isoDate: string) => {
    const idx = weekWindows.findIndex((w) => w.dates.includes(isoDate));
    if (idx >= 0) setWeekIndex(idx);
  };

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* Header */}
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E4E4E0] bg-[#FFFFFF] px-4 py-2.5">
        <div className="flex items-center gap-3">
          <h1 className="text-[20px] font-semibold tracking-tight text-[#1C1C1A]">
            Repair preview
          </h1>
          <span className="rounded-[6px] border border-[#1F5C4D] bg-[#FFFFFF] px-2 py-0.5 text-[12px] font-medium text-[#1F5C4D]">
            {repair_example.baseline_label}
          </span>
          <span className="rounded-[6px] border border-[#FECDCA] bg-[#FEF3F2] px-2 py-0.5 text-[12px] font-medium text-[#B42318] tabular-nums">
            Proposed v2 · {newly_created_gaps.length} new gap
            {newly_created_gaps.length === 1 ? "" : "s"}
          </span>
        </div>

        <div className="text-[12px] text-[#5C5C57] tabular-nums">
          Effective {formatDisplayDate(repair_example.effective_from)} ·{" "}
          {repair_example.unchanged_past_count} past entries frozen ·{" "}
          {changed_assignments.length} changed cells
        </div>
      </header>

      {/* Baseline & Trigger context strip */}
      <div className="border-b border-[#E4E4E0] bg-[#FFFFFF] px-4 py-2 text-[12px]">
        <div className="text-[#5C5C57]">
          <span className="font-medium text-[#1C1C1A]">Baseline note: </span>
          {repair_example.baseline_note}
        </div>
        <div className="mt-0.5 text-[#5C5C57]">
          <span className="font-medium text-[#1C1C1A]">Change trigger: </span>
          {repair_example.trigger_summary}
        </div>
      </div>

      <div className="flex flex-1 flex-col gap-2 overflow-auto p-2">
        {/* Newly created gaps table */}
        {newly_created_gaps.length > 0 && (
          <div className="shrink-0 overflow-hidden rounded-[6px] border border-[#FECDCA] bg-[#FFFFFF]">
            <div className="border-b border-[#FECDCA] bg-[#FEF3F2] px-3 py-1.5 text-[12px] font-medium text-[#B42318]">
              Newly created coverage gaps ({newly_created_gaps.length})
            </div>
            <table className="w-full border-collapse text-left text-[12px]">
              <thead>
                <tr className="border-b border-[#E4E4E0] bg-[#F7F7F5] text-[#5C5C57]">
                  <th className="px-3 py-1 font-medium">Date</th>
                  <th className="px-3 py-1 font-medium">Brand</th>
                  <th className="px-3 py-1 font-medium">Process</th>
                  <th className="px-3 py-1 font-medium">Required</th>
                  <th className="px-3 py-1 font-medium">Assigned</th>
                  <th className="px-3 py-1 font-medium">Shortfall</th>
                  <th className="px-3 py-1 font-medium">Reason</th>
                </tr>
              </thead>
              <tbody>
                {newly_created_gaps.map((g) => (
                  <tr
                    key={`${g.process_id}-${g.on_date}`}
                    className="border-b border-[#E4E4E0] last:border-b-0"
                  >
                    <td className="px-3 py-1 font-medium tabular-nums">
                      {formatDisplayDate(g.on_date)}
                    </td>
                    <td className="px-3 py-1 font-medium">{g.brand_name}</td>
                    <td className="px-3 py-1">{g.process_type}</td>
                    <td className="px-3 py-1 tabular-nums">{g.required}</td>
                    <td className="px-3 py-1 font-medium text-[#B42318] tabular-nums">
                      {g.actual}
                    </td>
                    <td className="px-3 py-1 font-medium text-[#B42318] tabular-nums">
                      {g.shortfall}
                    </td>
                    <td className="px-3 py-1 text-[#5C5C57]">{g.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* What changed table */}
        <div className="shrink-0 overflow-hidden rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF]">
          <div className="flex items-center justify-between border-b border-[#E4E4E0] bg-[#F7F7F5] px-3 py-1.5">
            <span className="text-[13px] font-medium text-[#1C1C1A]">
              What changed ({sortedChanges.length})
            </span>
            <span className="text-[12px] text-[#5C5C57]">
              Original v1 stays unchanged · Click a row to focus that week below
            </span>
          </div>

          {sortedChanges.length === 0 ? (
            <div className="px-3 py-2 text-[12px] text-[#5C5C57]">
              No assignment changes needed.
            </div>
          ) : (
            <table className="w-full border-collapse text-left text-[12px]">
              <thead>
                <tr className="border-b border-[#E4E4E0] bg-[#FFFFFF] text-[#5C5C57]">
                  <th className="px-3 py-1.5 font-medium">Date</th>
                  <th className="px-3 py-1.5 font-medium">Employee</th>
                  <th className="px-3 py-1.5 font-medium">Before</th>
                  <th className="px-3 py-1.5 font-medium">After</th>
                </tr>
              </thead>
              <tbody>
                {sortedChanges.map((change) => {
                  const emp = employeesById.get(change.employee_id);
                  const beforeText = summarizeAssignmentText(
                    change.previous_status,
                    change.previous_is_weekly_off,
                    change.previous_process_ids,
                    processById,
                  );
                  const afterText = summarizeAssignmentText(
                    change.new_status,
                    change.new_is_weekly_off,
                    change.new_process_ids,
                    processById,
                  );
                  return (
                    <tr
                      key={`${change.employee_id}-${change.on_date}`}
                      onClick={() => focusDateWeek(change.on_date)}
                      className="cursor-pointer border-b border-[#E4E4E0] last:border-b-0 hover:bg-[#F7F7F5]"
                    >
                      <td className="px-3 py-1.5 font-medium tabular-nums">
                        {formatDisplayDate(change.on_date)}
                      </td>
                      <td className="px-3 py-1.5 font-medium text-[#1C1C1A]">
                        {emp?.name ?? `Employee ${change.employee_id}`}
                        {emp ? (
                          <span className="ml-1.5 font-normal text-[#5C5C57]">
                            {emp.pod_name}
                          </span>
                        ) : null}
                      </td>
                      <td className="px-3 py-1.5 text-[#5C5C57]">{beforeText}</td>
                      <td className="px-3 py-1.5 font-medium text-[#9A5B13]">{afterText}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>

        {/* Full-width week grid with Original / Proposed toggle */}
        <div className="flex min-h-[340px] flex-1 flex-col overflow-hidden rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF]">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E4E4E0] bg-[#F7F7F5] px-3 py-1.5">
            <div className="flex items-center gap-2">
              <div
                className="flex rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] p-[2px]"
                role="group"
                aria-label="Roster version toggle"
              >
                <button
                  type="button"
                  onClick={() => setGridView("original")}
                  className={`rounded-[4px] px-2.5 py-0.5 text-[12px] ${
                    gridView === "original"
                      ? "bg-[#F7F7F5] font-medium text-[#1F5C4D]"
                      : "text-[#5C5C57] hover:text-[#1C1C1A]"
                  }`}
                >
                  Original (v1)
                </button>
                <button
                  type="button"
                  onClick={() => setGridView("proposed")}
                  className={`rounded-[4px] px-2.5 py-0.5 text-[12px] ${
                    gridView === "proposed"
                      ? "bg-[#F7F7F5] font-medium text-[#1F5C4D]"
                      : "text-[#5C5C57] hover:text-[#1C1C1A]"
                  }`}
                >
                  Proposed (v2)
                </button>
              </div>

              <div className="flex items-center gap-1">
                <button
                  type="button"
                  disabled={weekIndex <= 0}
                  onClick={() => setWeekIndex((i) => Math.max(0, i - 1))}
                  aria-label="Previous week"
                  className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2 py-0.5 text-[13px] hover:bg-[#F7F7F5] disabled:opacity-40"
                >
                  &lt;
                </button>
                <span className="min-w-[144px] text-center text-[13px] font-medium tabular-nums">
                  {weekWindows[weekIndex]?.label ?? ""}
                </span>
                <button
                  type="button"
                  disabled={weekIndex >= weekWindows.length - 1}
                  onClick={() => setWeekIndex((i) => Math.min(weekWindows.length - 1, i + 1))}
                  aria-label="Next week"
                  className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2 py-0.5 text-[13px] hover:bg-[#F7F7F5] disabled:opacity-40"
                >
                  &gt;
                </button>
              </div>
            </div>

            <div className="flex items-center gap-3">
              <span className="inline-flex items-center gap-1 text-[12px] text-[#5C5C57]">
                <span className="inline-block h-2.5 w-2.5 rounded-[2px] border border-[#9A5B13] bg-[#FEF8EC]" />
                Changed cell (shows Before / After)
              </span>
              <label className="flex cursor-pointer items-center gap-1.5 rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2.5 py-0.5 text-[12px] font-medium text-[#1C1C1A]">
                <input
                  type="checkbox"
                  checked={showChangesOnly}
                  onChange={(e) => setShowChangesOnly(e.target.checked)}
                  className="accent-[#1F5C4D]"
                />
                Changed employees only ({changedEmpIds.size})
              </label>
            </div>
          </div>

          <div className="flex-1 overflow-auto">
            <table className="w-full table-fixed border-separate border-spacing-0 text-left">
              <thead className="sticky top-0 z-20 bg-[#FFFFFF]">
                <tr>
                  <th className="sticky left-0 z-30 w-[164px] border-b border-r border-[#E4E4E0] bg-[#FFFFFF] px-2.5 py-1.5 text-[12px] font-medium text-[#5C5C57]">
                    Employee
                  </th>
                  {visibleDates.map((iso) => {
                    const { weekday, dayMonth } = formatDayHeaderParts(iso);
                    const isFrozen = iso < repair_example.effective_from;
                    return (
                      <th
                        key={iso}
                        className="border-b border-r border-[#E4E4E0] bg-[#FFFFFF] px-2 py-1.5 text-[12px] font-medium text-[#1C1C1A] tabular-nums"
                      >
                        <span>
                          {weekday} {dayMonth}
                        </span>
                        {isFrozen && (
                          <span className="ml-1.5 font-normal text-[#5C5C57]">Frozen</span>
                        )}
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody>
                {visibleEmployees.map((emp) => (
                  <tr key={emp.id} className="bg-[#FFFFFF]">
                    <td className="sticky left-0 z-10 w-[164px] border-b border-r border-[#E4E4E0] bg-[#FFFFFF] px-2.5 py-[3px] align-middle">
                      <div className="truncate text-[13px] font-medium text-[#1C1C1A]">
                        {emp.name}
                      </div>
                      <div className="truncate text-[12px] text-[#5C5C57]">{emp.pod_name}</div>
                    </td>
                    {visibleDates.map((iso) => {
                      const key = `${emp.id}|${iso}`;
                      const isChanged = changedByKey.has(key);
                      const isFrozen = iso < repair_example.effective_from;
                      const origEntry = origDaysByKey.get(key);
                      const propEntry = repDaysByKey.get(key);
                      const activeEntry = activeDaysMap.get(key);

                      if (isChanged) {
                        const beforeTxt = summarizeEntryCompact(origEntry);
                        const afterTxt = summarizeEntryCompact(propEntry);
                        return (
                          <td
                            key={key}
                            title={`Before: ${beforeTxt}\nAfter: ${afterTxt}`}
                            className="border-b border-r border-[#E4E4E0] bg-[#FEF8EC] px-1 py-[3px] align-middle"
                          >
                            <div className="rounded-[4px] border border-[#9A5B13] bg-[#FFFFFF] px-1.5 py-[2px] text-[12px] leading-[14px]">
                              <div className="truncate text-[#5C5C57]">
                                {gridView === "proposed" ? `Before: ${beforeTxt}` : `Original: ${beforeTxt}`}
                              </div>
                              <div className="truncate font-medium text-[#9A5B13]">
                                {gridView === "proposed" ? `After: ${afterTxt}` : `Proposed: ${afterTxt}`}
                              </div>
                            </div>
                          </td>
                        );
                      }

                      if (!activeEntry) {
                        return (
                          <td
                            key={key}
                            className="border-b border-r border-[#E4E4E0] px-1 py-[3px] text-[12px] text-[#5C5C57]"
                          >
                            —
                          </td>
                        );
                      }

                      if (activeEntry.status !== "working") {
                        const offLabel =
                          activeEntry.is_weekly_off && activeEntry.status !== "weekly_off"
                            ? `${OFF_LABELS[activeEntry.status]} · Weekly off`
                            : OFF_LABELS[activeEntry.status];
                        return (
                          <td
                            key={key}
                            className={`border-b border-r border-[#E4E4E0] px-1 py-[3px] align-middle ${
                              isFrozen ? "bg-[#F7F7F5]" : "bg-[#FFFFFF]"
                            }`}
                          >
                            <div className="truncate rounded-[4px] border border-[#E4E4E0] bg-[#F7F7F5] px-1.5 py-1 text-[12px] text-[#5C5C57]">
                              {offLabel}
                            </div>
                          </td>
                        );
                      }

                      const visibleDuties = activeEntry.duties.slice(0, 2);
                      const extra = activeEntry.duties.length - visibleDuties.length;
                      return (
                        <td
                          key={key}
                          className={`border-b border-r border-[#E4E4E0] px-1 py-[3px] align-middle ${
                            isFrozen ? "bg-[#F7F7F5]" : "bg-[#FFFFFF]"
                          }`}
                        >
                          <div className="flex flex-col gap-[2px]">
                            {visibleDuties.map((d, idx) => (
                              <div key={d.process_id} className="flex items-center gap-1">
                                <div className="flex min-w-0 flex-1 items-center justify-between rounded-[4px] border border-[#E4E4E0] border-l-[2px] border-l-[#1F5C4D] bg-[#FFFFFF] px-1.5 py-[1px] text-[12px] leading-[15px]">
                                  <span className="truncate">
                                    {d.brand_name} {d.process_type}
                                  </span>
                                  {d.is_cover && !(idx === 1 && extra > 0) && (
                                    <span className="shrink-0 text-[12px] text-[#5C5C57]">C</span>
                                  )}
                                </div>
                                {idx === 1 && extra > 0 && (
                                  <span className="shrink-0 rounded-[4px] border border-[#E4E4E0] bg-[#F7F7F5] px-1 py-[1px] text-[12px] font-medium leading-[15px] text-[#1F5C4D] tabular-nums">
                                    +{extra}
                                  </span>
                                )}
                              </div>
                            ))}
                          </div>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
