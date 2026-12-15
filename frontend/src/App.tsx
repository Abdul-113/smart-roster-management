import { useEffect, useState } from "react";
import {
  buildDatasetFromLiveRoster,
  pickDefaultRosterVersion,
  rosterClient,
} from "./api/rosterClient";
import { AppShell, type ScreenId } from "./components/AppShell";
import { ConflictCenterScreen } from "./components/ConflictCenterScreen";
import { GenerateRosterScreen } from "./components/GenerateRosterScreen";
import { RepairPreviewScreen } from "./components/RepairPreviewScreen";
import { RosterGridScreen } from "./components/RosterGridScreen";
import type {
  PrototypeDataset,
  RepairExamplePayload,
  RosterVersionSummary,
} from "./types/roster";

interface RepairBaselineBundle {
  repair_example: RepairExamplePayload;
  master_data: PrototypeDataset["master_data"];
  month_start: string;
  month_end: string;
}

export function App() {
  const [dataset, setDataset] = useState<PrototypeDataset | null>(null);
  const [rosterVersions, setRosterVersions] = useState<RosterVersionSummary[]>([]);
  const [selectedRosterId, setSelectedRosterId] = useState<number | null>(null);
  const [repairBaseline, setRepairBaseline] = useState<RepairBaselineBundle | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [activeScreen, setActiveScreen] = useState<ScreenId>("grid");
  const [selectedDate, setSelectedDate] = useState<string | null>(null);
  const [focusDate, setFocusDate] = useState<string | null>(null);

  const loadWorkspace = async (preferredRosterId?: number | null) => {
    setLoading(true);
    setError(null);
    try {
      const [rosters, meta, baseline] = await Promise.all([
        rosterClient.listRosters(),
        rosterClient.fetchMeta(),
        rosterClient.loadRepairBaseline(),
      ]);
      setRosterVersions(rosters);
      if (baseline) {
        setRepairBaseline(baseline);
      }

      const targetVersion =
        (preferredRosterId != null
          ? rosters.find((r) => r.id === preferredRosterId)
          : null) ?? pickDefaultRosterVersion(rosters);

      if (!targetVersion) {
        throw new Error(
          "No persisted roster with an input snapshot was found in PostgreSQL.",
        );
      }

      const [detail, violations] = await Promise.all([
        rosterClient.fetchRosterDetail(targetVersion.id),
        rosterClient.fetchRosterViolations(targetVersion.id),
      ]);

      setSelectedRosterId(targetVersion.id);
      setDataset(
        buildDatasetFromLiveRoster(
          detail,
          violations,
          meta,
          baseline?.repair_example ?? null,
        ),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load roster data");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadWorkspace();
  }, []);

  if (loading) {
    return (
      <div className="flex h-screen w-screen items-center justify-center bg-[#F7F7F5] text-[#1C1C1A]">
        <div className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-4 py-3 text-[13px]">
          Loading roster data from Neon PostgreSQL…
        </div>
      </div>
    );
  }

  if (error || !dataset) {
    return (
      <div className="flex h-screen w-screen items-center justify-center bg-[#F7F7F5] p-4 text-[#1C1C1A]">
        <div className="flex max-w-[420px] flex-col gap-2 rounded-[6px] border border-[#FECDCA] bg-[#FEF3F2] p-4">
          <div className="text-[14px] font-medium text-[#B42318]">
            Unable to load live roster
          </div>
          <div className="text-[13px] text-[#1C1C1A]">{error ?? "Empty response returned."}</div>
          <div>
            <button
              type="button"
              onClick={() => void loadWorkspace(selectedRosterId)}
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

  const handleSelectRoster = (nextRosterId: number) => {
    setSelectedDate(null);
    void loadWorkspace(nextRosterId);
  };

  const handleGenerationComplete = async (newRosterId: number) => {
    await loadWorkspace(newRosterId);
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
          rosterVersions={rosterVersions}
          selectedRosterId={selectedRosterId}
          onSelectRoster={handleSelectRoster}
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
          onGenerationComplete={handleGenerationComplete}
        />
      )}
      {activeScreen === "repair" && (
        <RepairPreviewScreen dataset={dataset} repairBaseline={repairBaseline} />
      )}
    </AppShell>
  );
}

export default App;
