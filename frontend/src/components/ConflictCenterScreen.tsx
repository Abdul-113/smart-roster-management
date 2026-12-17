import { useMemo, useState } from "react";
import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  useReactTable,
} from "@tanstack/react-table";
import { ApiError, rosterClient } from "../api/rosterClient";
import type {
  ActiveOverrideInfo,
  PrototypeDataset,
  ViolationItem,
} from "../types/roster";
import { formatDisplayDate } from "../utils/dateUtils";
import {
  AlertBanner,
  BTN_PRIMARY,
  BTN_SECONDARY,
  BTN_TABLE_ACTION,
  SearchIcon,
  SectionDisclosure,
  StatusBadge,
  TOOLBAR_CONTROL_CLASS,
} from "./ui";

interface ConflictCenterScreenProps {
  dataset: PrototypeDataset;
  rosterId: number | null;
  revision: number;
  rosterStatus: string;
  rosterVersion: number;
  publishedAt: string | null;
  onJumpToDay: (isoDate: string) => void;
  onRosterUpdated: () => Promise<void>;
}

interface ConflictTableRow {
  id: string;
  violationKey: string;
  kind: "gap" | "hard" | "breach";
  code: string;
  onDate: string;
  brandName: string;
  processType: string;
  required: number | null;
  eligible: number | null;
  assigned: number | null;
  reason: string;
  replacementText: string;
  cannotCoverText: string;
  overridable: boolean;
  isOverridden: boolean;
  override: ActiveOverrideInfo | null;
}

type IssueKindFilter = "all" | "gap" | "rules";

const conflictColHelper = createColumnHelper<ConflictTableRow>();
const prefColHelper = createColumnHelper<ViolationItem>();

export function ConflictCenterScreen({
  dataset,
  rosterId,
  revision,
  rosterStatus,
  rosterVersion,
  publishedAt,
  onJumpToDay,
  onRosterUpdated,
}: ConflictCenterScreenProps) {
  const { primary_roster } = dataset;
  const isPublished = rosterStatus === "published";

  const [kindFilter, setKindFilter] = useState<IssueKindFilter>("all");
  const [searchText, setSearchText] = useState<string>("");
  const [showPreferences, setShowPreferences] = useState(false);
  const [showHistory, setShowHistory] = useState(false);

  const [editingKey, setEditingKey] = useState<string | null>(null);
  const [reasonInput, setReasonInput] = useState<string>("");
  const [submittingKey, setSubmittingKey] = useState<string | null>(null);
  const [publishing, setPublishing] = useState<boolean>(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionSuccess, setActionSuccess] = useState<string | null>(null);

  const mainRows = useMemo<ConflictTableRow[]>(() => {
    const gapRows: ConflictTableRow[] = primary_roster.coverage_gaps.map((gap) => ({
      id: gap.violation_key ?? `gap-${gap.process_id}-${gap.on_date}`,
      violationKey: gap.violation_key ?? "",
      kind: "gap",
      code: "C1_COVERAGE_SHORTFALL",
      onDate: gap.on_date,
      brandName: gap.brand_name,
      processType: gap.process_type,
      required: gap.required,
      eligible: gap.eligible,
      assigned: gap.actual,
      reason: gap.reason,
      replacementText:
        gap.replacement_candidates.length > 0
          ? gap.replacement_candidates
              .map((c) => `${c.employee_name} (${c.remaining_capacity}u free)`)
              .join(", ")
          : "None available",
      cannotCoverText:
        gap.cannot_cover_reasons.length > 0
          ? gap.cannot_cover_reasons
              .map((r) => `${r.employee_name}: ${r.reason}`)
              .join("; ")
          : "No eligible staff assigned",
      overridable: true,
      isOverridden: Boolean(gap.is_overridden),
      override: gap.override ?? null,
    }));

    const otherViolations = primary_roster.violations.filter(
      (v) => v.severity !== "PREFERENCE" && v.code !== "C1_COVERAGE_SHORTFALL",
    );

    const hardRows: ConflictTableRow[] = [];
    const breachRows: ConflictTableRow[] = [];

    for (const v of otherViolations) {
      const row: ConflictTableRow = {
        id: v.violation_key,
        violationKey: v.violation_key,
        kind: v.severity === "HARD" ? "hard" : "breach",
        code: v.code,
        onDate: v.on_date,
        brandName: v.brand_name ?? "—",
        processType: v.process_type ?? "—",
        required: null,
        eligible: v.eligible_count,
        assigned: null,
        reason: v.message,
        replacementText: "—",
        cannotCoverText: v.employee_names.length > 0 ? v.employee_names.join(", ") : "—",
        overridable: v.severity === "BREACH",
        isOverridden: Boolean(v.is_overridden),
        override: v.override ?? null,
      };
      if (row.kind === "hard") {
        hardRows.push(row);
      } else {
        breachRows.push(row);
      }
    }

    // Strict hierarchy: coverage gaps first, then hard/breaches
    return [...gapRows, ...hardRows, ...breachRows];
  }, [primary_roster]);

  const gapRowCount = useMemo(
    () => mainRows.filter((r) => r.kind === "gap").length,
    [mainRows],
  );
  const ruleRowCount = mainRows.length - gapRowCount;

  const filteredMainRows = useMemo(() => {
    const q = searchText.trim().toLowerCase();
    return mainRows.filter((r) => {
      if (kindFilter === "gap" && r.kind !== "gap") return false;
      if (kindFilter === "rules" && r.kind === "gap") return false;
      if (!q) return true;
      return (
        r.brandName.toLowerCase().includes(q) ||
        r.processType.toLowerCase().includes(q) ||
        r.reason.toLowerCase().includes(q) ||
        r.cannotCoverText.toLowerCase().includes(q) ||
        r.replacementText.toLowerCase().includes(q)
      );
    });
  }, [mainRows, kindFilter, searchText]);

  const preferenceRows = useMemo(
    () => primary_roster.violations.filter((v) => v.severity === "PREFERENCE"),
    [primary_roster.violations],
  );

  const overrideHistory = primary_roster.override_history ?? [];

  const handleSaveOverride = async (violationKey: string) => {
    if (rosterId === null || !violationKey) return;
    const cleaned = reasonInput.trim();
    if (!cleaned) {
      setActionError("Please enter a manager override reason.");
      return;
    }
    setSubmittingKey(violationKey);
    setActionError(null);
    setActionSuccess(null);
    try {
      await rosterClient.createOverride(rosterId, {
        violation_key: violationKey,
        reason: cleaned,
        expected_revision: revision,
      });
      setEditingKey(null);
      setReasonInput("");
      setActionSuccess("Override recorded by Operations Manager.");
      await onRosterUpdated();
    } catch (err) {
      setActionError(
        err instanceof ApiError || err instanceof Error
          ? err.message
          : "Failed to save override.",
      );
    } finally {
      setSubmittingKey(null);
    }
  };

  const handlePublishRoster = async () => {
    if (rosterId === null || isPublished) return;
    setPublishing(true);
    setActionError(null);
    setActionSuccess(null);
    try {
      const res = await rosterClient.publishRoster(rosterId, revision);
      setActionSuccess(`Published v${res.version} (immutable).`);
      await onRosterUpdated();
    } catch (err) {
      setActionError(
        err instanceof ApiError || err instanceof Error
          ? err.message
          : "Unable to publish roster.",
      );
    } finally {
      setPublishing(false);
    }
  };

  const columns = useMemo(
    () => [
      conflictColHelper.accessor("kind", {
        header: () => "Type",
        cell: (info) => {
          const kind = info.getValue();
          if (kind === "gap") {
            return <StatusBadge tone="danger">Coverage gap</StatusBadge>;
          }
          if (kind === "hard") {
            return <StatusBadge tone="danger">Hard rule</StatusBadge>;
          }
          return <StatusBadge tone="warning">Breach</StatusBadge>;
        },
      }),
      conflictColHelper.accessor("onDate", {
        header: () => "Date",
        cell: (info) => (
          <span className="whitespace-nowrap text-[12px] font-medium text-[#1C1C1A] tabular-nums">
            {formatDisplayDate(info.getValue())}
          </span>
        ),
      }),
      conflictColHelper.accessor("brandName", {
        header: () => "Brand",
        cell: (info) => (
          <span className="whitespace-nowrap text-[13px] font-medium text-[#1C1C1A]">
            {info.getValue()}
          </span>
        ),
      }),
      conflictColHelper.accessor("processType", {
        header: () => "Process",
        cell: (info) => (
          <span className="whitespace-nowrap text-[12px] text-[#1C1C1A]">
            {info.getValue()}
          </span>
        ),
      }),
      conflictColHelper.accessor("required", {
        header: () => <div className="text-right">Req</div>,
        cell: (info) => (
          <div className="text-right text-[12px] text-[#1C1C1A] tabular-nums">
            {info.getValue() ?? "—"}
          </div>
        ),
      }),
      conflictColHelper.accessor("eligible", {
        header: () => <div className="text-right">Elig</div>,
        cell: (info) => (
          <div className="text-right text-[12px] text-[#1C1C1A] tabular-nums">
            {info.getValue() ?? "—"}
          </div>
        ),
      }),
      conflictColHelper.accessor("assigned", {
        header: () => <div className="text-right">Asgn</div>,
        cell: (info) => {
          const val = info.getValue();
          return (
            <div
              className={`text-right text-[12px] font-medium tabular-nums ${
                val !== null ? "text-[#B42318]" : "text-[#1C1C1A]"
              }`}
            >
              {val ?? "—"}
            </div>
          );
        },
      }),
      conflictColHelper.accessor("reason", {
        header: () => "Reason",
        cell: (info) => (
          <div className="min-w-[180px] text-[12px] leading-[17px] text-[#1C1C1A]">
            {info.getValue()}
          </div>
        ),
      }),
      conflictColHelper.accessor("replacementText", {
        header: () => "Replacement candidates",
        cell: (info) => {
          const txt = info.getValue();
          return (
            <span
              className={`text-[12px] ${
                txt === "None available" ? "font-medium text-[#B42318]" : "text-[#1C1C1A]"
              }`}
            >
              {txt}
            </span>
          );
        },
      }),
      conflictColHelper.accessor("cannotCoverText", {
        header: () => "Why others cannot cover",
        cell: (info) => (
          <div className="min-w-[180px] text-[12px] leading-[17px] text-[#5C5C57]">
            {info.getValue()}
          </div>
        ),
      }),
      conflictColHelper.display({
        id: "override_action",
        header: () => "Override",
        cell: (info) => {
          const row = info.row.original;
          if (!row.overridable) {
            return (
              <span className="whitespace-nowrap text-[12px] font-medium text-[#B42318]">
                Not overridable
              </span>
            );
          }
          if (row.isOverridden && row.override) {
            return (
              <div
                onClick={(e) => e.stopPropagation()}
                className="min-w-[184px] text-[12px]"
              >
                <StatusBadge tone="accent">
                  Overridden · {row.override.override_by}
                </StatusBadge>
                <div className="mt-1 text-[#1C1C1A]">{row.override.reason}</div>
                <div className="text-[#5C5C57] tabular-nums">
                  {new Date(row.override.override_at).toLocaleString()}
                </div>
              </div>
            );
          }

          if (isPublished) {
            return <span className="text-[12px] text-[#5C5C57]">Locked</span>;
          }

          const isEditingThis = editingKey === row.violationKey && row.violationKey !== "";
          if (isEditingThis) {
            return (
              <div
                onClick={(e) => e.stopPropagation()}
                className="flex min-w-[200px] flex-col gap-1.5"
              >
                <input
                  type="text"
                  autoFocus
                  placeholder="Manager override reason…"
                  value={reasonInput}
                  disabled={submittingKey === row.violationKey}
                  onChange={(e) => setReasonInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      void handleSaveOverride(row.violationKey);
                    } else if (e.key === "Escape") {
                      setEditingKey(null);
                      setReasonInput("");
                    }
                  }}
                  className="h-[28px] rounded-[4px] border border-[#E4E4E0] bg-[#FFFFFF] px-2 text-[12px] text-[#1C1C1A]"
                />
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={submittingKey === row.violationKey}
                    onClick={() => void handleSaveOverride(row.violationKey)}
                    className="rounded-[4px] border border-[#1F5C4D] bg-[#1F5C4D] px-2 py-0.5 text-[12px] font-medium text-[#FFFFFF] transition-colors hover:bg-[#194A3E] disabled:opacity-50"
                  >
                    Save
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setEditingKey(null);
                      setReasonInput("");
                    }}
                    className="rounded-[4px] border border-[#E4E4E0] bg-[#FFFFFF] px-2 py-0.5 text-[12px] text-[#5C5C57] transition-colors hover:bg-[#F7F7F5]"
                  >
                    Cancel
                  </button>
                </div>
              </div>
            );
          }

          return (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                setActionError(null);
                setEditingKey(row.violationKey);
                setReasonInput("");
              }}
              className={BTN_TABLE_ACTION}
            >
              Override
            </button>
          );
        },
      }),
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [editingKey, reasonInput, submittingKey, isPublished, revision, rosterId],
  );

  const prefColumns = useMemo(
    () => [
      prefColHelper.accessor("code", {
        header: "Preference",
        cell: (info) => (
          <span className="whitespace-nowrap text-[12px] font-medium text-[#5C5C57]">
            {info.getValue()}
          </span>
        ),
      }),
      prefColHelper.accessor("on_date", {
        header: "Date",
        cell: (info) => (
          <span className="whitespace-nowrap text-[12px] text-[#1C1C1A] tabular-nums">
            {formatDisplayDate(info.getValue())}
          </span>
        ),
      }),
      prefColHelper.accessor("employee_names", {
        header: "Employee",
        cell: (info) => (
          <span className="whitespace-nowrap text-[12px] text-[#1C1C1A]">
            {info.getValue().join(", ") || "—"}
          </span>
        ),
      }),
      prefColHelper.accessor("message", {
        header: "Details",
        cell: (info) => (
          <span className="text-[12px] text-[#5C5C57]">{info.getValue()}</span>
        ),
      }),
    ],
    [],
  );

  const mainTable = useReactTable({
    data: filteredMainRows,
    columns,
    getCoreRowModel: getCoreRowModel(),
  });

  const prefTable = useReactTable({
    data: preferenceRows,
    columns: prefColumns,
    getCoreRowModel: getCoreRowModel(),
  });

  const hardCount =
    primary_roster.hard_violations_count ??
    primary_roster.violation_counts_by_severity.HARD ??
    0;
  const pendingBreachCount =
    primary_roster.unacknowledged_breaches_count ??
    mainRows.filter((r) => r.kind !== "hard" && !r.isOverridden).length;

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* Header */}
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-[#E4E4E0] bg-[#FFFFFF] px-5 py-2.5">
        <div className="flex flex-wrap items-center gap-2.5">
          <h1 className="text-[20px] font-semibold tracking-tight text-[#1C1C1A]">
            Conflict center
          </h1>
          <StatusBadge tone="neutral">
            v{rosterVersion} · {rosterStatus}
          </StatusBadge>
          {isPublished ? (
            <StatusBadge tone="accent">
              Published{publishedAt ? ` · ${new Date(publishedAt).toLocaleDateString()}` : ""}
            </StatusBadge>
          ) : primary_roster.can_publish ? (
            <StatusBadge tone="accent">Ready to publish</StatusBadge>
          ) : (
            <StatusBadge tone={hardCount > 0 || gapRowCount > 0 ? "danger" : "warning"}>
              {hardCount > 0 ? `${hardCount} HARD · ` : ""}
              {pendingBreachCount} un-overridden breach
              {pendingBreachCount === 1 ? "" : "es"} · Publish blocked
            </StatusBadge>
          )}
        </div>

        <div className="flex items-center gap-3">
          <span className="text-[12px] text-[#5C5C57]">
            Click a row to open that day in Roster grid
          </span>
          {!isPublished && (
            <button
              type="button"
              disabled={!primary_roster.can_publish || publishing || rosterId === null}
              onClick={() => void handlePublishRoster()}
              className={BTN_PRIMARY}
            >
              {publishing ? "Publishing…" : "Publish roster"}
            </button>
          )}
        </div>
      </header>

      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E4E4E0] bg-[#FFFFFF] px-5 py-2">
        <div
          className="flex rounded-[6px] border border-[#E4E4E0] bg-[#F7F7F5] p-[2px]"
          role="group"
          aria-label="Filter conflicts by category"
        >
          {(
            [
              { id: "all", label: `All issues (${mainRows.length})` },
              { id: "gap", label: `Coverage gaps (${gapRowCount})` },
              { id: "rules", label: `Breaches & Hard (${ruleRowCount})` },
            ] as { id: IssueKindFilter; label: string }[]
          ).map((opt) => (
            <button
              key={opt.id}
              type="button"
              onClick={() => setKindFilter(opt.id)}
              className={`rounded-[4px] px-2.5 py-0.5 text-[12px] tabular-nums transition-colors ${
                kindFilter === opt.id
                  ? "bg-[#FFFFFF] font-medium text-[#1F5C4D]"
                  : "text-[#5C5C57] hover:text-[#1C1C1A]"
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2">
          <div className="relative flex items-center">
            <SearchIcon className="pointer-events-none absolute left-2.5 h-3.5 w-3.5 text-[#5C5C57]" />
            <input
              type="search"
              aria-label="Search conflicts"
              placeholder="Filter brand, process, or reason…"
              value={searchText}
              onChange={(e) => setSearchText(e.target.value)}
              className={`${TOOLBAR_CONTROL_CLASS} w-[230px] pl-7`}
            />
          </div>
          {searchText && (
            <button
              type="button"
              onClick={() => setSearchText("")}
              className={BTN_SECONDARY}
            >
              Clear
            </button>
          )}
        </div>
      </div>

      {/* Main Content */}
      <div className="flex-1 overflow-auto p-4">
        <div className="flex flex-col gap-3">
          {actionError && <AlertBanner tone="danger">{actionError}</AlertBanner>}
          {actionSuccess && <AlertBanner tone="accent">{actionSuccess}</AlertBanner>}

          {/* Primary table: Gaps first, then hard/breaches */}
          <div className="overflow-auto rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF]">
            {mainRows.length === 0 ? (
              <div className="p-6 text-center text-[13px] text-[#1F5C4D]">
                No coverage gaps, hard violations, or rest/capacity breaches detected.
              </div>
            ) : filteredMainRows.length === 0 ? (
              <div className="p-6 text-center text-[13px] text-[#5C5C57]">
                No conflicts match the current filter.
              </div>
            ) : (
              <table className="w-full border-collapse text-left">
                <thead className="sticky top-0 z-10 bg-[#F7F7F5]">
                  {mainTable.getHeaderGroups().map((hg) => (
                    <tr key={hg.id} className="border-b border-[#E4E4E0]">
                      {hg.headers.map((header) => (
                        <th
                          key={header.id}
                          className="px-3 py-2 text-[12px] font-medium text-[#5C5C57]"
                        >
                          {flexRender(header.column.columnDef.header, header.getContext())}
                        </th>
                      ))}
                    </tr>
                  ))}
                </thead>
                <tbody>
                  {mainTable.getRowModel().rows.map((row) => (
                    <tr
                      key={row.id}
                      onClick={() => onJumpToDay(row.original.onDate)}
                      className="cursor-pointer border-b border-[#E4E4E0] bg-[#FFFFFF] transition-colors last:border-b-0 hover:bg-[#F7F7F5]"
                      title="Jump to this date in Roster grid"
                    >
                      {row.getVisibleCells().map((cell) => (
                        <td key={cell.id} className="px-3 py-2 align-top">
                          {flexRender(cell.column.columnDef.cell, cell.getContext())}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>

          {/* Collapsible preferences section (collapsed by default) */}
          <SectionDisclosure
            title="Unmet preferences"
            subtitle={`${preferenceRows.length} items · Do not block publishing`}
            expanded={showPreferences}
            onToggle={() => setShowPreferences((prev) => !prev)}
            toggleLabel={
              showPreferences
                ? `Hide (${preferenceRows.length})`
                : `Show (${preferenceRows.length})`
            }
          >
            <div className="max-h-[320px] overflow-auto">
              {preferenceRows.length === 0 ? (
                <div className="p-4 text-[12px] text-[#5C5C57]">
                  No unmet soft preferences.
                </div>
              ) : (
                <table className="w-full border-collapse text-left">
                  <thead className="sticky top-0 bg-[#F7F7F5]">
                    {prefTable.getHeaderGroups().map((hg) => (
                      <tr key={hg.id} className="border-b border-[#E4E4E0]">
                        {hg.headers.map((header) => (
                          <th
                            key={header.id}
                            className="px-3 py-1.5 text-[12px] font-medium text-[#5C5C57]"
                          >
                            {flexRender(
                              header.column.columnDef.header,
                              header.getContext(),
                            )}
                          </th>
                        ))}
                      </tr>
                    ))}
                  </thead>
                  <tbody>
                    {prefTable.getRowModel().rows.map((row) => (
                      <tr
                        key={row.id}
                        onClick={() => onJumpToDay(row.original.on_date)}
                        className="cursor-pointer border-b border-[#E4E4E0] last:border-b-0 hover:bg-[#F7F7F5]"
                      >
                        {row.getVisibleCells().map((cell) => (
                          <td key={cell.id} className="px-3 py-1.5 align-top">
                            {flexRender(cell.column.columnDef.cell, cell.getContext())}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </SectionDisclosure>

          {/* Append-only override audit history (collapsed by default) */}
          <SectionDisclosure
            title="Override audit history"
            subtitle={`${overrideHistory.length} recorded on v${rosterVersion}`}
            expanded={showHistory}
            onToggle={() => setShowHistory((prev) => !prev)}
            toggleLabel={
              showHistory
                ? `Hide (${overrideHistory.length})`
                : `Show (${overrideHistory.length})`
            }
          >
            <div className="max-h-[260px] overflow-auto">
              {overrideHistory.length === 0 ? (
                <div className="p-4 text-[12px] text-[#5C5C57]">
                  No overrides recorded on this roster version.
                </div>
              ) : (
                <table className="w-full border-collapse text-left text-[12px]">
                  <thead className="sticky top-0 bg-[#F7F7F5] text-[#5C5C57]">
                    <tr className="border-b border-[#E4E4E0]">
                      <th className="px-3 py-1.5 font-medium">Status</th>
                      <th className="px-3 py-1.5 font-medium">Code</th>
                      <th className="px-3 py-1.5 font-medium">Date</th>
                      <th className="px-3 py-1.5 font-medium">Reason</th>
                      <th className="px-3 py-1.5 font-medium">Override by</th>
                      <th className="px-3 py-1.5 font-medium">Timestamp</th>
                    </tr>
                  </thead>
                  <tbody>
                    {overrideHistory.map((item) => (
                      <tr
                        key={item.id}
                        className="border-b border-[#E4E4E0] last:border-b-0"
                      >
                        <td className="px-3 py-1.5">
                          <StatusBadge tone={item.active ? "accent" : "neutral"}>
                            {item.active ? "Active" : "Inactive"}
                          </StatusBadge>
                        </td>
                        <td className="px-3 py-1.5 text-[#1C1C1A]">{item.code}</td>
                        <td className="px-3 py-1.5 tabular-nums text-[#1C1C1A]">
                          {formatDisplayDate(item.on_date)}
                        </td>
                        <td className="px-3 py-1.5 text-[#1C1C1A]">{item.reason}</td>
                        <td className="px-3 py-1.5 text-[#5C5C57]">{item.override_by}</td>
                        <td className="px-3 py-1.5 tabular-nums text-[#5C5C57]">
                          {new Date(item.override_at).toLocaleString()}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </SectionDisclosure>
        </div>
      </div>
    </div>
  );
}
