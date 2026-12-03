export function Footer() {
  return (
    <footer className="no-print bg-[#38424D] py-8 text-slate-300">
      <div className="mx-auto flex max-w-6xl flex-col items-start justify-between gap-4 px-4 sm:flex-row sm:items-center sm:px-6">
        <div className="flex items-center gap-3">
          <img
            src="/images/favicon.png"
            alt="TripMate AI"
            className="h-7 w-7 rounded-lg bg-white p-1"
          />
          <div>
            <p className="text-sm font-bold text-white">
              TripMate <span className="text-[#EEC41E]">AI</span>
            </p>
            <p className="text-xs text-slate-300">
              Plan smart, budget-checked trips across India.
            </p>
          </div>
        </div>

        <div className="max-w-lg text-xs leading-relaxed text-slate-300 sm:text-right">
          <p>
            Map &amp; place data © OpenStreetMap contributors · Prices shown are estimates.
          </p>
          <p className="mt-1 text-[11px] text-slate-300">
            Session data is stored anonymously via browser cookie and can be deleted anytime. When
            live AI providers are enabled, trip notes are processed to generate itineraries.
          </p>
        </div>
      </div>
    </footer>
  );
}
