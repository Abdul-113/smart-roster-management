import { useEffect, useRef, useState } from "react";
import { ApiError, rosterClient } from "../api/rosterClient";
import type {
  GenerationJobResponse,
  GenerationJobStage,
  PrototypeDataset,
} from "../types/roster";
import { formatDisplayDate } from "../utils/dateUtils";
import {
  AlertBanner,
  BTN_PRIMARY_LG,
  BTN_SECONDARY,
  FORM_SELECT_CLASS,
  SectionDisclosure,
  StatusBadge,
} from "./ui";

const ACTIVE_JOB_STORAGE_KEY = "smart_roster_active_job_id";
const POLL_INTERVAL_MS = 2000;

interface GenerateRosterScreenProps {
  dataset: PrototypeDataset;
  rosterVersion?: number;
  rosterStatus?: string;
  onOpenGrid: () => void;
  onOpenConflicts: () => void;
  onGenerationComplete: (rosterId: number) => Promise<void>;
}

const STAGES: {
  id: Exclude<GenerationJobStage, "completed" | "failed">;
  order: number;
  title: string;
  detail: string;
}[] = [
  {
    id: "generate",
    order: 1,
    title: "1. Generate",
    detail: "Load active staff, process calendars, leave approvals, and carry-in days",
  },
  {
    id: "optimise",
    order: 2,
    title: "2. Optimise",
    detail: "Minimise coverage shortfall first, then optimise rest & cover preferences",
  },
  {
    id: "validate",
    order: 3,
    title: "3. Validate",
    detail: "Run independent rule verification and save a new draft roster version",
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
  rosterVersion = 1,
  rosterStatus = "draft",
  onOpenGrid,
  onOpenConflicts,
  onGenerationComplete,
}: GenerateRosterScreenProps) {
  const [selectedMonth, setSelectedMonth] = useState(dataset.month || "2027-01");
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [showDiagnostics, setShowDiagnostics] = useState(false);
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
        text: `${formatJobStatusLabel(job.status)} · ${job.stage}`,
        tone: "warning" as const,
      };
    }
    if (job && job.status === "FAILED") {
      return {
        text: "Failed · Job did not complete",
        tone: "danger" as const,
      };
    }
    switch (activeSolverStatus) {
      case "OPTIMAL":
      case "FEASIBLE":
        return {
          text: "Valid · Full coverage",
          tone: "accent" as const,
        };
      case "PARTIAL_WITH_GAPS":
        return {
          text: `Partial with gaps · ${dataset.primary_roster.coverage_gaps.length} gap${
            dataset.primary_roster.coverage_gaps.length === 1 ? "" : "s"
          }`,
          tone: "danger" as const,
        };
      case "INFEASIBLE":
        return {
          text: "Infeasible · No roster generated",
          tone: "danger" as const,
        };
      default:
        return {
          text: `${activeSolverStatus} · No usable roster`,
          tone: "warning" as const,
        };
    }
  })();

  const hasUsableOutcome =
    job === null
      ? dataset.primary_roster.has_usable_solution
      : job.status === "COMPLETED" && job.result_roster_id !== null;

  const hardCount = dataset.primary_roster.violation_counts_by_severity.HARD ?? 0;
  const breachCount = dataset.primary_roster.violation_counts_by_severity.BREACH ?? 0;
  const prefCount = dataset.primary_roster.violation_counts_by_severity.PREFERENCE ?? 0;
  const monthLabel =
    dataset.month === "2027-01" ? "January 2027" : dataset.month;

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* Page Header */}
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-[#E4E4E0] bg-[#FFFFFF] px-5 py-2.5">
        <div className="flex items-center gap-2.5">
          <h1 className="text-[20px] font-semibold tracking-tight text-[#1C1C1A]">
            Generate roster
          </h1>
          <StatusBadge tone="neutral">New draft version</StatusBadge>
        </div>
        <div className="text-[12px] text-[#5C5C57]">
          Existing published and draft rosters remain untouched
        </div>
      </header>

      <div className="flex-1 overflow-auto p-4">
        <div className="mx-auto flex max-w-[1060px] flex-col gap-3">
          {/* 1. Generation controls */}
          <section className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF]">
            <div className="border-b border-[#E4E4E0] bg-[#F7F7F5] px-4 py-2">
              <h2 className="text-[14px] font-semibold text-[#1C1C1A]">
                Generation controls
              </h2>
            </div>

            <div className="p-4">
              <div className="flex flex-wrap items-end justify-between gap-3">
                <div className="w-[240px]">
                  <label
                    htmlFor="target-month-select"
                    className="mb-1 block text-[12px] font-medium text-[#5C5C57]"
                  >
                    Target month
                  </label>
                  <select
                    id="target-month-select"
                    value={selectedMonth}
                    disabled={isJobActive || submitting}
                    onChange={(e) => setSelectedMonth(e.target.value)}
                    className={FORM_SELECT_CLASS}
                  >
                    <option value="2027-01">January 2027</option>
                  </select>
                </div>

                <button
                  type="button"
                  disabled={isJobActive || submitting}
                  onClick={() => void handleStartGeneration()}
                  className={BTN_PRIMARY_LG}
                >
                  {submitting
                    ? "Starting job…"
                    : isJobActive
                      ? `Running (${job?.stage})…`
                      : "Generate new draft"}
                </button>
              </div>

              {errorBanner && (
                <AlertBanner tone="danger" className="mt-3">
                  {errorBanner}
                </AlertBanner>
              )}

              {/* Collapsible Advanced settings (collapsed by default) */}
              <div className="mt-3">
                <SectionDisclosure
                  title="Advanced settings"
                  subtitle="1 CP-SAT worker · 10 s shared budget · Draft version output"
                  expanded={showAdvanced}
                  onToggle={() => setShowAdvanced((prev) => !prev)}
                >
                  <div className="grid grid-cols-1 gap-3 bg-[#F7F7F5] p-3 text-[12px] tabular-nums sm:grid-cols-3">
                    <div className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-3 py-2">
                      <div className="text-[#5C5C57]">Solver concurrency</div>
                      <div className="mt-0.5 font-medium text-[#1C1C1A]">
                        1 worker (locked)
                      </div>
                    </div>
                    <div className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-3 py-2">
                      <div className="text-[#5C5C57]">Total solve budget</div>
                      <div className="mt-0.5 font-medium text-[#1C1C1A]">
                        10 seconds across phases
                      </div>
                    </div>
                    <div className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-3 py-2">
                      <div className="text-[#5C5C57]">Versioning mode</div>
                      <div className="mt-0.5 font-medium text-[#1C1C1A]">
                        New draft version (never overwrites)
                      </div>
                    </div>
                  </div>
                </SectionDisclosure>
              </div>
            </div>
          </section>

          {/* 2. Generation progress */}
          <section className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF]">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E4E4E0] bg-[#F7F7F5] px-4 py-2">
              <h2 className="text-[14px] font-semibold text-[#1C1C1A]">
                Generation progress
              </h2>
              <div className="flex items-center gap-2 text-[12px] tabular-nums">
                <StatusBadge
                  tone={
                    isJobActive
                      ? "warning"
                      : job?.status === "FAILED"
                        ? "danger"
                        : "accent"
                  }
                >
                  {formatJobStatusLabel(job?.status ?? null)}
                </StatusBadge>
                {job && (
                  <span className="text-[#5C5C57]">
                    Elapsed {job.elapsed_seconds.toFixed(1)} s
                  </span>
                )}
              </div>
            </div>

            <div className="p-4">
              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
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
                  let stateTone: "neutral" | "accent" | "danger" | "warning" = "neutral";
                  if (isDone) {
                    stateLabel = "Done";
                    stateTone = "accent";
                  } else if (isActive) {
                    stateLabel = "Running";
                    stateTone = "warning";
                  } else if (isFailed) {
                    stateLabel = "Stopped";
                    stateTone = "danger";
                  }

                  return (
                    <div
                      key={st.id}
                      className={`rounded-[6px] border p-3 ${
                        isActive
                          ? "border-[#1F5C4D] bg-[#F3F8F6]"
                          : isDone
                            ? "border-[#E4E4E0] bg-[#FFFFFF]"
                            : "border-[#E4E4E0] bg-[#F7F7F5] opacity-75"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[13px] font-medium text-[#1C1C1A]">
                          {st.title}
                        </span>
                        <StatusBadge tone={stateTone}>{stateLabel}</StatusBadge>
                      </div>
                      <div className="mt-1.5 text-[12px] leading-[17px] text-[#5C5C57]">
                        {st.detail}
                      </div>
                    </div>
                  );
                })}
              </div>

              {isJobActive && (
                <div className="mt-3 text-[12px] text-[#5C5C57]">
                  Polling status every 2 seconds. You can safely refresh or navigate without
                  losing progress.
                </div>
              )}
            </div>
          </section>

          {/* 3. Latest roster result */}
          <section className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF]">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E4E4E0] bg-[#F7F7F5] px-4 py-2">
              <div className="flex flex-wrap items-center gap-2.5">
                <h2 className="text-[14px] font-semibold text-[#1C1C1A]">
                  Latest roster result
                </h2>
                <StatusBadge tone="neutral">
                  {monthLabel} · v{rosterVersion} ({rosterStatus})
                </StatusBadge>
                <StatusBadge tone={outcomeBadge.tone}>{outcomeBadge.text}</StatusBadge>
              </div>

              {!isJobActive && hasUsableOutcome && (
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={onOpenConflicts}
                    className={BTN_SECONDARY}
                  >
                    Review in Conflict center
                  </button>
                  <button
                    type="button"
                    onClick={onOpenGrid}
                    className={BTN_SECONDARY}
                  >
                    Open Roster grid
                  </button>
                </div>
              )}
            </div>

            {/* Key operational metrics row */}
            <div className="grid grid-cols-2 gap-3 border-b border-[#E4E4E0] px-4 py-3 text-[12px] tabular-nums sm:grid-cols-5">
              <div>
                <div className="text-[#5C5C57]">Version & month</div>
                <div className="mt-0.5 text-[13px] font-medium text-[#1C1C1A]">
                  {monthLabel} · v{rosterVersion}
                </div>
              </div>
              <div>
                <div className="text-[#5C5C57]">Outcome</div>
                <div className="mt-0.5 text-[13px] font-medium text-[#1C1C1A]">
                  {activeSolverStatus}
                </div>
              </div>
              <div>
                <div className="text-[#5C5C57]">Duration</div>
                <div className="mt-0.5 text-[13px] font-medium text-[#1C1C1A]">
                  {(job ? job.elapsed_seconds : dataset.primary_roster.elapsed_seconds).toFixed(2)} s
                </div>
              </div>
              <div>
                <div className="text-[#5C5C57]">Publish status</div>
                <div
                  className={`mt-0.5 text-[13px] font-medium ${
                    rosterStatus === "published"
                      ? "text-[#1F5C4D]"
                      : dataset.primary_roster.can_publish
                        ? "text-[#1F5C4D]"
                        : "text-[#B42318]"
                  }`}
                >
                  {isJobActive
                    ? "Pending"
                    : rosterStatus === "published"
                      ? "Published"
                      : dataset.primary_roster.can_publish
                        ? "Ready to publish"
                        : "Blocked"}
                </div>
              </div>
              <div>
                <div className="text-[#5C5C57]">Hard / Breaches</div>
                <div
                  className={`mt-0.5 text-[13px] font-medium ${
                    hardCount > 0
                      ? "text-[#B42318]"
                      : breachCount > 0
                        ? "text-[#9A5B13]"
                        : "text-[#1F5C4D]"
                  }`}
                >
                  {hardCount} hard · {breachCount} breach{breachCount === 1 ? "" : "es"}
                </div>
              </div>
            </div>

            {job &&
            (job.status === "FAILED" ||
              (job.status === "COMPLETED" && job.result_roster_id === null)) ? (
              <div className="p-4">
                <AlertBanner tone="danger">
                  <div className="font-medium">
                    {job.status === "FAILED"
                      ? "Generation job failed"
                      : `No roster saved (${job.solver_status ?? "UNKNOWN"})`}
                  </div>
                  <div className="mt-0.5 text-[#1C1C1A]">
                    {job.error_message ?? "No additional error detail recorded."}
                  </div>
                </AlertBanner>
              </div>
            ) : !isJobActive && hasUsableOutcome ? (
              <div className="flex flex-col gap-3 p-4">
                {dataset.primary_roster.coverage_gaps.length === 0 ? (
                  <AlertBanner tone="accent">
                    All required brand processes are covered with zero mandatory rule breaches.
                  </AlertBanner>
                ) : (
                  <div className="overflow-auto rounded-[6px] border border-[#FECDCA]">
                    <div className="border-b border-[#FECDCA] bg-[#FEF3F2] px-3 py-1.5 text-[12px] font-medium text-[#B42318] tabular-nums">
                      Coverage gaps ({dataset.primary_roster.coverage_gaps.length})
                    </div>
                    <table className="w-full border-collapse text-left text-[12px]">
                      <thead>
                        <tr className="border-b border-[#E4E4E0] bg-[#F7F7F5] text-[#5C5C57]">
                          <th className="px-3 py-1.5 font-medium">Date</th>
                          <th className="px-3 py-1.5 font-medium">Brand</th>
                          <th className="px-3 py-1.5 font-medium">Process</th>
                          <th className="px-3 py-1.5 text-right font-medium">Required</th>
                          <th className="px-3 py-1.5 text-right font-medium">Assigned</th>
                          <th className="px-3 py-1.5 font-medium">Reason</th>
                        </tr>
                      </thead>
                      <tbody>
                        {dataset.primary_roster.coverage_gaps.map((g) => (
                          <tr
                            key={`${g.process_id}-${g.on_date}`}
                            className="border-b border-[#E4E4E0] bg-[#FFFFFF] last:border-b-0"
                          >
                            <td className="px-3 py-1.5 font-medium tabular-nums text-[#1C1C1A]">
                              {formatDisplayDate(g.on_date)}
                            </td>
                            <td className="px-3 py-1.5 font-medium text-[#1C1C1A]">
                              {g.brand_name}
                            </td>
                            <td className="px-3 py-1.5 text-[#1C1C1A]">
                              {g.process_type}
                            </td>
                            <td className="px-3 py-1.5 text-right tabular-nums text-[#1C1C1A]">
                              {g.required}
                            </td>
                            <td className="px-3 py-1.5 text-right font-medium text-[#B42318] tabular-nums">
                              {g.actual}
                            </td>
                            <td className="px-3 py-1.5 text-[#5C5C57]">{g.reason}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}

                {/* Secondary validation diagnostics in collapsible section */}
                <SectionDisclosure
                  title="Validation diagnostics"
                  subtitle={`${hardCount} hard · ${breachCount} breaches · ${prefCount} unmet preferences · ${dataset.primary_roster.pending_checks.length} month-end pending`}
                  expanded={showDiagnostics}
                  onToggle={() => setShowDiagnostics((prev) => !prev)}
                >
                  <div className="grid grid-cols-2 gap-3 bg-[#F7F7F5] p-3 text-[12px] tabular-nums sm:grid-cols-4">
                    <div className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-3 py-2">
                      <div className="text-[#5C5C57]">Hard violations (H1–H4)</div>
                      <div className="mt-0.5 font-semibold text-[#1C1C1A]">{hardCount}</div>
                    </div>
                    <div className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-3 py-2">
                      <div className="text-[#5C5C57]">Mandatory breaches (C1–C4)</div>
                      <div className="mt-0.5 font-semibold text-[#1C1C1A]">{breachCount}</div>
                    </div>
                    <div className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-3 py-2">
                      <div className="text-[#5C5C57]">Unmet preferences (S1–S3)</div>
                      <div className="mt-0.5 font-semibold text-[#1C1C1A]">{prefCount}</div>
                    </div>
                    <div className="rounded-[6px] border border-[#E4E4E0] bg-[#FFFFFF] px-3 py-2">
                      <div className="text-[#5C5C57]">Deferred month-end C2 checks</div>
                      <div className="mt-0.5 font-semibold text-[#1C1C1A]">
                        {dataset.primary_roster.pending_checks.length}
                      </div>
                    </div>
                  </div>
                </SectionDisclosure>
              </div>
            ) : (
              <div className="p-4 text-[13px] text-[#5C5C57]">
                Waiting for generation job to finish…
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
