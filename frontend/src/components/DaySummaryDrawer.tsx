import { useEffect, useState } from "react";
import type {
  DailyCoverageSummary,
  EmployeeItem,
  RosterDayEntry,
} from "../types/roster";
import { formatDisplayDate } from "../utils/dateUtils";

interface DaySummaryDrawerProps {
  summary: DailyCoverageSummary;
  employeesById: Map<number, EmployeeItem>;
  daysByKey: Map<string, RosterDayEntry>;
  onSelectEmployeeDay: (employee: EmployeeItem, dayEntry: RosterDayEntry) => void;
  onClose: () => void;
}

const OFF_LABELS: Record<RosterDayEntry["status"], string> = {
  working: "Working",
  weekly_off: "Weekly off",
  holiday: "Holiday",
  leave: "Leave",
  comp_off: "Comp off",
  inactive: "Inactive",
};

export function DaySummaryDrawer({
  summary,
  employeesById,
  daysByKey,
  onSelectEmployeeDay,
  onClose,
}: DaySummaryDrawerProps) {
  const [tab, setTab] = useState<"working" | "off">("working");

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  const workingRows = summary.working_employee_ids
    .map((id) => ({
      employee: employeesById.get(id),
      entry: daysByKey.get(`${id}|${summary.on_date}`),
    }))
    .filter((item): item is { employee: EmployeeItem; entry: RosterDayEntry } =>
      Boolean(item.employee && item.entry),
    );

  const offIds = [
    ...summary.leave_employee_ids,
    ...summary.comp_off_employee_ids,
    ...summary.holiday_employee_ids,
    ...summary.weekly_off_employee_ids,
  ];
  const offRows = offIds
    .map((id) => ({
      employee: employeesById.get(id),
      entry: daysByKey.get(`${id}|${summary.on_date}`),
    }))
    .filter((item): item is { employee: EmployeeItem; entry: RosterDayEntry } =>
      Boolean(item.employee && item.entry),
    );

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-[#1C1C1A]/20"
      onClick={onClose}
    >
      <div
        className="flex h-full w-[420px] max-w-full flex-col border-l border-[#E4E4E0] bg-[#FFFFFF] shadow-[0_8px_24px_rgba(28,28,26,0.14)]"
        role="dialog"
        aria-modal="true"
        aria-label="Day staffing breakdown"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between border-b border-[#E4E4E0] px-4 py-3">
          <div>
            <div className="text-[14px] font-semibold text-[#1C1C1A]">
              {formatDisplayDate(summary.on_date)}
            </div>
            <div className="text-[12px] text-[#5C5C57] tabular-nums">
              {summary.holiday_name ? `${summary.holiday_name} · ` : ""}
              {summary.covered_process_count}/{summary.required_process_count} processes covered
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2.5 py-1 text-[12px] font-medium text-[#1C1C1A] transition-colors hover:bg-[#F7F7F5]"
          >
            Close
          </button>
        </div>

      <div className="grid grid-cols-4 gap-1 border-b border-[#E4E4E0] bg-[#F7F7F5] px-4 py-2 text-[12px] tabular-nums">
        <div>
          <span className="text-[#5C5C57]">Working </span>
          <span className="font-semibold text-[#1C1C1A]">{workingRows.length}</span>
        </div>
        <div>
          <span className="text-[#5C5C57]">Off </span>
          <span className="font-semibold text-[#1C1C1A]">
            {summary.weekly_off_employee_ids.length + summary.holiday_employee_ids.length}
          </span>
        </div>
        <div>
          <span className="text-[#5C5C57]">Leave </span>
          <span className="font-semibold text-[#1C1C1A]">
            {summary.leave_employee_ids.length + summary.comp_off_employee_ids.length}
          </span>
        </div>
        <div>
          <span className="text-[#5C5C57]">Gaps </span>
          <span
            className={`font-semibold ${
              summary.gap_count > 0 ? "text-[#B42318]" : "text-[#1F5C4D]"
            }`}
          >
            {summary.gap_count}
          </span>
        </div>
      </div>

      <div className="flex flex-1 flex-col gap-3 overflow-y-auto p-4">
        {summary.gaps.length > 0 && (
          <div className="flex flex-col gap-2">
            <div className="text-[13px] font-medium text-[#B42318]">
              Coverage gaps ({summary.gaps.length})
            </div>
            {summary.gaps.map((gap) => (
              <div
                key={`${gap.process_id}-${gap.on_date}`}
                className="rounded-[6px] border border-[#FECDCA] bg-[#FEF3F2] p-3 text-[12px]"
              >
                <div className="flex items-center justify-between font-medium text-[#B42318] tabular-nums">
                  <span>
                    {gap.brand_name} · {gap.process_type}
                  </span>
                  <span>
                    {gap.actual}/{gap.required} staff (-{gap.shortfall})
                  </span>
                </div>
                <div className="mt-1 text-[#1C1C1A]">{gap.reason}</div>
                {gap.cannot_cover_reasons.length > 0 && (
                  <div className="mt-1.5 text-[#5C5C57]">
                    {gap.cannot_cover_reasons
                      .map((item) => `${item.employee_name}: ${item.reason}`)
                      .join(" · ")}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}

        <div className="flex rounded-[6px] border border-[#E4E4E0] bg-[#F7F7F5] p-[2px]">
          <button
            type="button"
            onClick={() => setTab("working")}
            className={`flex-1 rounded-[4px] px-2 py-1 text-[12px] tabular-nums ${
              tab === "working"
                ? "bg-[#FFFFFF] font-medium text-[#1F5C4D]"
                : "text-[#5C5C57] hover:text-[#1C1C1A]"
            }`}
          >
            Working ({workingRows.length})
          </button>
          <button
            type="button"
            onClick={() => setTab("off")}
            className={`flex-1 rounded-[4px] px-2 py-1 text-[12px] tabular-nums ${
              tab === "off"
                ? "bg-[#FFFFFF] font-medium text-[#1F5C4D]"
                : "text-[#5C5C57] hover:text-[#1C1C1A]"
            }`}
          >
            Off and leave ({offRows.length})
          </button>
        </div>

        {tab === "working" ? (
          <div className="flex flex-col gap-1.5">
            {workingRows.map(({ employee, entry }) => (
              <button
                key={employee.id}
                type="button"
                onClick={() => onSelectEmployeeDay(employee, entry)}
                className="flex items-start justify-between rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-3 py-2 text-left hover:bg-[#F7F7F5]"
              >
                <div className="min-w-0 pr-2">
                  <div className="text-[13px] font-medium text-[#1C1C1A]">{employee.name}</div>
                  <div className="truncate text-[12px] text-[#5C5C57]">
                    {entry.duties.map((d) => `${d.brand_name} · ${d.process_type}`).join(", ")}
                  </div>
                </div>
                <span className="shrink-0 text-[12px] font-medium text-[#1C1C1A] tabular-nums">
                  {entry.load_units}/{entry.daily_capacity}
                </span>
              </button>
            ))}
          </div>
        ) : (
          <div className="flex flex-col gap-1.5">
            {offRows.map(({ employee, entry }) => (
              <button
                key={employee.id}
                type="button"
                onClick={() => onSelectEmployeeDay(employee, entry)}
                className="flex items-center justify-between rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-3 py-2 text-left hover:bg-[#F7F7F5]"
              >
                <div>
                  <div className="text-[13px] font-medium text-[#1C1C1A]">{employee.name}</div>
                  <div className="text-[12px] text-[#5C5C57]">{employee.pod_name}</div>
                </div>
                <span className="rounded-[6px] border border-[#E4E4E0] bg-[#F7F7F5] px-2 py-0.5 text-[12px] text-[#1C1C1A]">
                  {OFF_LABELS[entry.status]}
                  {entry.is_weekly_off && entry.status !== "weekly_off" ? " · Weekly off" : ""}
                </span>
              </button>
            ))}
          </div>
        )}
      </div>
      </div>
    </div>
  );
}
