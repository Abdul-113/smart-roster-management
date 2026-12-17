import { useEffect, useMemo, useState } from "react";
import { createColumnHelper } from "@tanstack/react-table";
import { ApiError, rosterClient } from "../api/rosterClient";
import type {
  CoverageRuleType,
  SetupAssignmentItem,
  SetupBrandItem,
  SetupCoverageRuleItem,
  SetupEmployeeItem,
  SetupHolidayItem,
  SetupPodItem,
  SetupProcessItem,
  SetupShiftItem,
} from "../types/roster";
import { formatDisplayDate } from "../utils/dateUtils";
import {
  ConfirmDialog,
  SetupDataTable,
  SetupDrawer,
  StatusPill,
} from "./SetupPrimitives";
import {
  AlertBanner,
  BTN_PRIMARY,
  BTN_SECONDARY,
  BTN_TABLE_ACTION,
  BTN_TABLE_DANGER,
  FORM_INPUT_CLASS,
  FORM_SELECT_CLASS,
  SearchIcon,
  StatusBadge,
  TOOLBAR_CONTROL_CLASS,
} from "./ui";

export type SetupTabId =
  | "employees"
  | "pods"
  | "brands"
  | "processes"
  | "assignments"
  | "coverage_rules"
  | "holidays";

const TABS: { id: SetupTabId; label: string; addLabel: string }[] = [
  { id: "employees", label: "Employees", addLabel: "Add employee" },
  { id: "pods", label: "Pods", addLabel: "Add pod" },
  { id: "brands", label: "Brands", addLabel: "Add brand" },
  { id: "processes", label: "Processes", addLabel: "Add process" },
  { id: "assignments", label: "Assignments", addLabel: "Add assignment" },
  { id: "coverage_rules", label: "Coverage Rules", addLabel: "Add coverage rule" },
  { id: "holidays", label: "Holidays", addLabel: "Add holiday" },
];

const WEEKDAYS: { id: number; label: string }[] = [
  { id: 0, label: "Mon" },
  { id: 1, label: "Tue" },
  { id: 2, label: "Wed" },
  { id: 3, label: "Thu" },
  { id: 4, label: "Fri" },
  { id: 5, label: "Sat" },
  { id: 6, label: "Sun" },
];

const COMMON_PROCESS_TYPES = ["CS", "ACC", "NDR", "Retention", "Other"] as const;

function formatWeekdays(days: number[]): string {
  if (days.length === 7) return "Mon–Sun (7 days)";
  if (days.length === 6 && !days.includes(6)) return "Mon–Sat (Sun off)";
  if (days.length === 5 && !days.includes(5) && !days.includes(6)) return "Mon–Fri (Weekdays)";
  return days.map((d) => WEEKDAYS[d]?.label ?? String(d)).join(", ");
}

interface SetupScreenProps {
  masterDataChanged: boolean;
  onMasterDataChanged: () => Promise<void>;
  onNavigateGenerate: () => void;
}

const empCol = createColumnHelper<SetupEmployeeItem>();
const podCol = createColumnHelper<SetupPodItem>();
const brandCol = createColumnHelper<SetupBrandItem>();
const procCol = createColumnHelper<SetupProcessItem>();
const assignCol = createColumnHelper<SetupAssignmentItem>();
const ruleCol = createColumnHelper<SetupCoverageRuleItem>();
const holidayCol = createColumnHelper<SetupHolidayItem>();

export function SetupScreen({
  masterDataChanged,
  onMasterDataChanged,
  onNavigateGenerate,
}: SetupScreenProps) {
  const [activeTab, setActiveTab] = useState<SetupTabId>("employees");
  const [loading, setLoading] = useState<boolean>(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const [shifts, setShifts] = useState<SetupShiftItem[]>([]);
  const [pods, setPods] = useState<SetupPodItem[]>([]);
  const [employees, setEmployees] = useState<SetupEmployeeItem[]>([]);
  const [brands, setBrands] = useState<SetupBrandItem[]>([]);
  const [processes, setProcesses] = useState<SetupProcessItem[]>([]);
  const [assignments, setAssignments] = useState<SetupAssignmentItem[]>([]);
  const [coverageRules, setCoverageRules] = useState<SetupCoverageRuleItem[]>([]);
  const [holidays, setHolidays] = useState<SetupHolidayItem[]>([]);

  // Search/filter within Setup tabs
  const [searchText, setSearchText] = useState<string>("");
  const [activeOnly, setActiveOnly] = useState<boolean>(false);

  // Drawer & confirmation dialog state
  const [drawerOpen, setDrawerOpen] = useState<boolean>(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState<boolean>(false);
  const [confirmState, setConfirmState] = useState<{
    title: string;
    message: string;
    confirmLabel: string;
    destructive?: boolean;
    onConfirm: () => Promise<void>;
  } | null>(null);
  const [confirmBusy, setConfirmBusy] = useState<boolean>(false);

  // Entity form states
  const [empForm, setEmpForm] = useState<{
    id: number | null;
    name: string;
    employee_code: string;
    pod_id: number;
    daily_capacity: number;
    weekly_offs: number;
    max_consecutive_days: number;
    joined_on: string;
    left_on: string;
    active: boolean;
  } | null>(null);

  const [podForm, setPodForm] = useState<{
    id: number | null;
    name: string;
    lead_employee_id: number | null;
    employee_ids: number[];
    active: boolean;
  } | null>(null);

  const [brandForm, setBrandForm] = useState<{
    id: number | null;
    name: string;
    active: boolean;
  } | null>(null);

  const [procForm, setProcForm] = useState<{
    id: number | null;
    brand_id: number;
    shift_id: number;
    typePreset: string;
    customType: string;
    operating_weekdays: number[];
    closed_on_holidays: boolean;
    load_units: number;
    active: boolean;
  } | null>(null);

  const [assignForm, setAssignForm] = useState<{
    id: number | null;
    employee_id: number;
    process_id: number;
    role: "primary" | "backup";
    priority: number;
    effective_from: string;
    effective_to: string;
    active: boolean;
  } | null>(null);

  const [ruleForm, setRuleForm] = useState<{
    id: number | null;
    process_id: number;
    rule_type: CoverageRuleType;
    weekday: number;
    on_date: string;
    min_staff: number;
    effective_from: string;
    effective_to: string;
    active: boolean;
  } | null>(null);

  const [holidayForm, setHolidayForm] = useState<{
    id: number | null;
    on_date: string;
    name: string;
  } | null>(null);

  const loadAllSetupData = async (silent = false) => {
    if (!silent) setLoading(true);
    setLoadError(null);
    try {
      const [sh, pds, emps, brs, procs, assigns, rules, hols] = await Promise.all([
        rosterClient.listSetupShifts(),
        rosterClient.listSetupPods(),
        rosterClient.listSetupEmployees(),
        rosterClient.listSetupBrands(),
        rosterClient.listSetupProcesses(),
        rosterClient.listSetupAssignments(),
        rosterClient.listSetupCoverageRules(),
        rosterClient.listSetupHolidays(),
      ]);
      setShifts(sh);
      setPods(pds);
      setEmployees(emps);
      setBrands(brs);
      setProcesses(procs);
      setAssignments(assigns);
      setCoverageRules(rules);
      setHolidays(hols);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : "Failed to load setup data.");
    } finally {
      if (!silent) setLoading(false);
    }
  };

  useEffect(() => {
    void loadAllSetupData();
  }, []);

  const closeAllDrawers = () => {
    setDrawerOpen(false);
    setFormError(null);
    setEmpForm(null);
    setPodForm(null);
    setBrandForm(null);
    setProcForm(null);
    setAssignForm(null);
    setRuleForm(null);
    setHolidayForm(null);
  };

  const openAddDrawer = () => {
    closeAllDrawers();
    setActionError(null);
    if (activeTab === "employees") {
      setEmpForm({
        id: null,
        name: "",
        employee_code: "",
        pod_id: pods[0]?.id ?? 0,
        daily_capacity: 100,
        weekly_offs: 1,
        max_consecutive_days: 6,
        joined_on: "",
        left_on: "",
        active: true,
      });
    } else if (activeTab === "pods") {
      setPodForm({
        id: null,
        name: "",
        lead_employee_id: null,
        employee_ids: [],
        active: true,
      });
    } else if (activeTab === "brands") {
      setBrandForm({ id: null, name: "", active: true });
    } else if (activeTab === "processes") {
      setProcForm({
        id: null,
        brand_id: brands[0]?.id ?? 0,
        shift_id: shifts[0]?.id ?? 0,
        typePreset: "CS",
        customType: "",
        operating_weekdays: [0, 1, 2, 3, 4, 5, 6],
        closed_on_holidays: false,
        load_units: 50,
        active: true,
      });
    } else if (activeTab === "assignments") {
      setAssignForm({
        id: null,
        employee_id: employees[0]?.id ?? 0,
        process_id: processes[0]?.id ?? 0,
        role: "primary",
        priority: 1,
        effective_from: "",
        effective_to: "",
        active: true,
      });
    } else if (activeTab === "coverage_rules") {
      setRuleForm({
        id: null,
        process_id: processes[0]?.id ?? 0,
        rule_type: "default",
        weekday: 0,
        on_date: "2027-01-20",
        min_staff: 1,
        effective_from: "",
        effective_to: "",
        active: true,
      });
    } else if (activeTab === "holidays") {
      setHolidayForm({ id: null, on_date: "2027-01-26", name: "" });
    }
    setDrawerOpen(true);
  };

  const afterMutation = async () => {
    await loadAllSetupData(true);
    await onMasterDataChanged();
  };

  // Filtered views
  const q = searchText.trim().toLowerCase();
  const filteredEmployees = useMemo(
    () =>
      employees.filter((e) => {
        if (activeOnly && !e.active) return false;
        if (!q) return true;
        return (
          e.name.toLowerCase().includes(q) ||
          e.employee_code.toLowerCase().includes(q) ||
          e.pod_name.toLowerCase().includes(q)
        );
      }),
    [employees, q, activeOnly],
  );
  const filteredPods = useMemo(
    () =>
      pods.filter((p) => {
        if (activeOnly && !p.active) return false;
        if (!q) return true;
        return (
          p.name.toLowerCase().includes(q) ||
          (p.lead_employee_name ?? "").toLowerCase().includes(q)
        );
      }),
    [pods, q, activeOnly],
  );
  const filteredBrands = useMemo(
    () =>
      brands.filter((b) => {
        if (activeOnly && !b.active) return false;
        if (!q) return true;
        return b.name.toLowerCase().includes(q);
      }),
    [brands, q, activeOnly],
  );
  const filteredProcesses = useMemo(
    () =>
      processes.filter((p) => {
        if (activeOnly && !p.active) return false;
        if (!q) return true;
        return (
          p.brand_name.toLowerCase().includes(q) ||
          p.type.toLowerCase().includes(q) ||
          p.shift_name.toLowerCase().includes(q)
        );
      }),
    [processes, q, activeOnly],
  );
  const filteredAssignments = useMemo(
    () =>
      assignments.filter((a) => {
        if (activeOnly && !a.active) return false;
        if (!q) return true;
        return (
          a.employee_name.toLowerCase().includes(q) ||
          a.brand_name.toLowerCase().includes(q) ||
          a.process_type.toLowerCase().includes(q)
        );
      }),
    [assignments, q, activeOnly],
  );
  const filteredRules = useMemo(
    () =>
      coverageRules.filter((r) => {
        if (activeOnly && !r.active) return false;
        if (!q) return true;
        return (
          r.brand_name.toLowerCase().includes(q) ||
          r.process_type.toLowerCase().includes(q) ||
          r.rule_type.toLowerCase().includes(q)
        );
      }),
    [coverageRules, q, activeOnly],
  );
  const filteredHolidays = useMemo(
    () =>
      q
        ? holidays.filter(
            (h) => h.name.toLowerCase().includes(q) || h.on_date.includes(q),
          )
        : holidays,
    [holidays, q],
  );

  // Column definitions
  const employeeColumns = useMemo(
    () => [
      empCol.accessor("employee_code", {
        header: "Code",
        cell: (info) => (
          <span className="text-[12px] text-[#5C5C57] tabular-nums">{info.getValue()}</span>
        ),
      }),
      empCol.accessor("name", {
        header: "Employee",
        cell: (info) => (
          <span className="text-[13px] font-medium text-[#1C1C1A]">{info.getValue()}</span>
        ),
      }),
      empCol.accessor("pod_name", {
        header: "Pod",
        cell: (info) => <span className="text-[12px] text-[#1C1C1A]">{info.getValue()}</span>,
      }),
      empCol.accessor("daily_capacity", {
        header: "Capacity",
        cell: (info) => (
          <span className="text-[12px] text-[#1C1C1A] tabular-nums">{info.getValue()}u</span>
        ),
      }),
      empCol.accessor("weekly_offs", {
        header: "Weekly offs",
        cell: (info) => (
          <span className="text-[12px] text-[#1C1C1A] tabular-nums">{info.getValue()} / wk</span>
        ),
      }),
      empCol.accessor("max_consecutive_days", {
        header: "Max consecutive",
        cell: (info) => (
          <span className="text-[12px] text-[#1C1C1A] tabular-nums">{info.getValue()}d</span>
        ),
      }),
      empCol.display({
        id: "employment_dates",
        header: "Employment bounds",
        cell: (info) => {
          const e = info.row.original;
          if (!e.joined_on && !e.left_on) {
            return <span className="text-[12px] text-[#5C5C57]">Ongoing</span>;
          }
          return (
            <span className="text-[12px] text-[#1C1C1A] tabular-nums">
              {e.joined_on ? formatDisplayDate(e.joined_on) : "—"} →{" "}
              {e.left_on ? formatDisplayDate(e.left_on) : "—"}
            </span>
          );
        },
      }),
      empCol.accessor("active", {
        header: "Status",
        cell: (info) => <StatusPill active={info.getValue()} />,
      }),
      empCol.display({
        id: "actions",
        header: "Actions",
        cell: (info) => {
          const e = info.row.original;
          return (
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  closeAllDrawers();
                  setEmpForm({
                    id: e.id,
                    name: e.name,
                    employee_code: e.employee_code,
                    pod_id: e.pod_id,
                    daily_capacity: e.daily_capacity,
                    weekly_offs: e.weekly_offs,
                    max_consecutive_days: e.max_consecutive_days,
                    joined_on: e.joined_on ?? "",
                    left_on: e.left_on ?? "",
                    active: e.active,
                  });
                  setDrawerOpen(true);
                }}
                className={BTN_TABLE_ACTION}
              >
                Edit
              </button>
              <button
                type="button"
                onClick={() =>
                  setConfirmState({
                    title: e.active ? "Deactivate employee" : "Activate employee",
                    message: e.active
                      ? `Deactivate ${e.name}? Historical rosters stay preserved in snapshots.`
                      : `Re-activate ${e.name}?`,
                    confirmLabel: e.active ? "Deactivate" : "Activate",
                    destructive: e.active,
                    onConfirm: async () => {
                      await rosterClient.updateSetupEmployee(e.id, {
                        name: e.name,
                        employee_code: e.employee_code,
                        pod_id: e.pod_id,
                        daily_capacity: e.daily_capacity,
                        weekly_offs: e.weekly_offs,
                        max_consecutive_days: e.max_consecutive_days,
                        joined_on: e.joined_on,
                        left_on: e.left_on,
                        active: !e.active,
                      });
                      await afterMutation();
                    },
                  })
                }
                className={BTN_TABLE_ACTION}
              >
                {e.active ? "Deactivate" : "Activate"}
              </button>
            </div>
          );
        },
      }),
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [pods],
  );

  const podColumns = useMemo(
    () => [
      podCol.accessor("name", {
        header: "Pod",
        cell: (info) => (
          <span className="text-[13px] font-medium text-[#1C1C1A]">{info.getValue()}</span>
        ),
      }),
      podCol.accessor("lead_employee_name", {
        header: "Pod lead",
        cell: (info) => (
          <span className="text-[12px] text-[#1C1C1A]">{info.getValue() ?? "Unassigned"}</span>
        ),
      }),
      podCol.display({
        id: "counts",
        header: "Employees",
        cell: (info) => {
          const p = info.row.original;
          return (
            <span className="text-[12px] text-[#1C1C1A] tabular-nums">
              {p.active_employee_count} active / {p.employee_count} total
            </span>
          );
        },
      }),
      podCol.accessor("employee_names", {
        header: "Members",
        cell: (info) => {
          const names = info.getValue();
          return (
            <span className="text-[12px] text-[#5C5C57]">
              {names.length > 0 ? names.slice(0, 5).join(", ") : "None"}
              {names.length > 5 ? ` +${names.length - 5}` : ""}
            </span>
          );
        },
      }),
      podCol.accessor("active", {
        header: "Status",
        cell: (info) => <StatusPill active={info.getValue()} />,
      }),
      podCol.display({
        id: "actions",
        header: "Actions",
        cell: (info) => {
          const p = info.row.original;
          return (
            <button
              type="button"
              onClick={() => {
                closeAllDrawers();
                setPodForm({
                  id: p.id,
                  name: p.name,
                  lead_employee_id: p.lead_employee_id,
                  employee_ids: p.employee_ids,
                  active: p.active,
                });
                setDrawerOpen(true);
              }}
              className={BTN_TABLE_ACTION}
            >
              Edit
            </button>
          );
        },
      }),
    ],
    [],
  );

  const brandColumns = useMemo(
    () => [
      brandCol.accessor("name", {
        header: "Brand",
        cell: (info) => (
          <span className="text-[13px] font-medium text-[#1C1C1A]">{info.getValue()}</span>
        ),
      }),
      brandCol.accessor("processes", {
        header: "Processes",
        cell: (info) => {
          const list = info.getValue();
          if (list.length === 0) return <span className="text-[12px] text-[#5C5C57]">None</span>;
          return (
            <div className="flex flex-wrap gap-1">
              {list.map((p) => (
                <span
                  key={p.id}
                  className="rounded-[4px] border border-[#E4E4E0] bg-[#F7F7F5] px-1.5 py-0.5 text-[12px] text-[#1C1C1A]"
                >
                  {p.type} ({p.load_units}u)
                </span>
              ))}
            </div>
          );
        },
      }),
      brandCol.accessor("assigned_employees", {
        header: "Assigned employees",
        cell: (info) => {
          const list = info.getValue();
          if (list.length === 0) return <span className="text-[12px] text-[#5C5C57]">None</span>;
          return (
            <span className="text-[12px] text-[#1C1C1A]">
              {list.map((e) => e.employee_name).join(", ")}
            </span>
          );
        },
      }),
      brandCol.accessor("active", {
        header: "Status",
        cell: (info) => <StatusPill active={info.getValue()} />,
      }),
      brandCol.display({
        id: "actions",
        header: "Actions",
        cell: (info) => {
          const b = info.row.original;
          return (
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  closeAllDrawers();
                  setBrandForm({ id: b.id, name: b.name, active: b.active });
                  setDrawerOpen(true);
                }}
                className={BTN_TABLE_ACTION}
              >
                Edit
              </button>
              <button
                type="button"
                onClick={() =>
                  setConfirmState({
                    title: b.active ? "Deactivate brand" : "Activate brand",
                    message: b.active
                      ? `Deactivate ${b.name}? Historical rosters keep their snapshots.`
                      : `Re-activate ${b.name}?`,
                    confirmLabel: b.active ? "Deactivate" : "Activate",
                    destructive: b.active,
                    onConfirm: async () => {
                      await rosterClient.updateSetupBrand(b.id, {
                        name: b.name,
                        active: !b.active,
                      });
                      await afterMutation();
                    },
                  })
                }
                className={BTN_TABLE_ACTION}
              >
                {b.active ? "Deactivate" : "Activate"}
              </button>
              <button
                type="button"
                title={
                  b.referenced_by_rosters
                    ? "Used by existing rosters; deactivate instead of deleting"
                    : "Delete unused brand"
                }
                onClick={() =>
                  setConfirmState({
                    title: "Delete brand",
                    message: b.referenced_by_rosters
                      ? `${b.name} is referenced by existing rosters and cannot be deleted. Confirm anyway to verify backend protection.`
                      : `Delete unused brand ${b.name}?`,
                    confirmLabel: "Delete",
                    destructive: true,
                    onConfirm: async () => {
                      await rosterClient.deleteSetupBrand(b.id);
                      await afterMutation();
                    },
                  })
                }
                className={BTN_TABLE_DANGER}
              >
                Delete
              </button>
            </div>
          );
        },
      }),
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );

  const processColumns = useMemo(
    () => [
      procCol.accessor("brand_name", {
        header: "Brand",
        cell: (info) => (
          <span className="text-[13px] font-medium text-[#1C1C1A]">{info.getValue()}</span>
        ),
      }),
      procCol.accessor("type", {
        header: "Process type",
        cell: (info) => <span className="text-[12px] text-[#1C1C1A]">{info.getValue()}</span>,
      }),
      procCol.accessor("operating_weekdays", {
        header: "Operating weekdays",
        cell: (info) => (
          <span className="text-[12px] text-[#1C1C1A]">{formatWeekdays(info.getValue())}</span>
        ),
      }),
      procCol.accessor("closed_on_holidays", {
        header: "Public holidays",
        cell: (info) => (
          <span className="text-[12px] text-[#5C5C57]">
            {info.getValue() ? "Closed on holidays" : "Operational on holidays"}
          </span>
        ),
      }),
      procCol.accessor("load_units", {
        header: "Workload",
        cell: (info) => (
          <span className="text-[12px] text-[#1C1C1A] tabular-nums">{info.getValue()}u</span>
        ),
      }),
      procCol.accessor("shift_name", {
        header: "Shift",
        cell: (info) => <span className="text-[12px] text-[#5C5C57]">{info.getValue()}</span>,
      }),
      procCol.accessor("active", {
        header: "Status",
        cell: (info) => <StatusPill active={info.getValue()} />,
      }),
      procCol.display({
        id: "actions",
        header: "Actions",
        cell: (info) => {
          const p = info.row.original;
          const isPreset = COMMON_PROCESS_TYPES.includes(
            p.type as (typeof COMMON_PROCESS_TYPES)[number],
          );
          return (
            <button
              type="button"
              onClick={() => {
                closeAllDrawers();
                setProcForm({
                  id: p.id,
                  brand_id: p.brand_id,
                  shift_id: p.shift_id,
                  typePreset: isPreset && p.type !== "Other" ? p.type : "Other",
                  customType: isPreset && p.type !== "Other" ? "" : p.type,
                  operating_weekdays: p.operating_weekdays,
                  closed_on_holidays: p.closed_on_holidays,
                  load_units: p.load_units,
                  active: p.active,
                });
                setDrawerOpen(true);
              }}
              className={BTN_TABLE_ACTION}
            >
              Edit
            </button>
          );
        },
      }),
    ],
    [],
  );

  const assignmentColumns = useMemo(
    () => [
      assignCol.accessor("employee_name", {
        header: "Employee",
        cell: (info) => (
          <span className="text-[13px] font-medium text-[#1C1C1A]">{info.getValue()}</span>
        ),
      }),
      assignCol.accessor("brand_name", {
        header: "Brand",
        cell: (info) => <span className="text-[12px] text-[#1C1C1A]">{info.getValue()}</span>,
      }),
      assignCol.accessor("process_type", {
        header: "Process",
        cell: (info) => <span className="text-[12px] text-[#1C1C1A]">{info.getValue()}</span>,
      }),
      assignCol.accessor("role", {
        header: "Role",
        cell: (info) => (
          <StatusBadge tone={info.getValue() === "primary" ? "accent" : "neutral"}>
            <span className="capitalize">{info.getValue()}</span>
          </StatusBadge>
        ),
      }),
      assignCol.accessor("priority", {
        header: "Priority",
        cell: (info) => (
          <span className="text-[12px] text-[#1C1C1A] tabular-nums">{info.getValue()}</span>
        ),
      }),
      assignCol.accessor("effective_from", {
        header: "Effective from",
        cell: (info) => {
          const val = info.getValue();
          return (
            <span className="text-[12px] text-[#1C1C1A] tabular-nums">
              {val ? formatDisplayDate(val) : "—"}
            </span>
          );
        },
      }),
      assignCol.accessor("effective_to", {
        header: "Effective to",
        cell: (info) => {
          const val = info.getValue();
          return (
            <span className="text-[12px] text-[#1C1C1A] tabular-nums">
              {val ? formatDisplayDate(val) : "—"}
            </span>
          );
        },
      }),
      assignCol.accessor("active", {
        header: "Status",
        cell: (info) => <StatusPill active={info.getValue()} />,
      }),
      assignCol.display({
        id: "actions",
        header: "Actions",
        cell: (info) => {
          const a = info.row.original;
          return (
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  closeAllDrawers();
                  setAssignForm({
                    id: a.id,
                    employee_id: a.employee_id,
                    process_id: a.process_id,
                    role: a.role,
                    priority: a.priority,
                    effective_from: a.effective_from ?? "",
                    effective_to: a.effective_to ?? "",
                    active: a.active,
                  });
                  setDrawerOpen(true);
                }}
                className={BTN_TABLE_ACTION}
              >
                Edit
              </button>
              {a.active && (
                <button
                  type="button"
                  onClick={() =>
                    setConfirmState({
                      title: "Deactivate assignment",
                      message: `Deactivate ${a.employee_name}'s ${a.role} assignment for ${a.brand_name} ${a.process_type}? Historical records stay preserved.`,
                      confirmLabel: "Deactivate",
                      destructive: true,
                      onConfirm: async () => {
                        await rosterClient.deactivateSetupAssignment(a.id);
                        await afterMutation();
                      },
                    })
                  }
                  className={BTN_TABLE_DANGER}
                >
                  Deactivate
                </button>
              )}
            </div>
          );
        },
      }),
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );

  const ruleColumns = useMemo(
    () => [
      ruleCol.display({
        id: "process",
        header: "Process",
        cell: (info) => {
          const r = info.row.original;
          return (
            <span className="text-[13px] font-medium text-[#1C1C1A]">
              {r.brand_name} · {r.process_type}
            </span>
          );
        },
      }),
      ruleCol.accessor("rule_type", {
        header: "Rule type",
        cell: (info) => (
          <span className="text-[12px] capitalize text-[#1C1C1A]">{info.getValue()}</span>
        ),
      }),
      ruleCol.display({
        id: "target_day",
        header: "Weekday / Date",
        cell: (info) => {
          const r = info.row.original;
          if (r.rule_type === "date" && r.on_date) {
            return (
              <span className="text-[12px] font-medium text-[#1C1C1A] tabular-nums">
                {formatDisplayDate(r.on_date)}
              </span>
            );
          }
          if (r.rule_type === "weekday" && r.weekday !== null) {
            return (
              <span className="text-[12px] text-[#1C1C1A]">
                {WEEKDAYS[r.weekday]?.label ?? r.weekday}
              </span>
            );
          }
          return <span className="text-[12px] text-[#5C5C57]">All operating days</span>;
        },
      }),
      ruleCol.accessor("min_staff", {
        header: "Minimum staff",
        cell: (info) => (
          <span className="text-[12px] font-medium text-[#1C1C1A] tabular-nums">
            {info.getValue()}
          </span>
        ),
      }),
      ruleCol.display({
        id: "effective",
        header: "Effective bounds",
        cell: (info) => {
          const r = info.row.original;
          if (!r.effective_from && !r.effective_to) {
            return <span className="text-[12px] text-[#5C5C57]">Always</span>;
          }
          return (
            <span className="text-[12px] text-[#1C1C1A] tabular-nums">
              {r.effective_from ? formatDisplayDate(r.effective_from) : "—"} →{" "}
              {r.effective_to ? formatDisplayDate(r.effective_to) : "—"}
            </span>
          );
        },
      }),
      ruleCol.accessor("active", {
        header: "Status",
        cell: (info) => <StatusPill active={info.getValue()} />,
      }),
      ruleCol.display({
        id: "actions",
        header: "Actions",
        cell: (info) => {
          const r = info.row.original;
          return (
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  closeAllDrawers();
                  setRuleForm({
                    id: r.id,
                    process_id: r.process_id,
                    rule_type: r.rule_type,
                    weekday: r.weekday ?? 0,
                    on_date: r.on_date ?? "2027-01-20",
                    min_staff: r.min_staff,
                    effective_from: r.effective_from ?? "",
                    effective_to: r.effective_to ?? "",
                    active: r.active,
                  });
                  setDrawerOpen(true);
                }}
                className={BTN_TABLE_ACTION}
              >
                Edit
              </button>
              <button
                type="button"
                onClick={() =>
                  setConfirmState({
                    title: "Remove coverage rule",
                    message: `Delete this ${r.rule_type} coverage rule for ${r.brand_name} ${r.process_type}?`,
                    confirmLabel: "Remove",
                    destructive: true,
                    onConfirm: async () => {
                      await rosterClient.deleteSetupCoverageRule(r.id);
                      await afterMutation();
                    },
                  })
                }
                className={BTN_TABLE_DANGER}
              >
                Remove
              </button>
            </div>
          );
        },
      }),
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );

  const holidayColumns = useMemo(
    () => [
      holidayCol.accessor("on_date", {
        header: "Date",
        cell: (info) => (
          <span className="text-[13px] font-medium text-[#1C1C1A] tabular-nums">
            {formatDisplayDate(info.getValue())} ({info.getValue()})
          </span>
        ),
      }),
      holidayCol.accessor("name", {
        header: "Holiday name",
        cell: (info) => <span className="text-[13px] text-[#1C1C1A]">{info.getValue()}</span>,
      }),
      holidayCol.accessor("used_in_snapshots", {
        header: "Snapshots",
        cell: (info) => (
          <span className="text-[12px] text-[#5C5C57]">
            {info.getValue() ? "Recorded in past snapshots" : "Not in past snapshots"}
          </span>
        ),
      }),
      holidayCol.display({
        id: "actions",
        header: "Actions",
        cell: (info) => {
          const h = info.row.original;
          return (
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  closeAllDrawers();
                  setHolidayForm({ id: h.id, on_date: h.on_date, name: h.name });
                  setDrawerOpen(true);
                }}
                className={BTN_TABLE_ACTION}
              >
                Edit
              </button>
              <button
                type="button"
                onClick={() =>
                  setConfirmState({
                    title: "Remove holiday",
                    message: `Remove ${h.name} (${h.on_date}) from live holidays? Existing roster snapshots retain their historical holiday list.`,
                    confirmLabel: "Remove",
                    destructive: true,
                    onConfirm: async () => {
                      await rosterClient.deleteSetupHoliday(h.id);
                      await afterMutation();
                    },
                  })
                }
                className={BTN_TABLE_DANGER}
              >
                Remove
              </button>
            </div>
          );
        },
      }),
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );

  // Submit handlers
  const submitEmployee = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!empForm) return;
    setSaving(true);
    setFormError(null);
    try {
      const payload = {
        name: empForm.name,
        employee_code: empForm.employee_code.trim() || null,
        pod_id: empForm.pod_id,
        daily_capacity: empForm.daily_capacity,
        weekly_offs: empForm.weekly_offs,
        max_consecutive_days: empForm.max_consecutive_days,
        joined_on: empForm.joined_on || null,
        left_on: empForm.left_on || null,
        active: empForm.active,
      };
      if (empForm.id === null) {
        await rosterClient.createSetupEmployee(payload);
      } else {
        await rosterClient.updateSetupEmployee(empForm.id, payload);
      }
      closeAllDrawers();
      await afterMutation();
    } catch (err) {
      setFormError(err instanceof ApiError || err instanceof Error ? err.message : "Save failed.");
    } finally {
      setSaving(false);
    }
  };

  const submitPod = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!podForm) return;
    setSaving(true);
    setFormError(null);
    try {
      const payload = {
        name: podForm.name,
        lead_employee_id: podForm.lead_employee_id,
        employee_ids: podForm.employee_ids,
        active: podForm.active,
      };
      if (podForm.id === null) {
        await rosterClient.createSetupPod(payload);
      } else {
        await rosterClient.updateSetupPod(podForm.id, payload);
      }
      closeAllDrawers();
      await afterMutation();
    } catch (err) {
      setFormError(err instanceof ApiError || err instanceof Error ? err.message : "Save failed.");
    } finally {
      setSaving(false);
    }
  };

  const submitBrand = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!brandForm) return;
    setSaving(true);
    setFormError(null);
    try {
      const payload = { name: brandForm.name, active: brandForm.active };
      if (brandForm.id === null) {
        await rosterClient.createSetupBrand(payload);
      } else {
        await rosterClient.updateSetupBrand(brandForm.id, payload);
      }
      closeAllDrawers();
      await afterMutation();
    } catch (err) {
      setFormError(err instanceof ApiError || err instanceof Error ? err.message : "Save failed.");
    } finally {
      setSaving(false);
    }
  };

  const submitProcess = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!procForm) return;
    setSaving(true);
    setFormError(null);
    const resolvedType =
      procForm.typePreset === "Other" ? procForm.customType.trim() : procForm.typePreset;
    if (!resolvedType) {
      setFormError("Enter a custom process type.");
      setSaving(false);
      return;
    }
    try {
      const payload = {
        brand_id: procForm.brand_id,
        shift_id: procForm.shift_id,
        type: resolvedType,
        operating_weekdays: procForm.operating_weekdays,
        closed_on_holidays: procForm.closed_on_holidays,
        load_units: procForm.load_units,
        active: procForm.active,
      };
      if (procForm.id === null) {
        await rosterClient.createSetupProcess(payload);
      } else {
        await rosterClient.updateSetupProcess(procForm.id, payload);
      }
      closeAllDrawers();
      await afterMutation();
    } catch (err) {
      setFormError(err instanceof ApiError || err instanceof Error ? err.message : "Save failed.");
    } finally {
      setSaving(false);
    }
  };

  const submitAssignment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!assignForm) return;
    setSaving(true);
    setFormError(null);
    try {
      const payload = {
        employee_id: assignForm.employee_id,
        process_id: assignForm.process_id,
        role: assignForm.role,
        priority: assignForm.priority,
        effective_from: assignForm.effective_from || null,
        effective_to: assignForm.effective_to || null,
        active: assignForm.active,
      };
      if (assignForm.id === null) {
        await rosterClient.createSetupAssignment(payload);
      } else {
        await rosterClient.updateSetupAssignment(assignForm.id, payload);
      }
      closeAllDrawers();
      await afterMutation();
    } catch (err) {
      setFormError(err instanceof ApiError || err instanceof Error ? err.message : "Save failed.");
    } finally {
      setSaving(false);
    }
  };

  const submitCoverageRule = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!ruleForm) return;
    setSaving(true);
    setFormError(null);
    try {
      const payload = {
        process_id: ruleForm.process_id,
        rule_type: ruleForm.rule_type,
        weekday: ruleForm.rule_type === "weekday" ? ruleForm.weekday : null,
        on_date: ruleForm.rule_type === "date" ? ruleForm.on_date : null,
        min_staff: ruleForm.min_staff,
        effective_from: ruleForm.effective_from || null,
        effective_to: ruleForm.effective_to || null,
        active: ruleForm.active,
      };
      if (ruleForm.id === null) {
        await rosterClient.createSetupCoverageRule(payload);
      } else {
        await rosterClient.updateSetupCoverageRule(ruleForm.id, payload);
      }
      closeAllDrawers();
      await afterMutation();
    } catch (err) {
      setFormError(err instanceof ApiError || err instanceof Error ? err.message : "Save failed.");
    } finally {
      setSaving(false);
    }
  };

  const submitHoliday = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!holidayForm) return;
    setSaving(true);
    setFormError(null);
    try {
      const payload = { on_date: holidayForm.on_date, name: holidayForm.name };
      if (holidayForm.id === null) {
        await rosterClient.createSetupHoliday(payload);
      } else {
        await rosterClient.updateSetupHoliday(holidayForm.id, payload);
      }
      closeAllDrawers();
      await afterMutation();
    } catch (err) {
      setFormError(err instanceof ApiError || err instanceof Error ? err.message : "Save failed.");
    } finally {
      setSaving(false);
    }
  };

  const currentTabMeta = TABS.find((t) => t.id === activeTab)!;

  const tabCounts: Record<SetupTabId, number> = {
    employees: employees.length,
    pods: pods.length,
    brands: brands.length,
    processes: processes.length,
    assignments: assignments.length,
    coverage_rules: coverageRules.length,
    holidays: holidays.length,
  };

  const activeVisibleCount = (() => {
    switch (activeTab) {
      case "employees":
        return filteredEmployees.length;
      case "pods":
        return filteredPods.length;
      case "brands":
        return filteredBrands.length;
      case "processes":
        return filteredProcesses.length;
      case "assignments":
        return filteredAssignments.length;
      case "coverage_rules":
        return filteredRules.length;
      case "holidays":
        return filteredHolidays.length;
    }
  })();

  const activeTotalCount = tabCounts[activeTab];

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* Header */}
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-[#E4E4E0] bg-[#FFFFFF] px-5 py-2.5">
        <div className="flex flex-wrap items-center gap-2.5">
          <h1 className="text-[20px] font-semibold tracking-tight text-[#1C1C1A]">
            Setup
          </h1>
          <StatusBadge tone="neutral">
            {employees.length} staff · {pods.length} pods · {brands.length} brands ·{" "}
            {processes.length} processes
          </StatusBadge>
        </div>

        <button
          type="button"
          onClick={openAddDrawer}
          className={BTN_PRIMARY}
        >
          {currentTabMeta.addLabel}
        </button>
      </header>

      {/* Underline Tab Strip */}
      <div
        className="flex items-center gap-1 overflow-x-auto border-b border-[#E4E4E0] bg-[#FFFFFF] px-5"
        role="tablist"
        aria-label="Setup sections"
      >
        {TABS.map((tab) => {
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => {
                setActiveTab(tab.id);
                setSearchText("");
                setActionError(null);
              }}
              className={`-mb-px inline-flex items-center gap-1.5 whitespace-nowrap border-b-2 px-3 py-2.5 text-[13px] transition-colors ${
                active
                  ? "border-[#1F5C4D] font-medium text-[#1F5C4D]"
                  : "border-transparent text-[#5C5C57] hover:text-[#1C1C1A]"
              }`}
            >
              <span>{tab.label}</span>
              <span className="rounded-[4px] bg-[#F7F7F5] px-1.5 py-0 text-[12px] text-[#5C5C57] tabular-nums">
                {tabCounts[tab.id]}
              </span>
            </button>
          );
        })}
      </div>

      {/* Unified Tab Filter Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E4E4E0] bg-[#FFFFFF] px-5 py-2">
        <div className="flex items-center gap-3">
          <div className="relative flex items-center">
            <SearchIcon className="pointer-events-none absolute left-2.5 h-3.5 w-3.5 text-[#5C5C57]" />
            <input
              type="search"
              aria-label="Filter setup table"
              placeholder={`Search ${currentTabMeta.label.toLowerCase()}…`}
              value={searchText}
              onChange={(e) => setSearchText(e.target.value)}
              className={`${TOOLBAR_CONTROL_CLASS} w-[240px] pl-7`}
            />
          </div>

          {activeTab !== "holidays" && (
            <label className="flex cursor-pointer items-center gap-1.5 text-[12px] text-[#1C1C1A]">
              <input
                type="checkbox"
                checked={activeOnly}
                onChange={(e) => setActiveOnly(e.target.checked)}
                className="accent-[#1F5C4D]"
              />
              Active only
            </label>
          )}

          {(searchText || (activeOnly && activeTab !== "holidays")) && (
            <button
              type="button"
              onClick={() => {
                setSearchText("");
                setActiveOnly(false);
              }}
              className={BTN_SECONDARY}
            >
              Reset
            </button>
          )}
        </div>

        <span className="text-[12px] text-[#5C5C57] tabular-nums">
          Showing {activeVisibleCount} of {activeTotalCount}
        </span>
      </div>

      {/* Master-data change banner */}
      {masterDataChanged && (
        <div className="flex items-center justify-between gap-2 border-b border-[#F5D08A] bg-[#FEF8EC] px-5 py-2 text-[12px] text-[#9A5B13]">
          <span>
            Master data changed. Existing roster versions keep their own snapshots; generate a new
            draft to apply the changes.
          </span>
          <button
            type="button"
            onClick={onNavigateGenerate}
            className="shrink-0 rounded-[4px] border border-[#9A5B13] bg-[#FFFFFF] px-2.5 py-0.5 text-[12px] font-medium text-[#9A5B13] hover:bg-[#FEF8EC]"
          >
            Generate new draft
          </button>
        </div>
      )}

      {/* Content */}
      <div className="flex-1 overflow-auto p-4">
        {actionError && (
          <AlertBanner tone="danger" className="mb-3">
            {actionError}
          </AlertBanner>
        )}

        {loading ? (
          <div className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] p-8 text-center text-[13px] text-[#5C5C57]">
            Loading setup records from PostgreSQL…
          </div>
        ) : loadError ? (
          <AlertBanner
            tone="danger"
            action={
              <button
                type="button"
                onClick={() => void loadAllSetupData()}
                className={BTN_SECONDARY}
              >
                Retry
              </button>
            }
          >
            {loadError}
          </AlertBanner>
        ) : (
          <>
            {activeTab === "employees" && (
              <SetupDataTable
                data={filteredEmployees}
                columns={employeeColumns}
                emptyMessage="No employees match the current filter."
              />
            )}
            {activeTab === "pods" && (
              <SetupDataTable
                data={filteredPods}
                columns={podColumns}
                emptyMessage="No pods configured."
              />
            )}
            {activeTab === "brands" && (
              <SetupDataTable
                data={filteredBrands}
                columns={brandColumns}
                emptyMessage="No brands configured."
              />
            )}
            {activeTab === "processes" && (
              <SetupDataTable
                data={filteredProcesses}
                columns={processColumns}
                emptyMessage="No processes configured."
              />
            )}
            {activeTab === "assignments" && (
              <SetupDataTable
                data={filteredAssignments}
                columns={assignmentColumns}
                emptyMessage="No assignments configured."
              />
            )}
            {activeTab === "coverage_rules" && (
              <div className="flex flex-col gap-2">
                <div className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-3 py-2 text-[12px] text-[#5C5C57]">
                  Precedence: Specific-date overrides Weekday rules, which override Default rules.
                  Overlapping active rules at the same specificity level are rejected.
                </div>
                <SetupDataTable
                  data={filteredRules}
                  columns={ruleColumns}
                  emptyMessage="No coverage rules configured."
                />
              </div>
            )}
            {activeTab === "holidays" && (
              <SetupDataTable
                data={filteredHolidays}
                columns={holidayColumns}
                emptyMessage="No public holidays configured."
              />
            )}
          </>
        )}
      </div>

      {/* Add / Edit Drawers */}
      {drawerOpen && empForm && (
        <SetupDrawer
          title={empForm.id === null ? "Add employee" : "Edit employee"}
          subtitle="Master staff record and rest configuration"
          onClose={closeAllDrawers}
          footer={
            <>
              <button type="button" onClick={closeAllDrawers} className={BTN_SECONDARY}>
                Cancel
              </button>
              <button
                type="submit"
                form="emp-form"
                disabled={saving}
                className={BTN_PRIMARY}
              >
                {saving ? "Saving…" : "Save employee"}
              </button>
            </>
          }
        >
          <form id="emp-form" onSubmit={(e) => void submitEmployee(e)} className="flex flex-col gap-3.5">
            {formError && <AlertBanner tone="danger">{formError}</AlertBanner>}
            <div>
              <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">
                Full name *
              </label>
              <input
                type="text"
                required
                value={empForm.name}
                onChange={(e) => setEmpForm({ ...empForm, name: e.target.value })}
                className={FORM_INPUT_CLASS}
              />
            </div>
            <div>
              <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">
                Employee code (blank = auto)
              </label>
              <input
                type="text"
                placeholder="e.g. EMP-035"
                value={empForm.employee_code}
                onChange={(e) => setEmpForm({ ...empForm, employee_code: e.target.value })}
                className={FORM_INPUT_CLASS}
              />
            </div>
            <div>
              <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">Pod *</label>
              <select
                value={empForm.pod_id}
                onChange={(e) => setEmpForm({ ...empForm, pod_id: Number(e.target.value) })}
                className={FORM_SELECT_CLASS}
              >
                {pods.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </div>
            <div className="grid grid-cols-3 gap-2.5">
              <div>
                <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">Capacity</label>
                <input
                  type="number"
                  min={0}
                  required
                  value={empForm.daily_capacity}
                  onChange={(e) =>
                    setEmpForm({ ...empForm, daily_capacity: Number(e.target.value) })
                  }
                  className={`${FORM_INPUT_CLASS} tabular-nums`}
                />
              </div>
              <div>
                <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">Weekly offs</label>
                <input
                  type="number"
                  min={0}
                  required
                  value={empForm.weekly_offs}
                  onChange={(e) =>
                    setEmpForm({ ...empForm, weekly_offs: Number(e.target.value) })
                  }
                  className={`${FORM_INPUT_CLASS} tabular-nums`}
                />
              </div>
              <div>
                <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">Max streak</label>
                <input
                  type="number"
                  min={1}
                  required
                  value={empForm.max_consecutive_days}
                  onChange={(e) =>
                    setEmpForm({ ...empForm, max_consecutive_days: Number(e.target.value) })
                  }
                  className={`${FORM_INPUT_CLASS} tabular-nums`}
                />
              </div>
            </div>
            <div className="grid grid-cols-2 gap-2.5">
              <div>
                <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">Joined on</label>
                <input
                  type="date"
                  value={empForm.joined_on}
                  onChange={(e) => setEmpForm({ ...empForm, joined_on: e.target.value })}
                  className={`${FORM_INPUT_CLASS} text-[12px] tabular-nums`}
                />
              </div>
              <div>
                <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">Left on</label>
                <input
                  type="date"
                  value={empForm.left_on}
                  onChange={(e) => setEmpForm({ ...empForm, left_on: e.target.value })}
                  className={`${FORM_INPUT_CLASS} text-[12px] tabular-nums`}
                />
              </div>
            </div>
            <label className="flex cursor-pointer items-center gap-2 pt-1 text-[13px] text-[#1C1C1A]">
              <input
                type="checkbox"
                checked={empForm.active}
                onChange={(e) => setEmpForm({ ...empForm, active: e.target.checked })}
                className="accent-[#1F5C4D]"
              />
              Active employee
            </label>
          </form>
        </SetupDrawer>
      )}

      {drawerOpen && podForm && (
        <SetupDrawer
          title={podForm.id === null ? "Add pod" : "Edit pod"}
          subtitle="Pod lead must belong to this pod"
          onClose={closeAllDrawers}
          footer={
            <>
              <button type="button" onClick={closeAllDrawers} className={BTN_SECONDARY}>
                Cancel
              </button>
              <button
                type="submit"
                form="pod-form"
                disabled={saving}
                className={BTN_PRIMARY}
              >
                {saving ? "Saving…" : "Save pod"}
              </button>
            </>
          }
        >
          <form id="pod-form" onSubmit={(e) => void submitPod(e)} className="flex flex-col gap-3.5">
            {formError && <AlertBanner tone="danger">{formError}</AlertBanner>}
            <div>
              <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">
                Pod name *
              </label>
              <input
                type="text"
                required
                value={podForm.name}
                onChange={(e) => setPodForm({ ...podForm, name: e.target.value })}
                className={FORM_INPUT_CLASS}
              />
            </div>
            <div>
              <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">
                Pod lead
              </label>
              <select
                value={podForm.lead_employee_id ?? ""}
                onChange={(e) =>
                  setPodForm({
                    ...podForm,
                    lead_employee_id: e.target.value ? Number(e.target.value) : null,
                  })
                }
                className={FORM_SELECT_CLASS}
              >
                <option value="">Unassigned</option>
                {employees.map((emp) => (
                  <option key={emp.id} value={emp.id}>
                    {emp.name} ({emp.pod_name})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">
                Pod members ({podForm.employee_ids.length} selected)
              </label>
              <div className="max-h-[240px] overflow-auto rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] p-2">
                {employees.map((emp) => {
                  const checked = podForm.employee_ids.includes(emp.id);
                  return (
                    <label
                      key={emp.id}
                      className="flex cursor-pointer items-center justify-between rounded-[4px] px-1.5 py-1 text-[12px] hover:bg-[#F7F7F5]"
                    >
                      <span className="flex items-center gap-2 text-[#1C1C1A]">
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={(e) =>
                            setPodForm({
                              ...podForm,
                              employee_ids: e.target.checked
                                ? [...podForm.employee_ids, emp.id]
                                : podForm.employee_ids.filter((id) => id !== emp.id),
                            })
                          }
                          className="accent-[#1F5C4D]"
                        />
                        {emp.name}
                      </span>
                      <span className="text-[#5C5C57]">{emp.pod_name}</span>
                    </label>
                  );
                })}
              </div>
            </div>
            <label className="flex cursor-pointer items-center gap-2 pt-1 text-[13px] text-[#1C1C1A]">
              <input
                type="checkbox"
                checked={podForm.active}
                onChange={(e) => setPodForm({ ...podForm, active: e.target.checked })}
                className="accent-[#1F5C4D]"
              />
              Active pod
            </label>
          </form>
        </SetupDrawer>
      )}

      {drawerOpen && brandForm && (
        <SetupDrawer
          title={brandForm.id === null ? "Add brand" : "Edit brand"}
          onClose={closeAllDrawers}
          footer={
            <>
              <button type="button" onClick={closeAllDrawers} className={BTN_SECONDARY}>
                Cancel
              </button>
              <button
                type="submit"
                form="brand-form"
                disabled={saving}
                className={BTN_PRIMARY}
              >
                {saving ? "Saving…" : "Save brand"}
              </button>
            </>
          }
        >
          <form id="brand-form" onSubmit={(e) => void submitBrand(e)} className="flex flex-col gap-3.5">
            {formError && <AlertBanner tone="danger">{formError}</AlertBanner>}
            <div>
              <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">
                Brand name *
              </label>
              <input
                type="text"
                required
                value={brandForm.name}
                onChange={(e) => setBrandForm({ ...brandForm, name: e.target.value })}
                className={FORM_INPUT_CLASS}
              />
            </div>
            <label className="flex cursor-pointer items-center gap-2 pt-1 text-[13px] text-[#1C1C1A]">
              <input
                type="checkbox"
                checked={brandForm.active}
                onChange={(e) => setBrandForm({ ...brandForm, active: e.target.checked })}
                className="accent-[#1F5C4D]"
              />
              Active brand
            </label>
          </form>
        </SetupDrawer>
      )}

      {drawerOpen && procForm && (
        <SetupDrawer
          title={procForm.id === null ? "Add process" : "Edit process"}
          onClose={closeAllDrawers}
          footer={
            <>
              <button type="button" onClick={closeAllDrawers} className={BTN_SECONDARY}>
                Cancel
              </button>
              <button
                type="submit"
                form="proc-form"
                disabled={saving}
                className={BTN_PRIMARY}
              >
                {saving ? "Saving…" : "Save process"}
              </button>
            </>
          }
        >
          <form id="proc-form" onSubmit={(e) => void submitProcess(e)} className="flex flex-col gap-3.5">
            {formError && <AlertBanner tone="danger">{formError}</AlertBanner>}
            <div>
              <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">Brand *</label>
              <select
                value={procForm.brand_id}
                onChange={(e) => setProcForm({ ...procForm, brand_id: Number(e.target.value) })}
                className={FORM_SELECT_CLASS}
              >
                {brands.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">
                Process type *
              </label>
              <select
                value={procForm.typePreset}
                onChange={(e) => setProcForm({ ...procForm, typePreset: e.target.value })}
                className={FORM_SELECT_CLASS}
              >
                {COMMON_PROCESS_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
              {procForm.typePreset === "Other" && (
                <input
                  type="text"
                  required
                  placeholder="Enter custom process type (e.g. Escalations)"
                  value={procForm.customType}
                  onChange={(e) => setProcForm({ ...procForm, customType: e.target.value })}
                  className={`${FORM_INPUT_CLASS} mt-2`}
                />
              )}
            </div>
            <div>
              <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">Shift *</label>
              <select
                value={procForm.shift_id}
                onChange={(e) => setProcForm({ ...procForm, shift_id: Number(e.target.value) })}
                className={FORM_SELECT_CLASS}
              >
                {shifts.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name} ({s.starts_at.slice(0, 5)}–{s.ends_at.slice(0, 5)})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1.5 block text-[12px] font-medium text-[#5C5C57]">
                Operating weekdays *
              </label>
              <div className="flex flex-wrap gap-2">
                {WEEKDAYS.map((wd) => {
                  const checked = procForm.operating_weekdays.includes(wd.id);
                  return (
                    <label
                      key={wd.id}
                      className="flex cursor-pointer items-center gap-1 rounded-[4px] border border-[#E4E4E0] bg-[#FFFFFF] px-2 py-1 text-[12px] hover:bg-[#F7F7F5]"
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={(e) =>
                          setProcForm({
                            ...procForm,
                            operating_weekdays: e.target.checked
                              ? [...procForm.operating_weekdays, wd.id]
                              : procForm.operating_weekdays.filter((x) => x !== wd.id),
                          })
                        }
                        className="accent-[#1F5C4D]"
                      />
                      {wd.label}
                    </label>
                  );
                })}
              </div>
            </div>
            <div>
              <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">
                Workload units
              </label>
              <input
                type="number"
                min={0}
                required
                value={procForm.load_units}
                onChange={(e) => setProcForm({ ...procForm, load_units: Number(e.target.value) })}
                className={`${FORM_INPUT_CLASS} tabular-nums`}
              />
            </div>
            <label className="flex cursor-pointer items-center gap-2 text-[13px] text-[#1C1C1A]">
              <input
                type="checkbox"
                checked={procForm.closed_on_holidays}
                onChange={(e) =>
                  setProcForm({ ...procForm, closed_on_holidays: e.target.checked })
                }
                className="accent-[#1F5C4D]"
              />
              Closed on public holidays
            </label>
            <label className="flex cursor-pointer items-center gap-2 text-[13px] text-[#1C1C1A]">
              <input
                type="checkbox"
                checked={procForm.active}
                onChange={(e) => setProcForm({ ...procForm, active: e.target.checked })}
                className="accent-[#1F5C4D]"
              />
              Active process
            </label>
          </form>
        </SetupDrawer>
      )}

      {drawerOpen && assignForm && (
        <SetupDrawer
          title={assignForm.id === null ? "Add assignment" : "Edit assignment"}
          onClose={closeAllDrawers}
          footer={
            <>
              <button type="button" onClick={closeAllDrawers} className={BTN_SECONDARY}>
                Cancel
              </button>
              <button
                type="submit"
                form="assign-form"
                disabled={saving}
                className={BTN_PRIMARY}
              >
                {saving ? "Saving…" : "Save assignment"}
              </button>
            </>
          }
        >
          <form id="assign-form" onSubmit={(e) => void submitAssignment(e)} className="flex flex-col gap-3.5">
            {formError && <AlertBanner tone="danger">{formError}</AlertBanner>}
            <div>
              <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">
                Employee *
              </label>
              <select
                value={assignForm.employee_id}
                onChange={(e) =>
                  setAssignForm({ ...assignForm, employee_id: Number(e.target.value) })
                }
                className={FORM_SELECT_CLASS}
              >
                {employees.map((emp) => (
                  <option key={emp.id} value={emp.id}>
                    {emp.name} ({emp.pod_name})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">
                Brand & process *
              </label>
              <select
                value={assignForm.process_id}
                onChange={(e) =>
                  setAssignForm({ ...assignForm, process_id: Number(e.target.value) })
                }
                className={FORM_SELECT_CLASS}
              >
                {processes.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.brand_name} · {p.type}
                  </option>
                ))}
              </select>
            </div>
            <div className="grid grid-cols-2 gap-2.5">
              <div>
                <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">Role</label>
                <select
                  value={assignForm.role}
                  onChange={(e) =>
                    setAssignForm({
                      ...assignForm,
                      role: e.target.value as "primary" | "backup",
                    })
                  }
                  className={FORM_SELECT_CLASS}
                >
                  <option value="primary">Primary</option>
                  <option value="backup">Backup</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">
                  Priority
                </label>
                <input
                  type="number"
                  min={1}
                  required
                  value={assignForm.priority}
                  onChange={(e) =>
                    setAssignForm({ ...assignForm, priority: Number(e.target.value) })
                  }
                  className={`${FORM_INPUT_CLASS} tabular-nums`}
                />
              </div>
            </div>
            <div className="grid grid-cols-2 gap-2.5">
              <div>
                <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">
                  Effective from
                </label>
                <input
                  type="date"
                  value={assignForm.effective_from}
                  onChange={(e) =>
                    setAssignForm({ ...assignForm, effective_from: e.target.value })
                  }
                  className={`${FORM_INPUT_CLASS} text-[12px] tabular-nums`}
                />
              </div>
              <div>
                <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">
                  Effective to
                </label>
                <input
                  type="date"
                  value={assignForm.effective_to}
                  onChange={(e) =>
                    setAssignForm({ ...assignForm, effective_to: e.target.value })
                  }
                  className={`${FORM_INPUT_CLASS} text-[12px] tabular-nums`}
                />
              </div>
            </div>
            <label className="flex cursor-pointer items-center gap-2 pt-1 text-[13px] text-[#1C1C1A]">
              <input
                type="checkbox"
                checked={assignForm.active}
                onChange={(e) => setAssignForm({ ...assignForm, active: e.target.checked })}
                className="accent-[#1F5C4D]"
              />
              Active assignment
            </label>
          </form>
        </SetupDrawer>
      )}

      {drawerOpen && ruleForm && (
        <SetupDrawer
          title={ruleForm.id === null ? "Add coverage rule" : "Edit coverage rule"}
          onClose={closeAllDrawers}
          footer={
            <>
              <button type="button" onClick={closeAllDrawers} className={BTN_SECONDARY}>
                Cancel
              </button>
              <button
                type="submit"
                form="rule-form"
                disabled={saving}
                className={BTN_PRIMARY}
              >
                {saving ? "Saving…" : "Save rule"}
              </button>
            </>
          }
        >
          <form id="rule-form" onSubmit={(e) => void submitCoverageRule(e)} className="flex flex-col gap-3.5">
            {formError && <AlertBanner tone="danger">{formError}</AlertBanner>}
            <div>
              <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">
                Process *
              </label>
              <select
                value={ruleForm.process_id}
                onChange={(e) => setRuleForm({ ...ruleForm, process_id: Number(e.target.value) })}
                className={FORM_SELECT_CLASS}
              >
                {processes.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.brand_name} · {p.type}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">
                Rule type *
              </label>
              <select
                value={ruleForm.rule_type}
                onChange={(e) =>
                  setRuleForm({ ...ruleForm, rule_type: e.target.value as CoverageRuleType })
                }
                className={FORM_SELECT_CLASS}
              >
                <option value="default">Default (baseline)</option>
                <option value="weekday">Weekday override</option>
                <option value="date">Specific date override</option>
              </select>
            </div>
            {ruleForm.rule_type === "weekday" && (
              <div>
                <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">
                  Weekday *
                </label>
                <select
                  value={ruleForm.weekday}
                  onChange={(e) => setRuleForm({ ...ruleForm, weekday: Number(e.target.value) })}
                  className={FORM_SELECT_CLASS}
                >
                  {WEEKDAYS.map((wd) => (
                    <option key={wd.id} value={wd.id}>
                      {wd.label}
                    </option>
                  ))}
                </select>
              </div>
            )}
            {ruleForm.rule_type === "date" && (
              <div>
                <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">
                  Specific date *
                </label>
                <input
                  type="date"
                  required
                  value={ruleForm.on_date}
                  onChange={(e) => setRuleForm({ ...ruleForm, on_date: e.target.value })}
                  className={`${FORM_INPUT_CLASS} tabular-nums`}
                />
              </div>
            )}
            <div>
              <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">
                Minimum staff *
              </label>
              <input
                type="number"
                min={0}
                required
                value={ruleForm.min_staff}
                onChange={(e) => setRuleForm({ ...ruleForm, min_staff: Number(e.target.value) })}
                className={`${FORM_INPUT_CLASS} tabular-nums`}
              />
            </div>
            <div className="grid grid-cols-2 gap-2.5">
              <div>
                <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">
                  Effective from
                </label>
                <input
                  type="date"
                  value={ruleForm.effective_from}
                  onChange={(e) => setRuleForm({ ...ruleForm, effective_from: e.target.value })}
                  className={`${FORM_INPUT_CLASS} text-[12px] tabular-nums`}
                />
              </div>
              <div>
                <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">
                  Effective to
                </label>
                <input
                  type="date"
                  value={ruleForm.effective_to}
                  onChange={(e) => setRuleForm({ ...ruleForm, effective_to: e.target.value })}
                  className={`${FORM_INPUT_CLASS} text-[12px] tabular-nums`}
                />
              </div>
            </div>
            <label className="flex cursor-pointer items-center gap-2 pt-1 text-[13px] text-[#1C1C1A]">
              <input
                type="checkbox"
                checked={ruleForm.active}
                onChange={(e) => setRuleForm({ ...ruleForm, active: e.target.checked })}
                className="accent-[#1F5C4D]"
              />
              Active rule
            </label>
          </form>
        </SetupDrawer>
      )}

      {drawerOpen && holidayForm && (
        <SetupDrawer
          title={holidayForm.id === null ? "Add holiday" : "Edit holiday"}
          onClose={closeAllDrawers}
          footer={
            <>
              <button type="button" onClick={closeAllDrawers} className={BTN_SECONDARY}>
                Cancel
              </button>
              <button
                type="submit"
                form="holiday-form"
                disabled={saving}
                className={BTN_PRIMARY}
              >
                {saving ? "Saving…" : "Save holiday"}
              </button>
            </>
          }
        >
          <form id="holiday-form" onSubmit={(e) => void submitHoliday(e)} className="flex flex-col gap-3.5">
            {formError && <AlertBanner tone="danger">{formError}</AlertBanner>}
            <div>
              <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">
                Holiday date *
              </label>
              <input
                type="date"
                required
                value={holidayForm.on_date}
                onChange={(e) => setHolidayForm({ ...holidayForm, on_date: e.target.value })}
                className={`${FORM_INPUT_CLASS} tabular-nums`}
              />
            </div>
            <div>
              <label className="mb-1 block text-[12px] font-medium text-[#5C5C57]">
                Holiday name *
              </label>
              <input
                type="text"
                required
                value={holidayForm.name}
                onChange={(e) => setHolidayForm({ ...holidayForm, name: e.target.value })}
                className={FORM_INPUT_CLASS}
              />
            </div>
          </form>
        </SetupDrawer>
      )}

      {/* Confirmation dialog */}
      {confirmState && (
        <ConfirmDialog
          title={confirmState.title}
          message={confirmState.message}
          confirmLabel={confirmState.confirmLabel}
          destructive={confirmState.destructive}
          busy={confirmBusy}
          onCancel={() => setConfirmState(null)}
          onConfirm={() => {
            void (async () => {
              setConfirmBusy(true);
              setActionError(null);
              try {
                await confirmState.onConfirm();
                setConfirmState(null);
              } catch (err) {
                setActionError(
                  err instanceof ApiError || err instanceof Error
                    ? err.message
                    : "Operation failed.",
                );
                setConfirmState(null);
              } finally {
                setConfirmBusy(false);
              }
            })();
          }}
        />
      )}
    </div>
  );
}
