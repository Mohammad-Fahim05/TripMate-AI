import { Info } from "lucide-react";
import { useState } from "react";
import type { Provenance, ProvenanceKind } from "../types/trip";

const KIND_LABELS: Record<ProvenanceKind, string> = {
  LIVE_API: "Live API",
  CACHED_API: "Cached API",
  COMPUTED: "Computed",
  UNAVAILABLE: "Unavailable",
};

const KIND_STYLES: Record<ProvenanceKind, string> = {
  LIVE_API: "border-emerald-600/30 bg-emerald-500/15 text-emerald-800",
  CACHED_API: "border-[#EEC41E]/80 bg-[#EEC41E]/15 text-[#8A6D05]",
  COMPUTED: "border-slate-300 bg-slate-100 text-[#38424D]",
  UNAVAILABLE: "border-sky-300 bg-sky-50 text-sky-800",
};

const KIND_DEFAULT_NOTES: Record<ProvenanceKind, string> = {
  LIVE_API: "Retrieved directly from live travel or geo provider APIs.",
  CACHED_API: "Served from SQLite API cache within active TTL window.",
  COMPUTED: "Calculated deterministically with Python Decimal math from grounded inputs.",
  UNAVAILABLE: "Price or fee not published by upstream provider; confirm on-site.",
};

interface ProvenanceKindBadgeProps {
  kind: ProvenanceKind;
  calculationNote?: string;
}

export function ProvenanceKindBadge({ kind, calculationNote }: ProvenanceKindBadgeProps) {
  const [open, setOpen] = useState(false);
  const label = KIND_LABELS[kind];
  const tooltipText =
    calculationNote && calculationNote.trim().length > 0
      ? calculationNote
      : KIND_DEFAULT_NOTES[kind];

  return (
    <span className="group relative inline-flex items-center">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        onBlur={() => setOpen(false)}
        aria-expanded={open}
        aria-label={`${label}: ${tooltipText}`}
        title={tooltipText}
        className={`inline-flex cursor-pointer items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold transition focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none ${KIND_STYLES[kind]}`}
      >
        <span>{label}</span>
        <Info className="h-2.5 w-2.5 shrink-0 opacity-80" />
      </button>
      <span
        role="tooltip"
        className={`pointer-events-none absolute right-0 bottom-full z-30 mb-1.5 w-60 rounded-xl bg-[#38424D] px-3 py-2 text-[11px] font-normal leading-snug text-white shadow-lg ${
          open ? "block" : "hidden group-focus-within:block group-hover:block"
        }`}
      >
        {tooltipText}
      </span>
    </span>
  );
}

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
