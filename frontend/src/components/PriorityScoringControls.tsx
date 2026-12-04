import type { ScoringPreset } from "../types/trip";
import { type ScoreableOptionFields, resolveOptionScoreForPreset } from "../utils/scoring";

const PRESET_OPTIONS: { value: ScoringPreset; label: string }[] = [
  { value: "balanced", label: "Balanced" },
  { value: "cheapest", label: "Cheapest" },
  { value: "fastest", label: "Fastest" },
];

export function PriorityPresetToggle({
  preset,
  onChange,
}: {
  preset: ScoringPreset;
  onChange: (next: ScoringPreset) => void;
}) {
  return (
    <div
      role="group"
      aria-label="Option sorting priority preset"
      className="no-print inline-flex items-center rounded-full border border-[#DBDBDB] bg-[#F9FAFB] p-0.5"
    >
      {PRESET_OPTIONS.map((item) => {
        const active = preset === item.value;
        return (
          <button
            key={item.value}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(item.value)}
            className={`rounded-full px-3 py-1 text-[11px] font-semibold transition focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none ${
              active
                ? "bg-[#38424D] text-white shadow-xs"
                : "text-[#38424D] hover:bg-[#EEC41E]/25"
            }`}
          >
            {item.label}
          </button>
        );
      })}
    </div>
  );
}

function formatScoreInt(raw: string | number | undefined): string {
  if (raw === undefined || raw === "") {
    return "—";
  }
  const num = Number(raw);
  return Number.isFinite(num) ? String(Math.round(num)) : "—";
}

export function OptionScoreBreakdown({
  item,
  preset,
}: {
  item: ScoreableOptionFields;
  preset: ScoringPreset;
}) {
  const activeScore = resolveOptionScoreForPreset(item, preset);
  const hasComponents =
    item.cost_score !== undefined ||
    item.time_score !== undefined ||
    item.comfort_score !== undefined ||
    item.confidence_score !== undefined;

  if (activeScore === null && !hasComponents) {
    return null;
  }

  return (
    <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[10px] text-[#747E88]">
      {activeScore !== null ? (
        <span className="rounded-full bg-[#38424D]/10 px-2 py-0.5 font-mono font-bold text-[#38424D]">
          Score {Math.round(activeScore)}
        </span>
      ) : null}
      {hasComponents ? (
        <span className="font-mono">
          Cost {formatScoreInt(item.cost_score)} · Time {formatScoreInt(item.time_score)} · Comfort{" "}
          {formatScoreInt(item.comfort_score)} · Confidence {formatScoreInt(item.confidence_score)}
        </span>
      ) : null}
    </div>
  );
}
