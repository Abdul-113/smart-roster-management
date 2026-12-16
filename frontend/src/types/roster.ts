export type RosterDayStatus =
  | "working"
  | "weekly_off"
  | "holiday"
  | "leave"
  | "comp_off"
  | "inactive";

export type ViolationSeverity = "HARD" | "BREACH" | "PREFERENCE";

export type SolverStatus =
  | "OPTIMAL"
  | "FEASIBLE"
  | "PARTIAL_WITH_GAPS"
  | "INFEASIBLE"
  | "UNKNOWN"
  | "MANUAL";

export interface PodItem {
  id: number;
  name: string;
  lead_employee_id: number | null;
}

export interface EmployeeItem {
  id: number;
  pod_id: number;
  pod_name: string;
  name: string;
  daily_capacity: number;
  weekly_offs: number;
  max_consecutive_days: number;
}

export interface BrandItem {
  id: number;
  name: string;
}

export interface ProcessItem {
  id: number;
  brand_id: number;
  brand_name: string;
  shift_id: number;
  shift_name: string;
  type: string;
  operating_weekdays: number[];
  closed_on_holidays: boolean;
  load_units: number;
}

export interface HolidayItem {
  id: number;
  on_date: string;
  name: string;
}

export interface LeaveItem {
  id: number;
  employee_id: number;
  starts_on: string;
  ends_on: string;
  type: "planned" | "unplanned" | "comp_off";
  status: "pending" | "approved" | "rejected" | "cancelled";
}

export interface SnapshotAssignmentItem {
  id: number;
  employee_id: number;
  process_id: number;
  role: "primary" | "backup";
  priority: number;
  effective_from: string | null;
  effective_to: string | null;
  active: boolean;
}

export interface UnavailableEmployeeInfo {
  employee_id: number;
  employee_name: string;
  role: "primary" | "backup";
  reason: string;
}

export interface ProcessCoverageEntry {
  process_id: number;
  brand_id: number;
  on_date: string;
  is_required: boolean;
  closed_reason: string | null;
  required: number;
  actual: number;
  shortfall: number;
  eligible_employee_ids: number[];
  assigned_employee_ids: number[];
  unavailable_employees: UnavailableEmployeeInfo[];
}

export interface DutyAllocation {
  process_id: number;
  brand_id: number;
  brand_name: string;
  process_type: string;
  load_units: number;
  is_cover: boolean;
  locked: boolean;
  role: "primary" | "backup";
}

export interface RosterDayEntry {
  employee_id: number;
  on_date: string;
  status: RosterDayStatus;
  is_weekly_off: boolean;
  locked: boolean;
  load_units: number;
  daily_capacity: number;
  duties: DutyAllocation[];
}

export interface ReplacementCandidate {
  employee_id: number;
  employee_name: string;
  pod_name: string;
  role: "primary" | "backup";
  current_load: number;
  daily_capacity: number;
  remaining_capacity: number;
}

export interface CannotCoverReason {
  employee_id: number;
  employee_name: string;
  pod_name: string;
  role: "primary" | "backup";
  reason: string;
}

export interface ActiveOverrideInfo {
  id: number;
  reason: string;
  override_by: string;
  override_at: string;
}

export interface OverrideHistoryItem {
  id: number;
  violation_key: string;
  code: string;
  on_date: string;
  reason: string;
  override_by: string;
  override_at: string;
  is_latest_for_key: boolean;
  active: boolean;
}

export interface CoverageGapItem {
  violation_key?: string;
  brand_id: number;
  brand_name: string;
  process_id: number;
  process_type: string;
  on_date: string;
  required: number;
  eligible: number;
  actual: number;
  shortfall: number;
  reason: string;
  is_overridden?: boolean;
  override?: ActiveOverrideInfo | null;
  replacement_candidates: ReplacementCandidate[];
  cannot_cover_reasons: CannotCoverReason[];
}

export interface DailyCoverageSummary {
  on_date: string;
  holiday_name: string | null;
  required_process_count: number;
  covered_process_count: number;
  gap_count: number;
  total_shortfall: number;
  working_employee_ids: number[];
  weekly_off_employee_ids: number[];
  holiday_employee_ids: number[];
  leave_employee_ids: number[];
  comp_off_employee_ids: number[];
  gaps: CoverageGapItem[];
}

export interface ViolationItem {
  violation_key: string;
  code: string;
  severity: ViolationSeverity;
  on_date: string;
  process_id: number | null;
  process_type: string | null;
  brand_id: number | null;
  brand_name: string | null;
  employee_ids: number[];
  employee_names: string[];
  message: string;
  involves_lock: boolean;
  overridable?: boolean;
  is_overridden?: boolean;
  override?: ActiveOverrideInfo | null;
  eligible_count: number | null;
  details: Record<string, unknown>;
  replacement_candidates: ReplacementCandidate[];
  cannot_cover_reasons: CannotCoverReason[];
}

export interface PendingCheckItem {
  code: string;
  employee_id: number;
  week_start: string;
  week_end: string;
  status: string;
  reason: string;
}

export interface SolvedRosterPayload {
  cp_sat_status: string;
  solver_status: SolverStatus;
  elapsed_seconds: number;
  total_shortfall: number;
  has_usable_solution: boolean;
  can_publish: boolean;
  hard_violations_count?: number;
  unacknowledged_breaches_count?: number;
  violation_counts_by_severity: Record<string, number>;
  violation_counts_by_code: Record<string, number>;
  pending_checks: PendingCheckItem[];
  days: RosterDayEntry[];
  daily_summary: DailyCoverageSummary[];
  process_coverage?: ProcessCoverageEntry[];
  coverage_gaps: CoverageGapItem[];
  violations: ViolationItem[];
  override_history?: OverrideHistoryItem[];
}

export interface AssignmentChangeItem {
  employee_id: number;
  on_date: string;
  previous_status: RosterDayStatus | null;
  new_status: RosterDayStatus;
  previous_is_weekly_off: boolean | null;
  new_is_weekly_off: boolean;
  previous_process_ids: number[];
  new_process_ids: number[];
}

export interface RepairExamplePayload {
  effective_from: string;
  baseline_label: string;
  baseline_note: string;
  trigger_summary: string;
  unchanged_count: number;
  unchanged_past_count: number;
  changed_assignments: AssignmentChangeItem[];
  newly_created_gaps: Omit<
    CoverageGapItem,
    "eligible" | "replacement_candidates" | "cannot_cover_reasons"
  >[];
  original_roster: SolvedRosterPayload;
  repaired_roster: SolvedRosterPayload;
}

export interface NonUsableScenarioPayload {
  cp_sat_status: string;
  solver_status: SolverStatus;
  elapsed_seconds: number;
  total_shortfall: number;
  has_usable_solution: boolean;
  can_publish: boolean;
  reason: string;
}

export interface PrototypeDataset {
  generated_at: string;
  month: string;
  month_start: string;
  month_end: string;
  default_week_start: string;
  default_week_end: string;
  master_data: {
    pods: PodItem[];
    employees: EmployeeItem[];
    brands: BrandItem[];
    processes: ProcessItem[];
    holidays: HolidayItem[];
    leaves: LeaveItem[];
    assignments?: SnapshotAssignmentItem[];
  };
  primary_roster: SolvedRosterPayload;
  repair_example: RepairExamplePayload;
  simulation_scenarios: {
    valid: SolvedRosterPayload;
    partial_with_gaps: SolvedRosterPayload;
    infeasible: NonUsableScenarioPayload;
    timed_out: NonUsableScenarioPayload;
  };
}

export interface RosterVersionSummary {
  id: number;
  month: string;
  month_start: string;
  month_end: string;
  version: number;
  parent_id: number | null;
  status: string;
  revision?: number;
  published_at?: string | null;
  solver_status: SolverStatus;
  has_input_snapshot: boolean;
  day_count: number;
  coverage_gap_count: number;
  source?: string | null;
}

export interface ShiftMetaItem {
  id: number;
  name: string;
  starts_at: string;
  ends_at: string;
}

export interface MetaResponse {
  pods: PodItem[];
  employees?: EmployeeItem[];
  brands: BrandItem[];
  shifts: ShiftMetaItem[];
  processes: ProcessItem[];
}

export interface ViolationsResponse {
  roster_id: number;
  month: string;
  version: number;
  status: string;
  revision?: number;
  published_at?: string | null;
  solver_status: SolverStatus;
  can_publish: boolean;
  hard_violations_count?: number;
  unacknowledged_breaches_count?: number;
  total_shortfall: number;
  violation_counts_by_severity: Record<string, number>;
  violation_counts_by_code: Record<string, number>;
  pending_checks: PendingCheckItem[];
  coverage_gaps: CoverageGapItem[];
  violations: ViolationItem[];
  override_history?: OverrideHistoryItem[];
}

export interface RosterDetailResponse {
  id: number;
  month: string;
  month_start: string;
  month_end: string;
  version: number;
  parent_id: number | null;
  status: string;
  revision?: number;
  published_at?: string | null;
  solver_status: SolverStatus;
  master_data: {
    pods: PodItem[];
    employees: EmployeeItem[];
    brands: BrandItem[];
    processes: ProcessItem[];
    holidays: HolidayItem[];
    leaves: LeaveItem[];
    assignments?: SnapshotAssignmentItem[];
  };
  roster: SolvedRosterPayload;
}

export type GenerationJobStatus = "PENDING" | "RUNNING" | "COMPLETED" | "FAILED";
export type GenerationJobStage =
  | "generate"
  | "optimise"
  | "validate"
  | "completed"
  | "failed";

export interface GenerationJobResponse {
  id: number;
  job_id: number;
  job_type?: "generate" | "repair";
  month: string;
  source_roster_id?: number | null;
  leave_request_id?: number | null;
  status: GenerationJobStatus;
  stage: GenerationJobStage;
  workers: number;
  time_limit_seconds: number;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  elapsed_seconds: number;
  result_roster_id: number | null;
  solver_status: SolverStatus | null;
  error_message: string | null;
}

export interface CreateLeavePayload {
  employee_id: number;
  starts_on: string;
  ends_on: string;
  type: "planned" | "unplanned" | "comp_off";
}

export interface LeaveRequestResponse {
  id: number;
  employee_id: number;
  employee_name: string;
  starts_on: string;
  ends_on: string;
  type: "planned" | "unplanned" | "comp_off";
  status: string;
  approved_at: string | null;
  consumed_credit_ids: number[];
}

export interface RepairDiffDutyItem {
  process_id: number;
  brand_id: number | null;
  brand_name: string;
  process_type: string;
  load_units: number;
  is_cover: boolean;
  locked: boolean;
}

export interface RepairDiffCellState {
  status: RosterDayStatus;
  is_weekly_off: boolean;
  locked: boolean;
  load_units: number;
  process_ids: number[];
  duties: RepairDiffDutyItem[];
}

export interface RepairDiffChangedCell {
  employee_id: number;
  employee_name: string;
  pod_name: string;
  on_date: string;
  before: RepairDiffCellState | null;
  after: RepairDiffCellState | null;
}

export interface RepairDiffGapItem extends CoverageGapItem {
  previous_shortfall?: number;
  new_shortfall?: number;
}

export interface RepairDiffResponse {
  source_roster: {
    id: number;
    month: string;
    version: number;
    status: string;
    solver_status: SolverStatus;
    total_shortfall: number;
    coverage_gap_count: number;
  };
  repaired_roster: {
    id: number;
    month: string;
    version: number;
    parent_id: number;
    status: string;
    solver_status: SolverStatus;
    total_shortfall: number;
    coverage_gap_count: number;
  };
  leave_request: {
    id: number;
    employee_id: number | null;
    employee_name: string | null;
    starts_on: string | null;
    ends_on: string | null;
    type: string | null;
    status: string | null;
  } | null;
  effective_from: string;
  unchanged_count: number;
  frozen_past_count: number;
  changed_cells: RepairDiffChangedCell[];
  gaps_created: RepairDiffGapItem[];
  gaps_resolved: RepairDiffGapItem[];
  gaps_unchanged: RepairDiffGapItem[];
}

export interface PatchDutyInput {
  process_id: number;
  is_cover: boolean;
  locked?: boolean;
}

export interface PatchRosterDayPayload {
  employee_id: number;
  on_date: string;
  status: RosterDayStatus;
  duties?: PatchDutyInput[];
  locked?: boolean;
  is_weekly_off?: boolean;
  expected_revision: number;
}

export interface PatchRosterDayResponse {
  roster_id: number;
  revision: number;
  status: string;
  can_publish: boolean;
  day: RosterDayEntry;
  delta: {
    added: ViolationItem[];
    resolved: ViolationItem[];
    added_count: number;
    resolved_count: number;
  };
  hard_violations_count: number;
  unacknowledged_breaches_count: number;
  total_shortfall: number;
  violation_counts_by_severity: Record<string, number>;
  violation_counts_by_code: Record<string, number>;
  coverage_gaps: CoverageGapItem[];
  violations: ViolationItem[];
  override_history: OverrideHistoryItem[];
}

export interface CreateOverridePayload {
  violation_key: string;
  reason: string;
  expected_revision: number;
}

export interface CreateOverrideResponse {
  roster_id: number;
  revision: number;
  status: string;
  override: ActiveOverrideInfo & {
    violation_key: string;
    code: string;
    on_date: string;
  };
  can_publish: boolean;
  hard_violations_count: number;
  unacknowledged_breaches_count: number;
  coverage_gaps: CoverageGapItem[];
  violations: ViolationItem[];
  override_history: OverrideHistoryItem[];
}

export interface PublishRosterResponse {
  roster_id: number;
  month: string;
  version: number;
  status: string;
  revision: number;
  published_at: string;
  can_publish: boolean;
  total_shortfall: number;
  violation_counts_by_severity: Record<string, number>;
  override_history: OverrideHistoryItem[];
}

// ---------------------------------------------------------------------------
// Setup master-data management types
// ---------------------------------------------------------------------------

export interface SetupShiftItem {
  id: number;
  name: string;
  starts_at: string;
  ends_at: string;
  active: boolean;
}

export interface SetupPodItem {
  id: number;
  name: string;
  lead_employee_id: number | null;
  lead_employee_name: string | null;
  active: boolean;
  employee_count: number;
  active_employee_count: number;
  employee_ids: number[];
  employee_names: string[];
}

export interface SetupEmployeeItem {
  id: number;
  employee_code: string;
  pod_id: number;
  pod_name: string;
  name: string;
  daily_capacity: number;
  weekly_offs: number;
  max_consecutive_days: number;
  joined_on: string | null;
  left_on: string | null;
  active: boolean;
}

export interface SetupBrandProcessSummary {
  id: number;
  type: string;
  operating_weekdays: number[];
  closed_on_holidays: boolean;
  load_units: number;
  shift_id: number;
  shift_name: string;
  active: boolean;
}

export interface SetupBrandEmployeeSummary {
  employee_id: number;
  employee_name: string;
  active: boolean;
  roles: {
    process_id: number;
    process_type: string;
    role: "primary" | "backup";
    assignment_active: boolean;
  }[];
}

export interface SetupBrandItem {
  id: number;
  name: string;
  active: boolean;
  referenced_by_rosters: boolean;
  process_count: number;
  processes: SetupBrandProcessSummary[];
  assigned_employees: SetupBrandEmployeeSummary[];
}

export interface SetupProcessItem {
  id: number;
  brand_id: number;
  brand_name: string;
  shift_id: number;
  shift_name: string;
  type: string;
  operating_weekdays: number[];
  closed_on_holidays: boolean;
  load_units: number;
  active: boolean;
  assignment_count: number;
  coverage_rule_count: number;
}

export interface SetupAssignmentItem {
  id: number;
  employee_id: number;
  employee_name: string;
  employee_code: string;
  pod_name: string;
  brand_id: number | null;
  brand_name: string;
  process_id: number;
  process_type: string;
  role: "primary" | "backup";
  priority: number;
  effective_from: string | null;
  effective_to: string | null;
  active: boolean;
}

export type CoverageRuleType = "default" | "weekday" | "date";

export interface SetupCoverageRuleItem {
  id: number;
  process_id: number;
  brand_id: number | null;
  brand_name: string;
  process_type: string;
  rule_type: CoverageRuleType;
  weekday: number | null;
  on_date: string | null;
  min_staff: number;
  effective_from: string | null;
  effective_to: string | null;
  active: boolean;
}

export interface SetupHolidayItem {
  id: number;
  on_date: string;
  name: string;
  used_in_snapshots: boolean;
}

export interface SetupWriteResult<T> {
  item: T;
  master_data_changed?: boolean;
}
