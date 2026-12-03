import type { PlanningJobResponse } from "../types/trip";

export function JobProgressPanel({ job }: { job: PlanningJobResponse }) {
  return (
    <section
      aria-label="Agent Pipeline Progress"
      className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6 shadow-xl"
    >
      <div className="flex items-center justify-between">
        <h3 className="text-base font-semibold text-white">
          Pipeline Status: <span className="text-emerald-400">{job.status.toUpperCase()}</span>
        </h3>
        <span className="text-sm font-mono text-slate-300">{job.progress_percent}%</span>
      </div>

      <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-slate-800">
        <div
          className="h-full bg-emerald-400 transition-all"
          style={{ width: `${job.progress_percent}%` }}
        />
      </div>

      {job.events.length > 0 ? (
        <ul className="mt-4 space-y-2">
          {job.events.map((evt) => (
            <li
              key={evt.id}
              className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2 text-xs"
            >
              <span className="font-semibold text-slate-200">
                {evt.agent_name} · {evt.step_status}
              </span>
              <span className="font-mono text-slate-400">{evt.duration_ms} ms</span>
            </li>
          ))}
        </ul>
      ) : null}

      {job.error_message ? (
        <p className="mt-3 text-sm text-rose-300">{job.error_message}</p>
      ) : null}
    </section>
  );
}
