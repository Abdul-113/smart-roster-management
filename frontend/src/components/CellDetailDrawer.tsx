import { useEffect, useState } from "react";
import { ApiError, rosterClient } from "../api/rosterClient";
import type {
  EmployeeItem,
  PatchDutyInput,
  PatchRosterDayResponse,
  ProcessItem,
  RosterDayEntry,
  RosterDayStatus,
  ViolationItem,
} from "../types/roster";
import { formatDisplayDate } from "../utils/dateUtils";

interface CellDetailDrawerProps {
  rosterId: number | null;
  revision: number;
  rosterStatus: string;
  employee: EmployeeItem;
  dayEntry: RosterDayEntry;
  violations: ViolationItem[];
  allProcesses: ProcessItem[];
  onClose: () => void;
  onCellSaved: (response: PatchRosterDayResponse) => Promise<void>;
}

const STATUS_LABELS: Record<RosterDayStatus, string> = {
  working: "Working",
  weekly_off: "Weekly off",
  holiday: "Public holiday",
  leave: "Approved leave",
  comp_off: "Comp off",
  inactive: "Inactive",
};

export function CellDetailDrawer({
  rosterId,
  revision,
  rosterStatus,
  employee,
  dayEntry,
  violations,
  allProcesses,
  onClose,
  onCellSaved,
}: CellDetailDrawerProps) {
  const isPublished = rosterStatus === "published";

  const [editStatus, setEditStatus] = useState<RosterDayStatus>(dayEntry.status);
  const [editWeeklyOff, setEditWeeklyOff] = useState<boolean>(dayEntry.is_weekly_off);
  const [editLocked, setEditLocked] = useState<boolean>(dayEntry.locked);
  const [editDuties, setEditDuties] = useState<PatchDutyInput[]>(() =>
    dayEntry.duties.map((d) => ({
      process_id: d.process_id,
      is_cover: d.is_cover,
      locked: d.locked,
    })),
  );
  const [addProcessId, setAddProcessId] = useState<number>(allProcesses[0]?.id ?? 0);
  const [saving, setSaving] = useState<boolean>(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [deltaBanner, setDeltaBanner] = useState<{
    added: number;
    resolved: number;
  } | null>(null);

  useEffect(() => {
    setEditStatus(dayEntry.status);
    setEditWeeklyOff(dayEntry.is_weekly_off);
    setEditLocked(dayEntry.locked);
    setEditDuties(
      dayEntry.duties.map((d) => ({
        process_id: d.process_id,
        is_cover: d.is_cover,
        locked: d.locked,
      })),
    );
    setSaveError(null);
  }, [dayEntry]);

  useEffect(() => {
    setDeltaBanner(null);
  }, [employee.id, dayEntry.on_date]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  const procById = new Map<number, ProcessItem>(
    allProcesses.map((p) => [p.id, p]),
  );

  const loadPct =
    dayEntry.daily_capacity > 0
      ? Math.min(100, Math.round((dayEntry.load_units / dayEntry.daily_capacity) * 100))
      : 0;
  const overCapacity = dayEntry.load_units > dayEntry.daily_capacity;

  const availableToAdd = allProcesses.filter(
    (p) => !editDuties.some((d) => d.process_id === p.id),
  );

  const handleAddDuty = () => {
    const pid =
      availableToAdd.some((p) => p.id === addProcessId)
        ? addProcessId
        : availableToAdd[0]?.id;
    if (!pid) return;
    setEditDuties((prev) => [
      ...prev,
      { process_id: pid, is_cover: false, locked: editLocked },
    ]);
  };

  const handleSaveEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (rosterId === null || isPublished) return;
    setSaving(true);
    setSaveError(null);
    try {
      const resp = await rosterClient.patchRosterDay(rosterId, {
        employee_id: employee.id,
        on_date: dayEntry.on_date,
        status: editStatus,
        duties: editDuties,
        locked: editLocked,
        is_weekly_off: editWeeklyOff,
        expected_revision: revision,
      });
      setDeltaBanner({
        added: resp.delta.added_count,
        resolved: resp.delta.resolved_count,
      });
      await onCellSaved(resp);
    } catch (err) {
      if (err instanceof ApiError) {
        setSaveError(err.message);
      } else {
        setSaveError(err instanceof Error ? err.message : "Failed to save cell edit.");
      }
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-[#1C1C1A]/20"
      onClick={onClose}
    >
      <div
        className="flex h-full w-[400px] max-w-full flex-col border-l border-[#E4E4E0] bg-[#FFFFFF] shadow-[0_8px_24px_rgba(28,28,26,0.14)]"
        role="dialog"
        aria-modal="true"
        aria-label="Assignment details"
        onClick={(e) => e.stopPropagation()}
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
            className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2.5 py-1 text-[12px] font-medium text-[#1C1C1A] transition-colors hover:bg-[#F7F7F5]"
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

        {/* Manual edit form */}
        <form
          onSubmit={(e) => void handleSaveEdit(e)}
          className="flex flex-col gap-2.5 rounded-[6px] border border-[#E4E4E0] bg-[#F7F7F5] p-3"
        >
          <div className="flex items-center justify-between">
            <span className="text-[13px] font-medium text-[#1C1C1A]">
              Manual edit & lock
            </span>
            <span className="text-[12px] text-[#5C5C57] tabular-nums">
              Rev {revision}
            </span>
          </div>

          {isPublished && (
            <div className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2.5 py-1.5 text-[12px] text-[#5C5C57]">
              This roster version is published and read-only.
            </div>
          )}

          {deltaBanner && (
            <div
              className={`rounded-[6px] border px-2.5 py-1.5 text-[12px] font-medium tabular-nums ${
                deltaBanner.added > 0
                  ? "border-[#F5D08A] bg-[#FEF8EC] text-[#9A5B13]"
                  : "border-[#1F5C4D] bg-[#FFFFFF] text-[#1F5C4D]"
              }`}
            >
              Validated: {deltaBanner.added} new issues, {deltaBanner.resolved} resolved
            </div>
          )}

          {saveError && (
            <div className="rounded-[6px] border border-[#FECDCA] bg-[#FEF3F2] px-2.5 py-1.5 text-[12px] text-[#B42318]">
              {saveError}
            </div>
          )}

          <div>
            <label className="mb-1 block text-[12px] text-[#5C5C57]">Day status</label>
            <select
              aria-label="Edit day status"
              value={editStatus}
              disabled={isPublished || saving}
              onChange={(e) => {
                const next = e.target.value as RosterDayStatus;
                setEditStatus(next);
                if (next === "weekly_off") setEditWeeklyOff(true);
                if (next !== "working") setEditDuties([]);
              }}
              className="w-full rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2 py-1 text-[12px] text-[#1C1C1A]"
            >
              {(Object.keys(STATUS_LABELS) as RosterDayStatus[]).map((st) => (
                <option key={st} value={st}>
                  {STATUS_LABELS[st]}
                </option>
              ))}
            </select>
          </div>

          <div className="flex items-center gap-4 text-[12px] text-[#1C1C1A]">
            <label className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={editLocked}
                disabled={isPublished || saving}
                onChange={(e) => setEditLocked(e.target.checked)}
                className="accent-[#1F5C4D]"
              />
              Lock cell
            </label>
            <label className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={editWeeklyOff}
                disabled={isPublished || saving}
                onChange={(e) => setEditWeeklyOff(e.target.checked)}
                className="accent-[#1F5C4D]"
              />
              Weekly off flag
            </label>
          </div>

          <div>
            <div className="mb-1 flex items-center justify-between text-[12px] text-[#5C5C57]">
              <span>Edit duties ({editDuties.length})</span>
              {!isPublished && editDuties.length > 0 && (
                <button
                  type="button"
                  onClick={() => setEditDuties([])}
                  className="text-[12px] text-[#B42318] hover:underline"
                >
                  Clear all
                </button>
              )}
            </div>

            {editDuties.length > 0 && (
              <div className="mb-2 flex flex-col gap-1">
                {editDuties.map((d) => {
                  const proc = procById.get(d.process_id);
                  return (
                    <div
                      key={d.process_id}
                      className="flex items-center justify-between gap-2 rounded-[4px] border border-[#E4E4E0] bg-[#FFFFFF] px-2 py-1 text-[12px]"
                    >
                      <span className="truncate text-[#1C1C1A]">
                        {proc ? `${proc.brand_name} · ${proc.type}` : `Process ${d.process_id}`}
                      </span>
                      <div className="flex shrink-0 items-center gap-2">
                        <label className="flex items-center gap-1 text-[12px] text-[#5C5C57]">
                          <input
                            type="checkbox"
                            checked={d.is_cover}
                            disabled={isPublished || saving}
                            onChange={(e) =>
                              setEditDuties((prev) =>
                                prev.map((item) =>
                                  item.process_id === d.process_id
                                    ? { ...item, is_cover: e.target.checked }
                                    : item,
                                ),
                              )
                            }
                            className="accent-[#1F5C4D]"
                          />
                          Cover
                        </label>
                        {!isPublished && (
                          <button
                            type="button"
                            onClick={() =>
                              setEditDuties((prev) =>
                                prev.filter((item) => item.process_id !== d.process_id),
                              )
                            }
                            className="text-[12px] text-[#B42318] hover:underline"
                          >
                            Remove
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {!isPublished && availableToAdd.length > 0 && (
              <div className="flex items-center gap-1.5">
                <select
                  aria-label="Select process to assign"
                  value={addProcessId}
                  disabled={saving}
                  onChange={(e) => setAddProcessId(Number(e.target.value))}
                  className="min-w-0 flex-1 rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2 py-1 text-[12px] text-[#1C1C1A]"
                >
                  {availableToAdd.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.brand_name} · {p.type} ({p.load_units}u)
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  disabled={saving}
                  onClick={handleAddDuty}
                  className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2 py-1 text-[12px] font-medium text-[#1F5C4D] hover:bg-[#F7F7F5]"
                >
                  Add
                </button>
              </div>
            )}
          </div>

          {!isPublished && (
            <button
              type="submit"
              disabled={saving || rosterId === null}
              className="rounded-[6px] border border-[#1F5C4D] bg-[#1F5C4D] px-3 py-1.5 text-[12px] font-medium text-[#FFFFFF] hover:bg-[#194A3E] disabled:opacity-50"
            >
              {saving ? "Saving & validating…" : "Save & validate"}
            </button>
          )}
        </form>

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
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-medium">{heading}</span>
                      {v.is_overridden && (
                        <span className="text-[12px] font-medium text-[#1F5C4D]">
                          Overridden
                        </span>
                      )}
                    </div>
                    <div>{v.message}</div>
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>
      </div>
    </div>
  );
}
