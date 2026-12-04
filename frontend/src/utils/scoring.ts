import type {
  HotelOptionSummary,
  RankedTransportOption,
  ScoringPreset,
} from "../types/trip";

export interface ScoreableOptionFields {
  total_score?: string;
  cost_score?: string;
  time_score?: string;
  comfort_score?: string;
  confidence_score?: string;
  preset_scores?: Record<ScoringPreset, string>;
}

export function resolveOptionScoreForPreset(
  item: ScoreableOptionFields,
  preset: ScoringPreset
): number | null {
  const fromMap = item.preset_scores?.[preset];
  if (fromMap !== undefined && fromMap !== "") {
    const num = Number(fromMap);
    return Number.isFinite(num) ? num : null;
  }
  if (preset === "balanced" && item.total_score !== undefined && item.total_score !== "") {
    const num = Number(item.total_score);
    return Number.isFinite(num) ? num : null;
  }
  return null;
}

export function sortTransportOptionsByPreset(
  options: RankedTransportOption[],
  preset: ScoringPreset
): RankedTransportOption[] {
  return [...options].sort((a, b) => {
    const scoreA = resolveOptionScoreForPreset(a, preset);
    const scoreB = resolveOptionScoreForPreset(b, preset);
    if (scoreA !== null && scoreB !== null && scoreA !== scoreB) {
      return scoreB - scoreA;
    }
    if (preset === "cheapest") {
      const diff =
        Number(a.option.round_trip_group_fare_inr) - Number(b.option.round_trip_group_fare_inr);
      if (diff !== 0) {
        return diff;
      }
    }
    if (preset === "fastest") {
      const diff = a.option.duration_minutes - b.option.duration_minutes;
      if (diff !== 0) {
        return diff;
      }
    }
    return a.rank - b.rank;
  });
}

export function sortHotelOptionsByPreset(
  options: HotelOptionSummary[],
  preset: ScoringPreset
): HotelOptionSummary[] {
  return [...options].sort((a, b) => {
    const scoreA = resolveOptionScoreForPreset(a, preset);
    const scoreB = resolveOptionScoreForPreset(b, preset);
    if (scoreA !== null && scoreB !== null && scoreA !== scoreB) {
      return scoreB - scoreA;
    }
    if (preset === "cheapest") {
      const diff = Number(a.total_hotel_inr) - Number(b.total_hotel_inr);
      if (diff !== 0) {
        return diff;
      }
    }
    if (a.is_selected !== b.is_selected) {
      return a.is_selected ? -1 : 1;
    }
    return Number(a.total_hotel_inr) - Number(b.total_hotel_inr);
  });
}
