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
import { SetupScreen } from "./components/SetupScreen";
import type {
  PrototypeDataset,
  RosterVersionSummary,
} from "./types/roster";

export function App() {
  const [dataset, setDataset] = useState<PrototypeDataset | null>(null);
  const [rosterVersions, setRosterVersions] = useState<RosterVersionSummary[]>([]);
  const [selectedRosterId, setSelectedRosterId] = useState<number | null>(null);
  const [selectedRevision, setSelectedRevision] = useState<number>(0);
  const [selectedStatus, setSelectedStatus] = useState<string>("draft");
  const [selectedVersionNum, setSelectedVersionNum] = useState<number>(1);
  const [selectedPublishedAt, setSelectedPublishedAt] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [activeScreen, setActiveScreen] = useState<ScreenId>("grid");
  const [masterDataChanged, setMasterDataChanged] = useState<boolean>(false);
  const [selectedDate, setSelectedDate] = useState<string | null>(null);
  const [focusDate, setFocusDate] = useState<string | null>(null);

  const loadWorkspace = async (
    preferredRosterId?: number | null,
    options?: { silent?: boolean },
  ) => {
    const silent = options?.silent ?? false;
    if (!silent) {
      setLoading(true);
    }
    setError(null);
    try {
      const [rosters, meta] = await Promise.all([
        rosterClient.listRosters(),
        rosterClient.fetchMeta(),
      ]);
      setRosterVersions(rosters);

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
      setSelectedRevision(detail.revision ?? violations.revision ?? targetVersion.revision ?? 0);
      setSelectedStatus(detail.status);
      setSelectedVersionNum(detail.version);
      setSelectedPublishedAt(detail.published_at ?? null);
      setDataset(buildDatasetFromLiveRoster(detail, violations, meta, null));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load roster data");
    } finally {
      if (!silent) {
        setLoading(false);
      }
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
  const activeRosterLabel = `${dataset.month} · v${selectedVersionNum}`;

  const handleJumpToDay = (isoDate: string) => {
    setFocusDate(isoDate);
    setSelectedDate(isoDate);
    setActiveScreen("grid");
  };

  const handleSelectRoster = (nextRosterId: number) => {
    setSelectedDate(null);
    void loadWorkspace(nextRosterId);
  };

  const handleJobResultComplete = async (newRosterId: number) => {
    setMasterDataChanged(false);
    await loadWorkspace(newRosterId, { silent: true });
  };

  const handleRefreshActive = async () => {
    await loadWorkspace(selectedRosterId, { silent: true });
  };

  const handleMasterDataUpdated = async () => {
    setMasterDataChanged(true);
    await loadWorkspace(selectedRosterId, { silent: true });
  };

  return (
    <AppShell
      activeScreen={activeScreen}
      onSelectScreen={setActiveScreen}
      gapCount={gapCount}
      breachCount={breachCount}
      activeRosterLabel={activeRosterLabel}
      activeRosterStatus={selectedStatus}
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
          selectedRevision={selectedRevision}
          selectedRosterStatus={selectedStatus}
          onSelectRoster={handleSelectRoster}
          onRefreshActiveRoster={handleRefreshActive}
        />
      )}
      {activeScreen === "conflicts" && (
        <ConflictCenterScreen
          dataset={dataset}
          rosterId={selectedRosterId}
          revision={selectedRevision}
          rosterStatus={selectedStatus}
          rosterVersion={selectedVersionNum}
          publishedAt={selectedPublishedAt}
          onJumpToDay={handleJumpToDay}
          onRosterUpdated={handleRefreshActive}
        />
      )}
      {activeScreen === "generate" && (
        <GenerateRosterScreen
          dataset={dataset}
          rosterVersion={selectedVersionNum}
          rosterStatus={selectedStatus}
          onOpenGrid={() => setActiveScreen("grid")}
          onOpenConflicts={() => setActiveScreen("conflicts")}
          onGenerationComplete={handleJobResultComplete}
        />
      )}
      {activeScreen === "repair" && (
        <RepairPreviewScreen
          dataset={dataset}
          rosterVersions={rosterVersions}
          selectedRosterId={selectedRosterId}
          onRepairComplete={handleJobResultComplete}
        />
      )}
      {activeScreen === "setup" && (
        <SetupScreen
          masterDataChanged={masterDataChanged}
          onMasterDataChanged={handleMasterDataUpdated}
          onNavigateGenerate={() => setActiveScreen("generate")}
        />
      )}
    </AppShell>
  );
}

export default App;
