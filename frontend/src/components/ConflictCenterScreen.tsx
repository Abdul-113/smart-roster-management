import { useMemo, useState } from "react";
import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  useReactTable,
} from "@tanstack/react-table";
import type {
  PrototypeDataset,
  ViolationItem,
} from "../types/roster";
import { formatDisplayDate } from "../utils/dateUtils";

interface ConflictCenterScreenProps {
  dataset: PrototypeDataset;
  onJumpToDay: (isoDate: string) => void;
}

interface ConflictTableRow {
  id: string;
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
}

const conflictColHelper = createColumnHelper<ConflictTableRow>();
const prefColHelper = createColumnHelper<ViolationItem>();

export function ConflictCenterScreen({
  dataset,
  onJumpToDay,
}: ConflictCenterScreenProps) {
  const { primary_roster } = dataset;
  const [showPreferences, setShowPreferences] = useState(false);

  const mainRows = useMemo<ConflictTableRow[]>(() => {
    const gapRows: ConflictTableRow[] = primary_roster.coverage_gaps.map((gap) => ({
      id: `gap-${gap.process_id}-${gap.on_date}`,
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
    }));

    const otherViolations = primary_roster.violations.filter(
      (v) => v.severity !== "PREFERENCE" && v.code !== "C1_COVERAGE_SHORTFALL",
    );

    const hardRows: ConflictTableRow[] = [];
    const breachRows: ConflictTableRow[] = [];

    for (const v of otherViolations) {
      const row: ConflictTableRow = {
        id: v.violation_key,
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
      };
      if (row.kind === "hard") {
        hardRows.push(row);
      } else {
        breachRows.push(row);
      }
    }

    // Order strictly: gaps first, then hard/breaches
    return [...gapRows, ...hardRows, ...breachRows];
  }, [primary_roster]);

  const preferenceRows = useMemo(
    () => primary_roster.violations.filter((v) => v.severity === "PREFERENCE"),
    [primary_roster.violations],
  );

  const columns = useMemo(
    () => [
      conflictColHelper.accessor("kind", {
        header: "Type",
        cell: (info) => {
          const kind = info.getValue();
          if (kind === "gap") {
            return (
              <span className="inline-block rounded-[4px] border border-[#FECDCA] bg-[#FEF3F2] px-1.5 py-0.5 text-[12px] font-medium text-[#B42318]">
                Coverage gap
              </span>
            );
          }
          if (kind === "hard") {
            return (
              <span className="inline-block rounded-[4px] border border-[#FECDCA] bg-[#FEF3F2] px-1.5 py-0.5 text-[12px] font-medium text-[#B42318]">
                Hard rule
              </span>
            );
          }
          return (
            <span className="inline-block rounded-[4px] border border-[#F5D08A] bg-[#FEF8EC] px-1.5 py-0.5 text-[12px] font-medium text-[#9A5B13]">
              Breach
            </span>
          );
        },
      }),
      conflictColHelper.accessor("onDate", {
        header: "Date",
        cell: (info) => (
          <span className="whitespace-nowrap text-[12px] font-medium text-[#1C1C1A] tabular-nums">
            {formatDisplayDate(info.getValue())}
          </span>
        ),
      }),
      conflictColHelper.accessor("brandName", {
        header: "Brand",
        cell: (info) => (
          <span className="whitespace-nowrap text-[13px] font-medium text-[#1C1C1A]">
            {info.getValue()}
          </span>
        ),
      }),
      conflictColHelper.accessor("processType", {
        header: "Process",
        cell: (info) => (
          <span className="whitespace-nowrap text-[12px] text-[#1C1C1A]">
            {info.getValue()}
          </span>
        ),
      }),
      conflictColHelper.accessor("required", {
        header: "Required",
        cell: (info) => (
          <span className="text-[12px] text-[#1C1C1A] tabular-nums">
            {info.getValue() ?? "—"}
          </span>
        ),
      }),
      conflictColHelper.accessor("eligible", {
        header: "Eligible",
        cell: (info) => (
          <span className="text-[12px] text-[#1C1C1A] tabular-nums">
            {info.getValue() ?? "—"}
          </span>
        ),
      }),
      conflictColHelper.accessor("assigned", {
        header: "Assigned",
        cell: (info) => {
          const val = info.getValue();
          return (
            <span
              className={`text-[12px] font-medium tabular-nums ${
                val !== null ? "text-[#B42318]" : "text-[#1C1C1A]"
              }`}
            >
              {val ?? "—"}
            </span>
          );
        },
      }),
      conflictColHelper.accessor("reason", {
        header: "Reason",
        cell: (info) => (
          <span className="text-[12px] text-[#1C1C1A]">{info.getValue()}</span>
        ),
      }),
      conflictColHelper.accessor("replacementText", {
        header: "Replacement candidates",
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
        header: "Why others cannot cover",
        cell: (info) => (
          <span className="text-[12px] text-[#5C5C57]">{info.getValue()}</span>
        ),
      }),
    ],
    [],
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
    data: mainRows,
    columns,
    getCoreRowModel: getCoreRowModel(),
  });

  const prefTable = useReactTable({
    data: preferenceRows,
    columns: prefColumns,
    getCoreRowModel: getCoreRowModel(),
  });

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E4E4E0] bg-[#FFFFFF] px-4 py-2.5">
        <div className="flex items-center gap-3">
          <h1 className="text-[20px] font-semibold tracking-tight text-[#1C1C1A]">
            Conflict center
          </h1>
          <span className="rounded-[6px] border border-[#FECDCA] bg-[#FEF3F2] px-2 py-0.5 text-[12px] font-medium text-[#B42318] tabular-nums">
            {primary_roster.coverage_gaps.length} gap
            {primary_roster.coverage_gaps.length === 1 ? "" : "s"} · Publish blocked
          </span>
        </div>
        <div className="text-[12px] text-[#5C5C57]">
          Click any row to open that day in Roster grid
        </div>
      </header>

      <div className="flex-1 overflow-auto p-3">
        <div className="flex flex-col gap-3">
          {/* Primary table: Gaps first, then hard/breaches */}
          <div className="overflow-auto rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF]">
            {mainRows.length === 0 ? (
              <div className="p-6 text-center text-[13px] text-[#1F5C4D]">
                No coverage gaps, hard violations, or rest/capacity breaches detected.
              </div>
            ) : (
              <table className="w-full border-collapse text-left">
                <thead>
                  {mainTable.getHeaderGroups().map((hg) => (
                    <tr key={hg.id} className="border-b border-[#E4E4E0] bg-[#F7F7F5]">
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
                      className="cursor-pointer border-b border-[#E4E4E0] bg-[#FFFFFF] last:border-b-0 hover:bg-[#F7F7F5]"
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

          {/* Collapsible preferences section */}
          <div className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF]">
            <div className="flex items-center justify-between px-3 py-2">
              <div>
                <span className="text-[13px] font-medium text-[#1C1C1A]">
                  Unmet preferences
                </span>
                <span className="ml-2 text-[12px] text-[#5C5C57] tabular-nums">
                  {preferenceRows.length} items · Do not block publishing
                </span>
              </div>
              <button
                type="button"
                onClick={() => setShowPreferences((prev) => !prev)}
                className="rounded-[6px] border border-[#E4E4E0] bg-[#F7F7F5] px-2.5 py-1 text-[12px] font-medium text-[#1F5C4D] hover:bg-[#FFFFFF]"
              >
                {showPreferences
                  ? `Hide preferences (${preferenceRows.length})`
                  : `Show preferences (${preferenceRows.length})`}
              </button>
            </div>

            {showPreferences && (
              <div className="max-h-[320px] overflow-auto border-t border-[#E4E4E0]">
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
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
