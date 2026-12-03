import type { Provenance } from "../types/trip";

const BADGE_STYLES: Record<Provenance, string> = {
  LIVE: "border-emerald-600/30 bg-emerald-500/15 text-emerald-800",
  ESTIMATE: "border-[#D9B115] bg-[#EEC41E] text-[#38424D]",
  DEMO: "border-[#38424D] bg-[#38424D] text-white",
};

const BADGE_DESCRIPTIONS: Record<Provenance, string> = {
  LIVE: "Real-time external schedule lookup verified within budget limits.",
  ESTIMATE: "Realistic INR estimate based on typical local fares, hotel tiers, and fees.",
  DEMO: "Representative offline sample schedule or catalog entry, not a live booking quote.",
};

interface ProvenanceBadgeProps {
  label: Provenance;
  detail?: string;
}

export function ProvenanceBadge({ label, detail }: ProvenanceBadgeProps) {
  const description = detail ? `${BADGE_DESCRIPTIONS[label]} (${detail})` : BADGE_DESCRIPTIONS[label];

  return (
    <span className="group relative inline-flex">
      <span
        tabIndex={0}
        role="note"
        aria-label={`${label}: ${description}`}
        title={description}
        className={`inline-flex cursor-help items-center rounded-full border px-2.5 py-0.5 text-[11px] font-bold tracking-wide uppercase focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:ring-offset-1 focus-visible:outline-none ${BADGE_STYLES[label]}`}
      >
        {label}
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
