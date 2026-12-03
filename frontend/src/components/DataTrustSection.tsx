const STAT_TILES = [
  {
    value: "8",
    label: "Indian Cities",
    sub: "Delhi, Jaipur, Agra, Manali, Rishikesh, Varanasi, Goa & Udaipur",
    curve: "rounded-tr-[25px] rounded-bl-[25px]",
  },
  {
    value: "32",
    label: "Curated Stays",
    sub: "Grounded hostels, guesthouses & hotels across budget tiers",
    curve: "rounded-tl-[25px] rounded-br-[25px]",
  },
  {
    value: "104",
    label: "Grounded Attractions",
    sub: "Verified coordinates, closed-day schedules & INR entry fees",
    curve: "rounded-tr-[25px] rounded-bl-[25px]",
  },
  {
    value: "100%",
    label: "Decimal Budget Math",
    sub: "Zero floating-point drift; every rupee computed deterministically",
    curve: "rounded-tl-[25px] rounded-br-[25px]",
  },
] as const;

export function DataTrustSection() {
  return (
    <section id="data-trust" className="no-print bg-[#F9FAFB] py-16">
      <div className="mx-auto grid max-w-6xl grid-cols-1 items-center gap-12 px-4 sm:px-6 lg:grid-cols-12">
        <div className="lg:col-span-5">
          <div className="overflow-hidden rounded-2xl rounded-tr-[100px] shadow-traveland-card lg:rounded-tr-[220px]">
            <img
              src="/images/about_image.jpg"
              alt="Curated travel experiences across India"
              className="h-80 w-full object-cover sm:h-96"
            />
          </div>
        </div>

        <div className="space-y-6 lg:col-span-7">
          <div>
            <span className="inline-block rounded-full bg-[#EEC41E]/20 px-3.5 py-1 text-xs font-semibold tracking-wider text-[#38424D] uppercase">
              Offline-First &amp; Verifiable
            </span>
            <h2 className="mt-3 text-3xl font-bold text-[#38424D]">
              Transparent Data &amp; Guardrail-Verified Planning
            </h2>
            <p className="mt-2 text-sm leading-relaxed text-[#747E88]">
              TripMate AI separates generative planning from financial arithmetic. All fares, stay
              estimates, and attraction fees come from curated offline catalogs with explicit{" "}
              <strong className="text-[#38424D]">LIVE | ESTIMATE | DEMO</strong> provenance tags.
            </p>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            {STAT_TILES.map((tile) => (
              <div
                key={tile.label}
                className={`${tile.curve} border border-slate-100 bg-white p-5 shadow-traveland-card`}
              >
                <p className="text-3xl font-bold text-[#38424D]">{tile.value}</p>
                <p className="mt-1 text-sm font-semibold text-[#38424D]">{tile.label}</p>
                <p className="mt-1 text-xs leading-relaxed text-[#747E88]">{tile.sub}</p>
              </div>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
