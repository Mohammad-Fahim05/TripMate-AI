import { AlertTriangle, Info, MapPin, Utensils } from "lucide-react";
import type { FoodRecommendations, FoodStatus } from "../types/trip";
import { DIETARY_LABEL } from "../utils/dietary";

const STATUS_HEADLINE: Record<FoodStatus, string> = {
  complete: "Where to eat",
  partial: "Where to eat (fewer matches than requested)",
  no_matches: "No matching restaurants found",
  unavailable: "Restaurant suggestions unavailable",
};

const STATUS_STYLE: Record<FoodStatus, string> = {
  complete: "border-slate-200 bg-white",
  partial: "border-amber-300 bg-amber-50/60",
  no_matches: "border-amber-300 bg-amber-50/60",
  unavailable: "border-slate-200 bg-slate-50",
};

function isSampleData(source: string): boolean {
  return /fixture/i.test(source);
}

export function FoodRecommendationsCard({
  food,
  destination,
}: {
  food?: FoodRecommendations | null;
  destination: string;
}) {
  // Plans saved before the Food Agent existed have no `food` block: render nothing.
  if (!food) {
    return null;
  }

  const filterLabel = food.dietary_preferences.map((t) => DIETARY_LABEL[t] ?? t).join(", ");
  const showWarningIcon = food.status === "partial" || food.status === "no_matches";

  return (
    <section
      aria-label="Restaurant Recommendations"
      data-status={food.status}
      className={`rounded-2xl border p-5 shadow-traveland-card ${STATUS_STYLE[food.status]}`}
    >
      <header className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="flex items-center gap-2 text-sm font-bold text-[#38424D]">
          <Utensils className="h-4 w-4 text-[#8A6D05]" aria-hidden="true" />
          {STATUS_HEADLINE[food.status]}
          {food.status === "complete" || food.status === "partial" ? (
            <span className="font-normal text-[#747E88]"> in {destination}</span>
          ) : null}
        </h3>
        {filterLabel ? (
          <span className="rounded-full bg-[#38424D] px-2.5 py-0.5 text-[10px] font-bold text-white">
            Filtered for: {filterLabel}
          </span>
        ) : null}
      </header>

      {food.status === "partial" || food.status === "complete" ? (
        <p className="mt-1 text-[11px] text-[#747E88]">
          Showing {food.picks.length} of {food.target_count} suggested places — every one appeared
          in map search results
          {filterLabel ? ` and is listed as ${filterLabel.toLowerCase()}` : ""}.
        </p>
      ) : null}

      {food.notices.length > 0 ? (
        <ul
          role={showWarningIcon ? "alert" : undefined}
          className="mt-3 space-y-1 text-xs text-[#38424D]"
        >
          {food.notices.map((notice) => (
            <li key={notice} className="flex items-start gap-1.5">
              {showWarningIcon ? (
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" aria-hidden="true" />
              ) : (
                <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#747E88]" aria-hidden="true" />
              )}
              <span>{notice}</span>
            </li>
          ))}
        </ul>
      ) : null}

      {food.picks.length > 0 ? (
        <ul className="mt-4 grid gap-3 sm:grid-cols-2">
          {food.picks.map((pick) => (
            <li
              key={pick.record_id}
              className="rounded-xl border border-slate-200 bg-white px-3.5 py-3 text-xs"
            >
              <p className="font-semibold text-[#38424D]">{pick.name}</p>
              {pick.cuisine ? (
                <p className="text-[11px] capitalize text-[#747E88]">{pick.cuisine}</p>
              ) : null}
              <p className="mt-1.5 leading-relaxed text-[#38424D]">{pick.note}</p>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {pick.dietary_matches.map((tag) => (
                  <span
                    key={tag}
                    className="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-800"
                  >
                    Listed as {DIETARY_LABEL[tag]?.toLowerCase() ?? tag}
                  </span>
                ))}
                <span className="rounded-full border border-slate-200 bg-[#F9FAFB] px-2 py-0.5 text-[10px] text-[#747E88]">
                  {pick.opening_hours_text || "hours unverified"}
                </span>
              </div>
              <p className="mt-2 flex items-center gap-1 text-[10px] text-[#747E88]">
                <MapPin className="h-3 w-3" aria-hidden="true" />
                {pick.address}
              </p>
              <p className="mt-1 text-[10px] text-[#747E88]">
                Source: {pick.source}
                {isSampleData(pick.source) ? " — sample data" : ""}
              </p>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}
