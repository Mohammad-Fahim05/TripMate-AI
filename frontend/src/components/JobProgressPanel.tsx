import { CheckCircle2, ChevronDown, Clock, ShieldCheck } from "lucide-react";
import { useState } from "react";
import type { PlanningJobResponse } from "../types/trip";
import { formatUserFriendlyError } from "../utils/errors";

const HUMAN_STEP_LABELS: Record<string, string> = {
  queued: "Preparing your trip request...",
  transport_and_hotel: "Finding best routes...",
  transport_agent: "Finding best routes...",
  hotel_agent: "Selecting stays...",
  food: "Finding restaurants that fit your diet...",
  food_agent: "Finding restaurants that fit your diet...",
  itinerary_agent: "Building daily itinerary...",
  final_response_agent: "Finalizing cost estimate...",
  completed: "Your trip plan is ready",
  failed: "Could not complete trip plan",
  recovered_on_startup: "Previous session interrupted",
};

const MILESTONE_STEPS = [
  { key: "routes", label: "Finding best routes...", threshold: 25 },
  { key: "stays", label: "Selecting stays...", threshold: 50 },
  { key: "itinerary", label: "Building daily itinerary...", threshold: 75 },
  { key: "estimate", label: "Finalizing cost estimate...", threshold: 100 },
] as const;

function getHumanStepText(job: PlanningJobResponse): string {
  if (job.status === "completed") {
    return "Finalizing cost estimate... Complete";
  }
  const key = (job.current_step ?? "queued").toLowerCase();
  return HUMAN_STEP_LABELS[key] ?? "Preparing your trip...";
}

function getHeaderBadgeText(status: string): string {
  if (status === "completed") {
    return "Trip Plan Ready";
  }
  if (status === "failed") {
    return "Needs Attention";
  }
  return "Planning Your Trip";
}

interface JobProgressPanelProps {
  job?: PlanningJobResponse;
  error?: Error | null;
  onRetry?: () => void;
}

export function JobProgressPanel({ job, error = null, onRetry }: JobProgressPanelProps) {
  const [detailsOpen, setDetailsOpen] = useState(false);

  if (!job && error) {
    const friendly = formatUserFriendlyError(error);
    return (
      <section
        aria-label="Trip Planning Error"
        role="alert"
        className="no-print flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-rose-300 bg-rose-50 p-5 text-xs text-rose-900 shadow-traveland-card"
      >
        <div>
          <h3 className="text-sm font-bold">{friendly.title}</h3>
          <p className="mt-1 text-rose-800">{friendly.message}</p>
        </div>
        {friendly.retryable && onRetry ? (
          <button
            type="button"
            onClick={onRetry}
            className="rounded-full bg-[#38424D] px-4 py-1.5 text-xs font-semibold text-white transition hover:bg-[#EEC41E] hover:text-[#38424D] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
          >
            Retry
          </button>
        ) : null}
      </section>
    );
  }

  if (!job) {
    return null;
  }

  const pollingErrorBanner = error ? formatUserFriendlyError(error) : null;

  return (
    <section
      aria-label="Trip Planning Progress"
      className="no-print rounded-2xl border border-slate-100 bg-white p-5 shadow-traveland-card sm:p-6"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-base font-bold text-[#38424D]">
            {getHeaderBadgeText(job.status)}
          </h3>
          <p className="mt-0.5 text-xs font-medium text-[#747E88]">
            {getHumanStepText(job)}
          </p>
        </div>
        <span className="rounded-full bg-[#38424D] px-3 py-1 font-mono text-xs font-semibold text-white">
          {job.progress_percent}%
        </span>
      </div>

      <div className="mt-3 h-2.5 w-full overflow-hidden rounded-full bg-slate-100">
        <div
          className="h-full rounded-full bg-[#EEC41E] transition-all duration-300"
          style={{ width: `${job.progress_percent}%` }}
        />
      </div>

      <ul className="mt-4 grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
        {MILESTONE_STEPS.map((step) => {
          const isComplete = job.progress_percent >= step.threshold || job.status === "completed";
          return (
            <li
              key={step.key}
              className={`flex items-center gap-2 rounded-xl border px-3 py-2 text-xs ${
                isComplete
                  ? "border-[#EEC41E]/60 bg-[#EEC41E]/15 font-semibold text-[#38424D]"
                  : "border-slate-100 bg-[#F9FAFB] text-[#747E88]"
              }`}
            >
              {isComplete ? (
                <CheckCircle2 className="h-4 w-4 shrink-0 text-[#38424D]" />
              ) : (
                <Clock className="h-4 w-4 shrink-0 text-slate-400" />
              )}
              <span>{step.label}</span>
            </li>
          );
        })}
      </ul>

      {job.error_message || pollingErrorBanner ? (
        <div
          role="alert"
          className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-300 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-900"
        >
          <div>
            {pollingErrorBanner ? (
              <>
                <p className="font-bold">{pollingErrorBanner.title}</p>
                <p className="mt-0.5 text-rose-800">{pollingErrorBanner.message}</p>
              </>
            ) : (
              <p className="font-medium text-rose-800">{job.error_message}</p>
            )}
          </div>
          {onRetry ? (
            <button
              type="button"
              onClick={onRetry}
              className="rounded-full bg-[#38424D] px-3.5 py-1.5 font-semibold text-white transition hover:bg-[#EEC41E] hover:text-[#38424D] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
            >
              Retry
            </button>
          ) : null}
        </div>
      ) : null}

      <div className="mt-4 border-t border-slate-100 pt-3">
        <button
          type="button"
          aria-expanded={detailsOpen}
          aria-controls="technical-guardrail-details"
          onClick={() => setDetailsOpen((prev) => !prev)}
          className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-[#F9FAFB] px-3.5 py-1.5 text-xs font-semibold text-[#38424D] transition hover:border-[#EEC41E] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
        >
          <ShieldCheck className="h-3.5 w-3.5 text-[#38424D]" />
          <span>Technical &amp; Guardrail Details</span>
          <ChevronDown
            className={`h-3.5 w-3.5 transition-transform ${detailsOpen ? "rotate-180" : ""}`}
          />
        </button>

        {detailsOpen ? (
          <div
            id="technical-guardrail-details"
            className="mt-3 space-y-3 rounded-xl border border-slate-100 bg-[#F9FAFB] p-4 text-xs"
          >
            <p className="font-mono text-[11px] text-[#38424D]">
              Status: {job.status.toUpperCase()} · Step: {job.current_step ?? "queued"} · Revisions:{" "}
              {job.revision_count} · Total time: {job.total_duration_ms} ms
            </p>

            {job.events.length > 0 ? (
              <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                {job.events.map((evt) => (
                  <li
                    key={evt.id}
                    className="flex items-center justify-between rounded-xl border border-slate-100 bg-white px-3.5 py-2 text-xs"
                  >
                    <div>
                      <span className="font-semibold text-[#38424D] capitalize">
                        {evt.agent_name.replaceAll("_", " ")}
                      </span>
                      <span className="ml-2 text-[#747E88]">
                        ({evt.step_status} · attempt {evt.attempt})
                      </span>
                    </div>
                    <span className="font-mono font-semibold text-[#38424D]">
                      {evt.duration_ms} ms
                    </span>
                  </li>
                ))}
              </ul>
            ) : null}

            {job.guardrail_audit.length > 0 ? (
              <div className="rounded-xl border border-[#EEC41E]/50 bg-[#EEC41E]/10 p-3 text-xs text-[#38424D]">
                <p className="font-semibold">Guardrail Audit Log:</p>
                <ul className="mt-1 list-disc pl-4 text-[#747E88]">
                  {job.guardrail_audit.map((entry, idx) => (
                    <li key={idx}>
                      {entry.agent_name}: {entry.violations.join(", ") || entry.step_status}
                    </li>
                  ))}
                </ul>
              </div>
            ) : (
              <p className="text-[11px] text-[#747E88]">
                Guardrail Audit: Zero schema, grounding, or policy violations detected.
              </p>
            )}
          </div>
        ) : null}
      </div>
    </section>
  );
}
