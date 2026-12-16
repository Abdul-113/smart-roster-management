import React from "react";

export type ScreenId = "grid" | "conflicts" | "generate" | "repair" | "setup";

interface AppShellProps {
  activeScreen: ScreenId;
  onSelectScreen: (screen: ScreenId) => void;
  gapCount: number;
  breachCount: number;
  children: React.ReactNode;
}

const NAV_ITEMS: { id: ScreenId; label: string }[] = [
  { id: "grid", label: "Roster grid" },
  { id: "conflicts", label: "Conflict center" },
  { id: "generate", label: "Generate roster" },
  { id: "repair", label: "Repair preview" },
  { id: "setup", label: "Setup" },
];

export function AppShell({
  activeScreen,
  onSelectScreen,
  gapCount,
  breachCount,
  children,
}: AppShellProps) {
  const issueCount = gapCount > 0 ? gapCount : breachCount;

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-[#F7F7F5] text-[#1C1C1A]">
      <aside className="flex w-[184px] shrink-0 flex-col border-r border-[#E4E4E0] bg-[#FFFFFF]">
        <div className="flex h-[48px] items-center border-b border-[#E4E4E0] px-3">
          <div>
            <div className="text-[14px] font-semibold tracking-tight text-[#1C1C1A]">
              Smart Roster
            </div>
            <div className="text-[12px] text-[#5C5C57]">Operations</div>
          </div>
        </div>

        <nav className="flex flex-1 flex-col gap-1 p-2" aria-label="Primary navigation">
          {NAV_ITEMS.map((item) => {
            const isActive = activeScreen === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectScreen(item.id)}
                className={`flex items-center justify-between rounded-[6px] px-2.5 py-1.5 text-left text-[13px] transition-colors ${
                  isActive
                    ? "border border-[#E4E4E0] bg-[#F7F7F5] font-medium text-[#1F5C4D]"
                    : "border border-transparent text-[#1C1C1A] hover:bg-[#F7F7F5]"
                }`}
              >
                <span>{item.label}</span>
                {item.id === "conflicts" && issueCount > 0 && (
                  <span
                    className={`rounded-[6px] border px-1.5 py-0 text-[12px] font-medium tabular-nums ${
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
        </nav>
      </aside>

      <main className="flex min-w-0 flex-1 flex-col overflow-hidden">{children}</main>
    </div>
  );
}
