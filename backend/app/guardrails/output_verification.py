"""Five-stage agent output verification, grounding, sanitization, and fallbacks."""

import json
import re
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app.agents.hotel_pricing import compute_seasonal_hotel_rates
from app.agents.scorer import score_hotel_options
from app.core.decimal_utils import ceil_div, quantize_inr
from app.guardrails.input_guardrails import TokenBudgetExceededError
from app.schemas.agents import (
    FinalProseOutput,
    HotelOptionSummary,
    HotelSelectionOutput,
    ItineraryDraftOutput,
    TransportSelectionOutput,
    ValidatedActivitySlot,
    ValidatedHotelPlan,
    ValidatedItineraryDay,
    ValidatedItineraryPlan,
    ValidatedTransportPlan,
)
from app.schemas.catalog import AttractionRecord, CityRecord, HotelRecord
from app.schemas.trip import BudgetSummary, ProvenanceKind, TripProfile
from app.services.context_providers import (
    RAINY_PRECIP_THRESHOLD,
    DailyWeatherForecast,
    DayContextBundle,
    is_indoor_attraction,
)
from app.services.transport_provider import TransportOption

TModel = TypeVar("TModel", bound=BaseModel)

ALLOWED_PLACEHOLDERS = frozenset({"total", "per_person", "remaining", "days", "travelers"})

_SCRIPT_RE = re.compile(r"<script\b[^>]*>.*?</script>", re.I | re.S)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((?:https?://|javascript:)[^)]+\)", re.I)
_URL_RE = re.compile(r"(https?://\S+|javascript:\S+)", re.I)
_PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")
_RAW_CURRENCY_RE = re.compile(
    r"(?:₹\s*\d|Rs\.?\s*\d|INR\s*\d|\b\d{1,3}(?:,\d{2,3})+\b|\b\d+\.\d{2}\b)",
    re.I,
)
_CURRENCY_AMOUNT_RE = re.compile(
    r"(?:₹|Rs\.?|INR|\$|USD)\s*([0-9][0-9,]*(?:\.[0-9]+)?)|"
    r"\b([0-9][0-9,]*(?:\.[0-9]+)?)\s*(?:rupees|INR)\b",
    re.I,
)

BANNED_PHRASES_ALWAYS = (
    "reservation confirmed",
    "ticket issued",
    "guaranteed price",
    "confirmed",
    "booked",
)

FIXED_FINAL_TEMPLATE = (
    "Planned {{days}}-day estimate for {{travelers}} traveler(s): "
    "estimated total INR {{total}} (INR {{per_person}} per person), "
    "with budget variance INR {{remaining}}. "
    "All fares, stay rates, and schedules reflect offline catalog estimates unless marked LIVE."
)


def sanitize_prose_text(text: str, *, allow_live_phrase: bool = False) -> tuple[str, list[str]]:
    """Strip markup/URLs and neutralize banned booking/live-price claims."""
    violations: list[str] = []
    cleaned = _SCRIPT_RE.sub("", text)
    cleaned = _MD_LINK_RE.sub(r"\1", cleaned)
    if _URL_RE.search(cleaned):
        violations.append("sanitized_url")
        cleaned = _URL_RE.sub("[link removed]", cleaned)
    if _HTML_TAG_RE.search(cleaned):
        violations.append("sanitized_html")
        cleaned = _HTML_TAG_RE.sub("", cleaned)

    phrases = list(BANNED_PHRASES_ALWAYS)
    if not allow_live_phrase:
        phrases.append("live price")

    for phrase in phrases:
        pattern = re.compile(rf"\b{re.escape(phrase)}\b", re.I)
        if pattern.search(cleaned):
            violations.append(f"banned_phrase:{phrase}")
            cleaned = pattern.sub("estimated", cleaned)

    return cleaned.strip(), violations


def parse_with_schema_retry(
    *,
    invoke_fn: Callable[[str | None], str],
    schema_cls: type[TModel],
    max_retries: int = 1,
) -> tuple[TModel | None, list[str]]:
    """Parse raw JSON strictly; retry once with Pydantic error before fallback."""
    violations: list[str] = []
    retry_feedback: str | None = None

    for attempt in range(max_retries + 1):
        try:
            raw_output = invoke_fn(retry_feedback)
            parsed_obj = json.loads(raw_output)
            validated = schema_cls.model_validate(parsed_obj)
            return validated, violations
        except (json.JSONDecodeError, ValidationError, TimeoutError, RuntimeError) as exc:
            if isinstance(exc, TokenBudgetExceededError):
                violations.append(f"token_budget_exceeded:attempt_{attempt + 1}")
                break
            kind = (
                "schema_or_json_error"
                if isinstance(exc, (json.JSONDecodeError, ValidationError))
                else "llm_call_error"
            )
            violations.append(f"{kind}:attempt_{attempt + 1}")
            retry_feedback = (
                f"Previous output was invalid ({exc}). Return valid JSON matching schema."
            )
            if attempt >= max_retries:
                break

    return None, violations


def verify_transport_selection(
    *,
    raw_selection: TransportSelectionOutput | None,
    candidates: list[TransportOption],
    preferred_mode: str,
) -> tuple[ValidatedTransportPlan, list[str]]:
    """Ground transport selection against TransportProvider options and attach Decimal fares."""
    violations: list[str] = []
    by_id = {opt.record_id: opt for opt in candidates}

    chosen: TransportOption | None = None
    rationale = "Selected top-ranked grounded transport option from deterministic policy."

    if raw_selection is not None:
        if raw_selection.selected_record_id in by_id:
            chosen = by_id[raw_selection.selected_record_id]
            allow_live = chosen.schedule_provenance == "LIVE"
            rationale, prose_violations = sanitize_prose_text(
                raw_selection.rationale, allow_live_phrase=allow_live
            )
            violations.extend(prose_violations)
        else:
            violations.append(
                f"grounding_violation:unknown_transport:{raw_selection.selected_record_id}"
            )
    else:
        violations.append("schema_fallback:transport")

    if chosen is None:
        filtered = (
            [c for c in candidates if c.mode == preferred_mode]
            if preferred_mode != "any"
            else candidates
        )
        pool = filtered if filtered else candidates
        chosen = pool[0]

    return ValidatedTransportPlan(option=chosen, rationale=rationale), violations


def compute_nightly_rate_range(
    nightly_rate_inr: Decimal,
    *,
    low_multiplier: Decimal = Decimal("0.90"),
    high_multiplier: Decimal = Decimal("1.15"),
) -> tuple[Decimal, Decimal]:
    """Compute Decimal low/high nightly hotel rate band."""
    return (
        quantize_inr(nightly_rate_inr * low_multiplier),
        quantize_inr(nightly_rate_inr * high_multiplier),
    )


def build_hotel_option_summary(
    *,
    record: HotelRecord,
    rooms_required: int,
    nights: int,
    rationale: str,
    start_date: date | None = None,
    low_multiplier: Decimal = Decimal("0.90"),
    high_multiplier: Decimal = Decimal("1.15"),
    is_selected: bool = False,
    is_cheaper_alternative: bool = False,
) -> HotelOptionSummary:
    """Build a grounded HotelOptionSummary from a HotelRecord using seasonal Decimal totals."""
    if start_date is not None:
        eff_nightly, min_night, max_night, season = compute_seasonal_hotel_rates(
            record=record,
            start_date=start_date,
            low_multiplier=low_multiplier,
            high_multiplier=high_multiplier,
        )
        season_label = season.label
        season_mult = season.multiplier
    else:
        eff_nightly = record.nightly_rate_inr
        min_night, max_night = compute_nightly_rate_range(
            eff_nightly,
            low_multiplier=low_multiplier,
            high_multiplier=high_multiplier,
        )
        season_label = "Regular Season"
        season_mult = Decimal("1.00")

    total_hotel = quantize_inr(Decimal(rooms_required) * eff_nightly * Decimal(nights))
    calc_note = (
        f"{rooms_required} room(s) × {nights} night(s) × ₹{eff_nightly}/night "
        f"({season_label}, {season_mult}×)"
    )
    return HotelOptionSummary(
        record_id=record.record_id,
        city_id=record.city_id,
        name=record.name,
        category=record.category,
        tier=record.tier,
        neighborhood=record.neighborhood,
        nightly_rate_inr=eff_nightly,
        min_nightly_rate_inr=min_night,
        max_nightly_rate_inr=max_night,
        nightly_range_inr=[min_night, max_night],
        season_label=season_label,
        season_multiplier=season_mult,
        rooms_required=rooms_required,
        nights=nights,
        total_hotel_inr=total_hotel,
        latitude=record.latitude,
        longitude=record.longitude,
        provenance=record.provenance,
        provenance_kind="ASSUMPTION_ENVELOPE",
        calculation_note=calc_note,
        source_note=record.source_note,
        rationale=rationale,
        is_selected=is_selected,
        is_cheaper_alternative=is_cheaper_alternative,
    )


def build_hotel_options_list(
    *,
    selected: ValidatedHotelPlan,
    candidates: list[HotelRecord],
    requested_tier: str,
    start_date: date | None = None,
    is_over_budget: bool = False,
    low_multiplier: Decimal = Decimal("0.90"),
    high_multiplier: Decimal = Decimal("1.15"),
    center_lat: float | None = None,
    center_lng: float | None = None,
) -> list[HotelOptionSummary]:
    """Return top 3 matching hotels in chosen tier plus 1 cheaper alternative if over budget."""
    city_candidates = [h for h in candidates if h.city_id == selected.city_id]
    tier_matches = sorted(
        (h for h in city_candidates if h.tier == requested_tier),
        key=lambda h: h.nightly_rate_inr,
    )
    selected_rec = next((h for h in city_candidates if h.record_id == selected.record_id), None)

    options: list[HotelOptionSummary] = []
    seen_ids: set[str] = set()
    if selected_rec is not None:
        options.append(
            build_hotel_option_summary(
                record=selected_rec,
                rooms_required=selected.rooms_required,
                nights=selected.nights,
                rationale=selected.rationale,
                start_date=start_date,
                low_multiplier=low_multiplier,
                high_multiplier=high_multiplier,
                is_selected=True,
                is_cheaper_alternative=False,
            )
        )
        seen_ids.add(selected_rec.record_id)

    for candidate in tier_matches:
        if len(options) >= 3:
            break
        if candidate.record_id in seen_ids:
            continue
        options.append(
            build_hotel_option_summary(
                record=candidate,
                rooms_required=selected.rooms_required,
                nights=selected.nights,
                rationale=(
                    f"Curated {candidate.tier}-tier {candidate.category.replace('_', ' ')} "
                    f"in {candidate.neighborhood}."
                ),
                start_date=start_date,
                low_multiplier=low_multiplier,
                high_multiplier=high_multiplier,
                is_cheaper_alternative=False,
            )
        )
        seen_ids.add(candidate.record_id)

    if is_over_budget:
        cheaper_pool = sorted(
            (
                h
                for h in city_candidates
                if h.record_id not in seen_ids
            ),
            key=lambda h: (h.tier != "budget", h.nightly_rate_inr),
        )
        cheaper_filtered = []
        for cand in cheaper_pool:
            summary_cand = build_hotel_option_summary(
                record=cand,
                rooms_required=selected.rooms_required,
                nights=selected.nights,
                rationale=(
                    f"Budget-saving {cand.tier}-tier alternative "
                    f"(₹{cand.nightly_rate_inr}/night base)."
                ),
                start_date=start_date,
                low_multiplier=low_multiplier,
                high_multiplier=high_multiplier,
                is_cheaper_alternative=True,
            )
            if summary_cand.nightly_rate_inr < selected.nightly_rate_inr:
                cheaper_filtered.append(summary_cand)
                break
        if cheaper_filtered:
            options.append(cheaper_filtered[0])

    if options:
        score_map = score_hotel_options(
            options,
            preset="balanced",
            center_lat=center_lat,
            center_lng=center_lng,
        )
        for opt in options:
            breakdown = score_map.get(opt.record_id)
            if breakdown is not None:
                opt.total_score = breakdown.total_score
                opt.cost_score = breakdown.cost_score
                opt.time_score = breakdown.time_score
                opt.comfort_score = breakdown.comfort_score
                opt.confidence_score = breakdown.confidence_score
                opt.preset_scores = dict(breakdown.preset_scores)

    return options


def verify_hotel_selection(
    *,
    raw_selection: HotelSelectionOutput | None,
    candidates: list[HotelRecord],
    profile: TripProfile,
    max_guests_per_room: int,
    low_multiplier: Decimal = Decimal("0.90"),
    high_multiplier: Decimal = Decimal("1.15"),
) -> tuple[ValidatedHotelPlan, list[str]]:
    """Ground hotel selection against data/hotels/hotels.json and compute Decimal total."""
    violations: list[str] = []
    by_id = {h.record_id: h for h in candidates}

    chosen: HotelRecord | None = None
    rationale = f"Selected grounded {profile.stay_tier}-tier accommodation from offline catalog."

    if raw_selection is not None:
        if raw_selection.selected_record_id in by_id:
            chosen = by_id[raw_selection.selected_record_id]
            rationale, prose_violations = sanitize_prose_text(raw_selection.rationale)
            violations.extend(prose_violations)
        else:
            violations.append(
                f"grounding_violation:unknown_hotel:{raw_selection.selected_record_id}"
            )
    else:
        violations.append("schema_fallback:hotel")

    if chosen is None:
        tier_matches = [h for h in candidates if h.tier == profile.stay_tier]
        pool = tier_matches if tier_matches else candidates
        chosen = min(pool, key=lambda h: h.nightly_rate_inr)

    rooms_required = ceil_div(profile.num_travelers, max_guests_per_room)
    eff_nightly, min_night, max_night, season = compute_seasonal_hotel_rates(
        record=chosen,
        start_date=profile.start_date,
        low_multiplier=low_multiplier,
        high_multiplier=high_multiplier,
    )
    total_hotel = quantize_inr(Decimal(rooms_required) * eff_nightly * Decimal(profile.nights))
    calc_note = (
        f"{rooms_required} room(s) × {profile.nights} night(s) × ₹{eff_nightly}/night "
        f"({season.label}, {season.multiplier}×)"
    )

    return (
        ValidatedHotelPlan(
            record_id=chosen.record_id,
            city_id=chosen.city_id,
            name=chosen.name,
            category=chosen.category,
            tier=chosen.tier,
            neighborhood=chosen.neighborhood,
            nightly_rate_inr=eff_nightly,
            min_nightly_rate_inr=min_night,
            max_nightly_rate_inr=max_night,
            nightly_range_inr=[min_night, max_night],
            season_label=season.label,
            season_multiplier=season.multiplier,
            rooms_required=rooms_required,
            nights=profile.nights,
            total_hotel_inr=total_hotel,
            latitude=chosen.latitude,
            longitude=chosen.longitude,
            provenance=chosen.provenance,
            provenance_kind="ASSUMPTION_ENVELOPE",
            calculation_note=calc_note,
            source_note=chosen.source_note,
            rationale=rationale,
        ),
        violations,
    )


_PACING_BLOCK_RE = re.compile(
    r"^blk_(local_cuisine_walk|market_stroll|leisure_rest|free_exploration)_[a-z0-9_]+$"
)

PACING_BLOCK_SPECS: dict[str, tuple[str, str]] = {
    "local_cuisine_walk": (
        "Local Cuisine & Street Food Walk",
        "Sample regional dishes and evening snacks near central neighborhoods.",
    ),
    "market_stroll": (
        "Local Bazaar & Craft Market Stroll",
        "Browse local crafts, textiles, and heritage bazaar lanes at your own pace.",
    ),
    "leisure_rest": (
        "Leisure Rest & Hotel Reset",
        "Unscheduled afternoon break to rest and recharge.",
    ),
    "free_exploration": (
        "Free Neighborhood Exploration",
        "Unstructured cafe hopping and self-guided neighborhood walk.",
    ),
}

PACING_BLOCK_ROTATION: tuple[str, ...] = (
    "local_cuisine_walk",
    "market_stroll",
    "leisure_rest",
    "free_exploration",
)


def is_valid_pacing_block_id(record_id: str) -> bool:
    """Return True if record_id matches one of the 4 canonical non-attraction block types."""
    return bool(_PACING_BLOCK_RE.match(record_id))


def resolve_pacing_block_record(
    record_id: str,
    *,
    city: CityRecord | None = None,
    city_id: str = "india",
    city_name: str = "City Center",
) -> AttractionRecord | None:
    """Synthesize a zero-fee grounded AttractionRecord for canonical non-attraction blocks."""
    match = _PACING_BLOCK_RE.match(record_id)
    if not match:
        return None
    block_type = match.group(1)
    title, default_note = PACING_BLOCK_SPECS[block_type]
    resolved_city_id = city.city_id if city is not None else city_id
    resolved_name = city.name if city is not None else city_name
    lat = city.latitude if city is not None else 26.9124
    lon = city.longitude if city is not None else 75.7873
    return AttractionRecord(
        record_id=record_id,
        city_id=resolved_city_id,
        name=title,
        category=block_type,
        neighborhood=f"{resolved_name} Center",
        entry_fee_inr=Decimal("0.00"),
        foreign_fee_inr=None,
        typical_duration_hours=Decimal("2.0"),
        closed_days=[],
        latitude=lat,
        longitude=lon,
        provenance="ESTIMATE",
        source_note=default_note,
        last_reviewed=date(2026, 12, 3),
    )


def resolve_attraction_provenance_kind(
    attraction: AttractionRecord,
    *,
    num_travelers: int,
) -> tuple[ProvenanceKind, str]:
    """Map an attraction record to its ProvenanceKind and concise calculation note."""
    if attraction.provenance == "OSM_ESTIMATE":
        if attraction.entry_fee_inr > Decimal("0.00"):
            note = (
                "Unpublished OSM gate fee — category placeholder "
                f"₹{attraction.entry_fee_inr}/person "
                f"× {num_travelers} traveler(s); confirm at ticket counter."
            )
        else:
            note = "OpenStreetMap landmark with unpublished entry fee; verify on-site."
        return "UNKNOWN", note
    if is_valid_pacing_block_id(attraction.record_id):
        return (
            "ASSUMPTION_ENVELOPE",
            "Flexible local pacing block (zero ticket fee; optional food/shopping excluded).",
        )
    if attraction.entry_fee_inr == Decimal("0.00"):
        return "RULE_BASED_ESTIMATE", "Free public entry (₹0.00 ticket tariff)."
    return (
        "RULE_BASED_ESTIMATE",
        f"Catalog entry tariff ₹{attraction.entry_fee_inr}/person × {num_travelers} traveler(s).",
    )


def build_deterministic_day_strategy_note(
    *,
    day_number: int,
    total_days: int,
    pace: str,
    weather: DailyWeatherForecast | None,
    holiday_name: str | None,
) -> str:
    """Produce a concise deterministic pacing tip grounded in day order, weather, and holidays."""
    parts: list[str] = []
    if total_days >= 2 and day_number == 1:
        parts.append(
            "Day 1 is deliberately light — arrival day, nothing heavy before afternoon check-in."
        )
    elif total_days >= 2 and day_number == total_days:
        parts.append(
            f"Day {day_number} keeps the morning focused before return departure."
        )
    else:
        parts.append(
            f"Day {day_number} follows {pace} pacing with spaced morning and afternoon windows."
        )

    if weather is not None and weather.is_rainy and weather.precip_prob is not None:
        parts.append(
            f"Wet weather likely ({weather.precip_prob}% rain) — indoor spots placed earlier."
        )
    if holiday_name:
        parts.append(f"Public holiday ({holiday_name}) — expect extra queues and verify hours.")
    return " ".join(parts)


def build_deterministic_stop_prose(
    slot: ValidatedActivitySlot,
    *,
    attraction: AttractionRecord | None,
    destination_name: str,
    weather: DailyWeatherForecast | None,
    holiday_name: str | None,
) -> tuple[str, str]:
    """Generate 2-3 grounded sentences and a concise contextual tip without invented facts."""
    is_block = is_valid_pacing_block_id(slot.attraction_record_id)
    cat_label = slot.category.replace("_", " ")
    hours_span = max(1, slot.end_hour - slot.start_hour)
    if is_block:
        narrative = (
            f"Spend {slot.start_hour:02d}:00–{slot.end_hour:02d}:00 on {slot.name.lower()} "
            f"around {slot.neighborhood} in {destination_name}. "
            f"{slot.activity_note}"
        )
    else:
        closed_note = (
            f"Closed on {', '.join(attraction.closed_days)}."
            if attraction is not None and attraction.closed_days
            else "Open across standard daytime visiting hours."
        )
        source_ctx = (
            attraction.source_note.rstrip(".")
            if attraction is not None and attraction.source_note
            else f"{destination_name} {cat_label} stop"
        )
        narrative = (
            f"Visit {slot.name} ({cat_label}) in {slot.neighborhood} from "
            f"{slot.start_hour:02d}:00 to {slot.end_hour:02d}:00 (~{hours_span}h window). "
            f"{source_ctx}. {closed_note}"
        )

    if weather is not None and weather.is_rainy and weather.precip_prob is not None:
        tip = (
            f"Weather adjustment ({weather.precip_prob}% rain): indoor stops moved earlier; "
            "carry an umbrella."
        )
    elif holiday_name:
        tip = f"{holiday_name} holiday: arrive early and confirm gate timings."
    elif slot.provenance_kind == "UNKNOWN" or slot.provenance == "OSM_ESTIMATE":
        tip = "Verify live ticket price and gate hours locally (OSM estimate)."
    elif slot.entry_fee_per_person_inr == Decimal("0.00"):
        tip = "Zero gate fee — check local transit wait times before heading out."
    else:
        tip = "Verify counter prices & same-day timings before boarding local transit."

    return narrative, tip


def _apply_day_context_and_rain_order(
    *,
    day_num: int,
    total_days: int,
    trip_date: date,
    slots: list[ValidatedActivitySlot],
    pace: str,
    destination_name: str,
    by_id: dict[str, AttractionRecord],
    day_context: DayContextBundle | None,
) -> ValidatedItineraryDay:
    """Attach weather/holiday metadata, prioritize indoor slots when rainy, and fill prose."""
    weather = day_context.weather_by_date.get(trip_date) if day_context else None
    holiday_info = day_context.holidays_by_date.get(trip_date) if day_context else None
    holiday_name = holiday_info.local_name if holiday_info is not None else None

    ordered_slots = list(slots)
    if weather is not None and weather.is_rainy and len(ordered_slots) > 1:
        windows = sorted((s.start_hour, s.end_hour) for s in ordered_slots)
        reordered = sorted(
            ordered_slots,
            key=lambda s: (0 if is_indoor_attraction(category=s.category, name=s.name) else 1),
        )
        ordered_slots = [
            s.model_copy(update={"start_hour": win_start, "end_hour": win_end})
            for s, (win_start, win_end) in zip(reordered, windows, strict=True)
        ]

    enriched_slots: list[ValidatedActivitySlot] = []
    for s in ordered_slots:
        attr = by_id.get(s.attraction_record_id)
        det_narrative, det_tip = build_deterministic_stop_prose(
            s,
            attraction=attr,
            destination_name=destination_name,
            weather=weather,
            holiday_name=holiday_name,
        )
        enriched_slots.append(
            s.model_copy(
                update={
                    "narrative": s.narrative or det_narrative,
                    "contextual_tip": s.contextual_tip or det_tip,
                }
            )
        )

    day_strategy = build_deterministic_day_strategy_note(
        day_number=day_num,
        total_days=total_days,
        pace=pace,
        weather=weather,
        holiday_name=holiday_name,
    )
    return ValidatedItineraryDay(
        day_number=day_num,
        trip_date=trip_date,
        weekday=trip_date.strftime("%A"),
        day_strategy_note=day_strategy,
        temp_max_c=weather.temp_max_c if weather is not None else None,
        temp_min_c=weather.temp_min_c if weather is not None else None,
        precip_prob=weather.precip_prob if weather is not None else None,
        holiday_name=holiday_name,
        slots=enriched_slots,
    )


def validate_and_build_itinerary(
    *,
    draft: ItineraryDraftOutput | None,
    attractions: list[AttractionRecord],
    profile: TripProfile,
    destination_city: CityRecord | None = None,
    day_context: DayContextBundle | None = None,
) -> tuple[ValidatedItineraryPlan | None, list[str], list[str]]:
    """Validate day count, zero duplicates, overlaps, closed days, and catalog grounding."""
    if draft is None:
        return None, ["Itinerary draft was invalid or missing."], ["schema_fallback:itinerary"]

    by_id = {a.record_id: a for a in attractions}
    violations: list[str] = []
    validation_errors: list[str] = []

    day_slots: dict[int, list[ValidatedActivitySlot]] = {
        day_num: [] for day_num in range(1, profile.days + 1)
    }
    seen_attraction_days: dict[str, int] = {}

    for slot in draft.slots:
        attraction = by_id.get(slot.attraction_record_id)
        if attraction is None:
            attraction = resolve_pacing_block_record(
                slot.attraction_record_id,
                city=destination_city,
                city_id=profile.destination_city_id,
                city_name=profile.destination_city_name,
            )
        if attraction is None:
            violations.append(f"grounding_violation:unknown_attraction:{slot.attraction_record_id}")
            continue

        if not (1 <= slot.day_number <= profile.days):
            validation_errors.append(f"Day {slot.day_number} out of trip bounds 1..{profile.days}.")
            continue

        if slot.attraction_record_id in seen_attraction_days:
            first_day = seen_attraction_days[slot.attraction_record_id]
            violations.append(f"duplicate_attraction:{slot.attraction_record_id}")
            validation_errors.append(
                f"Duplicate activity '{attraction.name}' ({slot.attraction_record_id}) scheduled "
                f"on days {first_day} and {slot.day_number}; zero repeats allowed across a trip."
            )
            continue
        seen_attraction_days[slot.attraction_record_id] = slot.day_number

        if slot.end_hour <= slot.start_hour:
            validation_errors.append(
                f"{attraction.name} has invalid hours {slot.start_hour}:00-{slot.end_hour}:00."
            )
            continue

        trip_date = profile.start_date + timedelta(days=slot.day_number - 1)
        weekday = trip_date.strftime("%A")
        if weekday in attraction.closed_days:
            validation_errors.append(
                f"{attraction.name} is closed on {weekday} (day {slot.day_number})."
            )
            continue

        note_clean, note_violations = sanitize_prose_text(slot.activity_note)
        violations.extend(note_violations)

        group_fee = quantize_inr(attraction.entry_fee_inr * Decimal(profile.num_travelers))
        prov_kind, calc_note = resolve_attraction_provenance_kind(
            attraction, num_travelers=profile.num_travelers
        )
        day_slots[slot.day_number].append(
            ValidatedActivitySlot(
                attraction_record_id=attraction.record_id,
                name=attraction.name,
                category=attraction.category,
                neighborhood=attraction.neighborhood,
                day_number=slot.day_number,
                trip_date=trip_date,
                start_hour=slot.start_hour,
                end_hour=slot.end_hour,
                entry_fee_per_person_inr=attraction.entry_fee_inr,
                foreign_fee_inr=attraction.foreign_fee_inr,
                group_entry_fee_inr=group_fee,
                latitude=attraction.latitude,
                longitude=attraction.longitude,
                provenance=attraction.provenance,
                provenance_kind=prov_kind,
                calculation_note=calc_note,
                activity_note=note_clean,
            )
        )

    for day_num, slots in day_slots.items():
        if not slots:
            validation_errors.append(f"Day {day_num} has no valid grounded activities.")
            continue
        slots.sort(key=lambda s: (s.start_hour, s.end_hour))
        for prev, nxt in zip(slots, slots[1:], strict=False):
            if prev.end_hour > nxt.start_hour:
                validation_errors.append(
                    f"Overlapping activities on day {day_num}: {prev.name} and {nxt.name}."
                )

    if validation_errors:
        return None, validation_errors, violations

    days_list: list[ValidatedItineraryDay] = []
    total_entry = Decimal("0.00")
    for day_num in range(1, profile.days + 1):
        trip_date = profile.start_date + timedelta(days=day_num - 1)
        slots = day_slots[day_num]
        total_entry = quantize_inr(
            total_entry + sum((s.group_entry_fee_inr for s in slots), Decimal("0.00"))
        )
        days_list.append(
            _apply_day_context_and_rain_order(
                day_num=day_num,
                total_days=profile.days,
                trip_date=trip_date,
                slots=slots,
                pace=profile.pace,
                destination_name=profile.destination_city_name,
                by_id=by_id,
                day_context=day_context,
            )
        )

    return ValidatedItineraryPlan(days=days_list, total_entry_fees_inr=total_entry), [], violations


def _build_slot_from_record(
    *,
    record: AttractionRecord,
    day_num: int,
    trip_date: date,
    start_h: int,
    end_h: int,
    num_travelers: int,
    note: str,
) -> ValidatedActivitySlot:
    group_fee = quantize_inr(record.entry_fee_inr * Decimal(num_travelers))
    prov_kind, calc_note = resolve_attraction_provenance_kind(
        record, num_travelers=num_travelers
    )
    return ValidatedActivitySlot(
        attraction_record_id=record.record_id,
        name=record.name,
        category=record.category,
        neighborhood=record.neighborhood,
        day_number=day_num,
        trip_date=trip_date,
        start_hour=start_h,
        end_hour=end_h,
        entry_fee_per_person_inr=record.entry_fee_inr,
        foreign_fee_inr=record.foreign_fee_inr,
        group_entry_fee_inr=group_fee,
        latitude=record.latitude,
        longitude=record.longitude,
        provenance=record.provenance,
        provenance_kind=prov_kind,
        calculation_note=calc_note,
        activity_note=note,
    )


def deterministic_itinerary_fallback(
    *,
    attractions: list[AttractionRecord],
    profile: TripProfile,
    warnings: list[str] | None = None,
    destination_city: CityRecord | None = None,
    day_context: DayContextBundle | None = None,
) -> ValidatedItineraryPlan:
    """Build a conflict-free unique itinerary with light arrival/departure pacing & zero repeats."""
    days_list: list[ValidatedItineraryDay] = []
    total_entry = Decimal("0.00")
    used_ids: set[str] = set()
    block_seq = 0
    by_id = {a.record_id: a for a in attractions}

    for day_num in range(1, profile.days + 1):
        trip_date = profile.start_date + timedelta(days=day_num - 1)
        weekday = trip_date.strftime("%A")
        weather = day_context.weather_by_date.get(trip_date) if day_context else None
        unused_open = [
            a
            for a in attractions
            if weekday not in a.closed_days and a.record_id not in used_ids
        ]
        if weather is not None and weather.is_rainy:
            unused_open.sort(
                key=lambda a: (0 if is_indoor_attraction(category=a.category, name=a.name) else 1)
            )

        # Pacing rules: arrival (Day 1) light afternoon; middle days >= 2 slots;
        # departure (last day when days >= 2) light morning slot.
        if profile.days == 1:
            day_windows = [(10, 12), (14, 17)]
            attraction_quota = 2
        elif day_num == 1:
            day_windows = [(14, 17)]
            attraction_quota = 1
        elif day_num == profile.days:
            day_windows = [(9, 12)]
            attraction_quota = 1
        elif profile.pace == "packed":
            day_windows = [(9, 12), (14, 17), (18, 20)]
            attraction_quota = 3
        else:
            day_windows = [(9, 12), (14, 17)]
            attraction_quota = 2

        slots: list[ValidatedActivitySlot] = []
        for idx, (start_h, end_h) in enumerate(day_windows, start=1):
            use_attraction = idx <= attraction_quota and len(unused_open) > 0
            if use_attraction:
                record = unused_open.pop(0)
                used_ids.add(record.record_id)
                note = f"Explore {record.name} ({record.neighborhood})."
            else:
                block_type = PACING_BLOCK_ROTATION[block_seq % len(PACING_BLOCK_ROTATION)]
                block_seq += 1
                block_id = f"blk_{block_type}_day{day_num}_{idx}"
                built_block = resolve_pacing_block_record(
                    block_id,
                    city=destination_city,
                    city_id=profile.destination_city_id,
                    city_name=profile.destination_city_name,
                )
                assert built_block is not None
                record = built_block
                used_ids.add(record.record_id)
                note = record.source_note

            slot_obj = _build_slot_from_record(
                record=record,
                day_num=day_num,
                trip_date=trip_date,
                start_h=start_h,
                end_h=end_h,
                num_travelers=profile.num_travelers,
                note=note,
            )
            total_entry = quantize_inr(total_entry + slot_obj.group_entry_fee_inr)
            slots.append(slot_obj)

        days_list.append(
            _apply_day_context_and_rain_order(
                day_num=day_num,
                total_days=profile.days,
                trip_date=trip_date,
                slots=slots,
                pace=profile.pace,
                destination_name=profile.destination_city_name,
                by_id=by_id,
                day_context=day_context,
            )
        )

    return ValidatedItineraryPlan(
        days=days_list,
        total_entry_fees_inr=total_entry,
        warnings=list(warnings or []),
    )


def collect_ledger_amounts(
    *,
    budget_summary: BudgetSummary,
    transport_plan: ValidatedTransportPlan | None = None,
    hotel_plan: ValidatedHotelPlan | None = None,
    itinerary_plan: ValidatedItineraryPlan | None = None,
) -> set[Decimal]:
    """Collect every authorized quantized Decimal INR figure from the plan ledger."""
    b = budget_summary.breakdown
    amounts: set[Decimal] = {
        quantize_inr(budget_summary.requested_budget_inr),
        quantize_inr(budget_summary.estimated_minimum_total_inr),
        quantize_inr(budget_summary.min_estimate_inr),
        quantize_inr(budget_summary.max_estimate_inr),
        quantize_inr(budget_summary.difference_inr),
        quantize_inr(abs(budget_summary.difference_inr)),
        quantize_inr(budget_summary.per_person_estimated_inr),
        quantize_inr(b.transport_inr),
        quantize_inr(b.hotel_inr),
        quantize_inr(b.food_inr),
        quantize_inr(b.local_transit_inr),
        quantize_inr(b.contingency_inr),
        quantize_inr(b.subtotal_inr),
        quantize_inr(b.estimated_minimum_total_inr),
    }
    if transport_plan is not None:
        opt = transport_plan.option
        amounts.add(quantize_inr(opt.one_way_group_fare_inr))
        amounts.add(quantize_inr(opt.round_trip_group_fare_inr))
        if opt.min_round_trip_inr is not None:
            amounts.add(quantize_inr(opt.min_round_trip_inr))
        if opt.max_round_trip_inr is not None:
            amounts.add(quantize_inr(opt.max_round_trip_inr))
    if hotel_plan is not None:
        amounts.add(quantize_inr(hotel_plan.nightly_rate_inr))
        amounts.add(quantize_inr(hotel_plan.total_hotel_inr))
        if hotel_plan.min_nightly_rate_inr is not None:
            amounts.add(quantize_inr(hotel_plan.min_nightly_rate_inr))
        if hotel_plan.max_nightly_rate_inr is not None:
            amounts.add(quantize_inr(hotel_plan.max_nightly_rate_inr))
    if itinerary_plan is not None:
        amounts.add(quantize_inr(itinerary_plan.total_entry_fees_inr))
        for day in itinerary_plan.days:
            for slot in day.slots:
                amounts.add(quantize_inr(slot.entry_fee_per_person_inr))
                amounts.add(quantize_inr(slot.group_entry_fee_inr))
                if slot.foreign_fee_inr is not None:
                    amounts.add(quantize_inr(slot.foreign_fee_inr))
    return amounts


def find_ungrounded_currency_figures(text: str, allowed_amounts: set[Decimal]) -> list[str]:
    """Return any currency figures in prose that are not present in the Decimal ledger."""
    if not text:
        return []
    invalid: list[str] = []
    for match in _CURRENCY_AMOUNT_RE.finditer(text):
        num_str = match.group(1) or match.group(2)
        if not num_str:
            continue
        cleaned_num = num_str.replace(",", "")
        try:
            parsed = quantize_inr(Decimal(cleaned_num))
        except Exception:
            invalid.append(match.group(0).strip())
            continue
        if parsed not in allowed_amounts:
            invalid.append(match.group(0).strip())
    return invalid


def verify_and_render_final_prose(
    *,
    prose_output: FinalProseOutput | None,
    budget_summary: BudgetSummary,
    profile: TripProfile,
    allow_live_phrase: bool = False,
    allowed_amounts: set[Decimal] | None = None,
) -> tuple[str, list[str], list[str], list[str]]:
    """Verify safe placeholder prose (no ungrounded currency digits or unknown placeholders)."""
    violations: list[str] = []
    use_fallback = prose_output is None
    template = FIXED_FINAL_TEMPLATE
    default_highlights = [
        f"{profile.origin_city_name} to {profile.destination_city_name} ({profile.days} days)",
        f"Selected {profile.stay_tier} stay tier with INR Decimal budgeting",
    ]
    default_tips = [
        "Verify attraction timings and local transit conditions before departure.",
        "Offline catalog figures are planning estimates, not live booking prices.",
    ]
    highlights = list(default_highlights)
    tips = list(default_tips)
    ledger_amounts = (
        allowed_amounts
        if allowed_amounts is not None
        else collect_ledger_amounts(budget_summary=budget_summary)
    )

    if prose_output is not None:
        cleaned_tpl, tpl_violations = sanitize_prose_text(
            prose_output.summary_template, allow_live_phrase=allow_live_phrase
        )
        violations.extend(tpl_violations)

        placeholders = set(_PLACEHOLDER_RE.findall(cleaned_tpl))
        unknown_placeholders = placeholders - ALLOWED_PLACEHOLDERS
        has_raw_currency = bool(_RAW_CURRENCY_RE.search(cleaned_tpl))

        if unknown_placeholders:
            violations.append(f"unknown_placeholders:{','.join(sorted(unknown_placeholders))}")
            use_fallback = True
        if has_raw_currency:
            violations.append("raw_currency_digits_detected")
            use_fallback = True

        cleaned_highlights: list[str] = []
        highlight_rejected = False
        for item in prose_output.highlights:
            clean_item, h_viols = sanitize_prose_text(item, allow_live_phrase=allow_live_phrase)
            violations.extend(h_viols)
            bad_nums = find_ungrounded_currency_figures(clean_item, ledger_amounts)
            if bad_nums:
                violations.append(f"ungrounded_currency_in_prose:{','.join(bad_nums)}")
                highlight_rejected = True
            cleaned_highlights.append(clean_item)

        cleaned_tips: list[str] = []
        tips_rejected = False
        for item in prose_output.travel_tips:
            clean_item, t_viols = sanitize_prose_text(item, allow_live_phrase=allow_live_phrase)
            violations.extend(t_viols)
            bad_nums = find_ungrounded_currency_figures(clean_item, ledger_amounts)
            if bad_nums:
                violations.append(f"ungrounded_currency_in_prose:{','.join(bad_nums)}")
                tips_rejected = True
            cleaned_tips.append(clean_item)

        if not use_fallback:
            template = cleaned_tpl
        if not highlight_rejected and cleaned_highlights:
            highlights = cleaned_highlights
        if not tips_rejected and cleaned_tips:
            tips = cleaned_tips
    else:
        violations.append("schema_fallback:final_response")

    replacements = {
        "total": str(budget_summary.estimated_minimum_total_inr),
        "per_person": str(budget_summary.per_person_estimated_inr),
        "remaining": str(budget_summary.difference_inr),
        "days": str(profile.days),
        "travelers": str(profile.num_travelers),
    }

    rendered = template
    for key, val in replacements.items():
        rendered = re.sub(rf"\{{\{{\s*{key}\s*\}}\}}", val, rendered)

    return rendered, highlights, tips, violations


def verify_and_apply_editorial_prose(
    *,
    itinerary: ValidatedItineraryPlan,
    prose_output: FinalProseOutput | None,
    profile: TripProfile,
    attractions_by_id: dict[str, AttractionRecord],
    allowed_amounts: set[Decimal],
    allow_live_phrase: bool = False,
) -> tuple[ValidatedItineraryPlan, list[str]]:
    """Validate LLM day_strategy_note, narrative, and contextual_tip with numeric guardrails."""
    violations: list[str] = []
    day_note_map: dict[int, str] = {}
    stop_map: dict[tuple[int, str], tuple[str, str]] = {}

    if prose_output is not None:
        for d_item in prose_output.day_strategies:
            clean_note, d_viols = sanitize_prose_text(
                d_item.day_strategy_note, allow_live_phrase=allow_live_phrase
            )
            violations.extend(d_viols)
            bad_nums = find_ungrounded_currency_figures(clean_note, allowed_amounts)
            if bad_nums:
                violations.append(f"ungrounded_currency_in_day_strategy:{','.join(bad_nums)}")
                continue
            if clean_note:
                day_note_map[d_item.day_number] = clean_note

        for s_item in prose_output.stop_narratives:
            clean_nar, n_viols = sanitize_prose_text(
                s_item.narrative, allow_live_phrase=allow_live_phrase
            )
            clean_tip, tip_viols = sanitize_prose_text(
                s_item.contextual_tip, allow_live_phrase=allow_live_phrase
            )
            violations.extend(n_viols)
            violations.extend(tip_viols)
            bad_nar_nums = find_ungrounded_currency_figures(clean_nar, allowed_amounts)
            bad_tip_nums = find_ungrounded_currency_figures(clean_tip, allowed_amounts)
            if bad_nar_nums or bad_tip_nums:
                combined = bad_nar_nums + bad_tip_nums
                violations.append(f"ungrounded_currency_in_stop_narrative:{','.join(combined)}")
                continue
            if clean_nar:
                stop_map[(s_item.day_number, s_item.attraction_record_id)] = (
                    clean_nar,
                    clean_tip,
                )

    updated_days: list[ValidatedItineraryDay] = []
    for day in itinerary.days:
        weather = (
            DailyWeatherForecast(
                trip_date=day.trip_date,
                temp_max_c=day.temp_max_c,
                temp_min_c=day.temp_min_c,
                precip_prob=day.precip_prob,
            )
            if day.temp_max_c is not None or day.precip_prob is not None
            else None
        )
        det_day_note = day.day_strategy_note or build_deterministic_day_strategy_note(
            day_number=day.day_number,
            total_days=profile.days,
            pace=profile.pace,
            weather=weather,
            holiday_name=day.holiday_name,
        )
        final_day_note = day_note_map.get(day.day_number, det_day_note)

        updated_slots: list[ValidatedActivitySlot] = []
        for slot in day.slots:
            attr = attractions_by_id.get(slot.attraction_record_id)
            det_nar, det_tip = build_deterministic_stop_prose(
                slot,
                attraction=attr,
                destination_name=profile.destination_city_name,
                weather=weather,
                holiday_name=day.holiday_name,
            )
            llm_pair = stop_map.get((day.day_number, slot.attraction_record_id))
            final_nar = (
                llm_pair[0]
                if llm_pair is not None and llm_pair[0]
                else (slot.narrative or det_nar)
            )
            final_tip = (
                llm_pair[1]
                if llm_pair is not None and llm_pair[1]
                else (slot.contextual_tip or det_tip)
            )
            # Always keep rain adjustment tip visible on rainy days (>= 60% precipitation)
            if (
                day.precip_prob is not None
                and day.precip_prob >= RAINY_PRECIP_THRESHOLD
                and "rain" not in final_tip.lower()
                and "weather" not in final_tip.lower()
            ):
                final_tip = det_tip
            updated_slots.append(
                slot.model_copy(
                    update={"narrative": final_nar, "contextual_tip": final_tip}
                )
            )

        updated_days.append(
            day.model_copy(
                update={"day_strategy_note": final_day_note, "slots": updated_slots}
            )
        )

    return (
        ValidatedItineraryPlan(
            days=updated_days,
            total_entry_fees_inr=itinerary.total_entry_fees_inr,
            warnings=list(itinerary.warnings),
        ),
        violations,
    )
