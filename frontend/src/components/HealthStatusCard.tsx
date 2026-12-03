import { useHealth } from "../hooks/useHealth";

export function HealthStatusCard() {
  const { data, isLoading, isError, error, refetch, isFetching } = useHealth();

  return (
    <section
      aria-label="Backend Health Status"
      className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6 shadow-xl"
    >
      <div className="flex items-center justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold text-white">Backend Connectivity</h2>
          <p className="text-sm text-slate-400">
            Live check against <code className="text-emerald-300">GET /api/v1/health</code>
          </p>
        </div>

        <button
          type="button"
          onClick={() => void refetch()}
          disabled={isFetching}
          className="rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-sm font-medium text-slate-100 transition hover:bg-slate-700 disabled:opacity-50"
        >
          {isFetching ? "Checking..." : "Refresh"}
        </button>
      </div>

      <div className="mt-5">
        {isLoading ? (
          <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-4 text-sm text-slate-300">
            Checking backend health...
          </div>
        ) : isError ? (
          <div
            role="alert"
            className="rounded-lg border border-rose-500/40 bg-rose-950/40 p-4 text-sm text-rose-200"
          >
            <p className="font-semibold">Backend unreachable</p>
            <p className="mt-1 text-rose-300">{error.message}</p>
          </div>
        ) : data ? (
          <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
              <dt className="text-xs uppercase tracking-wider text-slate-400">Status</dt>
              <dd className="mt-1 flex items-center gap-2 text-sm font-semibold text-emerald-400">
                <span className="inline-block h-2 w-2 rounded-full bg-emerald-400" />
                {data.status.toUpperCase()} ({data.version})
              </dd>
            </div>

            <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
              <dt className="text-xs uppercase tracking-wider text-slate-400">Environment</dt>
              <dd className="mt-1 text-sm font-medium text-slate-100">{data.environment}</dd>
            </div>

            <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
              <dt className="text-xs uppercase tracking-wider text-slate-400">Data Mode</dt>
              <dd className="mt-1 text-sm font-medium text-amber-300">{data.data_mode}</dd>
            </div>

            <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
              <dt className="text-xs uppercase tracking-wider text-slate-400">LLM Provider</dt>
              <dd className="mt-1 text-sm font-medium text-slate-100">{data.llm_provider}</dd>
            </div>

            <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
              <dt className="text-xs uppercase tracking-wider text-slate-400">Currency</dt>
              <dd className="mt-1 text-sm font-medium text-slate-100">{data.default_currency}</dd>
            </div>

            <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
              <dt className="text-xs uppercase tracking-wider text-slate-400">Request ID</dt>
              <dd className="mt-1 truncate font-mono text-xs text-slate-300">
                {data.request_id ?? "n/a"}
              </dd>
            </div>
          </dl>
        ) : null}
      </div>
    </section>
  );
}
