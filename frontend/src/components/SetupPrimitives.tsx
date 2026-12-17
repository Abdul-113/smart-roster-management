import React, { useEffect } from "react";
import {
  flexRender,
  getCoreRowModel,
  useReactTable,
  type ColumnDef,
} from "@tanstack/react-table";
import { BTN_SECONDARY } from "./ui";

interface SetupDataTableProps<T> {
  data: T[];
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  columns: ColumnDef<T, any>[];
  emptyMessage: string;
}

export function SetupDataTable<T>({
  data,
  columns,
  emptyMessage,
}: SetupDataTableProps<T>) {
  const table = useReactTable({
    data,
    columns,
    getCoreRowModel: getCoreRowModel(),
  });

  if (data.length === 0) {
    return (
      <div className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] p-8 text-center text-[13px] text-[#5C5C57]">
        {emptyMessage}
      </div>
    );
  }

  return (
    <div className="overflow-auto rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF]">
      <table className="w-full border-collapse text-left">
        <thead className="sticky top-0 z-10 bg-[#F7F7F5]">
          {table.getHeaderGroups().map((hg) => (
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
          {table.getRowModel().rows.map((row) => (
            <tr
              key={row.id}
              className="border-b border-[#E4E4E0] bg-[#FFFFFF] transition-colors last:border-b-0 hover:bg-[#F7F7F5]"
            >
              {row.getVisibleCells().map((cell) => (
                <td key={cell.id} className="px-3 py-2 align-middle">
                  {flexRender(cell.column.columnDef.cell, cell.getContext())}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

interface SetupDrawerProps {
  title: string;
  subtitle?: string;
  onClose: () => void;
  footer?: React.ReactNode;
  children: React.ReactNode;
}

export function SetupDrawer({
  title,
  subtitle,
  onClose,
  footer,
  children,
}: SetupDrawerProps) {
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-[#1C1C1A]/20"
      onClick={onClose}
    >
      <div
        className="flex h-full w-[440px] max-w-full flex-col border-l border-[#E4E4E0] bg-[#FFFFFF] shadow-[0_8px_24px_rgba(28,28,26,0.14)]"
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between border-b border-[#E4E4E0] px-4 py-3">
          <div>
            <div className="text-[14px] font-semibold text-[#1C1C1A]">{title}</div>
            {subtitle && (
              <div className="mt-0.5 text-[12px] text-[#5C5C57]">{subtitle}</div>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            className={BTN_SECONDARY}
          >
            Close
          </button>
        </div>
        <div className="flex-1 overflow-y-auto p-4">{children}</div>
        {footer && (
          <div className="flex items-center justify-end gap-2 border-t border-[#E4E4E0] bg-[#F7F7F5] px-4 py-3">
            {footer}
          </div>
        )}
      </div>
    </div>
  );
}

interface ConfirmDialogProps {
  title: string;
  message: string;
  confirmLabel: string;
  destructive?: boolean;
  busy?: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}

export function ConfirmDialog({
  title,
  message,
  confirmLabel,
  destructive = false,
  busy = false,
  onCancel,
  onConfirm,
}: ConfirmDialogProps) {
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busy) onCancel();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [busy, onCancel]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[#1C1C1A]/25 p-4"
      role="alertdialog"
      aria-modal="true"
      aria-label={title}
      onClick={() => {
        if (!busy) onCancel();
      }}
    >
      <div
        className="w-full max-w-[400px] rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] p-4 shadow-[0_8px_24px_rgba(28,28,26,0.14)]"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="text-[14px] font-semibold text-[#1C1C1A]">{title}</div>
        <div className="mt-1.5 text-[13px] leading-[19px] text-[#5C5C57]">{message}</div>
        <div className="mt-4 flex justify-end gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={onCancel}
            className={BTN_SECONDARY}
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={onConfirm}
            className={`rounded-[6px] border px-3 py-1.5 text-[12px] font-medium text-[#FFFFFF] transition-colors disabled:opacity-50 ${
              destructive
                ? "border-[#B42318] bg-[#B42318] hover:bg-[#912018]"
                : "border-[#1F5C4D] bg-[#1F5C4D] hover:bg-[#194A3E]"
            }`}
          >
            {busy ? "Working…" : confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}

export function StatusPill({
  active,
  trueLabel = "Active",
  falseLabel = "Inactive",
}: {
  active: boolean;
  trueLabel?: string;
  falseLabel?: string;
}) {
  return (
    <span
      className={`inline-block rounded-[4px] border px-1.5 py-0.5 text-[12px] font-medium ${
        active
          ? "border-[#B9D4CC] bg-[#F3F8F6] text-[#1F5C4D]"
          : "border-[#E4E4E0] bg-[#F7F7F5] text-[#5C5C57]"
      }`}
    >
      {active ? trueLabel : falseLabel}
    </span>
  );
}
