import { useState } from "react";
import type { DestinationSummary, TripPlanCreateRequest } from "../types/trip";

interface TripPlannerFormProps {
  destinations: DestinationSummary[];
  isSubmitting: boolean;
  submitError: string | null;
  onSubmit: (payload: TripPlanCreateRequest) => void;
}

export function TripPlannerForm({
  destinations,
  isSubmitting,
  submitError,
  onSubmit,
}: TripPlannerFormProps) {
  const [originCity, setOriginCity] = useState("Delhi");
  const [destinationCity, setDestinationCity] = useState("Jaipur");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [numTravelers, setNumTravelers] = useState(2);
  const [budgetInr, setBudgetInr] = useState("20000");
  const [stayTier, setStayTier] = useState<"budget" | "midrange" | "comfort">("budget");
  const [transportPreference, setTransportPreference] = useState<
    "any" | "train" | "bus" | "cab" | "flight"
  >("any");
  const [continueAnyway, setContinueAnyway] = useState(false);
  const [notes, setNotes] = useState("");

  function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    onSubmit({
      origin_city: originCity,
      destination_city: destinationCity,
      start_date: startDate,
      end_date: endDate,
      num_travelers: numTravelers,
      total_budget_inr: budgetInr,
      stay_tier: stayTier,
      transport_preference: transportPreference,
      pace: "balanced",
      continue_anyway: continueAnyway,
      notes,
    });
  }

  return (
    <form
      onSubmit={handleSubmit}
      className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6 shadow-xl"
    >
      <div className="mb-5">
        <h2 className="text-lg font-semibold text-white">Plan a Trip (8 Indian Cities · INR)</h2>
        <p className="text-sm text-slate-400">
          Offline-first 4-agent LangGraph planner with Decimal budgeting and explicit provenance.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <label className="block text-sm">
          <span className="mb-1 block text-slate-300">Origin City</span>
          <select
            aria-label="Origin City"
            value={originCity}
            onChange={(e) => setOriginCity(e.target.value)}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
          >
            {destinations.map((city) => (
              <option key={city.city_id} value={city.name}>
                {city.name} ({city.state})
              </option>
            ))}
          </select>
        </label>

        <label className="block text-sm">
          <span className="mb-1 block text-slate-300">Destination City</span>
          <select
            aria-label="Destination City"
            value={destinationCity}
            onChange={(e) => setDestinationCity(e.target.value)}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
          >
            {destinations.map((city) => (
              <option key={city.city_id} value={city.name}>
                {city.name} ({city.state})
              </option>
            ))}
          </select>
        </label>

        <label className="block text-sm">
          <span className="mb-1 block text-slate-300">Start Date</span>
          <input
            aria-label="Start Date"
            type="date"
            required
            value={startDate}
            onChange={(e) => setStartDate(e.target.value)}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
          />
        </label>

        <label className="block text-sm">
          <span className="mb-1 block text-slate-300">End Date</span>
          <input
            aria-label="End Date"
            type="date"
            required
            value={endDate}
            onChange={(e) => setEndDate(e.target.value)}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
          />
        </label>

        <label className="block text-sm">
          <span className="mb-1 block text-slate-300">Travelers</span>
          <input
            aria-label="Travelers"
            type="number"
            min={1}
            max={20}
            required
            value={numTravelers}
            onChange={(e) => setNumTravelers(Number(e.target.value))}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
          />
        </label>

        <label className="block text-sm">
          <span className="mb-1 block text-slate-300">Total Budget (INR)</span>
          <input
            aria-label="Total Budget (INR)"
            type="text"
            required
            value={budgetInr}
            onChange={(e) => setBudgetInr(e.target.value)}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
          />
        </label>

        <label className="block text-sm">
          <span className="mb-1 block text-slate-300">Stay Tier</span>
          <select
            aria-label="Stay Tier"
            value={stayTier}
            onChange={(e) => setStayTier(e.target.value as "budget" | "midrange" | "comfort")}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
          >
            <option value="budget">Budget</option>
            <option value="midrange">Midrange</option>
            <option value="comfort">Comfort</option>
          </select>
        </label>

        <label className="block text-sm">
          <span className="mb-1 block text-slate-300">Transport Preference</span>
          <select
            aria-label="Transport Preference"
            value={transportPreference}
            onChange={(e) =>
              setTransportPreference(
                e.target.value as "any" | "train" | "bus" | "cab" | "flight"
              )
            }
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
          >
            <option value="any">Any (Lowest Cost)</option>
            <option value="train">Train</option>
            <option value="bus">Bus</option>
            <option value="cab">Cab</option>
            <option value="flight">Flight</option>
          </select>
        </label>
      </div>

      <label className="mt-4 block text-sm">
        <span className="mb-1 block text-slate-300">Preferences / Notes (max 1,500 chars)</span>
        <textarea
          aria-label="Preferences / Notes"
          rows={2}
          maxLength={1500}
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          placeholder="Heritage forts, vegetarian food, relaxed mornings..."
          className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
        />
      </label>

      <label className="mt-3 flex items-center gap-2 text-sm text-slate-300">
        <input
          type="checkbox"
          checked={continueAnyway}
          onChange={(e) => setContinueAnyway(e.target.checked)}
          className="h-4 w-4 rounded border-slate-700 bg-slate-950"
        />
        <span>Continue anyway if budget is below estimated minimum</span>
      </label>

      {submitError ? (
        <div
          role="alert"
          className="mt-4 rounded-lg border border-rose-500/40 bg-rose-950/40 p-3 text-sm text-rose-200"
        >
          {submitError}
        </div>
      ) : null}

      <div className="mt-5">
        <button
          type="submit"
          disabled={isSubmitting || destinations.length === 0}
          className="rounded-lg bg-emerald-500 px-5 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-50"
        >
          {isSubmitting ? "Submitting..." : "Plan Trip"}
        </button>
      </div>
    </form>
  );
}
