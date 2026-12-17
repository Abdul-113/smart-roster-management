import {
  ButtonHTMLAttributes,
  useEffect,
  useMemo,
  useState,
} from "react";
import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  useReactTable,
} from "@tanstack/react-table";
import {
  indexDailySummary,
  indexRosterDays,
  indexViolationsByEmployeeDate,
} from "../api/rosterClient";
import type {
  DailyCoverageSummary,
  DutyAllocation,
  EmployeeItem,
  PatchRosterDayResponse,
  PrototypeDataset,
  RosterDayEntry,
  RosterDayStatus,
  RosterVersionSummary,
  ViolationItem,
} from "../types/roster";
import {
  buildWeekWindows,
  enumerateDates,
  formatDayHeaderParts,
  formatRangeLabel,
} from "../utils/dateUtils";
import {
  filterGapsForView,
  getBrandRosterScope,
  getPodProcessIds,
  getProcessEligibleEmployees,
  indexProcessCoverage,
  summarizeEmployeeMonth,
  type RosterViewMode,
} from "../utils/rosterViewUtils";
import { CellDetailDrawer } from "./CellDetailDrawer";
import { DaySummaryDrawer } from "./DaySummaryDrawer";
import {
  BrandRosterView,
  EmployeeRosterView,
  ProcessRosterView,
} from "./RosterSubViews";
import { LockIcon, TOOLBAR_CONTROL_CLASS } from "./ui";

interface RosterGridScreenProps {
  dataset: PrototypeDataset;
  selectedDate: string | null;
  onSelectDate: (isoDate: string | null) => void;
  focusDate?: string | null;
  onNavigateConflicts?: () => void;
  rosterVersions?: RosterVersionSummary[];
  selectedRosterId?: number | null;
  selectedRevision?: number;
  selectedRosterStatus?: string;
  onSelectRoster?: (rosterId: number) => void;
  onRefreshActiveRoster?: () => Promise<void>;
}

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

// Reference unused import type safely
export type _NavBtnProps = ButtonHTMLAttributes<HTMLButtonElement>;

const columnHelper = createColumnHelper<EmployeeItem>();

export function RosterGridScreen({
  dataset,
  selectedDate,
  onSelectDate,
  focusDate,
  onNavigateConflicts,
  rosterVersions = [],
  selectedRosterId = null,
  selectedRevision = 0,
  selectedRosterStatus = "draft",
  onSelectRoster,
  onRefreshActiveRoster,
}: RosterGridScreenProps) {
  const { master_data, primary_roster } = dataset;

  const weekWindows = useMemo(
    () => buildWeekWindows(dataset.month_start, dataset.month_end),
    [dataset.month_start, dataset.month_end],
  );

  const defaultWeekIndex = useMemo(() => {
    const idx = weekWindows.findIndex((w) =>
      w.dates.includes(dataset.default_week_start),
    );
    return idx >= 0 ? idx : 0;
  }, [weekWindows, dataset.default_week_start]);

  const [viewScope, setViewScope] = useState<RosterViewMode>("company");
  const [viewMode, setViewMode] = useState<"week" | "month">("week");
  const [weekIndex, setWeekIndex] = useState<number>(defaultWeekIndex);
  const [podFilter, setPodFilter] = useState<string>("all");
  const [brandFilter, setBrandFilter] = useState<string>("all");
  const [processFilter, setProcessFilter] = useState<string>("all");
  const [selectedPodId, setSelectedPodId] = useState<number | null>(
    () => master_data.pods[0]?.id ?? null,
  );
  const [selectedBrandId, setSelectedBrandId] = useState<number | null>(
    () => master_data.brands[0]?.id ?? null,
  );
  const [selectedProcessId, setSelectedProcessId] = useState<number | null>(
    () => master_data.processes[0]?.id ?? null,
  );
  const [selectedEmployeeId, setSelectedEmployeeId] = useState<number | null>(
    () => master_data.employees[0]?.id ?? null,
  );

  // Ensure scope selections remain valid if switching roster versions
  useEffect(() => {
    if (
      selectedPodId === null ||
      !master_data.pods.some((p) => p.id === selectedPodId)
    ) {
      setSelectedPodId(master_data.pods[0]?.id ?? null);
    }
    if (
      selectedBrandId === null ||
      !master_data.brands.some((b) => b.id === selectedBrandId)
    ) {
      setSelectedBrandId(master_data.brands[0]?.id ?? null);
    }
    if (
      selectedProcessId === null ||
      !master_data.processes.some((p) => p.id === selectedProcessId)
    ) {
      setSelectedProcessId(master_data.processes[0]?.id ?? null);
    }
    if (
      selectedEmployeeId === null ||
      !master_data.employees.some((e) => e.id === selectedEmployeeId)
    ) {
      setSelectedEmployeeId(master_data.employees[0]?.id ?? null);
    }
  }, [
    master_data.pods,
    master_data.brands,
    master_data.processes,
    master_data.employees,
    selectedPodId,
    selectedBrandId,
    selectedProcessId,
    selectedEmployeeId,
  ]);

  const [selectedCell, setSelectedCell] = useState<{
    employee: EmployeeItem;
    dayEntry: RosterDayEntry;
  } | null>(null);

  useEffect(() => {
    if (!focusDate) return;
    const idx = weekWindows.findIndex((w) => w.dates.includes(focusDate));
    if (idx >= 0) {
      setWeekIndex(idx);
    }
    setSelectedCell(null);
  }, [focusDate, weekWindows]);

  const daysByKey = useMemo(
    () => indexRosterDays(primary_roster.days),
    [primary_roster.days],
  );
  const dailySummaryByDate = useMemo(
    () => indexDailySummary(primary_roster.daily_summary),
    [primary_roster.daily_summary],
  );
  const violationsByEmpDate = useMemo(
    () => indexViolationsByEmployeeDate(primary_roster.violations),
    [primary_roster.violations],
  );
  const employeesById = useMemo(() => {
    const map = new Map<number, EmployeeItem>();
    for (const emp of master_data.employees) {
      map.set(emp.id, emp);
    }
    return map;
  }, [master_data.employees]);
  const processesById = useMemo(() => {
    const map = new Map<number, (typeof master_data.processes)[number]>();
    for (const proc of master_data.processes) {
      map.set(proc.id, proc);
    }
    return map;
  }, [master_data.processes]);
  const procCovMap = useMemo(
    () => indexProcessCoverage(primary_roster.process_coverage),
    [primary_roster.process_coverage],
  );

  const allMonthDates = useMemo(
    () => enumerateDates(dataset.month_start, dataset.month_end),
    [dataset.month_start, dataset.month_end],
  );

  const visibleDates = useMemo(() => {
    if (viewMode === "month") {
      return allMonthDates;
    }
    return weekWindows[weekIndex]?.dates ?? allMonthDates;
  }, [viewMode, allMonthDates, weekWindows, weekIndex]);

  const employeeScopeIndex = useMemo(() => {
    const byBrand = new Map<number, Set<number>>();
    const byProcess = new Map<number, Set<number>>();
    for (const entry of primary_roster.days) {
      for (const duty of entry.duties) {
        if (!byBrand.has(duty.brand_id)) byBrand.set(duty.brand_id, new Set());
        byBrand.get(duty.brand_id)!.add(entry.employee_id);
        if (!byProcess.has(duty.process_id)) byProcess.set(duty.process_id, new Set());
        byProcess.get(duty.process_id)!.add(entry.employee_id);
      }
    }
    for (const gap of primary_roster.coverage_gaps) {
      for (const item of [...gap.replacement_candidates, ...gap.cannot_cover_reasons]) {
        if (!byBrand.has(gap.brand_id)) byBrand.set(gap.brand_id, new Set());
        byBrand.get(gap.brand_id)!.add(item.employee_id);
        if (!byProcess.has(gap.process_id)) byProcess.set(gap.process_id, new Set());
        byProcess.get(gap.process_id)!.add(item.employee_id);
      }
    }
    return { byBrand, byProcess };
  }, [primary_roster.days, primary_roster.coverage_gaps]);

  const availableProcesses = useMemo(() => {
    if (brandFilter === "all") {
      return master_data.processes;
    }
    const brandId = Number(brandFilter);
    return master_data.processes.filter((p) => p.brand_id === brandId);
  }, [master_data.processes, brandFilter]);

  const filteredEmployees = useMemo(() => {
    if (viewScope === "pod") {
      if (selectedPodId === null) return master_data.employees;
      return master_data.employees.filter((emp) => emp.pod_id === selectedPodId);
    }
    return master_data.employees.filter((emp) => {
      if (podFilter !== "all" && emp.pod_id !== Number(podFilter)) {
        return false;
      }
      if (brandFilter !== "all") {
        const set = employeeScopeIndex.byBrand.get(Number(brandFilter));
        if (!set || !set.has(emp.id)) return false;
      }
      if (processFilter !== "all") {
        const set = employeeScopeIndex.byProcess.get(Number(processFilter));
        if (!set || !set.has(emp.id)) return false;
      }
      return true;
    });
  }, [
    viewScope,
    selectedPodId,
    master_data.employees,
    podFilter,
    brandFilter,
    processFilter,
    employeeScopeIndex,
  ]);

  const activePod = useMemo(
    () => master_data.pods.find((p) => p.id === selectedPodId) ?? null,
    [master_data.pods, selectedPodId],
  );
  const activePodLead = useMemo(
    () =>
      activePod?.lead_employee_id != null
        ? employeesById.get(activePod.lead_employee_id) ?? null
        : null,
    [activePod, employeesById],
  );
  const podProcessIds = useMemo(() => {
    const targetPod =
      viewScope === "pod"
        ? selectedPodId
        : podFilter !== "all"
          ? Number(podFilter)
          : null;
    if (targetPod === null) return new Set<number>();
    return getPodProcessIds(targetPod, dataset);
  }, [viewScope, selectedPodId, podFilter, dataset]);

  const activeBrand = useMemo(
    () => master_data.brands.find((b) => b.id === selectedBrandId) ?? null,
    [master_data.brands, selectedBrandId],
  );
  const brandScope = useMemo(
    () =>
      activeBrand
        ? getBrandRosterScope(activeBrand.id, dataset)
        : { processes: [], assignedEmployees: [] },
    [activeBrand, dataset],
  );

  const processViewProcesses = useMemo(() => {
    if (selectedBrandId === null) return master_data.processes;
    return master_data.processes.filter((p) => p.brand_id === selectedBrandId);
  }, [master_data.processes, selectedBrandId]);

  const activeProcess = useMemo(
    () =>
      processViewProcesses.find((p) => p.id === selectedProcessId) ??
      processViewProcesses[0] ??
      null,
    [processViewProcesses, selectedProcessId],
  );
  const processEligibleEmployees = useMemo(
    () =>
      activeProcess ? getProcessEligibleEmployees(activeProcess.id, dataset) : [],
    [activeProcess, dataset],
  );

  const activeEmployee = useMemo(
    () => master_data.employees.find((e) => e.id === selectedEmployeeId) ?? null,
    [master_data.employees, selectedEmployeeId],
  );
  const activeEmployeeSummary = useMemo(
    () =>
      activeEmployee ? summarizeEmployeeMonth(activeEmployee.id, dataset) : null,
    [activeEmployee, dataset],
  );
  const activeEmployeeProcessSet = useMemo(
    () => new Set<number>(activeEmployeeSummary?.assignedProcessIds ?? []),
    [activeEmployeeSummary],
  );

  const hasActiveFilters =
    podFilter !== "all" || brandFilter !== "all" || processFilter !== "all";

  const resetFilters = () => {
    setPodFilter("all");
    setBrandFilter("all");
    setProcessFilter("all");
  };

  const handleBrandChange = (value: string) => {
    setBrandFilter(value);
    if (value !== "all" && processFilter !== "all") {
      const selectedProc = master_data.processes.find(
        (p) => p.id === Number(processFilter),
      );
      if (selectedProc && selectedProc.brand_id !== Number(value)) {
        setProcessFilter("all");
      }
    }
  };

  const getFilteredGapsForDate = (summary: DailyCoverageSummary | undefined) => {
    if (!summary) return [];
    return filterGapsForView(summary.gaps, {
      viewScope,
      podFilter,
      brandFilter,
      processFilter,
      selectedPodId,
      selectedBrandId,
      selectedProcessId: activeProcess?.id ?? null,
      selectedEmployeeId,
      podProcessIds,
      employeeProcessIds: activeEmployeeProcessSet,
    });
  };

  const columns = useMemo(() => {
    const empCol = columnHelper.accessor("name", {
      id: "employee",
      header: () => "Employee",
      cell: (info) => {
        const emp = info.row.original;
        const isPodLead =
          viewScope === "pod" && activePod?.lead_employee_id === emp.id;
        return (
          <div className="min-w-0 leading-tight">
            <div className="flex items-center gap-1.5">
              <span className="truncate text-[13px] font-medium text-[#1C1C1A]">
                {emp.name}
              </span>
              {isPodLead && (
                <span className="shrink-0 rounded-[4px] border border-[#B9D4CC] bg-[#F3F8F6] px-1.5 text-[12px] font-medium text-[#1F5C4D]">
                  Lead
                </span>
              )}
            </div>
            <div className="truncate text-[12px] text-[#5C5C57]">{emp.pod_name}</div>
          </div>
        );
      },
    });

    const dateCols = visibleDates.map((iso) =>
      columnHelper.display({
        id: iso,
        header: () => iso,
        cell: (info) => {
          const emp = info.row.original;
          const entry = daysByKey.get(`${emp.id}|${iso}`);
          if (!entry) {
            return <span className="text-[12px] text-[#5C5C57]">—</span>;
          }

          // Only show employee-cell borders for HARD rules (H1-H4) or personal rest/capacity breaches (C2-C4).
          // Process-level C1 coverage gaps are shown in red in the Coverage row and Conflict center.
          const empViolations: ViolationItem[] = (
            violationsByEmpDate.get(`${emp.id}|${iso}`) ?? []
          ).filter((v) => v.code !== "C1_COVERAGE_SHORTFALL");

          const hardViolation = empViolations.find((v) => v.severity === "HARD");
          const breachViolation = empViolations.find((v) => v.severity === "BREACH");
          const cellTooltip = hardViolation
            ? `Hard rule violation (${hardViolation.code}): ${hardViolation.message}`
            : breachViolation
              ? `Rest or capacity breach (${breachViolation.code}): ${breachViolation.message}`
              : undefined;

          if (entry.status !== "working") {
            const label =
              entry.is_weekly_off && entry.status !== "weekly_off"
                ? `${OFF_STATUS_LABEL[entry.status]} · Weekly off`
                : OFF_STATUS_LABEL[entry.status];
            return (
              <button
                type="button"
                title={cellTooltip ?? label}
                onClick={() => {
                  onSelectDate(null);
                  setSelectedCell({ employee: emp, dayEntry: entry });
                }}
                className={`flex h-[30px] w-full items-center rounded-[4px] border px-1.5 text-left text-[12px] transition-colors ${
                  hardViolation
                    ? "border-[#B42318] bg-[#FEF3F2] text-[#B42318]"
                    : breachViolation
                      ? "border-[#9A5B13] bg-[#FEF8EC] text-[#9A5B13]"
                      : OFF_STATUS_TONE[entry.status]
                }`}
              >
                <span className="truncate">{label}</span>
                {entry.locked && <LockIcon className="ml-auto h-3 w-3 shrink-0 opacity-70" />}
              </button>
            );
          }

          const sortedDuties: DutyAllocation[] = [...entry.duties].sort((a, b) => {
            const aMatch =
              (brandFilter !== "all" && a.brand_id === Number(brandFilter)) ||
              (processFilter !== "all" && a.process_id === Number(processFilter));
            const bMatch =
              (brandFilter !== "all" && b.brand_id === Number(brandFilter)) ||
              (processFilter !== "all" && b.process_id === Number(processFilter));
            return Number(bMatch) - Number(aMatch);
          });

          const visibleDuties = sortedDuties.slice(0, 2);
          const extraCount = sortedDuties.length - visibleDuties.length;
          const allDutiesTooltip = sortedDuties
            .map(
              (d) =>
                `${d.brand_name} · ${d.process_type} (${d.load_units}u${d.is_cover ? ", cover" : ""})`,
            )
            .join("\n");

          return (
            <button
              type="button"
              title={cellTooltip ? `${cellTooltip}\n${allDutiesTooltip}` : allDutiesTooltip}
              onClick={() => {
                onSelectDate(null);
                setSelectedCell({ employee: emp, dayEntry: entry });
              }}
              className={`flex w-full flex-col gap-[2px] rounded-[4px] text-left transition-colors ${
                hardViolation
                  ? "ring-1 ring-[#B42318]"
                  : breachViolation
                    ? "ring-1 ring-[#9A5B13]"
                    : ""
              }`}
            >
              {visibleDuties.map((duty, dutyIdx) => {
                const isFilteredMatch =
                  (brandFilter !== "all" && duty.brand_id === Number(brandFilter)) ||
                  (processFilter !== "all" && duty.process_id === Number(processFilter));
                const showMoreInline = dutyIdx === 1 && extraCount > 0;
                return (
                  <div key={duty.process_id} className="flex items-center gap-1">
                    <div
                      className={`flex min-w-0 flex-1 items-center justify-between gap-1 rounded-[4px] border border-[#E4E4E0] border-l-[2px] px-1.5 py-[1px] text-[12px] leading-[15px] ${
                        isFilteredMatch
                          ? "border-l-[#1F5C4D] bg-[#F7F7F5] font-medium text-[#1C1C1A]"
                          : "border-l-[#1F5C4D] bg-[#FFFFFF] text-[#1C1C1A]"
                      }`}
                    >
                      <span className="truncate">
                        {duty.brand_name} {duty.process_type}
                      </span>
                      {duty.is_cover && viewMode === "week" && !showMoreInline && (
                        <span className="shrink-0 text-[12px] text-[#5C5C57]">C</span>
                      )}
                    </div>
                    {showMoreInline && (
                      <span
                        title={`${extraCount} additional allocation${extraCount === 1 ? "" : "s"}`}
                        className="shrink-0 rounded-[4px] border border-[#E4E4E0] bg-[#F7F7F5] px-1 py-[1px] text-[12px] font-medium leading-[15px] text-[#1F5C4D] tabular-nums"
                      >
                        +{extraCount}
                      </span>
                    )}
                  </div>
                );
              })}
            </button>
          );
        },
      }),
    );

    return [empCol, ...dateCols];
  }, [
    visibleDates,
    daysByKey,
    violationsByEmpDate,
    brandFilter,
    processFilter,
    viewMode,
    viewScope,
    activePod,
    onSelectDate,
  ]);

  const table = useReactTable({
    data: filteredEmployees,
    columns,
    getCoreRowModel: getCoreRowModel(),
  });

  const activeDaySummary = selectedDate
    ? dailySummaryByDate.get(selectedDate) ?? null
    : null;

  const activeRangeLabel =
    viewMode === "month"
      ? formatRangeLabel(dataset.month_start, dataset.month_end)
      : weekWindows[weekIndex]?.label ?? "";

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* Header */}
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-[#E4E4E0] bg-[#FFFFFF] px-5 py-2.5">
        <div className="flex flex-wrap items-center gap-2.5">
          <h1 className="text-[20px] font-semibold tracking-tight text-[#1C1C1A]">
            {dataset.month === "2027-01" ? "January 2027 roster" : `${dataset.month} roster`}
          </h1>
          {rosterVersions.length > 0 && onSelectRoster && (
            <select
              aria-label="Select roster version"
              value={selectedRosterId ?? ""}
              onChange={(e) => {
                const nextId = Number(e.target.value);
                if (!Number.isNaN(nextId)) {
                  onSelectRoster(nextId);
                }
              }}
              className={`${TOOLBAR_CONTROL_CLASS} font-medium tabular-nums`}
            >
              {rosterVersions
                .filter((rv) => rv.has_input_snapshot)
                .map((rv) => (
                  <option key={rv.id} value={rv.id}>
                    {rv.month} · v{rv.version} ({rv.status})
                  </option>
                ))}
            </select>
          )}
          {primary_roster.can_publish ? (
            <span className="inline-flex items-center rounded-[4px] border border-[#B9D4CC] bg-[#F3F8F6] px-2 py-0.5 text-[12px] font-medium text-[#1F5C4D]">
              Valid · Ready to publish
            </span>
          ) : primary_roster.total_shortfall > 0 ? (
            <button
              type="button"
              onClick={onNavigateConflicts}
              className="inline-flex items-center rounded-[4px] border border-[#FECDCA] bg-[#FEF3F2] px-2 py-0.5 text-[12px] font-medium text-[#B42318] tabular-nums transition-colors hover:bg-[#FEE4E2]"
            >
              Partial with gaps · {primary_roster.total_shortfall} gap
              {primary_roster.total_shortfall === 1 ? "" : "s"}
            </button>
          ) : (
            <button
              type="button"
              onClick={onNavigateConflicts}
              className="inline-flex items-center rounded-[4px] border border-[#F5D08A] bg-[#FEF8EC] px-2 py-0.5 text-[12px] font-medium text-[#9A5B13] tabular-nums transition-colors hover:bg-[#FDEFC7]"
            >
              Publish blocked · Review issues
            </button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-3 text-[12px] text-[#5C5C57] tabular-nums">
          <span className="inline-flex items-center gap-1.5" title="Assigned process block">
            <span className="inline-block h-2.5 w-0.5 bg-[#1F5C4D]" />
            Working (C = cover)
          </span>
          <span className="inline-flex items-center gap-1.5" title="Uncovered process shortfall or hard rule violation">
            <span className="inline-block h-2.5 w-2.5 rounded-[2px] border border-[#FECDCA] bg-[#FEF3F2]" />
            Gap / Hard rule
          </span>
          <span className="inline-flex items-center gap-1.5" title="Weekly off, consecutive days, or capacity breach">
            <span className="inline-block h-2.5 w-2.5 rounded-[2px] border border-[#9A5B13] bg-[#FEF8EC]" />
            Rest / capacity breach
          </span>
        </div>
      </header>

      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E4E4E0] bg-[#FFFFFF] px-5 py-2">
        <div className="flex items-center gap-2">
          {viewMode === "week" && (
            <div className="flex items-center gap-1">
              <button
                type="button"
                disabled={weekIndex <= 0}
                onClick={() => setWeekIndex((i) => Math.max(0, i - 1))}
                aria-label="Previous week"
                className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2 py-0.5 text-[13px] text-[#1C1C1A] hover:bg-[#F7F7F5] disabled:cursor-not-allowed disabled:opacity-40"
              >
                &lt;
              </button>
              <span className="min-w-[144px] text-center text-[13px] font-medium text-[#1C1C1A] tabular-nums">
                {activeRangeLabel}
              </span>
              <button
                type="button"
                disabled={weekIndex >= weekWindows.length - 1}
                onClick={() => setWeekIndex((i) => Math.min(weekWindows.length - 1, i + 1))}
                aria-label="Next week"
                className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2 py-0.5 text-[13px] text-[#1C1C1A] hover:bg-[#F7F7F5] disabled:cursor-not-allowed disabled:opacity-40"
              >
                &gt;
              </button>
            </div>
          )}

          {viewMode === "month" && (
            <span className="px-1 text-[13px] font-medium text-[#1C1C1A] tabular-nums">
              {activeRangeLabel}
            </span>
          )}

          <div
            className="flex rounded-[6px] border border-[#E4E4E0] bg-[#F7F7F5] p-[2px]"
            role="group"
            aria-label="Roster view scope"
          >
            {(
              [
                { id: "company", label: "Company" },
                { id: "pod", label: "Pod" },
                { id: "brand", label: "Brand" },
                { id: "process", label: "Process" },
                { id: "employee", label: "Employee" },
              ] as { id: RosterViewMode; label: string }[]
            ).map((opt) => (
              <button
                key={opt.id}
                type="button"
                onClick={() => setViewScope(opt.id)}
                className={`rounded-[4px] px-2 py-0.5 text-[12px] ${
                  viewScope === opt.id
                    ? "bg-[#FFFFFF] font-medium text-[#1F5C4D]"
                    : "text-[#5C5C57] hover:text-[#1C1C1A]"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>

          <div
            className="flex rounded-[6px] border border-[#E4E4E0] bg-[#F7F7F5] p-[2px]"
            role="group"
            aria-label="View mode"
          >
            <button
              type="button"
              onClick={() => setViewMode("week")}
              className={`rounded-[4px] px-2 py-0.5 text-[12px] ${
                viewMode === "week"
                  ? "bg-[#FFFFFF] font-medium text-[#1F5C4D]"
                  : "text-[#5C5C57] hover:text-[#1C1C1A]"
              }`}
            >
              Week
            </button>
            <button
              type="button"
              onClick={() => setViewMode("month")}
              className={`rounded-[4px] px-2 py-0.5 text-[12px] ${
                viewMode === "month"
                  ? "bg-[#FFFFFF] font-medium text-[#1F5C4D]"
                  : "text-[#5C5C57] hover:text-[#1C1C1A]"
              }`}
            >
              Month
            </button>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {viewScope === "company" && (
            <>
              <select
                aria-label="Filter by pod"
                value={podFilter}
                onChange={(e) => setPodFilter(e.target.value)}
                className={TOOLBAR_CONTROL_CLASS}
              >
                <option value="all">All pods</option>
                {master_data.pods.map((pod) => (
                  <option key={pod.id} value={pod.id}>
                    {pod.name}
                  </option>
                ))}
              </select>

              <select
                aria-label="Filter by brand"
                value={brandFilter}
                onChange={(e) => handleBrandChange(e.target.value)}
                className={TOOLBAR_CONTROL_CLASS}
              >
                <option value="all">All brands</option>
                {master_data.brands.map((brand) => (
                  <option key={brand.id} value={brand.id}>
                    {brand.name}
                  </option>
                ))}
              </select>

              <select
                aria-label="Filter by process"
                value={processFilter}
                onChange={(e) => setProcessFilter(e.target.value)}
                className={TOOLBAR_CONTROL_CLASS}
              >
                <option value="all">All processes</option>
                {availableProcesses.map((proc) => (
                  <option key={proc.id} value={proc.id}>
                    {proc.brand_name} · {proc.type}
                  </option>
                ))}
              </select>

              {hasActiveFilters && (
                <button
                  type="button"
                  onClick={resetFilters}
                  className={`${TOOLBAR_CONTROL_CLASS} font-medium text-[#1F5C4D] hover:bg-[#F7F7F5]`}
                >
                  Reset
                </button>
              )}

              <span className="text-[12px] text-[#5C5C57] tabular-nums">
                {filteredEmployees.length} of {master_data.employees.length} staff
              </span>
            </>
          )}

          {viewScope === "pod" && (
            <select
              aria-label="Select pod"
              value={selectedPodId ?? ""}
              onChange={(e) => setSelectedPodId(Number(e.target.value))}
              className={`${TOOLBAR_CONTROL_CLASS} font-medium`}
            >
              {master_data.pods.map((pod) => (
                <option key={pod.id} value={pod.id}>
                  {pod.name}
                </option>
              ))}
            </select>
          )}

          {viewScope === "brand" && (
            <select
              aria-label="Select brand"
              value={selectedBrandId ?? ""}
              onChange={(e) => setSelectedBrandId(Number(e.target.value))}
              className={`${TOOLBAR_CONTROL_CLASS} font-medium`}
            >
              {master_data.brands.map((brand) => (
                <option key={brand.id} value={brand.id}>
                  {brand.name}
                </option>
              ))}
            </select>
          )}

          {viewScope === "process" && (
            <>
              <select
                aria-label="Select process brand"
                value={selectedBrandId ?? ""}
                onChange={(e) => {
                  const bid = Number(e.target.value);
                  setSelectedBrandId(bid);
                  const firstProc = master_data.processes.find(
                    (p) => p.brand_id === bid,
                  );
                  if (firstProc) setSelectedProcessId(firstProc.id);
                }}
                className={`${TOOLBAR_CONTROL_CLASS} font-medium`}
              >
                {master_data.brands.map((brand) => (
                  <option key={brand.id} value={brand.id}>
                    {brand.name}
                  </option>
                ))}
              </select>
              <select
                aria-label="Select process"
                value={activeProcess?.id ?? ""}
                onChange={(e) => setSelectedProcessId(Number(e.target.value))}
                className={`${TOOLBAR_CONTROL_CLASS} font-medium`}
              >
                {processViewProcesses.map((proc) => (
                  <option key={proc.id} value={proc.id}>
                    {proc.type} ({proc.load_units}u)
                  </option>
                ))}
              </select>
            </>
          )}

          {viewScope === "employee" && (
            <select
              aria-label="Select employee"
              value={selectedEmployeeId ?? ""}
              onChange={(e) => setSelectedEmployeeId(Number(e.target.value))}
              className={`${TOOLBAR_CONTROL_CLASS} font-medium`}
            >
              {master_data.employees.map((emp) => (
                <option key={emp.id} value={emp.id}>
                  {emp.name} ({emp.pod_name})
                </option>
              ))}
            </select>
          )}
        </div>
      </div>

      {/* Pod summary strip when in Pod view */}
      {viewScope === "pod" && activePod && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E4E4E0] bg-[#FFFFFF] px-4 py-1.5 text-[12px]">
          <div className="flex flex-wrap items-center gap-3">
            <span className="font-semibold text-[#1C1C1A]">{activePod.name}</span>
            <span className="text-[#5C5C57]">
              Pod lead:{" "}
              <strong className="font-medium text-[#1C1C1A]">
                {activePodLead?.name ?? "Unassigned"}
              </strong>
            </span>
            <span className="text-[#5C5C57] tabular-nums">
              {filteredEmployees.length} employee{filteredEmployees.length === 1 ? "" : "s"}
            </span>
          </div>
          {(() => {
            const podGaps = primary_roster.coverage_gaps.filter((g) =>
              podProcessIds.has(g.process_id),
            );
            return podGaps.length > 0 ? (
              <button
                type="button"
                onClick={onNavigateConflicts}
                className="rounded-[4px] border border-[#FECDCA] bg-[#FEF3F2] px-2 py-0.5 font-medium text-[#B42318] tabular-nums"
              >
                {podGaps.length} coverage gap{podGaps.length === 1 ? "" : "s"} in pod
              </button>
            ) : (
              <span className="rounded-[4px] border border-[#1F5C4D] bg-[#FFFFFF] px-2 py-0.5 font-medium text-[#1F5C4D]">
                All pod processes covered
              </span>
            );
          })()}
        </div>
      )}

      {/* View Content */}
      {viewScope === "brand" ? (
        <div className="flex-1 overflow-hidden">
          <BrandRosterView
            brand={activeBrand}
            processes={brandScope.processes}
            assignedEmployees={brandScope.assignedEmployees}
            visibleDates={visibleDates}
            viewMode={viewMode}
            daysByKey={daysByKey}
            dailySummaryByDate={dailySummaryByDate}
            procCovMap={procCovMap}
            gaps={primary_roster.coverage_gaps}
            employeesById={employeesById}
            selectedDate={selectedDate}
            onSelectDate={onSelectDate}
            onSelectCell={(employee, dayEntry) => {
              onSelectDate(null);
              setSelectedCell({ employee, dayEntry });
            }}
            dataset={dataset}
          />
        </div>
      ) : viewScope === "process" ? (
        <div className="flex-1 overflow-hidden">
          <ProcessRosterView
            process={activeProcess}
            eligibleEmployees={processEligibleEmployees}
            visibleDates={visibleDates}
            viewMode={viewMode}
            daysByKey={daysByKey}
            dailySummaryByDate={dailySummaryByDate}
            procCovMap={procCovMap}
            gaps={primary_roster.coverage_gaps}
            selectedDate={selectedDate}
            onSelectDate={onSelectDate}
            onSelectCell={(employee, dayEntry) => {
              onSelectDate(null);
              setSelectedCell({ employee, dayEntry });
            }}
            dataset={dataset}
          />
        </div>
      ) : viewScope === "employee" ? (
        <div className="flex-1 overflow-hidden">
          <EmployeeRosterView
            employee={activeEmployee}
            summary={activeEmployeeSummary}
            dates={allMonthDates}
            daysByKey={daysByKey}
            dailySummaryByDate={dailySummaryByDate}
            violationsByEmpDate={violationsByEmpDate}
            processesById={processesById}
            onSelectCell={(employee, dayEntry) => {
              onSelectDate(null);
              setSelectedCell({ employee, dayEntry });
            }}
            dataset={dataset}
          />
        </div>
      ) : (
        /* Scrollable Company / Pod TanStack Table Container */
        <div className="flex-1 overflow-hidden p-2">
          <div className="h-full w-full overflow-auto rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF]">
          {filteredEmployees.length === 0 ? (
            <div className="flex h-full flex-col items-center justify-center gap-2 p-8 text-center">
              <div className="text-[14px] font-medium text-[#1C1C1A]">
                No employees match the selected filters
              </div>
              <div className="text-[13px] text-[#5C5C57]">
                Adjust the pod, brand, or process filter to view assigned schedules.
              </div>
              <button
                type="button"
                onClick={resetFilters}
                className="mt-1 rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-3 py-1.5 text-[13px] font-medium text-[#1F5C4D] hover:bg-[#F7F7F5]"
              >
                Reset filters
              </button>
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
                {/* Row 1: Date headers */}
                <tr>
                  <th
                    className={`sticky left-0 z-30 border-b border-r border-[#E4E4E0] bg-[#FFFFFF] px-2.5 py-1.5 text-left text-[12px] font-medium text-[#5C5C57] ${
                      viewMode === "week" ? "w-[164px]" : "w-[172px] min-w-[172px]"
                    }`}
                  >
                    Employee
                  </th>
                  {visibleDates.map((iso) => {
                    const { weekday, dayMonth } = formatDayHeaderParts(iso);
                    const summary = dailySummaryByDate.get(iso);
                    const isSelected = selectedDate === iso;
                    return (
                      <th
                        key={iso}
                        className={`border-b border-r border-[#E4E4E0] p-0 text-left align-top ${
                          viewMode === "month" ? "w-[116px] min-w-[116px]" : ""
                        } ${isSelected ? "bg-[#F7F7F5]" : "bg-[#FFFFFF]"}`}
                      >
                        <button
                          type="button"
                          onClick={() => {
                            setSelectedCell(null);
                            onSelectDate(isSelected ? null : iso);
                          }}
                          className="flex w-full flex-col px-2 py-1 text-left hover:bg-[#F7F7F5]"
                        >
                          <span className="truncate text-[13px] font-medium text-[#1C1C1A] tabular-nums">
                            {weekday} {dayMonth}
                          </span>
                          <span className="truncate text-[12px] font-normal text-[#5C5C57] tabular-nums">
                            {summary
                              ? `${summary.working_employee_ids.length} on · ${
                                  summary.weekly_off_employee_ids.length +
                                  summary.holiday_employee_ids.length +
                                  summary.leave_employee_ids.length +
                                  summary.comp_off_employee_ids.length
                                } off`
                              : "—"}
                            {summary?.holiday_name ? ` · ${summary.holiday_name}` : ""}
                          </span>
                        </button>
                      </th>
                    );
                  })}
                </tr>

                {/* Row 2: Pinned Coverage summary row */}
                <tr className="bg-[#F7F7F5]">
                  <th
                    className={`sticky left-0 z-30 border-b border-r border-[#E4E4E0] bg-[#F7F7F5] px-2.5 py-1 text-left text-[12px] font-medium text-[#5C5C57] ${
                      viewMode === "week" ? "w-[164px]" : "w-[172px] min-w-[172px]"
                    }`}
                  >
                    Coverage
                  </th>
                  {visibleDates.map((iso) => {
                    const summary = dailySummaryByDate.get(iso);
                    const gaps = getFilteredGapsForDate(summary);
                    const hasGap = gaps.length > 0;
                    const primaryGapLabel =
                      gaps.length === 1
                        ? `${gaps[0].brand_name} ${gaps[0].process_type}, short ${gaps[0].shortfall}`
                        : gaps.length > 1
                          ? `${gaps[0].brand_name} ${gaps[0].process_type}, short ${gaps[0].shortfall} (+${gaps.length - 1})`
                          : "";
                    const gapTooltip = gaps
                      .map((g) => `${g.brand_name} ${g.process_type}, short ${g.shortfall}: ${g.reason}`)
                      .join("\n");

                    return (
                      <th
                        key={`cov-${iso}`}
                        className={`border-b border-r border-[#E4E4E0] p-0 text-left ${
                          hasGap ? "bg-[#FEF3F2]" : "bg-[#F7F7F5]"
                        }`}
                      >
                        <button
                          type="button"
                          title={hasGap ? gapTooltip : "All required processes covered"}
                          onClick={() => {
                            setSelectedCell(null);
                            onSelectDate(iso);
                          }}
                          className={`block w-full truncate px-2 py-1 text-left text-[12px] tabular-nums ${
                            hasGap
                              ? "font-medium text-[#B42318] hover:bg-[#FEE4E2]"
                              : "font-normal text-[#1F5C4D] hover:bg-[#EFEFEC]"
                          }`}
                        >
                          {hasGap
                            ? primaryGapLabel
                            : summary
                              ? `${summary.covered_process_count}/${summary.required_process_count} covered`
                              : "—"}
                        </button>
                      </th>
                    );
                  })}
                </tr>
              </thead>

              <tbody>
                {table.getRowModel().rows.map((row) => {
                  return (
                    <tr key={row.id} className="bg-[#FFFFFF]">
                      {row.getVisibleCells().map((cell, idx) => {
                        if (idx === 0) {
                          return (
                            <td
                              key={cell.id}
                              className={`sticky left-0 z-10 border-b border-r border-[#E4E4E0] bg-[#FFFFFF] px-2.5 py-[3px] align-middle ${
                                viewMode === "week" ? "w-[164px]" : "w-[172px] min-w-[172px]"
                              }`}
                            >
                              {flexRender(cell.column.columnDef.cell, cell.getContext())}
                            </td>
                          );
                        }
                        const colDate = cell.column.id;
                        const isColSelected = selectedDate === colDate;
                        return (
                          <td
                            key={cell.id}
                            className={`border-b border-r border-[#E4E4E0] px-1 py-[3px] align-middle ${
                              viewMode === "month" ? "w-[116px] min-w-[116px]" : ""
                            } ${isColSelected ? "bg-[#F7F7F5]" : "bg-[#FFFFFF]"}`}
                          >
                            {flexRender(cell.column.columnDef.cell, cell.getContext())}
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
        </div>
      )}

      {/* Drawers (shadow only on drawers) */}
      {selectedCell && (
        <CellDetailDrawer
          rosterId={selectedRosterId}
          revision={selectedRevision}
          rosterStatus={selectedRosterStatus}
          employee={selectedCell.employee}
          dayEntry={selectedCell.dayEntry}
          violations={
            violationsByEmpDate.get(
              `${selectedCell.employee.id}|${selectedCell.dayEntry.on_date}`,
            ) ?? []
          }
          allProcesses={master_data.processes}
          onClose={() => setSelectedCell(null)}
          onCellSaved={async (resp: PatchRosterDayResponse) => {
            setSelectedCell((prev) =>
              prev
                ? {
                    ...prev,
                    dayEntry: resp.day,
                  }
                : null,
            );
            if (onRefreshActiveRoster) {
              await onRefreshActiveRoster();
            }
          }}
        />
      )}

      {activeDaySummary && !selectedCell && (
        <DaySummaryDrawer
          summary={activeDaySummary}
          employeesById={employeesById}
          daysByKey={daysByKey}
          onSelectEmployeeDay={(employee, dayEntry) => {
            onSelectDate(null);
            setSelectedCell({ employee, dayEntry });
          }}
          onClose={() => onSelectDate(null)}
        />
      )}
    </div>
  );
}
