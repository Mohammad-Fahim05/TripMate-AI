import type { PlanningJobResponse } from "../types/trip";

export function JobProgressPanel({ job }: { job: PlanningJobResponse }) {
  return (
    <section
      aria-label="Agent Pipeline Progress"
      className="no-print rounded-2xl border border-slate-100 bg-white p-6 shadow-traveland-card"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-base font-bold text-[#38424D]">
            Pipeline Status:{" "}
            <span className="text-[#D9B115]">{job.status.toUpperCase()}</span>
          </h3>
          <p className="text-xs text-[#747E88]">
            Step: {job.current_step ?? "queued"} · Revisions: {job.revision_count} · Total time:{" "}
            {job.total_duration_ms} ms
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

      {job.events.length > 0 ? (
        <ul className="mt-4 grid grid-cols-1 gap-2 sm:grid-cols-2">
          {job.events.map((evt) => (
            <li
              key={evt.id}
              className="flex items-center justify-between rounded-xl border border-slate-100 bg-[#F9FAFB] px-3.5 py-2.5 text-xs"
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
        <div className="mt-3 rounded-xl border border-[#EEC41E]/50 bg-[#EEC41E]/10 p-3 text-xs text-[#38424D]">
          <p className="font-semibold">Guardrail Audit Log:</p>
          <ul className="mt-1 list-disc pl-4 text-[#747E88]">
            {job.guardrail_audit.map((entry, idx) => (
              <li key={idx}>
                {entry.agent_name}: {entry.violations.join(", ") || entry.step_status}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {job.error_message ? (
        <p className="mt-3 text-xs font-medium text-rose-700">{job.error_message}</p>
      ) : null}
    </section>
  );
}
