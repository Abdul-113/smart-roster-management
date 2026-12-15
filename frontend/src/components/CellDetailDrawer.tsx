import type { EmployeeItem, RosterDayEntry, ViolationItem } from "../types/roster";
import { formatDisplayDate } from "../utils/dateUtils";

interface CellDetailDrawerProps {
  employee: EmployeeItem;
  dayEntry: RosterDayEntry;
  violations: ViolationItem[];
  onClose: () => void;
}

const STATUS_LABELS: Record<RosterDayEntry["status"], string> = {
  working: "Working",
  weekly_off: "Weekly off",
  holiday: "Public holiday",
  leave: "Approved leave",
  comp_off: "Comp off",
  inactive: "Inactive",
};

export function CellDetailDrawer({
  employee,
  dayEntry,
  violations,
  onClose,
}: CellDetailDrawerProps) {
  const loadPct =
    dayEntry.daily_capacity > 0
      ? Math.min(100, Math.round((dayEntry.load_units / dayEntry.daily_capacity) * 100))
      : 0;
  const overCapacity = dayEntry.load_units > dayEntry.daily_capacity;

  return (
    <div
      className="fixed inset-y-0 right-0 z-50 flex w-[380px] flex-col border-l border-[#E4E4E0] bg-[#FFFFFF] shadow-[0_8px_24px_rgba(28,28,26,0.14)]"
      role="dialog"
      aria-label="Assignment details"
    >
      <div className="flex items-start justify-between border-b border-[#E4E4E0] px-4 py-3">
        <div>
          <div className="text-[14px] font-semibold text-[#1C1C1A]">{employee.name}</div>
          <div className="text-[12px] text-[#5C5C57] tabular-nums">
            {employee.pod_name} · {formatDisplayDate(dayEntry.on_date)}
          </div>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2.5 py-1 text-[12px] text-[#1C1C1A] hover:bg-[#F7F7F5]"
        >
          Close
        </button>
      </div>

      <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-4">
        <div className="grid grid-cols-2 gap-2 rounded-[6px] border border-[#E4E4E0] bg-[#F7F7F5] p-3">
          <div>
            <div className="text-[12px] text-[#5C5C57]">Day status</div>
            <div className="text-[13px] font-medium text-[#1C1C1A]">
              {STATUS_LABELS[dayEntry.status]}
            </div>
          </div>
          <div>
            <div className="text-[12px] text-[#5C5C57]">Weekly off flag</div>
            <div className="text-[13px] font-medium text-[#1C1C1A]">
              {dayEntry.is_weekly_off ? "Designated" : "No"}
            </div>
          </div>
          <div>
            <div className="text-[12px] text-[#5C5C57]">Manual lock</div>
            <div className="text-[13px] font-medium text-[#1C1C1A]">
              {dayEntry.locked ? "Locked" : "Unlocked"}
            </div>
          </div>
          <div>
            <div className="text-[12px] text-[#5C5C57]">Daily workload</div>
            <div
              className={`text-[13px] font-medium tabular-nums ${
                overCapacity ? "text-[#9A5B13]" : "text-[#1C1C1A]"
              }`}
            >
              {dayEntry.load_units} / {dayEntry.daily_capacity} units
            </div>
          </div>
        </div>

        <div>
          <div className="mb-1 flex items-center justify-between text-[12px] text-[#5C5C57] tabular-nums">
            <span>Capacity utilization</span>
            <span>{loadPct}%</span>
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-[6px] bg-[#E4E4E0]">
            <div
              className={`h-full ${overCapacity ? "bg-[#9A5B13]" : "bg-[#1F5C4D]"}`}
              style={{ width: `${loadPct}%` }}
            />
          </div>
        </div>

        <div>
          <div className="mb-2 flex items-center justify-between">
            <span className="text-[13px] font-medium text-[#1C1C1A]">
              Process allocations ({dayEntry.duties.length})
            </span>
          </div>

          {dayEntry.duties.length === 0 ? (
            <div className="rounded-[6px] border border-[#E4E4E0] bg-[#F7F7F5] p-3 text-[12px] text-[#5C5C57]">
              No process duties assigned on this date.
            </div>
          ) : (
            <div className="flex flex-col gap-2">
              {dayEntry.duties.map((duty) => (
                <div
                  key={duty.process_id}
                  className="flex items-center justify-between rounded-[6px] border border-[#E4E4E0] border-l-[3px] border-l-[#1F5C4D] bg-[#FFFFFF] px-3 py-2"
                >
                  <div>
                    <div className="text-[13px] font-medium text-[#1C1C1A]">
                      {duty.brand_name} · {duty.process_type}
                    </div>
                    <div className="text-[12px] text-[#5C5C57]">
                      {duty.is_cover ? "Backup cover" : "Primary assignment"}
                      {duty.locked ? " · Locked" : ""}
                    </div>
                  </div>
                  <div className="text-[12px] font-medium text-[#1C1C1A] tabular-nums">
                    {duty.load_units} units
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        {violations.length > 0 && (
          <div>
            <div className="mb-2 text-[13px] font-medium text-[#1C1C1A]">
              Validation notes ({violations.length})
            </div>
            <div className="flex flex-col gap-2">
              {violations.map((v) => {
                const isGapOrHard =
                  v.severity === "HARD" || v.code === "C1_COVERAGE_SHORTFALL";
                const style = isGapOrHard
                  ? "border-[#FECDCA] bg-[#FEF3F2] text-[#B42318]"
                  : v.severity === "BREACH"
                    ? "border-[#F5D08A] bg-[#FEF8EC] text-[#9A5B13]"
                    : "border-[#E4E4E0] bg-[#F7F7F5] text-[#5C5C57]";
                const heading =
                  v.code === "C1_COVERAGE_SHORTFALL"
                    ? "Coverage gap on assigned process (C1)"
                    : v.code;
                return (
                  <div
                    key={v.violation_key}
                    className={`rounded-[6px] border p-2.5 text-[12px] ${style}`}
                  >
                    <div className="font-medium">{heading}</div>
                    <div>{v.message}</div>
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
