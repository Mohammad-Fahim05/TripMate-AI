import type { Provenance } from "../types/trip";

const BADGE_STYLES: Record<Provenance, string> = {
  LIVE: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
  ESTIMATE: "border-amber-500/40 bg-amber-500/15 text-amber-300",
  DEMO: "border-sky-500/40 bg-sky-500/15 text-sky-300",
};

export function ProvenanceBadge({ label }: { label: Provenance }) {
  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-[11px] font-semibold tracking-wide ${BADGE_STYLES[label]}`}
    >
      {label}
    </span>
  );
}
