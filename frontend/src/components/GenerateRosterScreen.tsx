import { useEffect, useRef, useState } from "react";
import { ApiError, rosterClient } from "../api/rosterClient";
import type {
  GenerationJobResponse,
  GenerationJobStage,
  PrototypeDataset,
} from "../types/roster";
import { formatDisplayDate } from "../utils/dateUtils";

const ACTIVE_JOB_STORAGE_KEY = "smart_roster_active_job_id";
const POLL_INTERVAL_MS = 2000;

interface GenerateRosterScreenProps {
  dataset: PrototypeDataset;
  onOpenGrid: () => void;
  onOpenConflicts: () => void;
  onGenerationComplete: (rosterId: number) => Promise<void>;
}

const STAGES: { id: Exclude<GenerationJobStage, "completed" | "failed">; order: number; title: string; detail: string }[] = [
  {
    id: "generate",
    order: 1,
    title: "1. Generate",
    detail: "Load database master data, demand map, eligibility, and prior days",
  },
  {
    id: "optimise",
    order: 2,
    title: "2. Optimise",
    detail: "Phase 1 shortfall minimisation and Phase 2 S1–S3 preferences (1 worker, shared budget)",
  },
  {
    id: "validate",
    order: 3,
    title: "3. Validate",
    detail: "Independent M2 verification and persistent draft version creation",
  },
];

function stageOrder(stage: GenerationJobStage): number {
  switch (stage) {
    case "generate":
      return 1;
    case "optimise":
      return 2;
    case "validate":
      return 3;
    case "completed":
      return 4;
    case "failed":
      return 0;
  }
}

export function GenerateRosterScreen({
  dataset,
  onOpenGrid,
  onOpenConflicts,
  onGenerationComplete,
}: GenerateRosterScreenProps) {
  const [selectedMonth, setSelectedMonth] = useState(dataset.month || "2027-01");
  const [job, setJob] = useState<GenerationJobResponse | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const completedRosterNotifiedRef = useRef<number | null>(null);

  const isJobActive = job !== null && (job.status === "PENDING" || job.status === "RUNNING");

  const handleTerminalJob = async (latest: GenerationJobResponse) => {
    window.localStorage.removeItem(ACTIVE_JOB_STORAGE_KEY);
    if (
      latest.status === "COMPLETED" &&
      latest.result_roster_id !== null &&
      completedRosterNotifiedRef.current !== latest.id
    ) {
      completedRosterNotifiedRef.current = latest.id;
      await onGenerationComplete(latest.result_roster_id);
    }
  };

  useEffect(() => {
    const savedId = window.localStorage.getItem(ACTIVE_JOB_STORAGE_KEY);
    if (!savedId) return;
    const numericId = Number(savedId);
    if (Number.isNaN(numericId) || numericId <= 0) {
      window.localStorage.removeItem(ACTIVE_JOB_STORAGE_KEY);
      return;
    }

    let cancelled = false;
    void (async () => {
      try {
        const fetched = await rosterClient.fetchGenerationJob(numericId);
        if (cancelled) return;
        setJob(fetched);
        if (fetched.status === "COMPLETED" || fetched.status === "FAILED") {
          await handleTerminalJob(fetched);
        }
      } catch {
        if (!cancelled) {
          window.localStorage.removeItem(ACTIVE_JOB_STORAGE_KEY);
        }
      }
    })();

    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!job || (job.status !== "PENDING" && job.status !== "RUNNING")) {
      return;
    }

    const timer = window.setInterval(() => {
      void (async () => {
        try {
          const updated = await rosterClient.fetchGenerationJob(job.id);
          setJob(updated);
          if (updated.status === "COMPLETED" || updated.status === "FAILED") {
            await handleTerminalJob(updated);
          }
        } catch (err) {
          setErrorBanner(
            err instanceof Error ? err.message : "Failed to poll job status.",
          );
        }
      })();
    }, POLL_INTERVAL_MS);

    return () => {
      window.clearInterval(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job?.id, job?.status]);

  const handleStartGeneration = async () => {
    setSubmitting(true);
    setErrorBanner(null);
    completedRosterNotifiedRef.current = null;
    try {
      const created = await rosterClient.startRosterGeneration(selectedMonth);
      window.localStorage.setItem(ACTIVE_JOB_STORAGE_KEY, String(created.id));
      setJob(created);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setErrorBanner(
          "Another roster generation job is already active. Wait for it to finish before starting a new draft.",
        );
      } else {
        setErrorBanner(
          err instanceof Error ? err.message : "Unable to start roster generation.",
        );
      }
    } finally {
      setSubmitting(false);
    }
  };

  const activeOrder = job ? stageOrder(job.stage) : 4;
  const activeSolverStatus = job?.solver_status ?? dataset.primary_roster.solver_status;

  const formatJobStatusLabel = (rawStatus: GenerationJobResponse["status"] | null): string => {
    if (rawStatus === null) return "Completed";
    switch (rawStatus) {
      case "PENDING":
        return "Pending";
      case "RUNNING":
        return "Running";
      case "COMPLETED":
        return "Completed";
      case "FAILED":
        return "Failed";
    }
  };

  const outcomeBadge = (() => {
    if (job && (job.status === "PENDING" || job.status === "RUNNING")) {
      return {
        text: `${job.status} · Stage: ${job.stage}`,
        cls: "border-[#F5D08A] bg-[#FEF8EC] text-[#9A5B13]",
      };
    }
    if (job && job.status === "FAILED") {
      return {
        text: "Failed · Job did not complete",
        cls: "border-[#FECDCA] bg-[#FEF3F2] text-[#B42318]",
      };
    }
    switch (activeSolverStatus) {
      case "OPTIMAL":
      case "FEASIBLE":
        return {
          text: `Valid · ${activeSolverStatus}`,
          cls: "border-[#1F5C4D] bg-[#FFFFFF] text-[#1F5C4D]",
        };
      case "PARTIAL_WITH_GAPS":
        return {
          text: `Partial with gaps · ${dataset.primary_roster.total_shortfall} shortfall`,
          cls: "border-[#FECDCA] bg-[#FEF3F2] text-[#B42318]",
        };
      case "INFEASIBLE":
        return {
          text: "Infeasible · No roster generated",
          cls: "border-[#FECDCA] bg-[#FEF3F2] text-[#B42318]",
        };
      default:
        return {
          text: `${activeSolverStatus} · No usable roster`,
          cls: "border-[#F5D08A] bg-[#FEF8EC] text-[#9A5B13]",
        };
    }
  })();

  const hasUsableOutcome =
    job === null
      ? dataset.primary_roster.has_usable_solution
      : job.status === "COMPLETED" && job.result_roster_id !== null;

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E4E4E0] bg-[#FFFFFF] px-4 py-2.5">
        <div className="flex items-center gap-3">
          <h1 className="text-[20px] font-semibold tracking-tight text-[#1C1C1A]">
            Generate roster
          </h1>
          <span className="rounded-[6px] border border-[#1F5C4D] bg-[#FFFFFF] px-2 py-0.5 text-[12px] font-medium text-[#1F5C4D]">
            Live solver · Persistent draft versions
          </span>
        </div>
        <div className="text-[12px] text-[#5C5C57] tabular-nums">
          Active database: Neon PostgreSQL
        </div>
      </header>

      <div className="flex-1 overflow-auto p-3">
        <div className="mx-auto flex max-w-[1120px] flex-col gap-3">
          {/* Generation controls */}
          <section className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] p-3">
            <div className="mb-2 text-[13px] font-medium text-[#1C1C1A]">
              Generation parameters
            </div>
            <div className="grid grid-cols-12 items-end gap-2">
              <div className="col-span-3">
                <label className="mb-1 block text-[12px] text-[#5C5C57]">Target month</label>
                <select
                  value={selectedMonth}
                  disabled={isJobActive || submitting}
                  onChange={(e) => setSelectedMonth(e.target.value)}
                  className="w-full rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-2 py-1.5 text-[13px] text-[#1C1C1A]"
                >
                  <option value="2027-01">January 2027</option>
                </select>
              </div>

              <div className="col-span-6 grid grid-cols-3 gap-2 text-[12px] tabular-nums">
                <div className="rounded-[6px] border border-[#E4E4E0] bg-[#F7F7F5] px-2.5 py-1.5">
                  <div className="text-[#5C5C57]">CP-SAT workers</div>
                  <div className="font-medium text-[#1C1C1A]">1 (locked)</div>
                </div>
                <div className="rounded-[6px] border border-[#E4E4E0] bg-[#F7F7F5] px-2.5 py-1.5">
                  <div className="text-[#5C5C57]">Shared budget</div>
                  <div className="font-medium text-[#1C1C1A]">10 s total</div>
                </div>
                <div className="rounded-[6px] border border-[#E4E4E0] bg-[#F7F7F5] px-2.5 py-1.5">
                  <div className="text-[#5C5C57]">Output mode</div>
                  <div className="font-medium text-[#1C1C1A]">New draft version</div>
                </div>
              </div>

              <div className="col-span-3 flex justify-end">
                <button
                  type="button"
                  disabled={isJobActive || submitting}
                  onClick={() => void handleStartGeneration()}
                  className="rounded-[6px] border border-[#1F5C4D] bg-[#1F5C4D] px-3 py-1.5 text-[13px] font-medium text-[#FFFFFF] hover:bg-[#194A3E] disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {submitting
                    ? "Starting job…"
                    : isJobActive
                      ? `Running (${job?.stage})…`
                      : "Generate new draft"}
                </button>
              </div>
            </div>

            {errorBanner && (
              <div className="mt-2 rounded-[6px] border border-[#FECDCA] bg-[#FEF3F2] px-3 py-2 text-[12px] text-[#B42318]">
                {errorBanner}
              </div>
            )}
          </section>

          {/* Stages pipeline */}
          <section className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] p-3">
            <div className="grid grid-cols-3 gap-2">
              {STAGES.map((st) => {
                const isFailed = job?.status === "FAILED";
                const isDone =
                  job === null
                    ? true
                    : job.status === "COMPLETED" ||
                      (!isFailed && activeOrder > st.order);
                const isActive =
                  job !== null &&
                  (job.status === "PENDING" || job.status === "RUNNING") &&
                  job.stage === st.id;

                let stateLabel = "Pending";
                let stateColor = "text-[#5C5C57]";
                if (isDone) {
                  stateLabel = "Done";
                  stateColor = "text-[#1F5C4D]";
                } else if (isActive) {
                  stateLabel = "Running";
                  stateColor = "text-[#1F5C4D]";
                } else if (isFailed) {
                  stateLabel = "Stopped";
                  stateColor = "text-[#B42318]";
                }

                return (
                  <div
                    key={st.id}
                    className={`rounded-[6px] border p-2.5 ${
                      isActive
                        ? "border-[#1F5C4D] bg-[#F7F7F5]"
                        : isDone
                          ? "border-[#E4E4E0] bg-[#FFFFFF]"
                          : "border-[#E4E4E0] bg-[#F7F7F5] opacity-70"
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="text-[13px] font-medium text-[#1C1C1A]">
                        {st.title}
                      </span>
                      <span className={`text-[12px] font-medium ${stateColor}`}>
                        {stateLabel}
                      </span>
                    </div>
                    <div className="mt-1 text-[12px] text-[#5C5C57]">{st.detail}</div>
                  </div>
                );
              })}
            </div>
          </section>

          {/* Outcome panel */}
          <section className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF]">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E4E4E0] px-3 py-2.5">
              <div className="flex items-center gap-2">
                <span className="text-[14px] font-semibold text-[#1C1C1A]">
                  {job ? `Job #${job.id} outcome` : "Latest loaded roster outcome"}
                </span>
                <span
                  className={`rounded-[6px] border px-2 py-0.5 text-[12px] font-medium tabular-nums ${outcomeBadge.cls}`}
                >
                  {outcomeBadge.text}
                </span>
              </div>

              {!isJobActive && hasUsableOutcome && (
                <div className="flex items-center gap-2">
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
                </div>
              )}
            </div>

            <div className="grid grid-cols-5 gap-2 border-b border-[#E4E4E0] bg-[#F7F7F5] px-3 py-2 text-[12px] tabular-nums">
              <div>
                <div className="text-[#5C5C57]">Job status</div>
                <div className="font-medium text-[#1C1C1A]">
                  {formatJobStatusLabel(job?.status ?? null)}
                </div>
              </div>
              <div>
                <div className="text-[#5C5C57]">Roster outcome</div>
                <div className="font-medium text-[#1C1C1A]">
                  {job?.solver_status ?? dataset.primary_roster.solver_status}
                </div>
              </div>
              <div>
                <div className="text-[#5C5C57]">Elapsed time</div>
                <div className="font-medium text-[#1C1C1A]">
                  {(job ? job.elapsed_seconds : dataset.primary_roster.elapsed_seconds).toFixed(3)} s
                </div>
              </div>
              <div>
                <div className="text-[#5C5C57]">Result roster ID</div>
                <div className="font-medium text-[#1C1C1A]">
                  {job ? (job.result_roster_id ?? "—") : "Active version"}
                </div>
              </div>
              <div>
                <div className="text-[#5C5C57]">Publish gate</div>
                <div
                  className={`font-medium ${
                    dataset.primary_roster.can_publish ? "text-[#1F5C4D]" : "text-[#B42318]"
                  }`}
                >
                  {isJobActive
                    ? "Running"
                    : dataset.primary_roster.can_publish
                      ? "Allowed (0 breaches)"
                      : "Blocked"}
                </div>
              </div>
            </div>

            {job && (job.status === "FAILED" || (job.status === "COMPLETED" && job.result_roster_id === null)) ? (
              <div className="p-4 text-[13px] text-[#1C1C1A]">
                <div className="font-medium text-[#B42318]">
                  {job.status === "FAILED"
                    ? "Generation job failed"
                    : `No roster saved (${job.solver_status ?? "UNKNOWN"})`}
                </div>
                <div className="mt-1 text-[#5C5C57]">
                  {job.error_message ?? "No additional error detail recorded."}
                </div>
              </div>
            ) : !isJobActive && hasUsableOutcome ? (
              <div className="p-3">
                <div className="mb-2 text-[12px] font-medium text-[#5C5C57]">
                  Independent M2 validation summary
                </div>
                <div className="mb-3 flex flex-wrap gap-2 text-[12px] tabular-nums">
                  <span className="rounded-[4px] border border-[#E4E4E0] bg-[#F7F7F5] px-2 py-1 text-[#1C1C1A]">
                    Hard: {dataset.primary_roster.violation_counts_by_severity.HARD ?? 0}
                  </span>
                  <span className="rounded-[4px] border border-[#E4E4E0] bg-[#F7F7F5] px-2 py-1 text-[#1C1C1A]">
                    Breach: {dataset.primary_roster.violation_counts_by_severity.BREACH ?? 0}
                  </span>
                  <span className="rounded-[4px] border border-[#E4E4E0] bg-[#F7F7F5] px-2 py-1 text-[#1C1C1A]">
                    Preferences unmet:{" "}
                    {dataset.primary_roster.violation_counts_by_severity.PREFERENCE ?? 0}
                  </span>
                  <span className="rounded-[4px] border border-[#E4E4E0] bg-[#F7F7F5] px-2 py-1 text-[#1C1C1A]">
                    Pending month-end checks: {dataset.primary_roster.pending_checks.length}
                  </span>
                </div>

                {dataset.primary_roster.coverage_gaps.length === 0 ? (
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
                        {dataset.primary_roster.coverage_gaps.map((g) => (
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
            ) : (
              <div className="p-4 text-[13px] text-[#5C5C57]">
                Polling job progress every 2 seconds. You can safely refresh without losing this job.
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
