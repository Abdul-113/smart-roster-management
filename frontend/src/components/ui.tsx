import React from "react";

// ---------------------------------------------------------------------------
// Shared Class Constants (strict 1px borders, 6px radius, 12/13/14/20px type)
// ---------------------------------------------------------------------------

export const TOOLBAR_CONTROL_CLASS =
  "h-[28px] rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2.5 text-[12px] text-[#1C1C1A] transition-colors hover:border-[#C8C8C2] disabled:cursor-not-allowed disabled:bg-[#F7F7F5] disabled:text-[#5C5C57]";

export const FORM_INPUT_CLASS =
  "h-[34px] w-full rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2.5 text-[13px] text-[#1C1C1A] transition-colors hover:border-[#C8C8C2] disabled:cursor-not-allowed disabled:bg-[#F7F7F5] disabled:text-[#5C5C57]";

export const FORM_SELECT_CLASS =
  "h-[34px] w-full rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2.5 text-[13px] text-[#1C1C1A] transition-colors hover:border-[#C8C8C2] disabled:cursor-not-allowed disabled:bg-[#F7F7F5] disabled:text-[#5C5C57]";

export const BTN_PRIMARY =
  "inline-flex items-center justify-center gap-1.5 rounded-[6px] border border-[#1F5C4D] bg-[#1F5C4D] px-3 py-1.5 text-[12px] font-medium text-[#FFFFFF] transition-colors hover:bg-[#194A3E] disabled:cursor-not-allowed disabled:opacity-45";

export const BTN_PRIMARY_LG =
  "inline-flex items-center justify-center gap-1.5 rounded-[6px] border border-[#1F5C4D] bg-[#1F5C4D] px-3.5 py-2 text-[13px] font-medium text-[#FFFFFF] transition-colors hover:bg-[#194A3E] disabled:cursor-not-allowed disabled:opacity-45";

export const BTN_SECONDARY =
  "inline-flex items-center justify-center gap-1.5 rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2.5 py-1 text-[12px] font-medium text-[#1C1C1A] transition-colors hover:border-[#C8C8C2] hover:bg-[#F7F7F5] disabled:cursor-not-allowed disabled:opacity-45";

export const BTN_TABLE_ACTION =
  "inline-flex items-center justify-center rounded-[4px] border border-[#E4E4E0] bg-[#FFFFFF] px-2 py-0.5 text-[12px] font-medium text-[#1C1C1A] transition-colors hover:border-[#C8C8C2] hover:bg-[#F7F7F5]";

export const BTN_TABLE_DANGER =
  "inline-flex items-center justify-center rounded-[4px] border border-[#FECDCA] bg-[#FFFFFF] px-2 py-0.5 text-[12px] font-medium text-[#B42318] transition-colors hover:bg-[#FEF3F2]";

// ---------------------------------------------------------------------------
// Minimal Monochrome Icons (1.5px stroke, inline SVG)
// ---------------------------------------------------------------------------

interface IconProps {
  className?: string;
}

export function GridIcon({ className = "h-4 w-4" }: IconProps) {
  return (
    <svg className={className} viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" aria-hidden="true">
      <rect x="2" y="2.5" width="12" height="11" rx="1.5" />
      <path d="M2 6h12M6.2 6v7.5M10.1 6v7.5" />
    </svg>
  );
}

export function AlertIcon({ className = "h-4 w-4" }: IconProps) {
  return (
    <svg className={className} viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" aria-hidden="true">
      <path d="M8 2.2 14 13H2L8 2.2Z" strokeLinejoin="round" />
      <path d="M8 6.2v3.3M8 11.3v.2" strokeLinecap="round" />
    </svg>
  );
}

export function PlaySquareIcon({ className = "h-4 w-4" }: IconProps) {
  return (
    <svg className={className} viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" aria-hidden="true">
      <rect x="2.2" y="2.2" width="11.6" height="11.6" rx="2" />
      <path d="m6.5 5.4 4.2 2.6-4.2 2.6V5.4Z" strokeLinejoin="round" />
    </svg>
  );
}

export function RepairIcon({ className = "h-4 w-4" }: IconProps) {
  return (
    <svg className={className} viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" aria-hidden="true">
      <path d="M3.2 5.5h8.2l-2-2M12.8 10.5H4.6l2 2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function SlidersIcon({ className = "h-4 w-4" }: IconProps) {
  return (
    <svg className={className} viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" aria-hidden="true">
      <path d="M2.5 4.5h11M2.5 8h11M2.5 11.5h11" strokeLinecap="round" />
      <circle cx="5.5" cy="4.5" r="1.3" fill="#FFFFFF" />
      <circle cx="10.5" cy="8" r="1.3" fill="#FFFFFF" />
      <circle cx="6.8" cy="11.5" r="1.3" fill="#FFFFFF" />
    </svg>
  );
}

export function SearchIcon({ className = "h-3.5 w-3.5" }: IconProps) {
  return (
    <svg className={className} viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
      <circle cx="7.2" cy="7.2" r="4.5" />
      <path d="m10.7 10.7 2.8 2.8" strokeLinecap="round" />
    </svg>
  );
}

export function LockIcon({ className = "h-3 w-3" }: IconProps) {
  return (
    <svg className={className} viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
      <rect x="3.5" y="7" width="9" height="6.5" rx="1.2" />
      <path d="M5.5 7V5.2a2.5 2.5 0 0 1 5 0V7" />
    </svg>
  );
}

export function ChevronDownIcon({ className = "h-3.5 w-3.5" }: IconProps) {
  return (
    <svg className={className} viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
      <path d="m4 6 4 4 4-4" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

// ---------------------------------------------------------------------------
// Reusable Status Badge & Disclosure Section
// ---------------------------------------------------------------------------

export type BadgeTone = "neutral" | "accent" | "danger" | "warning";

const BADGE_STYLES: Record<BadgeTone, string> = {
  neutral: "border-[#E4E4E0] bg-[#F7F7F5] text-[#5C5C57]",
  accent: "border-[#B9D4CC] bg-[#F3F8F6] text-[#1F5C4D]",
  danger: "border-[#FECDCA] bg-[#FEF3F2] text-[#B42318]",
  warning: "border-[#F5D08A] bg-[#FEF8EC] text-[#9A5B13]",
};

export function StatusBadge({
  tone = "neutral",
  children,
  className = "",
}: {
  tone?: BadgeTone;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-[4px] border px-1.5 py-0.5 text-[12px] font-medium tabular-nums ${BADGE_STYLES[tone]} ${className}`}
    >
      {children}
    </span>
  );
}

export function AlertBanner({
  tone = "neutral",
  children,
  action,
  className = "",
}: {
  tone?: BadgeTone;
  children: React.ReactNode;
  action?: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      className={`flex flex-wrap items-center justify-between gap-2 rounded-[6px] border px-3 py-2 text-[12px] ${BADGE_STYLES[tone]} ${className}`}
    >
      <div className="min-w-0 flex-1">{children}</div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  );
}

export function SectionDisclosure({
  title,
  subtitle,
  expanded,
  onToggle,
  children,
  toggleLabel,
}: {
  title: string;
  subtitle?: string;
  expanded: boolean;
  onToggle: () => void;
  children: React.ReactNode;
  toggleLabel?: string;
}) {
  return (
    <div className="overflow-hidden rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF]">
      <button
        type="button"
        aria-expanded={expanded}
        onClick={onToggle}
        className="flex w-full items-center justify-between gap-2 px-3.5 py-2.5 text-left transition-colors hover:bg-[#F7F7F5]"
      >
        <div className="min-w-0">
          <span className="text-[13px] font-medium text-[#1C1C1A]">{title}</span>
          {subtitle && (
            <span className="ml-2 text-[12px] text-[#5C5C57] tabular-nums">{subtitle}</span>
          )}
        </div>
        <span className="inline-flex shrink-0 items-center gap-1 text-[12px] font-medium text-[#1F5C4D]">
          <span>{toggleLabel ?? (expanded ? "Hide" : "Show")}</span>
          <ChevronDownIcon
            className={`h-3.5 w-3.5 transition-transform ${expanded ? "rotate-180" : ""}`}
          />
        </span>
      </button>
      {expanded && <div className="border-t border-[#E4E4E0]">{children}</div>}
    </div>
  );
}
