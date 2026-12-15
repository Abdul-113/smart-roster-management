import { useEffect, useMemo, useRef, useState } from "react";
import { ApiError, indexRosterDays, rosterClient } from "../api/rosterClient";
import type {
  EmployeeItem,
  GenerationJobResponse,
  PrototypeDataset,
  RepairDiffCellState,
  RepairDiffResponse,
  RosterDayEntry,
  RosterDetailResponse,
  RosterVersionSummary,
} from "../types/roster";
import {
  buildWeekWindows,
  formatDayHeaderParts,
  formatDisplayDate,
} from "../utils/dateUtils";

const ACTIVE_REPAIR_JOB_STORAGE_KEY = "smart_roster_active_repair_job_id";
const POLL_INTERVAL_MS = 2000;

interface RepairPreviewScreenProps {
  dataset: PrototypeDataset;
  rosterVersions: RosterVersionSummary[];
  selectedRosterId: number | null;
  onRepairComplete: (repairedRosterId: number) => Promise<void>;
}

const OFF_LABELS: Record<RosterDayEntry["status"], string> = {
  working: "Working",
  weekly_off: "Weekly off",
  holiday: "Holiday",
  leave: "Leave",
  comp_off: "Comp off",
  inactive: "Inactive",
};

function formatCellSummary(cell: RepairDiffCellState | null): string {
  if (!cell) return "—";
  if (cell.status !== "working") {
    return cell.is_weekly_off && cell.status !== "weekly_off"
      ? `${OFF_LABELS[cell.status]} · Weekly off`
      : OFF_LABELS[cell.status];
  }
  if (cell.duties.length === 0) return "Working";
  return cell.duties
    .map((d) => `${d.brand_name} ${d.process_type}${d.is_cover ? " (C)" : ""}`)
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

export function RepairPreviewScreen({
  dataset,
  rosterVersions,
  selectedRosterId,
  onRepairComplete,
}: RepairPreviewScreenProps) {
  const snapshotVersions = useMemo(
    () => rosterVersions.filter((rv) => rv.has_input_snapshot),
    [rosterVersions],
  );
  const repairedVersions = useMemo(
    () => snapshotVersions.filter((rv) => rv.parent_id !== null),
    [snapshotVersions],
  );

  // Pick initially displayed repaired roster (active if child, else newest child)
  const initialDiffId = useMemo(() => {
    const active = snapshotVersions.find((rv) => rv.id === selectedRosterId);
    if (active && active.parent_id !== null) return active.id;
    return repairedVersions[0]?.id ?? null;
  }, [snapshotVersions, selectedRosterId, repairedVersions]);

  const [selectedDiffRosterId, setSelectedDiffRosterId] = useState<number | null>(
    initialDiffId,
  );
  const [sourceRosterId, setSourceRosterId] = useState<number>(
    selectedRosterId ?? snapshotVersions[0]?.id ?? 0,
  );

  // Sync defaults when versions change
  useEffect(() => {
    if (
      selectedDiffRosterId === null ||
      !repairedVersions.some((r) => r.id === selectedDiffRosterId)
    ) {
      setSelectedDiffRosterId(initialDiffId);
    }
  }, [initialDiffId, repairedVersions, selectedDiffRosterId]);

  useEffect(() => {
    if (!snapshotVersions.some((r) => r.id === sourceRosterId)) {
      const next =
        snapshotVersions.find((r) => r.id === selectedRosterId)?.id ??
        snapshotVersions[0]?.id ??
        0;
      setSourceRosterId(next);
    }
  }, [snapshotVersions, selectedRosterId, sourceRosterId]);

  // "New leave" form state
  const employees = dataset.master_data.employees;
  const [leaveEmployeeId, setLeaveEmployeeId] = useState<number>(
    employees[0]?.id ?? 1,
  );
  const [leaveStartsOn, setLeaveStartsOn] = useState<string>("2027-01-20");
  const [leaveEndsOn, setLeaveEndsOn] = useState<string>("2027-01-20");
  const [leaveType, setLeaveType] = useState<"planned" | "unplanned" | "comp_off">(
    "unplanned",
  );
  const [submitting, setSubmitting] = useState<boolean>(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [repairJob, setRepairJob] = useState<GenerationJobResponse | null>(null);
  const completedJobNotifiedRef = useRef<number | null>(null);

  // Loaded real repair diff + source & repaired grid details
  const [diffLoading, setDiffLoading] = useState<boolean>(false);
  const [diffError, setDiffError] = useState<string | null>(null);
  const [diffData, setDiffData] = useState<RepairDiffResponse | null>(null);
  const [origDetail, setOrigDetail] = useState<RosterDetailResponse | null>(null);
  const [propDetail, setPropDetail] = useState<RosterDetailResponse | null>(null);

  const [gridView, setGridView] = useState<"proposed" | "original">("proposed");
  const [showChangesOnly, setShowChangesOnly] = useState(false);

  const weekWindows = useMemo(
    () =>
      buildWeekWindows(
        propDetail?.month_start ?? dataset.month_start,
        propDetail?.month_end ?? dataset.month_end,
      ),
    [propDetail?.month_start, propDetail?.month_end, dataset.month_start, dataset.month_end],
  );
  const [weekIndex, setWeekIndex] = useState<number>(0);

  // Load real repair diff and source/child rosters whenever selectedDiffRosterId changes
  useEffect(() => {
    if (selectedDiffRosterId === null) {
      setDiffData(null);
      setOrigDetail(null);
      setPropDetail(null);
      setDiffError(null);
      return;
    }

    let cancelled = false;
    setDiffLoading(true);
    setDiffError(null);
    void (async () => {
      try {
        const diff = await rosterClient.fetchRepairDiff(selectedDiffRosterId);
        const [parentRes, childRes] = await Promise.all([
          rosterClient.fetchRosterDetail(diff.source_roster.id),
          rosterClient.fetchRosterDetail(diff.repaired_roster.id),
        ]);
        if (cancelled) return;
        setDiffData(diff);
        setOrigDetail(parentRes);
        setPropDetail(childRes);

        const targetDate = diff.changed_cells[0]?.on_date ?? diff.effective_from;
        const windows = buildWeekWindows(childRes.month_start, childRes.month_end);
        const idx = windows.findIndex((w) => w.dates.includes(targetDate));
        setWeekIndex(idx >= 0 ? idx : 0);
      } catch (err) {
        if (!cancelled) {
          setDiffError(err instanceof Error ? err.message : "Failed to load repair diff.");
        }
      } finally {
        if (!cancelled) {
          setDiffLoading(false);
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [selectedDiffRosterId]);

  const handleTerminalRepairJob = async (latest: GenerationJobResponse) => {
    window.localStorage.removeItem(ACTIVE_REPAIR_JOB_STORAGE_KEY);
    if (
      latest.status === "COMPLETED" &&
      latest.result_roster_id !== null &&
      completedJobNotifiedRef.current !== latest.id
    ) {
      completedJobNotifiedRef.current = latest.id;
      await onRepairComplete(latest.result_roster_id);
      setSelectedDiffRosterId(latest.result_roster_id);
    }
  };

  // Resume active repair job polling across browser refreshes
  useEffect(() => {
    const savedId = window.localStorage.getItem(ACTIVE_REPAIR_JOB_STORAGE_KEY);
    if (!savedId) return;
    const numericId = Number(savedId);
    if (Number.isNaN(numericId) || numericId <= 0) {
      window.localStorage.removeItem(ACTIVE_REPAIR_JOB_STORAGE_KEY);
      return;
    }

    let cancelled = false;
    void (async () => {
      try {
        const fetched = await rosterClient.fetchGenerationJob(numericId);
        if (cancelled) return;
        setRepairJob(fetched);
        if (fetched.status === "COMPLETED" || fetched.status === "FAILED") {
          await handleTerminalRepairJob(fetched);
        }
      } catch {
        if (!cancelled) {
          window.localStorage.removeItem(ACTIVE_REPAIR_JOB_STORAGE_KEY);
        }
      }
    })();

    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!repairJob || (repairJob.status !== "PENDING" && repairJob.status !== "RUNNING")) {
      return;
    }

    const timer = window.setInterval(() => {
      void (async () => {
        try {
          const updated = await rosterClient.fetchGenerationJob(repairJob.id);
          setRepairJob(updated);
          if (updated.status === "COMPLETED" || updated.status === "FAILED") {
            await handleTerminalRepairJob(updated);
          }
        } catch (err) {
          setFormError(
            err instanceof Error ? err.message : "Failed to poll repair job status.",
          );
        }
      })();
    }, POLL_INTERVAL_MS);

    return () => {
      window.clearInterval(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [repairJob?.id, repairJob?.status]);

  const isJobRunning =
    repairJob !== null &&
    (repairJob.status === "PENDING" || repairJob.status === "RUNNING");

  const handleSubmitLeaveAndRepair = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!sourceRosterId) {
      setFormError("Select a source roster version first.");
      return;
    }
    setSubmitting(true);
    setFormError(null);
    completedJobNotifiedRef.current = null;
    try {
      const leave = await rosterClient.createLeaveRequest({
        employee_id: leaveEmployeeId,
        starts_on: leaveStartsOn,
        ends_on: leaveEndsOn,
        type: leaveType,
      });
      const job = await rosterClient.startRosterRepair(sourceRosterId, leave.id);
      window.localStorage.setItem(ACTIVE_REPAIR_JOB_STORAGE_KEY, String(job.id));
      setRepairJob(job);
    } catch (err) {
      if (err instanceof ApiError) {
        setFormError(err.message);
      } else {
        setFormError(
          err instanceof Error ? err.message : "Unable to approve leave and run repair.",
        );
      }
    } finally {
      setSubmitting(false);
    }
  };

  const origDaysByKey = useMemo<Map<string, RosterDayEntry>>(
    () =>
      origDetail
        ? indexRosterDays(origDetail.roster.days)
        : new Map<string, RosterDayEntry>(),
    [origDetail],
  );
  const propDaysByKey = useMemo<Map<string, RosterDayEntry>>(
    () =>
      propDetail
        ? indexRosterDays(propDetail.roster.days)
        : new Map<string, RosterDayEntry>(),
    [propDetail],
  );

  const changedByKey = useMemo(() => {
    const map = new Map<string, boolean>();
    if (diffData) {
      for (const c of diffData.changed_cells) {
        map.set(`${c.employee_id}|${c.on_date}`, true);
      }
    }
    return map;
  }, [diffData]);

  const changedEmpIds = useMemo(() => {
    const set = new Set<number>();
    if (diffData) {
      for (const c of diffData.changed_cells) {
        set.add(c.employee_id);
      }
    }
    return set;
  }, [diffData]);

  const gridEmployees: EmployeeItem[] = propDetail?.master_data.employees ?? employees;
  const visibleEmployees = useMemo(() => {
    if (!showChangesOnly) return gridEmployees;
    return gridEmployees.filter((e) => changedEmpIds.has(e.id));
  }, [gridEmployees, showChangesOnly, changedEmpIds]);

  const visibleDates = useMemo(
    () => weekWindows[weekIndex]?.dates ?? [],
    [weekWindows, weekIndex],
  );
  const activeDaysMap = gridView === "proposed" ? propDaysByKey : origDaysByKey;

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
          {diffData ? (
            <>
              <span className="rounded-[6px] border border-[#1F5C4D] bg-[#FFFFFF] px-2 py-0.5 text-[12px] font-medium text-[#1F5C4D] tabular-nums">
                Source v{diffData.source_roster.version} ({diffData.source_roster.status}) → Draft v
                {diffData.repaired_roster.version}
              </span>
              <span
                className={`rounded-[6px] border px-2 py-0.5 text-[12px] font-medium tabular-nums ${
                  diffData.gaps_created.length > 0
                    ? "border-[#FECDCA] bg-[#FEF3F2] text-[#B42318]"
                    : "border-[#E4E4E0] bg-[#F7F7F5] text-[#1C1C1A]"
                }`}
              >
                {diffData.gaps_created.length} new gap
                {diffData.gaps_created.length === 1 ? "" : "s"} ·{" "}
                {diffData.gaps_resolved.length} resolved ·{" "}
                {diffData.gaps_unchanged.length} unchanged
              </span>
            </>
          ) : (
            <span className="rounded-[6px] border border-[#E4E4E0] bg-[#F7F7F5] px-2 py-0.5 text-[12px] font-medium text-[#5C5C57]">
              No repaired draft selected
            </span>
          )}
        </div>

        <div className="flex items-center gap-2 text-[12px] text-[#5C5C57] tabular-nums">
          {repairedVersions.length > 0 && (
            <select
              aria-label="Select repaired roster diff"
              value={selectedDiffRosterId ?? ""}
              onChange={(e) => {
                const v = Number(e.target.value);
                if (!Number.isNaN(v)) setSelectedDiffRosterId(v);
              }}
              className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2 py-0.5 text-[12px] font-medium text-[#1C1C1A]"
            >
              {repairedVersions.map((rv) => (
                <option key={rv.id} value={rv.id}>
                  {rv.month} · v{rv.version} ({rv.status})
                </option>
              ))}
            </select>
          )}
          {diffData && (
            <span>
              Effective {formatDisplayDate(diffData.effective_from)} ·{" "}
              {diffData.frozen_past_count} past entries frozen ·{" "}
              {diffData.changed_cells.length} changed cells
            </span>
          )}
        </div>
      </header>

      {/* New leave & repair form */}
      <form
        onSubmit={(e) => void handleSubmitLeaveAndRepair(e)}
        className="border-b border-[#E4E4E0] bg-[#FFFFFF] px-4 py-2"
      >
        <div className="flex flex-wrap items-end gap-2">
          <div className="min-w-[140px]">
            <label className="mb-0.5 block text-[12px] text-[#5C5C57]">
              Source version
            </label>
            <select
              aria-label="Source roster version"
              value={sourceRosterId}
              disabled={submitting || isJobRunning}
              onChange={(e) => setSourceRosterId(Number(e.target.value))}
              className="w-full rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2 py-1 text-[12px] text-[#1C1C1A] tabular-nums"
            >
              {snapshotVersions.map((rv) => (
                <option key={rv.id} value={rv.id}>
                  {rv.month} · v{rv.version} ({rv.status})
                </option>
              ))}
            </select>
          </div>

          <div className="min-w-[180px] flex-1">
            <label className="mb-0.5 block text-[12px] text-[#5C5C57]">
              New leave · Employee
            </label>
            <select
              aria-label="Leave employee"
              value={leaveEmployeeId}
              disabled={submitting || isJobRunning}
              onChange={(e) => setLeaveEmployeeId(Number(e.target.value))}
              className="w-full rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2 py-1 text-[12px] text-[#1C1C1A]"
            >
              {employees.map((emp) => (
                <option key={emp.id} value={emp.id}>
                  {emp.name} ({emp.pod_name})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="mb-0.5 block text-[12px] text-[#5C5C57]">Starts on</label>
            <input
              type="date"
              aria-label="Leave start date"
              value={leaveStartsOn}
              min={dataset.month_start}
              max={dataset.month_end}
              disabled={submitting || isJobRunning}
              onChange={(e) => {
                setLeaveStartsOn(e.target.value);
                if (e.target.value > leaveEndsOn) setLeaveEndsOn(e.target.value);
              }}
              className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2 py-1 text-[12px] text-[#1C1C1A] tabular-nums"
            />
          </div>

          <div>
            <label className="mb-0.5 block text-[12px] text-[#5C5C57]">Ends on</label>
            <input
              type="date"
              aria-label="Leave end date"
              value={leaveEndsOn}
              min={leaveStartsOn}
              max={dataset.month_end}
              disabled={submitting || isJobRunning}
              onChange={(e) => setLeaveEndsOn(e.target.value)}
              className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2 py-1 text-[12px] text-[#1C1C1A] tabular-nums"
            />
          </div>

          <div>
            <label className="mb-0.5 block text-[12px] text-[#5C5C57]">Type</label>
            <select
              aria-label="Leave type"
              value={leaveType}
              disabled={submitting || isJobRunning}
              onChange={(e) =>
                setLeaveType(e.target.value as "planned" | "unplanned" | "comp_off")
              }
              className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2 py-1 text-[12px] text-[#1C1C1A]"
            >
              <option value="unplanned">Unplanned</option>
              <option value="planned">Planned</option>
              <option value="comp_off">Comp off</option>
            </select>
          </div>

          <button
            type="submit"
            disabled={submitting || isJobRunning || !sourceRosterId}
            className="rounded-[6px] border border-[#1F5C4D] bg-[#1F5C4D] px-3 py-1.5 text-[12px] font-medium text-[#FFFFFF] hover:bg-[#194A3E] disabled:cursor-not-allowed disabled:opacity-50"
          >
            {submitting
              ? "Approving leave…"
              : isJobRunning
                ? `Repairing (${repairJob?.stage})…`
                : "Approve leave & run repair"}
          </button>
        </div>

        {formError && (
          <div className="mt-2 rounded-[6px] border border-[#FECDCA] bg-[#FEF3F2] px-2.5 py-1.5 text-[12px] text-[#B42318]">
            {formError}
          </div>
        )}

        {repairJob && (
          <div className="mt-1.5 flex items-center gap-3 text-[12px] text-[#5C5C57] tabular-nums">
            <span>
              Repair job #{repairJob.id}:{" "}
              <strong className="text-[#1C1C1A]">
                {repairJob.status === "COMPLETED"
                  ? "Completed"
                  : repairJob.status === "FAILED"
                    ? "Failed"
                    : `${repairJob.status} (${repairJob.stage})`}
              </strong>
            </span>
            <span>Elapsed: {repairJob.elapsed_seconds.toFixed(3)} s</span>
            {repairJob.solver_status && <span>Outcome: {repairJob.solver_status}</span>}
            {repairJob.error_message && (
              <span className="text-[#B42318]">{repairJob.error_message}</span>
            )}
          </div>
        )}
      </form>

      {/* Source version & Leave request context strip */}
      {diffData && (
        <div className="border-b border-[#E4E4E0] bg-[#FFFFFF] px-4 py-1.5 text-[12px]">
          <div className="text-[#5C5C57]">
            <span className="font-medium text-[#1C1C1A]">Source version: </span>
            {diffData.source_roster.month} · v{diffData.source_roster.version} (
            {diffData.source_roster.status}, {diffData.source_roster.solver_status}, unchanged in
            Neon)
          </div>
          {diffData.leave_request && (
            <div className="mt-0.5 text-[#5C5C57]">
              <span className="font-medium text-[#1C1C1A]">Leave request: </span>
              {diffData.leave_request.employee_name} · {diffData.leave_request.type} leave (
              {formatDisplayDate(diffData.leave_request.starts_on ?? diffData.effective_from)}
              {diffData.leave_request.ends_on &&
              diffData.leave_request.ends_on !== diffData.leave_request.starts_on
                ? ` – ${formatDisplayDate(diffData.leave_request.ends_on)}`
                : ""}
              , status: {diffData.leave_request.status})
            </div>
          )}
        </div>
      )}

      <div className="flex flex-1 flex-col gap-2 overflow-auto p-2">
        {diffLoading ? (
          <div className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] p-4 text-[13px] text-[#5C5C57]">
            Recomputing repair diff from persisted rosters…
          </div>
        ) : diffError ? (
          <div className="rounded-[6px] border border-[#FECDCA] bg-[#FEF3F2] p-4 text-[13px] text-[#B42318]">
            {diffError}
          </div>
        ) : !diffData ? (
          <div className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] p-4 text-[13px] text-[#5C5C57]">
            No repaired child roster exists yet. Use the New leave form above to approve leave
            and run a minimal-change repair against a persisted source version.
          </div>
        ) : (
          <>
            {/* Newly created gaps table */}
            {diffData.gaps_created.length > 0 && (
              <div className="shrink-0 overflow-hidden rounded-[6px] border border-[#FECDCA] bg-[#FFFFFF]">
                <div className="border-b border-[#FECDCA] bg-[#FEF3F2] px-3 py-1.5 text-[12px] font-medium text-[#B42318]">
                  Gaps created ({diffData.gaps_created.length})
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
                    {diffData.gaps_created.map((g) => (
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

            {/* Resolved gaps table (if any) */}
            {diffData.gaps_resolved.length > 0 && (
              <div className="shrink-0 overflow-hidden rounded-[6px] border border-[#1F5C4D] bg-[#FFFFFF]">
                <div className="border-b border-[#E4E4E0] bg-[#F7F7F5] px-3 py-1.5 text-[12px] font-medium text-[#1F5C4D]">
                  Gaps resolved ({diffData.gaps_resolved.length})
                </div>
                <table className="w-full border-collapse text-left text-[12px]">
                  <thead>
                    <tr className="border-b border-[#E4E4E0] bg-[#FFFFFF] text-[#5C5C57]">
                      <th className="px-3 py-1 font-medium">Date</th>
                      <th className="px-3 py-1 font-medium">Brand</th>
                      <th className="px-3 py-1 font-medium">Process</th>
                      <th className="px-3 py-1 font-medium">Previous shortfall</th>
                      <th className="px-3 py-1 font-medium">New shortfall</th>
                    </tr>
                  </thead>
                  <tbody>
                    {diffData.gaps_resolved.map((g) => (
                      <tr
                        key={`${g.process_id}-${g.on_date}`}
                        className="border-b border-[#E4E4E0] last:border-b-0"
                      >
                        <td className="px-3 py-1 font-medium tabular-nums">
                          {formatDisplayDate(g.on_date)}
                        </td>
                        <td className="px-3 py-1 font-medium">{g.brand_name}</td>
                        <td className="px-3 py-1">{g.process_type}</td>
                        <td className="px-3 py-1 tabular-nums">
                          {g.previous_shortfall ?? g.shortfall}
                        </td>
                        <td className="px-3 py-1 font-medium text-[#1F5C4D] tabular-nums">
                          {g.new_shortfall ?? 0}
                        </td>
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
                  What changed ({diffData.changed_cells.length})
                </span>
                <span className="text-[12px] text-[#5C5C57]">
                  Source v{diffData.source_roster.version} stays unchanged · Click a row to focus
                  that week below
                </span>
              </div>

              {diffData.changed_cells.length === 0 ? (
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
                    {diffData.changed_cells.map((change) => (
                      <tr
                        key={`${change.employee_id}-${change.on_date}`}
                        onClick={() => focusDateWeek(change.on_date)}
                        className="cursor-pointer border-b border-[#E4E4E0] last:border-b-0 hover:bg-[#F7F7F5]"
                      >
                        <td className="px-3 py-1.5 font-medium tabular-nums">
                          {formatDisplayDate(change.on_date)}
                        </td>
                        <td className="px-3 py-1.5 font-medium text-[#1C1C1A]">
                          {change.employee_name}
                          <span className="ml-1.5 font-normal text-[#5C5C57]">
                            {change.pod_name}
                          </span>
                        </td>
                        <td className="px-3 py-1.5 text-[#5C5C57]">
                          {formatCellSummary(change.before)}
                        </td>
                        <td className="px-3 py-1.5 font-medium text-[#9A5B13]">
                          {formatCellSummary(change.after)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>

            {/* Full-width week grid with Original / Proposed toggle */}
            {origDetail && propDetail && (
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
                        Original (v{diffData.source_roster.version})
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
                        Proposed (v{diffData.repaired_roster.version})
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
                        onClick={() =>
                          setWeekIndex((i) => Math.min(weekWindows.length - 1, i + 1))
                        }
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
                          const isFrozen = iso < diffData.effective_from;
                          return (
                            <th
                              key={iso}
                              className="border-b border-r border-[#E4E4E0] bg-[#FFFFFF] px-2 py-1.5 text-[12px] font-medium text-[#1C1C1A] tabular-nums"
                            >
                              <span>
                                {weekday} {dayMonth}
                              </span>
                              {isFrozen && (
                                <span className="ml-1.5 font-normal text-[#5C5C57]">
                                  Frozen
                                </span>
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
                            <div className="truncate text-[12px] text-[#5C5C57]">
                              {emp.pod_name}
                            </div>
                          </td>
                          {visibleDates.map((iso) => {
                            const key = `${emp.id}|${iso}`;
                            const isChanged = changedByKey.has(key);
                            const isFrozen = iso < diffData.effective_from;
                            const origEntry = origDaysByKey.get(key);
                            const propEntry = propDaysByKey.get(key);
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
                                      {gridView === "proposed"
                                        ? `Before: ${beforeTxt}`
                                        : `Original: ${beforeTxt}`}
                                    </div>
                                    <div className="truncate font-medium text-[#9A5B13]">
                                      {gridView === "proposed"
                                        ? `After: ${afterTxt}`
                                        : `Proposed: ${afterTxt}`}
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
                                          <span className="shrink-0 text-[12px] text-[#5C5C57]">
                                            C
                                          </span>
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
            )}
          </>
        )}
      </div>
    </div>
  );
}
