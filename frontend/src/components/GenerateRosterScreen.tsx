import { useEffect, useRef, useState } from "react";
import type {
  NonUsableScenarioPayload,
  PrototypeDataset,
  SolvedRosterPayload,
} from "../types/roster";
import { formatDisplayDate } from "../utils/dateUtils";

type ScenarioKey = "partial_with_gaps" | "valid" | "infeasible" | "timed_out";

interface GenerateRosterScreenProps {
  dataset: PrototypeDataset;
  onOpenGrid: () => void;
  onOpenConflicts: () => void;
}

const SCENARIO_META: Record<
  ScenarioKey,
  { label: string; description: string; defaultTimeLimit: string; defaultWorkers: string }
> = {
  partial_with_gaps: {
    label: "January 2027 · Standard dataset (with planted conflicts)",
    description:
      "34 employees, 25 brands, 2 unavoidable conflicts (leave overlap on Tue 19 Jan, 3 staff required on Fri 22 Jan).",
    defaultTimeLimit: "20",
    defaultWorkers: "4",
  },
  valid: {
    label: "January 2027 · Clean dataset (all backups available)",
    description:
      "All 25 brands covered within 100-unit daily capacity, full Mon–Sun weekly offs and 6-day consecutive limit.",
    defaultTimeLimit: "20",
    defaultWorkers: "4",
  },
  infeasible: {
    label: "January 2027 · Manual lock vs approved leave (H1/H4 conflict)",
    description:
      "Manual lock forces Chirag Patel to work on 13 Jan during approved leave; H1 and H4 are never relaxed.",
    defaultTimeLimit: "5",
    defaultWorkers: "1",
  },
  timed_out: {
    label: "January 2027 · Zero-second solver timeout",
    description:
      "0.0 s time limit stops CP-SAT before finding an incumbent solution (UNKNOWN).",
    defaultTimeLimit: "0",
    defaultWorkers: "1",
  },
};

const STAGES = [
  { id: 1, title: "1. Generate", detail: "Build demand map, eligibility, and CP-SAT variables" },
  { id: 2, title: "2. Optimise", detail: "Phase 1 shortfall minimisation, then Phase 2 preferences" },
  { id: 3, title: "3. Validate", detail: "Independent M2 rule and publish-gate verification" },
] as const;

export function GenerateRosterScreen({
  dataset,
  onOpenGrid,
  onOpenConflicts,
}: GenerateRosterScreenProps) {
  const [selectedMonth, setSelectedMonth] = useState("2027-01");
  const [scenario, setScenario] = useState<ScenarioKey>("partial_with_gaps");
  const [timeLimit, setTimeLimit] = useState("20");
  const [workers, setWorkers] = useState("4");
  const [optimizePrefs, setOptimizePrefs] = useState(true);

  const [running, setRunning] = useState(false);
  const [stageStep, setStageStep] = useState<number>(4); // Start showing ready simulated outcome
  const [completedScenario, setCompletedScenario] = useState<ScenarioKey>("partial_with_gaps");

  const timersRef = useRef<number[]>([]);

  useEffect(() => {
    return () => {
      for (const t of timersRef.current) {
        window.clearTimeout(t);
      }
    };
  }, []);

  const handleScenarioChange = (next: ScenarioKey) => {
    setScenario(next);
    setTimeLimit(SCENARIO_META[next].defaultTimeLimit);
    setWorkers(SCENARIO_META[next].defaultWorkers);
  };

  const runSimulation = () => {
    for (const t of timersRef.current) {
      window.clearTimeout(t);
    }
    timersRef.current = [];
    setRunning(true);
    setStageStep(1);

    const t1 = window.setTimeout(() => setStageStep(2), 320);
    const t2 = window.setTimeout(() => setStageStep(3), 680);
    const t3 = window.setTimeout(() => {
      setStageStep(4);
      setCompletedScenario(scenario);
      setRunning(false);
    }, 1020);
    timersRef.current = [t1, t2, t3];
  };

  const activeResult: SolvedRosterPayload | NonUsableScenarioPayload =
    dataset.simulation_scenarios[completedScenario];

  const isSolvedPayload = (
    item: SolvedRosterPayload | NonUsableScenarioPayload,
  ): item is SolvedRosterPayload => "days" in item;

  const outcomeBadge = (() => {
    switch (activeResult.solver_status) {
      case "OPTIMAL":
      case "FEASIBLE":
        return {
          text: `Valid · ${activeResult.solver_status}`,
          cls: "border-[#1F5C4D] bg-[#FFFFFF] text-[#1F5C4D]",
        };
      case "PARTIAL_WITH_GAPS":
        return {
          text: `Partial with gaps · ${activeResult.total_shortfall} shortfall`,
          cls: "border-[#FECDCA] bg-[#FEF3F2] text-[#B42318]",
        };
      case "INFEASIBLE":
        return {
          text: "Infeasible · No roster generated",
          cls: "border-[#FECDCA] bg-[#FEF3F2] text-[#B42318]",
        };
      default:
        return {
          text: "Timed out · No incumbent solution",
          cls: "border-[#F5D08A] bg-[#FEF8EC] text-[#9A5B13]",
        };
    }
  })();

  const solvedData = isSolvedPayload(activeResult) ? activeResult : null;

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E4E4E0] bg-[#FFFFFF] px-4 py-2.5">
        <div className="flex items-center gap-3">
          <h1 className="text-[20px] font-semibold tracking-tight text-[#1C1C1A]">
            Generate roster
          </h1>
          <span className="rounded-[6px] border border-[#E4E4E0] bg-[#F7F7F5] px-2 py-0.5 text-[12px] font-medium text-[#5C5C57]">
            Simulation · Precomputed M3 CP-SAT outputs
          </span>
        </div>
        <div className="text-[12px] text-[#5C5C57] tabular-nums">
          Snapshot month: January 2027
        </div>
      </header>

      <div className="flex-1 overflow-auto p-3">
        <div className="mx-auto flex max-w-[1120px] flex-col gap-3">
          {/* Configuration bar */}
          <section className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] p-3">
            <div className="mb-2 text-[13px] font-medium text-[#1C1C1A]">
              Simulation parameters
            </div>
            <div className="grid grid-cols-12 gap-2">
              <div className="col-span-2">
                <label className="mb-1 block text-[12px] text-[#5C5C57]">Month</label>
                <select
                  value={selectedMonth}
                  onChange={(e) => setSelectedMonth(e.target.value)}
                  className="w-full rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2 py-1.5 text-[13px] text-[#1C1C1A]"
                >
                  <option value="2027-01">January 2027</option>
                </select>
              </div>

              <div className="col-span-5">
                <label className="mb-1 block text-[12px] text-[#5C5C57]">
                  Outcome scenario (simulation)
                </label>
                <select
                  value={scenario}
                  onChange={(e) => handleScenarioChange(e.target.value as ScenarioKey)}
                  className="w-full rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2 py-1.5 text-[13px] text-[#1C1C1A]"
                >
                  {(Object.keys(SCENARIO_META) as ScenarioKey[]).map((key) => (
                    <option key={key} value={key}>
                      {SCENARIO_META[key].label}
                    </option>
                  ))}
                </select>
              </div>

              <div className="col-span-1">
                <label className="mb-1 block text-[12px] text-[#5C5C57]">Limit (s)</label>
                <select
                  value={timeLimit}
                  onChange={(e) => setTimeLimit(e.target.value)}
                  className="w-full rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2 py-1.5 text-[13px] text-[#1C1C1A] tabular-nums"
                >
                  <option value="0">0</option>
                  <option value="5">5</option>
                  <option value="15">15</option>
                  <option value="20">20</option>
                </select>
              </div>

              <div className="col-span-1">
                <label className="mb-1 block text-[12px] text-[#5C5C57]">Workers</label>
                <select
                  value={workers}
                  onChange={(e) => setWorkers(e.target.value)}
                  className="w-full rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2 py-1.5 text-[13px] text-[#1C1C1A] tabular-nums"
                >
                  <option value="1">1</option>
                  <option value="4">4</option>
                </select>
              </div>

              <div className="col-span-3 flex items-end justify-between gap-2">
                <label className="flex items-center gap-1.5 py-1.5 text-[12px] text-[#1C1C1A]">
                  <input
                    type="checkbox"
                    checked={optimizePrefs}
                    onChange={(e) => setOptimizePrefs(e.target.checked)}
                    className="accent-[#1F5C4D]"
                  />
                  Optimise S1–S3
                </label>
                <button
                  type="button"
                  disabled={running}
                  onClick={runSimulation}
                  className="rounded-[6px] border border-[#1F5C4D] bg-[#1F5C4D] px-3 py-1.5 text-[13px] font-medium text-[#FFFFFF] hover:bg-[#194A3E] disabled:opacity-50"
                >
                  {running ? "Running…" : "Run simulation"}
                </button>
              </div>
            </div>
            <div className="mt-2 text-[12px] text-[#5C5C57]">
              {SCENARIO_META[scenario].description}
            </div>
          </section>

          {/* Stages pipeline */}
          <section className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] p-3">
            <div className="grid grid-cols-3 gap-2">
              {STAGES.map((st) => {
                const isDone = stageStep > st.id;
                const isActive = stageStep === st.id && running;
                return (
                  <div
                    key={st.id}
                    className={`rounded-[6px] border p-2.5 ${
                      isActive
                        ? "border-[#1F5C4D] bg-[#F7F7F5]"
                        : isDone
                          ? "border-[#E4E4E0] bg-[#FFFFFF]"
                          : "border-[#E4E4E0] bg-[#F7F7F5] opacity-60"
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="text-[13px] font-medium text-[#1C1C1A]">
                        {st.title}
                      </span>
                      <span
                        className={`text-[12px] font-medium ${
                          isDone
                            ? "text-[#1F5C4D]"
                            : isActive
                              ? "text-[#1F5C4D]"
                              : "text-[#5C5C57]"
                        }`}
                      >
                        {isDone ? "Done" : isActive ? "Running" : "Pending"}
                      </span>
                    </div>
                    <div className="mt-1 text-[12px] text-[#5C5C57]">{st.detail}</div>
                  </div>
                );
              })}
            </div>
          </section>

          {/* Outcome panel */}
          {!running && (
            <section className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF]">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E4E4E0] px-3 py-2.5">
                <div className="flex items-center gap-2">
                  <span className="text-[14px] font-semibold text-[#1C1C1A]">
                    Simulation outcome
                  </span>
                  <span
                    className={`rounded-[6px] border px-2 py-0.5 text-[12px] font-medium tabular-nums ${outcomeBadge.cls}`}
                  >
                    {outcomeBadge.text}
                  </span>
                </div>

                <div className="flex items-center gap-2">
                  {completedScenario === "partial_with_gaps" && (
                    <>
                      <button
                        type="button"
                        onClick={onOpenConflicts}
                        className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2.5 py-1 text-[12px] font-medium text-[#B42318] hover:bg-[#FEF3F2]"
                      >
                        View in Conflict center
                      </button>
                      <button
                        type="button"
                        onClick={onOpenGrid}
                        className="rounded-[6px] border border-[#E4E4E0] bg-[#F7F7F5] px-2.5 py-1 text-[12px] font-medium text-[#1F5C4D] hover:bg-[#FFFFFF]"
                      >
                        Open Roster grid
                      </button>
                    </>
                  )}
                </div>
              </div>

              <div className="grid grid-cols-5 gap-2 border-b border-[#E4E4E0] bg-[#F7F7F5] px-3 py-2 text-[12px] tabular-nums">
                <div>
                  <div className="text-[#5C5C57]">CP-SAT status</div>
                  <div className="font-medium text-[#1C1C1A]">{activeResult.cp_sat_status}</div>
                </div>
                <div>
                  <div className="text-[#5C5C57]">Roster outcome</div>
                  <div className="font-medium text-[#1C1C1A]">{activeResult.solver_status}</div>
                </div>
                <div>
                  <div className="text-[#5C5C57]">Elapsed time</div>
                  <div className="font-medium text-[#1C1C1A]">
                    {activeResult.elapsed_seconds.toFixed(3)} s
                  </div>
                </div>
                <div>
                  <div className="text-[#5C5C57]">Total shortfall</div>
                  <div
                    className={`font-medium ${
                      activeResult.total_shortfall > 0 ? "text-[#B42318]" : "text-[#1C1C1A]"
                    }`}
                  >
                    {activeResult.total_shortfall}
                  </div>
                </div>
                <div>
                  <div className="text-[#5C5C57]">Publish gate</div>
                  <div
                    className={`font-medium ${
                      activeResult.can_publish ? "text-[#1F5C4D]" : "text-[#B42318]"
                    }`}
                  >
                    {activeResult.can_publish ? "Allowed (0 breaches)" : "Blocked"}
                  </div>
                </div>
              </div>

              {!solvedData ? (
                <div className="p-4 text-[13px] text-[#1C1C1A]">
                  <div className="font-medium text-[#B42318]">
                    No roster was produced ({activeResult.solver_status})
                  </div>
                  <div className="mt-1 text-[#5C5C57]">
                    {(activeResult as NonUsableScenarioPayload).reason}
                  </div>
                </div>
              ) : (
                <div className="p-3">
                  <div className="mb-2 text-[12px] font-medium text-[#5C5C57]">
                    Independent M2 validation summary
                  </div>
                  <div className="mb-3 flex flex-wrap gap-2 text-[12px] tabular-nums">
                    <span className="rounded-[4px] border border-[#E4E4E0] bg-[#F7F7F5] px-2 py-1 text-[#1C1C1A]">
                      Hard: {solvedData.violation_counts_by_severity.HARD ?? 0}
                    </span>
                    <span className="rounded-[4px] border border-[#E4E4E0] bg-[#F7F7F5] px-2 py-1 text-[#1C1C1A]">
                      Breach: {solvedData.violation_counts_by_severity.BREACH ?? 0}
                    </span>
                    <span className="rounded-[4px] border border-[#E4E4E0] bg-[#F7F7F5] px-2 py-1 text-[#1C1C1A]">
                      Preferences unmet: {solvedData.violation_counts_by_severity.PREFERENCE ?? 0}
                    </span>
                    <span className="rounded-[4px] border border-[#E4E4E0] bg-[#F7F7F5] px-2 py-1 text-[#1C1C1A]">
                      Pending month-end checks: {solvedData.pending_checks.length}
                    </span>
                  </div>

                  {solvedData.coverage_gaps.length === 0 ? (
                    <div className="rounded-[6px] border border-[#E4E4E0] bg-[#F7F7F5] px-3 py-2 text-[13px] text-[#1F5C4D]">
                      All required brand processes are covered with zero mandatory rule breaches.
                    </div>
                  ) : (
                    <div className="overflow-auto rounded-[6px] border border-[#E4E4E0]">
                      <table className="w-full border-collapse text-left">
                        <thead>
                          <tr className="border-b border-[#E4E4E0] bg-[#F7F7F5] text-[12px] font-medium text-[#5C5C57]">
                            <th className="px-3 py-1.5">Date</th>
                            <th className="px-3 py-1.5">Brand</th>
                            <th className="px-3 py-1.5">Process</th>
                            <th className="px-3 py-1.5">Required</th>
                            <th className="px-3 py-1.5">Assigned</th>
                            <th className="px-3 py-1.5">Reason</th>
                          </tr>
                        </thead>
                        <tbody>
                          {solvedData.coverage_gaps.map((g) => (
                            <tr
                              key={`${g.process_id}-${g.on_date}`}
                              className="border-b border-[#E4E4E0] text-[12px] last:border-b-0"
                            >
                              <td className="px-3 py-1.5 font-medium tabular-nums">
                                {formatDisplayDate(g.on_date)}
                              </td>
                              <td className="px-3 py-1.5">{g.brand_name}</td>
                              <td className="px-3 py-1.5">{g.process_type}</td>
                              <td className="px-3 py-1.5 tabular-nums">{g.required}</td>
                              <td className="px-3 py-1.5 font-medium text-[#B42318] tabular-nums">
                                {g.actual}
                              </td>
                              <td className="px-3 py-1.5 text-[#5C5C57]">{g.reason}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )}
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
