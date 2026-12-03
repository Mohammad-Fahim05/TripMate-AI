import { BedDouble, CalendarCheck2, FileCheck2, Train } from "lucide-react";

const AGENTS = [
  {
    name: "1. Route Discovery",
    role: "Compare Trains, Buses, Cabs & Flights",
    desc: "Filters practical travel modes by distance and compares travel times alongside realistic INR round-trip fares.",
    Icon: Train,
  },
  {
    name: "2. Stay Matching",
    role: "Tier-Matched Grounded Accommodations",
    desc: "Picks verified hotels, guesthouses, or hostels in central neighborhoods matched to your group size and comfort tier.",
    Icon: BedDouble,
  },
  {
    name: "3. Smart Day Plans",
    role: "Conflict-Free Multi-Day Scheduling",
    desc: "Arranges attractions in sensible time windows, respecting weekly closed days and including relaxed pacing blocks.",
    Icon: CalendarCheck2,
  },
  {
    name: "4. Cost Check",
    role: "Honest INR Totals & Cost Levers",
    desc: "Calculates transport, stay, food, transit, entry fees, and 10% buffer together with honest low-to-high budget ranges.",
    Icon: FileCheck2,
  },
] as const;

export function PipelineShowcaseSection() {
  return (
    <section id="pipeline" className="no-print bg-white py-16">
      <div className="mx-auto max-w-6xl px-4 sm:px-6">
        <div className="mx-auto mb-12 max-w-2xl text-center">
          <span className="inline-block rounded-full bg-[#EEC41E] px-3.5 py-1 text-xs font-bold tracking-wider text-[#38424D] uppercase">
            How It Works
          </span>
          <h2 className="mt-3 text-3xl font-bold text-[#38424D]">
            How It Works — Step by Step
          </h2>
          <p className="mt-2 text-sm text-[#747E88]">
            Every itinerary is checked against real opening days, curated places, and transparent
            INR budget calculations.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
          {AGENTS.map(({ name, role, desc, Icon }) => (
            <div
              key={name}
              className="group rounded-2xl border border-slate-100 bg-white p-6 text-center shadow-traveland-card transition hover:-translate-y-1 hover:border-[#EEC41E]"
            >
              <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-full border-2 border-[#EEC41E] text-[#EEC41E] transition-colors group-hover:bg-[#EEC41E] group-hover:text-[#38424D]">
                <Icon className="h-7 w-7" />
              </div>
              <h3 className="mt-5 text-base font-bold text-[#38424D]">{name}</h3>
              <p className="mt-1 text-xs font-semibold text-[#8A6D05]">{role}</p>
              <p className="mt-2 text-xs leading-relaxed text-[#747E88]">{desc}</p>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
