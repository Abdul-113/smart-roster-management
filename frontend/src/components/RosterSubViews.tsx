import type {
  BrandItem,
  CoverageGapItem,
  DailyCoverageSummary,
  EmployeeItem,
  ProcessCoverageEntry,
  ProcessItem,
  PrototypeDataset,
  RosterDayEntry,
  RosterDayStatus,
  ViolationItem,
} from "../types/roster";
import { formatDayHeaderParts, formatDisplayDate } from "../utils/dateUtils";
import {
  resolveProcessDayCoverage,
  type AssignedEmployeeRoleSummary,
  type EmployeeMonthSummary,
} from "../utils/rosterViewUtils";

const OFF_STATUS_LABEL: Record<RosterDayEntry["status"], string> = {
  working: "Working",
  weekly_off: "Weekly off",
  holiday: "Holiday",
  leave: "Leave",
  comp_off: "Comp off",
  inactive: "Inactive",
};

const OFF_STATUS_TONE: Record<RosterDayStatus, string> = {
  working: "border-[#E4E4E0] bg-[#FFFFFF] text-[#1C1C1A]",
  weekly_off: "border-[#E4E4E0] bg-[#F7F7F5] text-[#5C5C57]",
  holiday: "border-[#D7DDD9] bg-[#F2F4F3] text-[#45524C]",
  leave: "border-dashed border-[#C8C8C2] bg-[#F7F7F5] text-[#1C1C1A]",
  comp_off: "border-[#B9D4CC] bg-[#F3F8F6] text-[#1F5C4D]",
  inactive: "border-[#E4E4E0] bg-[#F7F7F5] text-[#5C5C57]/75",
};

interface SharedCellClickHandler {
  (employee: EmployeeItem, dayEntry: RosterDayEntry): void;
}

// ---------------------------------------------------------------------------
// Brand View
// ---------------------------------------------------------------------------

interface BrandRosterViewProps {
  brand: BrandItem | null;
  processes: ProcessItem[];
  assignedEmployees: AssignedEmployeeRoleSummary[];
  visibleDates: string[];
  viewMode: "week" | "month";
  daysByKey: Map<string, RosterDayEntry>;
  dailySummaryByDate: Map<string, DailyCoverageSummary>;
  procCovMap: Map<string, ProcessCoverageEntry>;
  gaps: CoverageGapItem[];
  employeesById: Map<number, EmployeeItem>;
  selectedDate: string | null;
  onSelectDate: (iso: string | null) => void;
  onSelectCell: SharedCellClickHandler;
  dataset: PrototypeDataset;
}

export function BrandRosterView({
  brand,
  processes,
  assignedEmployees,
  visibleDates,
  viewMode,
  daysByKey,
  dailySummaryByDate,
  procCovMap,
  gaps,
  employeesById,
  selectedDate,
  onSelectDate,
  onSelectCell,
  dataset,
}: BrandRosterViewProps) {
  if (!brand) {
    return (
      <div className="flex h-full items-center justify-center p-8 text-[13px] text-[#5C5C57]">
        No brands available in this roster snapshot.
      </div>
    );
  }

  const brandGaps = dataset.primary_roster.coverage_gaps.filter(
    (g) => g.brand_id === brand.id,
  );
  const uncoveredProcessIds = new Set(brandGaps.map((g) => g.process_id));

  return (
    <div className="flex h-full flex-col gap-2 overflow-auto p-2">
      {/* Brand context strip */}
      <div className="shrink-0 rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-3 py-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[14px] font-semibold text-[#1C1C1A]">
              {brand.name}
            </span>
            <span className="rounded-[4px] border border-[#E4E4E0] bg-[#F7F7F5] px-1.5 py-0.5 text-[12px] text-[#5C5C57] tabular-nums">
              {processes.length} process{processes.length === 1 ? "" : "es"} ·{" "}
              {assignedEmployees.length} assigned employee
              {assignedEmployees.length === 1 ? "" : "s"}
            </span>
            {brandGaps.length > 0 ? (
              <span className="rounded-[4px] border border-[#FECDCA] bg-[#FEF3F2] px-1.5 py-0.5 text-[12px] font-medium text-[#B42318] tabular-nums">
                {brandGaps.length} uncovered slot{brandGaps.length === 1 ? "" : "s"}
              </span>
            ) : (
              <span className="rounded-[4px] border border-[#1F5C4D] bg-[#FFFFFF] px-1.5 py-0.5 text-[12px] font-medium text-[#1F5C4D]">
                Fully covered
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-1.5 text-[12px]">
            <span className="text-[#5C5C57]">Assigned:</span>
            {assignedEmployees.length === 0 ? (
              <span className="text-[#5C5C57]">None</span>
            ) : (
              assignedEmployees.map((item) => (
                <span
                  key={item.employee.id}
                  className="rounded-[4px] border border-[#E4E4E0] bg-[#F7F7F5] px-1.5 py-0.5 text-[#1C1C1A]"
                >
                  {item.employee.name} (
                  {item.role === "primary" ? "Primary" : "Backup"})
                </span>
              ))
            )}
          </div>
        </div>
      </div>

      {/* Process daily staffing matrix: Required vs Actual */}
      <div className="shrink-0 overflow-auto rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF]">
        <div className="border-b border-[#E4E4E0] bg-[#F7F7F5] px-3 py-1.5 text-[12px] font-medium text-[#5C5C57]">
          Daily process staffing (required vs actual)
        </div>
        {processes.length === 0 ? (
          <div className="p-4 text-[13px] text-[#5C5C57]">
            No processes defined for {brand.name}.
          </div>
        ) : (
          <table
            className={
              viewMode === "week"
                ? "w-full table-fixed border-separate border-spacing-0 text-left"
                : "w-max min-w-full border-separate border-spacing-0 text-left"
            }
          >
            <thead className="sticky top-0 z-20 bg-[#FFFFFF]">
              <tr>
                <th
                  className={`sticky left-0 z-30 border-b border-r border-[#E4E4E0] bg-[#FFFFFF] px-2.5 py-1.5 text-[12px] font-medium text-[#5C5C57] ${
                    viewMode === "week" ? "w-[176px]" : "w-[176px] min-w-[176px]"
                  }`}
                >
                  Process
                </th>
                {visibleDates.map((iso) => {
                  const { weekday, dayMonth } = formatDayHeaderParts(iso);
                  const summary = dailySummaryByDate.get(iso);
                  return (
                    <th
                      key={iso}
                      className={`border-b border-r border-[#E4E4E0] p-0 text-left align-top ${
                        viewMode === "month" ? "w-[116px] min-w-[116px]" : ""
                      } ${selectedDate === iso ? "bg-[#F7F7F5]" : "bg-[#FFFFFF]"}`}
                    >
                      <button
                        type="button"
                        onClick={() => onSelectDate(selectedDate === iso ? null : iso)}
                        className="flex w-full flex-col px-2 py-1 text-left hover:bg-[#F7F7F5]"
                      >
                        <span className="truncate text-[13px] font-medium text-[#1C1C1A] tabular-nums">
                          {weekday} {dayMonth}
                        </span>
                        {summary?.holiday_name && (
                          <span className="truncate text-[12px] font-normal text-[#5C5C57]">
                            {summary.holiday_name}
                          </span>
                        )}
                      </button>
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody>
              {processes.map((proc) => {
                const procUncovered = uncoveredProcessIds.has(proc.id);
                return (
                  <tr key={proc.id} className="bg-[#FFFFFF]">
                    <td
                      className={`sticky left-0 z-10 border-b border-r border-[#E4E4E0] px-2.5 py-1.5 align-middle ${
                        procUncovered ? "bg-[#FEF3F2]" : "bg-[#FFFFFF]"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-1">
                        <span className="truncate text-[13px] font-medium text-[#1C1C1A]">
                          {proc.type}
                        </span>
                        {procUncovered && (
                          <span className="shrink-0 rounded-[4px] border border-[#FECDCA] bg-[#FFFFFF] px-1 text-[12px] font-medium text-[#B42318]">
                            Gap
                          </span>
                        )}
                      </div>
                      <div className="truncate text-[12px] text-[#5C5C57] tabular-nums">
                        {proc.load_units}u ·{" "}
                        {proc.closed_on_holidays ? "Holiday off" : "Holiday on"}
                      </div>
                    </td>
                    {visibleDates.map((iso) => {
                      const cov = resolveProcessDayCoverage(
                        proc,
                        iso,
                        procCovMap,
                        dataset.primary_roster.days,
                        gaps,
                      );
                      const isUncovered = cov.is_required && cov.shortfall > 0;
                      const staffNames = cov.assigned_employee_ids
                        .map((eid) => employeesById.get(eid)?.name ?? `#${eid}`)
                        .join(", ");

                      if (!cov.is_required) {
                        return (
                          <td
                            key={`${proc.id}-${iso}`}
                            className="border-b border-r border-[#E4E4E0] bg-[#F7F7F5] px-2 py-1.5 align-middle text-[12px] text-[#5C5C57]"
                          >
                            {cov.closed_reason ?? "Not required"}
                          </td>
                        );
                      }

                      return (
                        <td
                          key={`${proc.id}-${iso}`}
                          title={
                            isUncovered
                              ? `${brand.name} ${proc.type}: ${cov.actual}/${cov.required} staffed (short ${cov.shortfall})`
                              : staffNames || undefined
                          }
                          className={`border-b border-r border-[#E4E4E0] px-2 py-1.5 align-middle ${
                            isUncovered ? "bg-[#FEF3F2]" : "bg-[#FFFFFF]"
                          }`}
                        >
                          <div className="flex items-center justify-between gap-1 text-[12px] tabular-nums">
                            <span
                              className={`font-medium ${
                                isUncovered ? "text-[#B42318]" : "text-[#1F5C4D]"
                              }`}
                            >
                              {cov.actual} / {cov.required}
                            </span>
                            {isUncovered && (
                              <span className="font-medium text-[#B42318]">
                                -{cov.shortfall}
                              </span>
                            )}
                          </div>
                          <div className="truncate text-[12px] text-[#5C5C57]">
                            {staffNames || "Unassigned"}
                          </div>
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>

      {/* Assigned Employees Schedules */}
      <div className="min-h-[220px] flex-1 overflow-auto rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF]">
        <div className="border-b border-[#E4E4E0] bg-[#F7F7F5] px-3 py-1.5 text-[12px] font-medium text-[#5C5C57]">
          Assigned employees schedule ({assignedEmployees.length})
        </div>
        {assignedEmployees.length === 0 ? (
          <div className="p-4 text-[13px] text-[#5C5C57]">
            No employees assigned to {brand.name}.
          </div>
        ) : (
          <table
            className={
              viewMode === "week"
                ? "w-full table-fixed border-separate border-spacing-0 text-left"
                : "w-max min-w-full border-separate border-spacing-0 text-left"
            }
          >
            <thead className="sticky top-0 z-20 bg-[#FFFFFF]">
              <tr>
                <th className="sticky left-0 z-30 w-[176px] border-b border-r border-[#E4E4E0] bg-[#FFFFFF] px-2.5 py-1.5 text-[12px] font-medium text-[#5C5C57]">
                  Employee
                </th>
                {visibleDates.map((iso) => {
                  const { weekday, dayMonth } = formatDayHeaderParts(iso);
                  return (
                    <th
                      key={`emp-h-${iso}`}
                      className={`border-b border-r border-[#E4E4E0] bg-[#FFFFFF] px-2 py-1 text-[12px] font-medium text-[#1C1C1A] tabular-nums ${
                        viewMode === "month" ? "w-[116px] min-w-[116px]" : ""
                      }`}
                    >
                      {weekday} {dayMonth}
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody>
              {assignedEmployees.map(({ employee, role }) => (
                <tr key={employee.id} className="bg-[#FFFFFF]">
                  <td className="sticky left-0 z-10 border-b border-r border-[#E4E4E0] bg-[#FFFFFF] px-2.5 py-1 align-middle">
                    <div className="truncate text-[13px] font-medium text-[#1C1C1A]">
                      {employee.name}
                    </div>
                    <div className="truncate text-[12px] text-[#5C5C57]">
                      {employee.pod_name} · {role === "primary" ? "Primary" : "Backup"}
                    </div>
                  </td>
                  {visibleDates.map((iso) => {
                    const entry = daysByKey.get(`${employee.id}|${iso}`);
                    if (!entry) {
                      return (
                        <td
                          key={`${employee.id}-${iso}`}
                          className="border-b border-r border-[#E4E4E0] px-1.5 py-1 text-[12px] text-[#5C5C57]"
                        >
                          —
                        </td>
                      );
                    }
                    if (entry.status !== "working") {
                      const label =
                        entry.is_weekly_off && entry.status !== "weekly_off"
                          ? `${OFF_STATUS_LABEL[entry.status]} · Weekly off`
                          : OFF_STATUS_LABEL[entry.status];
                      return (
                        <td
                          key={`${employee.id}-${iso}`}
                          className="border-b border-r border-[#E4E4E0] px-1 py-1 align-middle"
                        >
                          <button
                            type="button"
                            onClick={() => onSelectCell(employee, entry)}
                            className={`flex h-[28px] w-full items-center rounded-[4px] border px-1.5 text-left text-[12px] transition-colors hover:border-[#1F5C4D] ${OFF_STATUS_TONE[entry.status]}`}
                          >
                            <span className="truncate">{label}</span>
                          </button>
                        </td>
                      );
                    }
                    const brandDuties = entry.duties.filter(
                      (d) => d.brand_id === brand.id,
                    );
                    const displayDuties =
                      brandDuties.length > 0 ? brandDuties : entry.duties.slice(0, 2);
                    return (
                      <td
                        key={`${employee.id}-${iso}`}
                        className="border-b border-r border-[#E4E4E0] px-1 py-1 align-middle"
                      >
                        <button
                          type="button"
                          onClick={() => onSelectCell(employee, entry)}
                          className="flex w-full flex-col gap-[2px] text-left"
                        >
                          {displayDuties.slice(0, 2).map((d, idx) => (
                            <div key={d.process_id} className="flex items-center gap-1">
                              <div
                                className={`min-w-0 flex-1 truncate rounded-[4px] border border-[#E4E4E0] border-l-[2px] px-1.5 py-[1px] text-[12px] ${
                                  d.brand_id === brand.id
                                    ? "border-l-[#1F5C4D] bg-[#FFFFFF] font-medium text-[#1C1C1A]"
                                    : "border-l-[#E4E4E0] bg-[#F7F7F5] text-[#5C5C57]"
                                }`}
                              >
                                {d.brand_name} {d.process_type}
                              </div>
                              {idx === 1 && displayDuties.length > 2 && (
                                <span className="shrink-0 rounded-[4px] border border-[#E4E4E0] bg-[#F7F7F5] px-1 py-[1px] text-[12px] font-medium text-[#1F5C4D] tabular-nums">
                                  +{displayDuties.length - 2}
                                </span>
                              )}
                            </div>
                          ))}
                        </button>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Process View
// ---------------------------------------------------------------------------

interface ProcessRosterViewProps {
  process: ProcessItem | null;
  eligibleEmployees: AssignedEmployeeRoleSummary[];
  visibleDates: string[];
  viewMode: "week" | "month";
  daysByKey: Map<string, RosterDayEntry>;
  dailySummaryByDate: Map<string, DailyCoverageSummary>;
  procCovMap: Map<string, ProcessCoverageEntry>;
  gaps: CoverageGapItem[];
  selectedDate: string | null;
  onSelectDate: (iso: string | null) => void;
  onSelectCell: SharedCellClickHandler;
  dataset: PrototypeDataset;
}

export function ProcessRosterView({
  process,
  eligibleEmployees,
  visibleDates,
  viewMode,
  daysByKey,
  dailySummaryByDate,
  procCovMap,
  gaps,
  selectedDate,
  onSelectDate,
  onSelectCell,
  dataset,
}: ProcessRosterViewProps) {
  if (!process) {
    return (
      <div className="flex h-full items-center justify-center p-8 text-[13px] text-[#5C5C57]">
        Select a brand and process to view staffing coverage and eligible staff.
      </div>
    );
  }

  const procGaps = dataset.primary_roster.coverage_gaps.filter(
    (g) => g.process_id === process.id,
  );

  return (
    <div className="flex h-full flex-col gap-2 overflow-auto p-2">
      {/* Process context strip */}
      <div className="shrink-0 rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-3 py-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[14px] font-semibold text-[#1C1C1A]">
              {process.brand_name} · {process.type}
            </span>
            <span className="rounded-[4px] border border-[#E4E4E0] bg-[#F7F7F5] px-1.5 py-0.5 text-[12px] text-[#5C5C57] tabular-nums">
              {process.load_units} units · {process.shift_name}
            </span>
            <span className="rounded-[4px] border border-[#E4E4E0] bg-[#F7F7F5] px-1.5 py-0.5 text-[12px] text-[#5C5C57]">
              {process.closed_on_holidays
                ? "Closed on public holidays"
                : "Operational on public holidays"}
            </span>
            {procGaps.length > 0 ? (
              <span className="rounded-[4px] border border-[#FECDCA] bg-[#FEF3F2] px-1.5 py-0.5 text-[12px] font-medium text-[#B42318] tabular-nums">
                {procGaps.length} uncovered operational day
                {procGaps.length === 1 ? "" : "s"}
              </span>
            ) : (
              <span className="rounded-[4px] border border-[#1F5C4D] bg-[#FFFFFF] px-1.5 py-0.5 text-[12px] font-medium text-[#1F5C4D]">
                All operational days covered
              </span>
            )}
          </div>

          <div className="text-[12px] text-[#5C5C57] tabular-nums">
            {eligibleEmployees.length} eligible employee
            {eligibleEmployees.length === 1 ? "" : "s"}
          </div>
        </div>
      </div>

      {/* Main process coverage & eligible employee grid */}
      <div className="min-h-0 flex-1 overflow-auto rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF]">
        <table
          className={
            viewMode === "week"
              ? "w-full table-fixed border-separate border-spacing-0 text-left"
              : "w-max min-w-full border-separate border-spacing-0 text-left"
          }
        >
          <thead className="sticky top-0 z-20 bg-[#FFFFFF]">
            <tr>
              <th className="sticky left-0 z-30 w-[176px] border-b border-r border-[#E4E4E0] bg-[#FFFFFF] px-2.5 py-1.5 text-[12px] font-medium text-[#5C5C57]">
                Coverage / Staff
              </th>
              {visibleDates.map((iso) => {
                const { weekday, dayMonth } = formatDayHeaderParts(iso);
                const summary = dailySummaryByDate.get(iso);
                return (
                  <th
                    key={iso}
                    className={`border-b border-r border-[#E4E4E0] p-0 text-left align-top ${
                      viewMode === "month" ? "w-[116px] min-w-[116px]" : ""
                    } ${selectedDate === iso ? "bg-[#F7F7F5]" : "bg-[#FFFFFF]"}`}
                  >
                    <button
                      type="button"
                      onClick={() => onSelectDate(selectedDate === iso ? null : iso)}
                      className="flex w-full flex-col px-2 py-1 text-left hover:bg-[#F7F7F5]"
                    >
                      <span className="truncate text-[13px] font-medium text-[#1C1C1A] tabular-nums">
                        {weekday} {dayMonth}
                      </span>
                      {summary?.holiday_name && (
                        <span className="truncate text-[12px] font-normal text-[#5C5C57]">
                          {summary.holiday_name}
                        </span>
                      )}
                    </button>
                  </th>
                );
              })}
            </tr>

            {/* Required vs Actual row */}
            <tr className="bg-[#F7F7F5]">
              <th className="sticky left-0 z-30 border-b border-r border-[#E4E4E0] bg-[#F7F7F5] px-2.5 py-1 text-left text-[12px] font-medium text-[#5C5C57]">
                Req vs Actual
              </th>
              {visibleDates.map((iso) => {
                const cov = resolveProcessDayCoverage(
                  process,
                  iso,
                  procCovMap,
                  dataset.primary_roster.days,
                  gaps,
                );
                const isGap = cov.is_required && cov.shortfall > 0;
                return (
                  <th
                    key={`req-${iso}`}
                    className={`border-b border-r border-[#E4E4E0] px-2 py-1 text-left text-[12px] tabular-nums ${
                      isGap
                        ? "bg-[#FEF3F2] font-medium text-[#B42318]"
                        : !cov.is_required
                          ? "bg-[#F7F7F5] font-normal text-[#5C5C57]"
                          : "bg-[#F7F7F5] font-medium text-[#1F5C4D]"
                    }`}
                  >
                    {!cov.is_required
                      ? cov.closed_reason ?? "Off"
                      : isGap
                        ? `${cov.actual} / ${cov.required} (short ${cov.shortfall})`
                        : `${cov.actual} / ${cov.required} covered`}
                  </th>
                );
              })}
            </tr>

            {/* Unavailable assigned employees row */}
            <tr className="bg-[#FFFFFF]">
              <th className="sticky left-0 z-30 border-b border-r border-[#E4E4E0] bg-[#FFFFFF] px-2.5 py-1 text-left text-[12px] font-medium text-[#5C5C57]">
                Unavailable staff
              </th>
              {visibleDates.map((iso) => {
                const cov = resolveProcessDayCoverage(
                  process,
                  iso,
                  procCovMap,
                  dataset.primary_roster.days,
                  gaps,
                );
                const list = cov.unavailable_employees;
                const txt =
                  !cov.is_required
                    ? "—"
                    : list.length === 0
                      ? "None"
                      : list
                          .map((u) => `${u.employee_name} (${u.reason})`)
                          .join("; ");
                return (
                  <th
                    key={`unav-${iso}`}
                    title={txt}
                    className={`border-b border-r border-[#E4E4E0] px-2 py-1 text-left text-[12px] font-normal ${
                      list.length > 0 && cov.is_required
                        ? "bg-[#FEF8EC] text-[#9A5B13]"
                        : "bg-[#FFFFFF] text-[#5C5C57]"
                    }`}
                  >
                    <div className="truncate">{txt}</div>
                  </th>
                );
              })}
            </tr>
          </thead>

          <tbody>
            {eligibleEmployees.length === 0 ? (
              <tr>
                <td
                  colSpan={visibleDates.length + 1}
                  className="p-6 text-center text-[13px] text-[#5C5C57]"
                >
                  No eligible employees assigned to {process.brand_name} {process.type}.
                </td>
              </tr>
            ) : (
              eligibleEmployees.map(({ employee, role }) => (
                <tr key={employee.id} className="bg-[#FFFFFF]">
                  <td className="sticky left-0 z-10 border-b border-r border-[#E4E4E0] bg-[#FFFFFF] px-2.5 py-1 align-middle">
                    <div className="truncate text-[13px] font-medium text-[#1C1C1A]">
                      {employee.name}
                    </div>
                    <div className="truncate text-[12px] text-[#5C5C57]">
                      {employee.pod_name} · {role === "primary" ? "Primary" : "Backup"}
                    </div>
                  </td>
                  {visibleDates.map((iso) => {
                    const entry = daysByKey.get(`${employee.id}|${iso}`);
                    if (!entry) {
                      return (
                        <td
                          key={`${employee.id}-${iso}`}
                          className="border-b border-r border-[#E4E4E0] px-1.5 py-1 text-[12px] text-[#5C5C57]"
                        >
                          —
                        </td>
                      );
                    }
                    if (entry.status !== "working") {
                      const label =
                        entry.is_weekly_off && entry.status !== "weekly_off"
                          ? `${OFF_STATUS_LABEL[entry.status]} · Weekly off`
                          : OFF_STATUS_LABEL[entry.status];
                      return (
                        <td
                          key={`${employee.id}-${iso}`}
                          className="border-b border-r border-[#E4E4E0] px-1 py-1 align-middle"
                        >
                          <button
                            type="button"
                            onClick={() => onSelectCell(employee, entry)}
                            className={`flex h-[28px] w-full items-center rounded-[4px] border px-1.5 text-left text-[12px] transition-colors hover:border-[#1F5C4D] ${OFF_STATUS_TONE[entry.status]}`}
                          >
                            <span className="truncate">{label}</span>
                          </button>
                        </td>
                      );
                    }

                    const coversThisProcess = entry.duties.some(
                      (d) => d.process_id === process.id,
                    );
                    const sortedDuties = [...entry.duties].sort(
                      (a, b) =>
                        Number(b.process_id === process.id) -
                        Number(a.process_id === process.id),
                    );
                    return (
                      <td
                        key={`${employee.id}-${iso}`}
                        className="border-b border-r border-[#E4E4E0] px-1 py-1 align-middle"
                      >
                        <button
                          type="button"
                          onClick={() => onSelectCell(employee, entry)}
                          className="flex w-full flex-col gap-[2px] text-left"
                        >
                          {sortedDuties.slice(0, 2).map((d, idx) => (
                            <div key={d.process_id} className="flex items-center gap-1">
                              <div
                                className={`min-w-0 flex-1 truncate rounded-[4px] border border-[#E4E4E0] border-l-[2px] px-1.5 py-[1px] text-[12px] ${
                                  d.process_id === process.id
                                    ? "border-l-[#1F5C4D] bg-[#FFFFFF] font-medium text-[#1C1C1A]"
                                    : "border-l-[#E4E4E0] bg-[#F7F7F5] text-[#5C5C57]"
                                }`}
                              >
                                {d.brand_name} {d.process_type}
                              </div>
                              {idx === 1 && sortedDuties.length > 2 && (
                                <span className="shrink-0 rounded-[4px] border border-[#E4E4E0] bg-[#F7F7F5] px-1 py-[1px] text-[12px] font-medium text-[#1F5C4D] tabular-nums">
                                  +{sortedDuties.length - 2}
                                </span>
                              )}
                            </div>
                          ))}
                          {!coversThisProcess && sortedDuties.length === 0 && (
                            <div className="rounded-[4px] border border-[#E4E4E0] bg-[#F7F7F5] px-1.5 py-[1px] text-[12px] text-[#5C5C57]">
                              Working (other)
                            </div>
                          )}
                        </button>
                      </td>
                    );
                  })}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Employee View
// ---------------------------------------------------------------------------

interface EmployeeRosterViewProps {
  employee: EmployeeItem | null;
  summary: EmployeeMonthSummary | null;
  dates: string[];
  daysByKey: Map<string, RosterDayEntry>;
  dailySummaryByDate: Map<string, DailyCoverageSummary>;
  violationsByEmpDate: Map<string, ViolationItem[]>;
  processesById: Map<number, ProcessItem>;
  onSelectCell: SharedCellClickHandler;
  dataset: PrototypeDataset;
}

export function EmployeeRosterView({
  employee,
  summary,
  dates,
  daysByKey,
  dailySummaryByDate,
  violationsByEmpDate,
  processesById,
  onSelectCell,
  dataset,
}: EmployeeRosterViewProps) {
  if (!employee || !summary) {
    return (
      <div className="flex h-full items-center justify-center p-8 text-[13px] text-[#5C5C57]">
        Select an employee to view their monthly schedule.
      </div>
    );
  }

  const assignedProcessLabels = summary.assignedProcessIds
    .map((pid) => processesById.get(pid))
    .filter((p): p is ProcessItem => Boolean(p))
    .map((p) => `${p.brand_name} · ${p.type}`);

  const empGaps = dataset.primary_roster.coverage_gaps.filter((g) =>
    summary.assignedProcessIds.includes(g.process_id),
  );

  return (
    <div className="flex h-full flex-col gap-2 overflow-auto p-2">
      {/* Employee summary strip */}
      <div className="shrink-0 rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-3 py-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[14px] font-semibold text-[#1C1C1A]">
                {employee.name}
              </span>
              <span className="text-[12px] text-[#5C5C57]">
                {employee.pod_name} · Daily capacity {employee.daily_capacity}u
              </span>
            </div>
            <div className="mt-0.5 text-[12px] text-[#5C5C57]">
              Eligible processes:{" "}
              {assignedProcessLabels.length > 0
                ? assignedProcessLabels.join(", ")
                : "None"}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-1.5 text-[12px] tabular-nums">
            <span className="rounded-[4px] border border-[#1F5C4D] bg-[#FFFFFF] px-2 py-0.5 font-medium text-[#1F5C4D]">
              Working: {summary.workingDays}
            </span>
            <span className="rounded-[4px] border border-[#E4E4E0] bg-[#F7F7F5] px-2 py-0.5 text-[#1C1C1A]">
              Weekly offs: {summary.weeklyOffs}
            </span>
            <span className="rounded-[4px] border border-[#E4E4E0] bg-[#F7F7F5] px-2 py-0.5 text-[#1C1C1A]">
              Holidays: {summary.holidays}
            </span>
            <span className="rounded-[4px] border border-[#E4E4E0] bg-[#F7F7F5] px-2 py-0.5 text-[#1C1C1A]">
              Leaves: {summary.leaves}
            </span>
            <span className="rounded-[4px] border border-[#E4E4E0] bg-[#F7F7F5] px-2 py-0.5 text-[#1C1C1A]">
              Comp offs: {summary.compOffs}
            </span>
            {empGaps.length > 0 ? (
              <span className="rounded-[4px] border border-[#FECDCA] bg-[#FEF3F2] px-2 py-0.5 font-medium text-[#B42318]">
                {empGaps.length} assigned process gap{empGaps.length === 1 ? "" : "s"}
              </span>
            ) : dataset.primary_roster.coverage_gaps.length > 0 ? (
              <span className="rounded-[4px] border border-[#FECDCA] bg-[#FEF3F2] px-2 py-0.5 font-medium text-[#B42318]">
                {dataset.primary_roster.coverage_gaps.length} roster gap
                {dataset.primary_roster.coverage_gaps.length === 1 ? "" : "s"} elsewhere
              </span>
            ) : (
              <span className="rounded-[4px] border border-[#1F5C4D] bg-[#FFFFFF] px-2 py-0.5 font-medium text-[#1F5C4D]">
                0 roster gaps
              </span>
            )}
          </div>
        </div>
      </div>

      {/* Day-by-day employee schedule table */}
      <div className="min-h-0 flex-1 overflow-auto rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF]">
        <table className="w-full border-collapse text-left text-[12px]">
          <thead className="sticky top-0 z-10 bg-[#F7F7F5] text-[#5C5C57]">
            <tr className="border-b border-[#E4E4E0]">
              <th className="px-3 py-1.5 font-medium">Date</th>
              <th className="px-3 py-1.5 font-medium">Status</th>
              <th className="px-3 py-1.5 font-medium">Weekly off</th>
              <th className="px-3 py-1.5 font-medium">Load</th>
              <th className="px-3 py-1.5 font-medium">Brand & process allocations</th>
              <th className="px-3 py-1.5 font-medium">Gaps & notes</th>
            </tr>
          </thead>
          <tbody>
            {dates.map((iso) => {
              const entry = daysByKey.get(`${employee.id}|${iso}`);
              const daySum = dailySummaryByDate.get(iso);
              const dateGaps =
                daySum?.gaps.filter((g) =>
                  summary.assignedProcessIds.includes(g.process_id),
                ) ?? [];
              const empViols = (
                violationsByEmpDate.get(`${employee.id}|${iso}`) ?? []
              ).filter((v) => v.code !== "C1_COVERAGE_SHORTFALL");

              return (
                <tr
                  key={iso}
                  onClick={() => {
                    if (entry) onSelectCell(employee, entry);
                  }}
                  className={`border-b border-[#E4E4E0] last:border-b-0 ${
                    entry ? "cursor-pointer hover:bg-[#F7F7F5]" : ""
                  } ${dateGaps.length > 0 ? "bg-[#FEF3F2]/50" : "bg-[#FFFFFF]"}`}
                >
                  <td className="whitespace-nowrap px-3 py-1.5 font-medium text-[#1C1C1A] tabular-nums">
                    {formatDisplayDate(iso)}
                    {daySum?.holiday_name && (
                      <span className="ml-1.5 font-normal text-[#5C5C57]">
                        · {daySum.holiday_name}
                      </span>
                    )}
                  </td>
                  <td className="whitespace-nowrap px-3 py-1.5">
                    {entry ? (
                      <span
                        className={`inline-block rounded-[4px] border px-1.5 py-0.5 font-medium ${
                          entry.status === "working"
                            ? "border-[#B9D4CC] bg-[#F3F8F6] text-[#1F5C4D]"
                            : OFF_STATUS_TONE[entry.status]
                        }`}
                      >
                        {OFF_STATUS_LABEL[entry.status]}
                      </span>
                    ) : (
                      "—"
                    )}
                  </td>
                  <td className="whitespace-nowrap px-3 py-1.5 text-[#5C5C57]">
                    {entry?.is_weekly_off ? "Designated" : "—"}
                  </td>
                  <td className="whitespace-nowrap px-3 py-1.5 tabular-nums text-[#1C1C1A]">
                    {entry ? (
                      <div className="flex items-center gap-2">
                        <span>
                          {entry.load_units} / {entry.daily_capacity}u
                        </span>
                        <span className="inline-block h-1.5 w-10 overflow-hidden rounded-[2px] bg-[#E4E4E0]">
                          <span
                            className={`block h-full ${
                              entry.load_units > entry.daily_capacity
                                ? "bg-[#9A5B13]"
                                : "bg-[#1F5C4D]"
                            }`}
                            style={{
                              width: `${
                                entry.daily_capacity > 0
                                  ? Math.min(100, Math.round((entry.load_units / entry.daily_capacity) * 100))
                                  : 0
                              }%`,
                            }}
                          />
                        </span>
                      </div>
                    ) : (
                      "—"
                    )}
                  </td>
                  <td className="px-3 py-1.5">
                    {!entry || entry.duties.length === 0 ? (
                      <span className="text-[#5C5C57]">—</span>
                    ) : (
                      <div className="flex flex-wrap gap-1">
                        {entry.duties.map((d) => (
                          <span
                            key={d.process_id}
                            className="rounded-[4px] border border-[#E4E4E0] border-l-[2px] border-l-[#1F5C4D] bg-[#FFFFFF] px-1.5 py-0.5 text-[#1C1C1A]"
                          >
                            {d.brand_name} · {d.process_type} ({d.load_units}u
                            {d.is_cover ? ", Cover" : ""})
                          </span>
                        ))}
                      </div>
                    )}
                  </td>
                  <td className="px-3 py-1.5">
                    {dateGaps.length > 0 ? (
                      <div className="font-medium text-[#B42318]">
                        {dateGaps
                          .map(
                            (g) =>
                              `${g.brand_name} ${g.process_type}, short ${g.shortfall}`,
                          )
                          .join("; ")}
                      </div>
                    ) : empViols.length > 0 ? (
                      <div className="text-[#9A5B13]">
                        {empViols.map((v) => v.message).join("; ")}
                      </div>
                    ) : entry?.locked ? (
                      <span className="text-[#5C5C57]">Locked</span>
                    ) : (
                      <span className="text-[#5C5C57]">—</span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
