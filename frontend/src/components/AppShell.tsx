import React from "react";
import {
  AlertIcon,
  GridIcon,
  PlaySquareIcon,
  RepairIcon,
  SlidersIcon,
} from "./ui";

export type ScreenId = "grid" | "conflicts" | "generate" | "repair" | "setup";

interface AppShellProps {
  activeScreen: ScreenId;
  onSelectScreen: (screen: ScreenId) => void;
  gapCount: number;
  breachCount: number;
  activeRosterLabel?: string;
  activeRosterStatus?: string;
  children: React.ReactNode;
}

const NAV_GROUPS: {
  groupLabel: string;
  items: {
    id: ScreenId;
    label: string;
    Icon: React.ComponentType<{ className?: string }>;
  }[];
}[] = [
  {
    groupLabel: "Schedule",
    items: [
      { id: "grid", label: "Roster grid", Icon: GridIcon },
      { id: "conflicts", label: "Conflict center", Icon: AlertIcon },
    ],
  },
  {
    groupLabel: "Planning",
    items: [
      { id: "generate", label: "Generate roster", Icon: PlaySquareIcon },
      { id: "repair", label: "Repair preview", Icon: RepairIcon },
    ],
  },
  {
    groupLabel: "Administration",
    items: [{ id: "setup", label: "Setup", Icon: SlidersIcon }],
  },
];

export function AppShell({
  activeScreen,
  onSelectScreen,
  gapCount,
  breachCount,
  activeRosterLabel,
  activeRosterStatus,
  children,
}: AppShellProps) {
  const issueCount = gapCount > 0 ? gapCount : breachCount;

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-[#F7F7F5] text-[#1C1C1A]">
      <aside className="flex w-[196px] shrink-0 flex-col border-r border-[#E4E4E0] bg-[#FFFFFF]">
        {/* Brand header */}
        <div className="flex h-[52px] items-center gap-2.5 border-b border-[#E4E4E0] px-3.5">
          <div
            className="flex h-6 w-6 shrink-0 items-center justify-center rounded-[5px] bg-[#1F5C4D] text-[12px] font-semibold text-[#FFFFFF]"
            aria-hidden="true"
          >
            S
          </div>
          <div className="min-w-0 leading-tight">
            <div className="truncate text-[14px] font-semibold tracking-tight text-[#1C1C1A]">
              Smart Roster
            </div>
            <div className="truncate text-[12px] text-[#5C5C57]">Operations</div>
          </div>
        </div>

        {/* Grouped Navigation */}
        <nav
          className="flex flex-1 flex-col gap-3 overflow-y-auto px-2.5 py-3"
          aria-label="Primary navigation"
        >
          {NAV_GROUPS.map((group) => (
            <div key={group.groupLabel} className="flex flex-col gap-0.5">
              <div className="px-2 pb-1 text-[12px] font-medium text-[#5C5C57]">
                {group.groupLabel}
              </div>
              {group.items.map((item) => {
                const isActive = activeScreen === item.id;
                const { Icon } = item;
                return (
                  <button
                    key={item.id}
                    type="button"
                    aria-current={isActive ? "page" : undefined}
                    onClick={() => onSelectScreen(item.id)}
                    className={`group relative flex items-center justify-between rounded-[6px] px-2.5 py-1.5 text-left text-[13px] transition-colors ${
                      isActive
                        ? "bg-[#F3F8F6] font-medium text-[#1F5C4D]"
                        : "text-[#1C1C1A] hover:bg-[#F7F7F5]"
                    }`}
                  >
                    <span className="flex min-w-0 items-center gap-2">
                      <Icon
                        className={`h-4 w-4 shrink-0 ${
                          isActive
                            ? "text-[#1F5C4D]"
                            : "text-[#5C5C57] group-hover:text-[#1C1C1A]"
                        }`}
                      />
                      <span className="truncate">{item.label}</span>
                    </span>
                    {item.id === "conflicts" && issueCount > 0 && (
                      <span
                        className={`ml-1.5 shrink-0 rounded-[4px] border px-1.5 py-0 text-[12px] font-medium tabular-nums ${
                          gapCount > 0
                            ? "border-[#FECDCA] bg-[#FEF3F2] text-[#B42318]"
                            : "border-[#F5D08A] bg-[#FEF8EC] text-[#9A5B13]"
                        }`}
                      >
                        {issueCount}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          ))}
        </nav>

        {/* Active version context strip */}
        {activeRosterLabel && (
          <div className="border-t border-[#E4E4E0] bg-[#F7F7F5] px-3.5 py-2.5 text-[12px] tabular-nums">
            <div className="text-[#5C5C57]">Active roster</div>
            <div className="mt-0.5 flex items-center justify-between gap-1 font-medium text-[#1C1C1A]">
              <span className="truncate">{activeRosterLabel}</span>
              {activeRosterStatus && (
                <span
                  className={`shrink-0 rounded-[4px] border px-1.5 py-0 text-[12px] capitalize ${
                    activeRosterStatus === "published"
                      ? "border-[#B9D4CC] bg-[#FFFFFF] text-[#1F5C4D]"
                      : "border-[#E4E4E0] bg-[#FFFFFF] text-[#5C5C57]"
                  }`}
                >
                  {activeRosterStatus}
                </span>
              )}
            </div>
          </div>
        )}
      </aside>

      <main className="flex min-w-0 flex-1 flex-col overflow-hidden">{children}</main>
    </div>
  );
}
