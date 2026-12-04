import { MapPin, Plane } from "lucide-react";
import type { DestinationSummary } from "../types/trip";
import { ProvenanceBadge } from "./ProvenanceBadge";

interface DestinationsSectionProps {
  destinations: DestinationSummary[];
  selectedDestination: string;
  onSelectDestination: (cityName: string) => void;
}

export function DestinationsSection({
  destinations,
  selectedDestination,
  onSelectDestination,
}: DestinationsSectionProps) {
  return (
    <section id="destinations" className="no-print bg-white py-16">
      <div className="mx-auto max-w-6xl px-4 sm:px-6">
        <div className="mx-auto mb-12 max-w-2xl text-center">
          <span className="inline-block rounded-full bg-[#EEC41E]/20 px-3.5 py-1 text-xs font-semibold tracking-wider text-[#38424D] uppercase">
            Curated Offline Catalog
          </span>
          <h2 className="mt-3 text-3xl font-bold text-[#38424D]">
            8 Supported Indian Destinations
          </h2>
          <p className="mt-2 text-sm text-[#747E88]">
            Click any destination card to pre-fill your trip planner with grounded stays,
            attractions, and INR estimates.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-8 sm:grid-cols-2 lg:grid-cols-4">
          {destinations.map((city) => {
            const isSelected = selectedDestination.toLowerCase() === city.name.toLowerCase();
            return (
              <button
                key={city.city_id}
                type="button"
                onClick={() => onSelectDestination(city.name)}
                aria-label={`Select destination ${city.name}`}
                className={`group relative rounded-2xl border bg-white p-6 pt-8 text-left shadow-traveland-card transition-all duration-200 hover:-translate-y-1 hover:border-[#EEC41E] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none ${
                  isSelected ? "border-[#EEC41E] ring-2 ring-[#EEC41E]/30" : "border-slate-100"
                }`}
              >
                <span className="absolute -top-4 right-6 inline-flex items-center gap-1 rounded-full bg-[#38424D] px-3 py-1 text-[11px] font-bold text-white shadow-sm transition-colors group-hover:bg-[#EEC41E] group-hover:text-[#38424D]">
                  <Plane className="h-3 w-3" />
                  {city.airport_iata}
                </span>

                <div className="flex items-start justify-between gap-2">
                  <div>
                    <h3 className="text-lg font-bold text-[#38424D] group-hover:text-[#8A6D05]">
                      {city.name}
                    </h3>
                    <p className="mt-0.5 flex items-center gap-1 text-xs text-[#747E88]">
                      <MapPin className="h-3.5 w-3.5 text-[#8A6D05]" />
                      {city.state}
                    </p>
                  </div>
                  <div className="flex flex-col items-end gap-1">
                    {city.is_verified !== false ? (
                      <ProvenanceBadge label="VERIFIED" />
                    ) : (
                      <ProvenanceBadge label={city.provenance} />
                    )}
                  </div>
                </div>

                <p className="mt-4 text-xs text-[#747E88]">
                  <span className="font-semibold text-[#38424D]">Best seasons:</span>{" "}
                  {city.best_seasons.slice(0, 3).join(", ")}
                </p>

                <span className="mt-4 inline-flex items-center text-xs font-semibold text-[#38424D] transition-colors group-hover:text-[#8A6D05]">
                  {isSelected ? "Selected in Planner" : "Use in Planner →"}
                </span>
              </button>
            );
          })}
        </div>
      </div>
    </section>
  );
}
