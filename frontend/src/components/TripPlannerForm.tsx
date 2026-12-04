import { AlertTriangle } from "lucide-react";
import { useEffect, useState } from "react";
import { useCatalogEstimate } from "../hooks/useTripPlanner";
import { ApiClientError } from "../services/api";
import type { BudgetSummary, DestinationSummary, TripPlanCreateRequest } from "../types/trip";
import { formatInr } from "../utils/currency";
import { formatUserFriendlyError } from "../utils/errors";

type TransportMode = "train" | "bus" | "cab" | "flight";
const ALL_MODES: readonly TransportMode[] = ["train", "bus", "cab", "flight"];

interface TripPlannerFormProps {
  destinations: DestinationSummary[];
  destinationCity: string;
  onDestinationCityChange: (city: string) => void;
  isSubmitting: boolean;
  submitError: Error | null;
  onSubmit: (payload: TripPlanCreateRequest) => void;
}

function extractInsufficientBudget(err: Error | null): BudgetSummary | null {
  if (!(err instanceof ApiClientError) || err.code !== "budget_insufficient") {
    return null;
  }
  const raw = err.details?.budget_summary;
  if (!raw || typeof raw !== "object") {
    return null;
  }
  return raw as BudgetSummary;
}

export function TripPlannerForm({
  destinations,
  destinationCity,
  onDestinationCityChange,
  isSubmitting,
  submitError,
  onSubmit,
}: TripPlannerFormProps) {
  const [originCity, setOriginCity] = useState("Delhi");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [numTravelers, setNumTravelers] = useState(2);
  const [budgetInr, setBudgetInr] = useState("20000");
  const [stayTier, setStayTier] = useState<"budget" | "midrange" | "comfort">("budget");
  const [tierManuallyOverridden, setTierManuallyOverridden] = useState(false);
  const [allowedModes, setAllowedModes] = useState<TransportMode[]>([
    "train",
    "bus",
    "cab",
    "flight",
  ]);
  const [continueAnyway, setContinueAnyway] = useState(false);
  const [notes, setNotes] = useState("");
  const [inlineError, setInlineError] = useState<string | null>(null);

  const parsedBudget = Number(budgetInr);
  const computedNights =
    startDate && endDate && endDate > startDate
      ? Math.min(
          21,
          Math.max(
            1,
            Math.round((new Date(endDate).getTime() - new Date(startDate).getTime()) / 86_400_000)
          )
        )
      : 2;
  const transportPreference: TripPlanCreateRequest["transport_preference"] =
    allowedModes.length === 1 ? allowedModes[0] : "any";

  const estimateQuery = useCatalogEstimate({
    originCity,
    destinationCity,
    nights: computedNights,
    travelers: numTravelers,
    budgetInr: Number.isFinite(parsedBudget) && parsedBudget > 0 ? parsedBudget : 0,
    transportPreference,
    enabled:
      Boolean(originCity) &&
      Boolean(destinationCity) &&
      originCity !== destinationCity &&
      Number.isFinite(parsedBudget) &&
      parsedBudget > 0,
  });

  useEffect(() => {
    if (!tierManuallyOverridden && estimateQuery.data?.recommended_tier) {
      setStayTier(estimateQuery.data.recommended_tier);
    }
  }, [tierManuallyOverridden, estimateQuery.data?.recommended_tier]);

  const estimate = estimateQuery.data ?? null;
  const selectedTierEstimate = estimate?.tier_estimates.find((item) => item.tier === stayTier);
  const curatedNames = new Set(destinations.map((c) => c.name.trim().toLowerCase()));
  const originIsVerified = curatedNames.has(originCity.trim().toLowerCase());
  const destIsVerified = curatedNames.has(destinationCity.trim().toLowerCase());

  const insufficientBudget = extractInsufficientBudget(submitError);
  const friendlySubmitError =
    submitError && !insufficientBudget ? formatUserFriendlyError(submitError) : null;

  function toggleMode(mode: TransportMode) {
    setAllowedModes((prev) => {
      if (prev.includes(mode)) {
        return prev.length === 1 ? prev : prev.filter((m) => m !== mode);
      }
      return [...prev, mode];
    });
  }

  function buildPayload(forceContinueAnyway: boolean): TripPlanCreateRequest {
    const preference: TripPlanCreateRequest["transport_preference"] =
      allowedModes.length === 1 ? allowedModes[0] : "any";
    return {
      origin_city: originCity,
      destination_city: destinationCity,
      start_date: startDate,
      end_date: endDate,
      num_travelers: numTravelers,
      total_budget_inr: budgetInr,
      stay_tier: stayTier,
      transport_preference: preference,
      allowed_modes: allowedModes,
      pace: "balanced",
      continue_anyway: forceContinueAnyway,
      notes,
    };
  }

  function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!startDate || !endDate) {
      setInlineError("Please select both a start date and an end date.");
      return;
    }
    if (endDate <= startDate) {
      setInlineError("End date must be strictly after start date.");
      return;
    }
    if (originCity.toLowerCase() === destinationCity.toLowerCase()) {
      setInlineError("Origin city and destination city must be different.");
      return;
    }
    setInlineError(null);
    onSubmit(buildPayload(continueAnyway));
  }

  function handleContinueAnywaySubmit() {
    setContinueAnyway(true);
    setInlineError(null);
    onSubmit(buildPayload(true));
  }

  const inputClass =
    "w-full rounded-full border-2 border-[#DBDBDB] bg-white px-4 py-2.5 text-sm text-[#38424D] transition focus:border-[#EEC41E] focus:outline-none focus-visible:ring-2 focus-visible:ring-[#38424D]";

  return (
    <form
      onSubmit={handleSubmit}
      noValidate
      className="rounded-3xl border border-slate-100 bg-white p-5 shadow-traveland-card sm:p-8"
    >
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <div>
          <span className="inline-block rounded-full bg-[#EEC41E] px-3 py-0.5 text-xs font-bold text-[#38424D]">
            Transparent INR Planner
          </span>
          <h2 className="mt-1.5 text-xl font-bold text-[#38424D]">
            Customize Your India Trip
          </h2>
        </div>
        <span className="text-xs text-[#747E88]">
          Curated routes &amp; stays · Travel dates required
        </span>
      </div>

      <datalist id="tripmate-verified-cities">
        {destinations.map((city) => (
          <option key={city.city_id} value={city.name}>
            {city.name} ({city.state})
          </option>
        ))}
      </datalist>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <label className="block text-xs font-semibold text-[#38424D]">
          <span className="mb-1.5 flex items-center justify-between gap-2">
            <span>Origin City</span>
            {originCity.trim() ? (
              <span
                className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                  originIsVerified
                    ? "bg-emerald-500/15 text-emerald-800"
                    : "bg-sky-500/15 text-sky-800"
                }`}
              >
                {originIsVerified ? "Verified Catalog" : "Live Map Data · Estimate"}
              </span>
            ) : null}
          </span>
          <input
            aria-label="Origin City"
            type="text"
            list="tripmate-verified-cities"
            placeholder="Type any Indian city (e.g., Delhi, Mumbai)"
            value={originCity}
            onChange={(e) => setOriginCity(e.target.value)}
            className={inputClass}
          />
        </label>

        <label className="block text-xs font-semibold text-[#38424D]">
          <span className="mb-1.5 flex items-center justify-between gap-2">
            <span>Destination City</span>
            {destinationCity.trim() ? (
              <span
                className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                  destIsVerified
                    ? "bg-emerald-500/15 text-emerald-800"
                    : "bg-sky-500/15 text-sky-800"
                }`}
              >
                {destIsVerified ? "Verified Catalog" : "Live Map Data · Estimate"}
              </span>
            ) : null}
          </span>
          <input
            aria-label="Destination City"
            type="text"
            list="tripmate-verified-cities"
            placeholder="Type any Indian city (e.g., Jaipur, Kochi)"
            value={destinationCity}
            onChange={(e) => onDestinationCityChange(e.target.value)}
            className={inputClass}
          />
        </label>

        <label className="block text-xs font-semibold text-[#38424D]">
          <span className="mb-1.5 flex items-center justify-between gap-2">
            <span>Hotel Tier</span>
            {estimate ? (
              <span className="text-[10px] font-medium text-[#8A6D05]">
                Suggested: {estimate.recommended_tier}
              </span>
            ) : null}
          </span>
          <select
            aria-label="Hotel Tier"
            value={stayTier}
            onChange={(e) => {
              setTierManuallyOverridden(true);
              setStayTier(e.target.value as "budget" | "midrange" | "comfort");
            }}
            className={inputClass}
          >
            <option value="budget">Budget</option>
            <option value="midrange">Midrange</option>
            <option value="comfort">Comfort</option>
          </select>
        </label>

        <label className="block text-xs font-semibold text-[#38424D]">
          <span className="mb-1.5 block">Start Date</span>
          <input
            aria-label="Start Date"
            type="date"
            value={startDate}
            onChange={(e) => setStartDate(e.target.value)}
            className={inputClass}
          />
        </label>

        <label className="block text-xs font-semibold text-[#38424D]">
          <span className="mb-1.5 block">End Date</span>
          <input
            aria-label="End Date"
            type="date"
            value={endDate}
            onChange={(e) => setEndDate(e.target.value)}
            className={inputClass}
          />
        </label>

        <div className="grid grid-cols-2 gap-3">
          <label className="block text-xs font-semibold text-[#38424D]">
            <span className="mb-1.5 block">Travelers</span>
            <input
              aria-label="Travelers"
              type="number"
              min={1}
              max={20}
              value={numTravelers}
              onChange={(e) => setNumTravelers(Number(e.target.value))}
              className={inputClass}
            />
          </label>

          <label className="block text-xs font-semibold text-[#38424D]">
            <span className="mb-1.5 block">Budget (₹ INR)</span>
            <input
              aria-label="Total Budget (INR)"
              type="text"
              value={budgetInr}
              onChange={(e) => setBudgetInr(e.target.value)}
              className={inputClass}
            />
          </label>
        </div>
      </div>

      <div className="mt-4">
        <span className="mb-2 block text-xs font-semibold text-[#38424D]">
          Allowed Transport Modes
        </span>
        <div className="flex flex-wrap gap-2">
          {ALL_MODES.map((mode) => {
            const active = allowedModes.includes(mode);
            return (
              <label
                key={mode}
                className={`inline-flex cursor-pointer items-center gap-2 rounded-full border-2 px-3.5 py-1.5 text-xs font-semibold capitalize transition ${
                  active
                    ? "border-[#EEC41E] bg-[#EEC41E]/15 text-[#38424D]"
                    : "border-[#DBDBDB] bg-white text-[#747E88]"
                }`}
              >
                <input
                  type="checkbox"
                  checked={active}
                  onChange={() => toggleMode(mode)}
                  className="accent-[#EEC41E] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
                />
                {mode}
              </label>
            );
          })}
        </div>
      </div>

      <label className="mt-4 block text-xs font-semibold text-[#38424D]">
        <span className="mb-1.5 block">Preferences / Notes (max 1,500 chars)</span>
        <input
          aria-label="Preferences / Notes"
          type="text"
          maxLength={1500}
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          placeholder="Heritage forts, local cuisine, relaxed mornings..."
          className={inputClass}
        />
      </label>

      <label className="mt-3 flex items-center gap-2 text-xs text-[#747E88]">
        <input
          type="checkbox"
          checked={continueAnyway}
          onChange={(e) => setContinueAnyway(e.target.checked)}
          className="h-4 w-4 accent-[#EEC41E] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
        />
        <span>Continue anyway if budget is below estimated minimum</span>
      </label>

      {inlineError ? (
        <div
          role="alert"
          className="mt-4 rounded-2xl border border-rose-300 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-800"
        >
          {inlineError}
        </div>
      ) : null}

      {insufficientBudget ? (
        <div
          role="alert"
          className="mt-4 rounded-2xl border-2 border-[#EEC41E] bg-[#EEC41E]/10 p-4 text-xs text-[#38424D]"
        >
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[#8A6D05]" />
            <div className="space-y-2">
              <p className="font-bold">Low-Budget Feasibility Warning</p>
              <p className="text-[#747E88]">{insufficientBudget.warning_message}</p>
              <div className="grid grid-cols-1 gap-2 rounded-xl bg-white p-3 font-mono text-[11px] sm:grid-cols-3">
                <span>Transport: {formatInr(insufficientBudget.breakdown.transport_inr)}</span>
                <span>Hotel: {formatInr(insufficientBudget.breakdown.hotel_inr)}</span>
                <span>Food: {formatInr(insufficientBudget.breakdown.food_inr)}</span>
                <span>
                  Local Transit: {formatInr(insufficientBudget.breakdown.local_transit_inr)}
                </span>
                <span>Contingency: {formatInr(insufficientBudget.breakdown.contingency_inr)}</span>
                <span className="font-bold">
                  Est. Min: {formatInr(insufficientBudget.estimated_minimum_total_inr)}
                </span>
              </div>
              <button
                type="button"
                onClick={handleContinueAnywaySubmit}
                disabled={isSubmitting}
                className="rounded-full bg-[#38424D] px-4 py-2 text-xs font-semibold text-white transition hover:bg-[#EEC41E] hover:text-[#38424D] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
              >
                Continue Anyway
              </button>
            </div>
          </div>
        </div>
      ) : friendlySubmitError ? (
        <div
          role="alert"
          className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-rose-300 bg-rose-50 px-4 py-3 text-xs text-rose-900"
        >
          <div>
            <p className="font-bold">{friendlySubmitError.title}</p>
            <p className="mt-0.5 text-rose-800">{friendlySubmitError.message}</p>
          </div>
          {friendlySubmitError.retryable ? (
            <button
              type="button"
              disabled={isSubmitting}
              onClick={() => onSubmit(buildPayload(continueAnyway))}
              className="rounded-full bg-[#38424D] px-3.5 py-1.5 font-semibold text-white transition hover:bg-[#EEC41E] hover:text-[#38424D] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none disabled:opacity-50"
            >
              Retry
            </button>
          ) : null}
        </div>
      ) : null}

      {estimate && !insufficientBudget ? (
        !estimate.fits_cheapest || (selectedTierEstimate && !selectedTierEstimate.fits_budget) ? (
          <div
            role="status"
            data-testid="precheck-budget-banner"
            className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#EEC41E] bg-[#EEC41E]/10 px-4 py-3 text-xs text-[#38424D]"
          >
            <div className="flex items-start gap-2">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[#8A6D05]" />
              <div>
                <p className="font-bold">Pre-Submit Budget Check</p>
                <p className="text-[#747E88]">
                  {!estimate.fits_cheapest && estimate.warning_message
                    ? estimate.warning_message
                    : `${stayTier} tier estimates ${formatInr(
                        selectedTierEstimate?.estimated_total_inr ?? estimate.cheapest_realistic_total_inr
                      )}, above your ${formatInr(estimate.budget_inr)} budget.`}
                </p>
              </div>
            </div>
            {stayTier !== estimate.recommended_tier ? (
              <button
                type="button"
                onClick={() => {
                  setTierManuallyOverridden(false);
                  setStayTier(estimate.recommended_tier);
                }}
                className="rounded-full bg-[#38424D] px-3.5 py-1.5 text-[11px] font-semibold text-white transition hover:bg-[#EEC41E] hover:text-[#38424D] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
              >
                Switch to {estimate.recommended_tier}
              </button>
            ) : null}
          </div>
        ) : (
          <div
            data-testid="precheck-budget-ok"
            className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50/70 px-4 py-2.5 text-xs text-emerald-900"
          >
            Pre-check estimate ({stayTier}):{" "}
            <span className="font-mono font-bold">
              {formatInr(
                selectedTierEstimate?.estimated_total_inr ?? estimate.cheapest_realistic_total_inr
              )}
            </span>{" "}
            for {estimate.nights} {estimate.nights === 1 ? "night" : "nights"} · Fits budget cleanly.
          </div>
        )
      ) : null}

      <div className="mt-5 flex items-center gap-3">
        <button
          type="submit"
          disabled={isSubmitting || destinations.length === 0}
          className="rounded-full bg-[#EEC41E] px-7 py-3 text-sm font-bold text-[#38424D] shadow-traveland-gold transition hover:bg-[#D9B115] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none disabled:opacity-50"
        >
          {isSubmitting ? "Submitting..." : "Plan Trip"}
        </button>
      </div>
    </form>
  );
}
