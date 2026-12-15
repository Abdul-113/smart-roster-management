import { useEffect, useState } from "react";
import { rosterClient } from "./api/rosterClient";
import { AppShell, type ScreenId } from "./components/AppShell";
import { ConflictCenterScreen } from "./components/ConflictCenterScreen";
import { GenerateRosterScreen } from "./components/GenerateRosterScreen";
import { RepairPreviewScreen } from "./components/RepairPreviewScreen";
import { RosterGridScreen } from "./components/RosterGridScreen";
import type { PrototypeDataset } from "./types/roster";

export function App() {
  const [dataset, setDataset] = useState<PrototypeDataset | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [activeScreen, setActiveScreen] = useState<ScreenId>("grid");
  const [selectedDate, setSelectedDate] = useState<string | null>(null);
  const [focusDate, setFocusDate] = useState<string | null>(null);

  const loadData = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await rosterClient.loadPrototypeDataset();
      setDataset(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load roster data");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadData();
  }, []);

  if (loading) {
    return (
      <div className="flex h-screen w-screen items-center justify-center bg-[#F7F7F5] text-[#1C1C1A]">
        <div className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-4 py-3 text-[13px]">
          Loading January 2027 roster data…
        </div>
      </div>
    );
  }

  if (error || !dataset) {
    return (
      <div className="flex h-screen w-screen items-center justify-center bg-[#F7F7F5] p-4 text-[#1C1C1A]">
        <div className="flex max-w-[420px] flex-col gap-2 rounded-[6px] border border-[#FECDCA] bg-[#FEF3F2] p-4">
          <div className="text-[14px] font-medium text-[#B42318]">
            Unable to load roster snapshot
          </div>
          <div className="text-[13px] text-[#1C1C1A]">{error ?? "Empty dataset returned."}</div>
          <div>
            <button
              type="button"
              onClick={() => void loadData()}
              className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-3 py-1.5 text-[13px] font-medium text-[#1C1C1A] hover:bg-[#F7F7F5]"
            >
              Retry
            </button>
          </div>
        </div>
      </div>
    );
  }

  const gapCount = dataset.primary_roster.coverage_gaps.length;
  const breachCount = dataset.primary_roster.violation_counts_by_severity.BREACH ?? 0;

  const handleJumpToDay = (isoDate: string) => {
    setFocusDate(isoDate);
    setSelectedDate(isoDate);
    setActiveScreen("grid");
  };

  return (
    <AppShell
      activeScreen={activeScreen}
      onSelectScreen={setActiveScreen}
      gapCount={gapCount}
      breachCount={breachCount}
    >
      {activeScreen === "grid" && (
        <RosterGridScreen
          dataset={dataset}
          selectedDate={selectedDate}
          onSelectDate={setSelectedDate}
          focusDate={focusDate}
          onNavigateConflicts={() => setActiveScreen("conflicts")}
        />
      )}
      {activeScreen === "conflicts" && (
        <ConflictCenterScreen dataset={dataset} onJumpToDay={handleJumpToDay} />
      )}
      {activeScreen === "generate" && (
        <GenerateRosterScreen
          dataset={dataset}
          onOpenGrid={() => setActiveScreen("grid")}
          onOpenConflicts={() => setActiveScreen("conflicts")}
        />
      )}
      {activeScreen === "repair" && <RepairPreviewScreen dataset={dataset} />}
    </AppShell>
  );
}

export default App;
