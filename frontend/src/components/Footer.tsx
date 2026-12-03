import { useHealth } from "../hooks/useHealth";

export function Footer() {
  const { data, isLoading, isError } = useHealth();

  return (
    <footer className="no-print bg-[#38424D] py-12 text-slate-300">
      <div className="mx-auto max-w-6xl px-4 sm:px-6">
        <div className="grid grid-cols-1 gap-8 md:grid-cols-3">
          <div>
            <div className="flex items-center gap-2.5">
              <img
                src="/images/favicon.png"
                alt="TripMate AI"
                className="h-8 w-8 rounded-lg bg-white p-1"
              />
              <span className="text-lg font-bold text-white">
                TripMate <span className="text-[#EEC41E]">AI</span>
              </span>
            </div>
            <p className="mt-3 text-xs leading-relaxed text-slate-300">
              Offline-first multi-agent travel planner for 8 Indian cities using LangGraph,
              FastAPI, SQLite, and exact Python Decimal INR budgeting.
            </p>
          </div>

          <div>
            <h3 className="text-sm font-semibold text-white">Quick Navigation</h3>
            <ul className="mt-3 space-y-2 text-xs">
              <li>
                <a
                  href="#planner"
                  className="rounded-sm transition hover:text-[#EEC41E] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
                >
                  Trip Planner
                </a>
              </li>
              <li>
                <a
                  href="#destinations"
                  className="rounded-sm transition hover:text-[#EEC41E] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
                >
                  8 Indian Destinations
                </a>
              </li>
              <li>
                <a
                  href="#data-trust"
                  className="rounded-sm transition hover:text-[#EEC41E] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
                >
                  Data Provenance &amp; Trust
                </a>
              </li>
              <li>
                <a
                  href="#pipeline"
                  className="rounded-sm transition hover:text-[#EEC41E] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
                >
                  How It Works
                </a>
              </li>
            </ul>
          </div>

          <div>
            <h3 className="text-sm font-semibold text-white">System Status &amp; Attribution</h3>
            <div className="mt-3 rounded-xl border border-white/10 bg-white/5 p-3 text-xs">
              {isLoading ? (
                <span className="text-slate-300">Checking backend /api/v1/health...</span>
              ) : isError ? (
                <span className="text-rose-300">Backend health unreachable</span>
              ) : data ? (
                <div className="space-y-1">
                  <p className="font-semibold text-emerald-300">
                    ● API {data.status.toUpperCase()} ({data.version}) · {data.llm_provider}
                  </p>
                  <p className="text-[11px] text-slate-300">
                    Mode: {data.data_mode} · Currency: {data.default_currency}
                  </p>
                </div>
              ) : null}
            </div>
            <p className="mt-3 text-[11px] leading-relaxed text-slate-300">
              Map &amp; POI reference data © OpenStreetMap contributors (ODbL) · Airline route
              metadata from OpenFlights (ODbL). All fares, hotel rates, and daily costs shown with{" "}
              <strong className="text-[#EEC41E]">ESTIMATE</strong> or{" "}
              <strong className="text-white">DEMO</strong> tags are offline planning assumptions,
              not live booking quotes.
            </p>
          </div>
        </div>
      </div>
    </footer>
  );
}
