import { BedDouble, CalendarCheck2, FileCheck2, Train } from "lucide-react";

const AGENTS = [
  {
    name: "Transport Agent",
    role: "Layered Rail, Bus, Cab & Flight Selection",
    desc: "Evaluates offline catalog fares and optional RailRadar schedules while attaching exact Decimal INR costs.",
    Icon: Train,
  },
  {
    name: "Hotel Agent",
    role: "Tier-Matched Grounded Accommodations",
    desc: "Selects verified hotels, guesthouses, or hostels in parallel and calculates rooms × nights in Decimal.",
    Icon: BedDouble,
  },
  {
    name: "Itinerary Agent",
    role: "Conflict-Free Multi-Day Scheduling",
    desc: "Builds day-by-day plans checked against attraction closed days, opening windows, and time overlaps.",
    Icon: CalendarCheck2,
  },
  {
    name: "Final Response Agent",
    role: "Placeholder-Safe Narrative Synthesis",
    desc: "Fills verified narrative templates strictly from BudgetSummary totals with zero hallucinated digits.",
    Icon: FileCheck2,
  },
] as const;

export function PipelineShowcaseSection() {
  return (
    <section id="pipeline" className="no-print bg-white py-16">
      <div className="mx-auto max-w-6xl px-4 sm:px-6">
        <div className="mx-auto mb-12 max-w-2xl text-center">
          <span className="inline-block rounded-full bg-[#EEC41E]/20 px-3.5 py-1 text-xs font-semibold tracking-wider text-[#38424D] uppercase">
            LangGraph Architecture
          </span>
          <h2 className="mt-3 text-3xl font-bold text-[#38424D]">
            Four Guardrail-Enforced AI Agents
          </h2>
          <p className="mt-2 text-sm text-[#747E88]">
            Every agent output passes Pydantic schema validation, catalog ID grounding, and
            server-side Decimal verification before persistence.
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
              <p className="mt-1 text-xs font-semibold text-[#D9B115]">{role}</p>
              <p className="mt-2 text-xs leading-relaxed text-[#747E88]">{desc}</p>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
