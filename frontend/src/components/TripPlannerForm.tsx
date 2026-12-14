import { AlertTriangle, Sparkles } from "lucide-react";
import { useState } from "react";
import { ApiClientError } from "../services/api";
import type { BudgetSummary, DietaryTag, TripPlanCreateRequest } from "../types/trip";
import { DIETARY_OPTIONS } from "../utils/dietary";
import { formatInr } from "../utils/currency";
import { formatUserFriendlyError } from "../utils/errors";

interface TripPlannerFormProps {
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
  const details = err.details;
  if (!details || typeof details !== "object" || Array.isArray(details)) {
    return null;
  }
  const raw = details.budget_summary;
  if (!raw || typeof raw !== "object") {
    return null;
  }
  return raw as BudgetSummary;
}

export function TripPlannerForm({
  destinationCity,
  onDestinationCityChange,
  isSubmitting,
  submitError,
  onSubmit,
}: TripPlannerFormProps) {
  const [inputMode, setInputMode] = useState<"form" | "prompt">("form");
  const [promptText, setPromptText] = useState("");
  const [originCity, setOriginCity] = useState("Delhi");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [numTravelers, setNumTravelers] = useState(2);
  const [budgetInr, setBudgetInr] = useState("25000");
  const [stayTier, setStayTier] = useState<"budget" | "midrange" | "comfort">("budget");
  const [continueAnyway, setContinueAnyway] = useState(false);
  const [preferencesInput, setPreferencesInput] = useState("");
  const [dietary, setDietary] = useState<DietaryTag[]>([]);
  const [inlineError, setInlineError] = useState<string | null>(null);

  function toggleDietary(tag: DietaryTag) {
    setDietary((prev) => (prev.includes(tag) ? prev.filter((t) => t !== tag) : [...prev, tag]));
  }

  const insufficientBudget = extractInsufficientBudget(submitError);
  const friendlySubmitError =
    submitError && !insufficientBudget ? formatUserFriendlyError(submitError) : null;

  function buildPayload(forceContinueAnyway: boolean): TripPlanCreateRequest {
    const parsedPreferences = preferencesInput
      .split(",")
      .map((item) => item.trim())
      .filter(Boolean);

    if (inputMode === "prompt") {
      return {
        prompt: promptText.trim(),
        origin_city: "",
        destination_city: "",
        start_date: "",
        end_date: "",
        num_travelers: 1,
        total_budget_inr: "",
        stay_tier: stayTier,
        transport_preference: "flight",
        allowed_modes: ["flight"],
        pace: "balanced",
        continue_anyway: forceContinueAnyway,
        notes: "",
        dietary_preferences: dietary,
      };
    }

    return {
      origin: originCity.trim(),
      origin_city: originCity.trim(),
      destination: destinationCity.trim(),
      destination_city: destinationCity.trim(),
      start_date: startDate,
      end_date: endDate,
      passengers: numTravelers,
      num_travelers: numTravelers,
      budget_inr: budgetInr.trim(),
      total_budget_inr: budgetInr.trim(),
      preferences: parsedPreferences,
      stay_tier: stayTier,
      transport_preference: "flight",
      allowed_modes: ["flight"],
      pace: "balanced",
      continue_anyway: forceContinueAnyway,
      notes: preferencesInput.trim(),
      dietary_preferences: dietary,
    };
  }

  function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inputMode === "prompt") {
      if (!promptText.trim()) {
        setInlineError("Please describe your origin, destination, dates, travelers, and budget.");
        return;
      }
      setInlineError(null);
      onSubmit(buildPayload(continueAnyway));
      return;
    }

    if (!originCity.trim() || !destinationCity.trim()) {
      setInlineError("Please enter both an origin city and a destination city.");
      return;
    }
    if (!startDate || !endDate) {
      setInlineError("Please select both a start date and an end date.");
      return;
    }
    if (endDate <= startDate) {
      setInlineError("End date must be strictly after start date.");
      return;
    }
    if (originCity.trim().toLowerCase() === destinationCity.trim().toLowerCase()) {
      setInlineError("Origin city and destination city must be different.");
      return;
    }
    if (!budgetInr.trim() || Number(budgetInr) <= 0 || Number.isNaN(Number(budgetInr))) {
      setInlineError("Please enter a valid positive budget in INR.");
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
            Live API Trip Planner
          </span>
          <h2 className="mt-1.5 text-xl font-bold text-[#38424D]">
            Plan Any Destination with Real Quotes
          </h2>
        </div>

        <div
          role="group"
          aria-label="Input Mode"
          className="inline-flex rounded-full border border-[#DBDBDB] bg-[#F9FAFB] p-1 text-xs"
        >
          <button
            type="button"
            onClick={() => {
              setInputMode("form");
              setInlineError(null);
            }}
            className={`rounded-full px-3 py-1 font-semibold transition ${
              inputMode === "form"
                ? "bg-[#38424D] text-white"
                : "text-[#747E88] hover:text-[#38424D]"
            }`}
          >
            Structured Form
          </button>
          <button
            type="button"
            onClick={() => {
              setInputMode("prompt");
              setInlineError(null);
            }}
            className={`inline-flex items-center gap-1 rounded-full px-3 py-1 font-semibold transition ${
              inputMode === "prompt"
                ? "bg-[#38424D] text-white"
                : "text-[#747E88] hover:text-[#38424D]"
            }`}
          >
            <Sparkles className="h-3 w-3 text-[#EEC41E]" />
            Describe in Plain Text
          </button>
        </div>
      </div>

      {inputMode === "prompt" ? (
        <div className="space-y-4">
          <label className="block text-xs font-semibold text-[#38424D]">
            <span className="mb-1.5 block">
              Describe Your Trip (include origin, destination, dates, travelers, and INR budget)
            </span>
            <textarea
              aria-label="Trip Prompt"
              rows={4}
              maxLength={1500}
              value={promptText}
              onChange={(e) => setPromptText(e.target.value)}
              placeholder="Example: Plan a trip from Delhi to Kochi from 2026-12-20 to 2026-12-23 for 2 travelers with a budget of 35000 INR focusing on forts, backwaters, and local cuisine."
              className="w-full rounded-2xl border-2 border-[#DBDBDB] bg-white p-4 text-sm text-[#38424D] transition focus:border-[#EEC41E] focus:outline-none focus-visible:ring-2 focus-visible:ring-[#38424D]"
            />
          </label>
        </div>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <label className="block text-xs font-semibold text-[#38424D]">
              <span className="mb-1.5 block">Origin City</span>
              <input
                aria-label="Origin City"
                type="text"
                placeholder="Any city (e.g., Delhi, Mumbai)"
                value={originCity}
                onChange={(e) => setOriginCity(e.target.value)}
                className={inputClass}
              />
            </label>

            <label className="block text-xs font-semibold text-[#38424D]">
              <span className="mb-1.5 block">Destination City</span>
              <input
                aria-label="Destination City"
                type="text"
                placeholder="Any destination city (e.g., Kochi, Jodhpur, Jaipur)"
                value={destinationCity}
                onChange={(e) => onDestinationCityChange(e.target.value)}
                className={inputClass}
              />
            </label>

            <label className="block text-xs font-semibold text-[#38424D]">
              <span className="mb-1.5 block">Hotel Tier Preference</span>
              <select
                aria-label="Hotel Tier"
                value={stayTier}
                onChange={(e) =>
                  setStayTier(e.target.value as "budget" | "midrange" | "comfort")
                }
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

          <label className="mt-4 block text-xs font-semibold text-[#38424D]">
            <span className="mb-1.5 block">Preferences / Interests (comma-separated, max 1,500 chars)</span>
            <input
              aria-label="Preferences / Notes"
              type="text"
              maxLength={1500}
              value={preferencesInput}
              onChange={(e) => setPreferencesInput(e.target.value)}
              placeholder="Heritage forts, museums, local cuisine..."
              className={inputClass}
            />
          </label>
        </>
      )}

      <fieldset className="mt-4">
        <legend className="mb-1.5 block text-xs font-semibold text-[#38424D]">
          Dietary needs (restaurants are filtered strictly)
        </legend>
        <div className="flex flex-wrap gap-3">
          {DIETARY_OPTIONS.map((opt) => (
            <label key={opt.tag} className="flex items-center gap-1.5 text-xs text-[#38424D]">
              <input
                type="checkbox"
                checked={dietary.includes(opt.tag)}
                onChange={() => toggleDietary(opt.tag)}
              />
              {opt.label}
            </label>
          ))}
        </div>
      </fieldset>

      <label className="mt-3 flex items-center gap-2 text-xs text-[#747E88]">
        <input
          type="checkbox"
          checked={continueAnyway}
          onChange={(e) => setContinueAnyway(e.target.checked)}
          className="h-4 w-4 accent-[#EEC41E] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
        />
        <span>Continue anyway if verified flight + hotel quotes exceed target budget</span>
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
              <p className="font-bold">Budget Below Verified Quotes</p>
              <p className="text-[#747E88]">{insufficientBudget.warning_message}</p>
              <div className="grid grid-cols-1 gap-2 rounded-xl bg-white p-3 font-mono text-[11px] sm:grid-cols-3">
                <span>Flights: {formatInr(insufficientBudget.breakdown.transport_inr)}</span>
                <span>Hotel: {formatInr(insufficientBudget.breakdown.hotel_inr)}</span>
                <span>Verified Subtotal: {formatInr(insufficientBudget.breakdown.subtotal_inr)}</span>
                <span>Contingency (10%): {formatInr(insufficientBudget.breakdown.contingency_inr)}</span>
                <span className="font-bold sm:col-span-2">
                  Verified Total: {formatInr(insufficientBudget.estimated_minimum_total_inr)}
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

      <div className="mt-5 flex items-center gap-3">
        <button
          type="submit"
          disabled={isSubmitting}
          className="rounded-full bg-[#EEC41E] px-7 py-3 text-sm font-bold text-[#38424D] shadow-traveland-gold transition hover:bg-[#D9B115] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none disabled:opacity-50"
        >
          {isSubmitting ? "Submitting..." : "Plan Trip"}
        </button>
      </div>
    </form>
  );
}
