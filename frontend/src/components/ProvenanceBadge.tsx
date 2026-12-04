import type { Provenance } from "../types/trip";

const BADGE_STYLES: Record<Provenance, string> = {
  LIVE: "border-emerald-600/30 bg-emerald-500/15 text-emerald-800",
  VERIFIED: "border-emerald-600/30 bg-emerald-500/15 text-emerald-800",
  ESTIMATE: "border-[#D9B115] bg-[#EEC41E] text-[#38424D]",
  OSM_ESTIMATE: "border-sky-600/30 bg-sky-500/10 text-sky-800",
  DEMO: "border-[#38424D] bg-[#38424D] text-white",
};

const BADGE_LABELS: Record<Provenance, string> = {
  LIVE: "LIVE",
  VERIFIED: "Verified Catalog",
  ESTIMATE: "ESTIMATE",
  OSM_ESTIMATE: "Live Map Data · Estimate",
  DEMO: "DEMO",
};

const BADGE_DESCRIPTIONS: Record<Provenance, string> = {
  LIVE: "Real-time external schedule lookup verified within budget limits.",
  VERIFIED: "Verified curated Indian city dataset with grounded stays and attractions.",
  ESTIMATE: "Realistic INR estimate based on typical local fares, hotel tiers, and fees.",
  OSM_ESTIMATE:
    "Resolved dynamically from OpenStreetMap Nominatim/Overpass with baseline INR estimates.",
  DEMO: "Representative offline sample schedule or catalog entry, not a live booking quote.",
};

interface ProvenanceBadgeProps {
  label: Provenance;
  detail?: string;
}

export function ProvenanceBadge({ label, detail }: ProvenanceBadgeProps) {
  const displayLabel = BADGE_LABELS[label] ?? label;
  const description = detail ? `${BADGE_DESCRIPTIONS[label]} (${detail})` : BADGE_DESCRIPTIONS[label];

  return (
    <span className="group relative inline-flex">
      <span
        tabIndex={0}
        role="note"
        aria-label={`${displayLabel}: ${description}`}
        title={description}
        className={`inline-flex cursor-help items-center rounded-full border px-2.5 py-0.5 text-[11px] font-bold tracking-wide uppercase focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:ring-offset-1 focus-visible:outline-none ${BADGE_STYLES[label]}`}
      >
        {displayLabel}
      </span>
      <span
        role="tooltip"
        className="pointer-events-none absolute right-0 bottom-full z-30 mb-1.5 hidden w-56 rounded-xl bg-[#38424D] px-3 py-2 text-[11px] font-normal leading-snug tracking-normal text-white normal-case shadow-lg group-focus-within:block group-hover:block"
      >
        {description}
      </span>
    </span>
  );
}
