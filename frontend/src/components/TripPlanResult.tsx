import type { TripPlanDetailResponse } from "../types/trip";
import { ProvenanceBadge } from "./ProvenanceBadge";

export function TripPlanResult({ detail }: { detail: TripPlanDetailResponse }) {
  const { plan } = detail;
  const { budget_summary: budget, transport, hotel, itinerary } = plan;

  return (
    <section aria-label="Generated Trip Plan" className="space-y-6">
      <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6 shadow-xl">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-xl font-bold text-white">
            {plan.origin_city_name} → {plan.destination_city_name}
          </h2>
          <div className="flex items-center gap-2">
            <ProvenanceBadge label={budget.provenance} />
            <span className="text-xs text-slate-400">
              {plan.start_date} to {plan.end_date} ({plan.num_travelers} travelers)
            </span>
          </div>
        </div>

        <p className="mt-3 text-sm leading-relaxed text-slate-200">{plan.narrative}</p>

        {plan.warnings.length > 0 ? (
          <div className="mt-4 space-y-1 rounded-lg border border-amber-500/40 bg-amber-950/30 p-3 text-xs text-amber-200">
            {plan.warnings.map((w, idx) => (
              <p key={idx}>{w}</p>
            ))}
          </div>
        ) : null}
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
          <div className="flex items-center justify-between">
            <h3 className="text-base font-semibold text-white">Transport Selection</h3>
            <div className="flex gap-1.5">
              <ProvenanceBadge label={transport.option.schedule_provenance} />
              <ProvenanceBadge label={transport.option.fare_provenance} />
            </div>
          </div>
          <p className="mt-2 text-sm font-medium text-emerald-300">{transport.option.label}</p>
          <p className="mt-1 text-xs text-slate-400">{transport.rationale}</p>
          <p className="mt-2 font-mono text-sm text-slate-100">
            Round-trip group estimate: INR {transport.option.round_trip_group_fare_inr}
          </p>
        </div>

        <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
          <div className="flex items-center justify-between">
            <h3 className="text-base font-semibold text-white">Hotel Selection</h3>
            <ProvenanceBadge label={hotel.provenance} />
          </div>
          <p className="mt-2 text-sm font-medium text-emerald-300">
            {hotel.name} ({hotel.neighborhood})
          </p>
          <p className="mt-1 text-xs text-slate-400">{hotel.rationale}</p>
          <p className="mt-2 font-mono text-sm text-slate-100">
            INR {hotel.nightly_rate_inr}/night × {hotel.rooms_required} room(s) × {hotel.nights}{" "}
            night(s) = INR {hotel.total_hotel_inr}
          </p>
        </div>
      </div>

      <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
        <div className="flex items-center justify-between">
          <h3 className="text-base font-semibold text-white">Budget Summary (INR Decimal)</h3>
          <ProvenanceBadge label={budget.provenance} />
        </div>
        <dl className="mt-4 grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
          <div>
            <dt className="text-xs text-slate-400">Transport</dt>
            <dd className="font-mono text-slate-100">INR {budget.breakdown.transport_inr}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-400">Hotel</dt>
            <dd className="font-mono text-slate-100">INR {budget.breakdown.hotel_inr}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-400">Food &amp; Local Transit</dt>
            <dd className="font-mono text-slate-100">
              INR {budget.breakdown.food_inr} + {budget.breakdown.local_transit_inr}
            </dd>
          </div>
          <div>
            <dt className="text-xs text-slate-400">Estimated Total</dt>
            <dd className="font-mono font-semibold text-emerald-300">
              INR {budget.estimated_minimum_total_inr}
            </dd>
          </div>
        </dl>
      </div>

      <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
        <h3 className="text-base font-semibold text-white">Day-by-Day Itinerary</h3>
        <div className="mt-4 space-y-4">
          {itinerary.days.map((day) => (
            <div
              key={day.day_number}
              className="rounded-xl border border-slate-800 bg-slate-950/60 p-4"
            >
              <h4 className="text-sm font-semibold text-emerald-300">
                Day {day.day_number} · {day.trip_date} ({day.weekday})
              </h4>
              <ul className="mt-2 space-y-2">
                {day.slots.map((slot) => (
                  <li
                    key={`${day.day_number}-${slot.attraction_record_id}`}
                    className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-300"
                  >
                    <span>
                      <strong className="text-slate-100">
                        {slot.start_hour}:00–{slot.end_hour}:00
                      </strong>{" "}
                      {slot.name} ({slot.neighborhood})
                    </span>
                    <span className="flex items-center gap-2 font-mono">
                      INR {slot.group_entry_fee_inr}
                      <ProvenanceBadge label={slot.provenance} />
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
