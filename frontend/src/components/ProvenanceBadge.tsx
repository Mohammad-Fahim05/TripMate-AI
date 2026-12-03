import type { Provenance } from "../types/trip";

const BADGE_STYLES: Record<Provenance, string> = {
  LIVE: "border-emerald-600/30 bg-emerald-500/15 text-emerald-700",
  ESTIMATE: "border-[#D9B115] bg-[#EEC41E] text-[#38424D]",
  DEMO: "border-[#38424D] bg-[#38424D] text-white",
};

export function ProvenanceBadge({ label }: { label: Provenance }) {
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-semibold tracking-wide uppercase ${BADGE_STYLES[label]}`}
    >
      {label}
    </span>
  );
}
