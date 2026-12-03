"""Five-stage agent output verification, grounding, sanitization, and fallbacks."""

import json
import re
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app.core.decimal_utils import ceil_div, quantize_inr
from app.schemas.agents import (
    FinalProseOutput,
    HotelSelectionOutput,
    ItineraryDraftOutput,
    TransportSelectionOutput,
    ValidatedActivitySlot,
    ValidatedHotelPlan,
    ValidatedItineraryDay,
    ValidatedItineraryPlan,
    ValidatedTransportPlan,
)
from app.schemas.catalog import AttractionRecord, HotelRecord
from app.schemas.trip import BudgetSummary, TripProfile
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
    rationale = "Selected lowest-cost grounded transport option from offline catalog."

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
        chosen = min(pool, key=lambda opt: opt.round_trip_group_fare_inr)

    return ValidatedTransportPlan(option=chosen, rationale=rationale), violations


def verify_hotel_selection(
    *,
    raw_selection: HotelSelectionOutput | None,
    candidates: list[HotelRecord],
    profile: TripProfile,
    max_guests_per_room: int,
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
    total_hotel = quantize_inr(
        Decimal(rooms_required) * chosen.nightly_rate_inr * Decimal(profile.nights)
    )

    return (
        ValidatedHotelPlan(
            record_id=chosen.record_id,
            city_id=chosen.city_id,
            name=chosen.name,
            category=chosen.category,
            tier=chosen.tier,
            neighborhood=chosen.neighborhood,
            nightly_rate_inr=chosen.nightly_rate_inr,
            rooms_required=rooms_required,
            nights=profile.nights,
            total_hotel_inr=total_hotel,
            latitude=chosen.latitude,
            longitude=chosen.longitude,
            provenance=chosen.provenance,
            source_note=chosen.source_note,
            rationale=rationale,
        ),
        violations,
    )


def validate_and_build_itinerary(
    *,
    draft: ItineraryDraftOutput | None,
    attractions: list[AttractionRecord],
    profile: TripProfile,
) -> tuple[ValidatedItineraryPlan | None, list[str], list[str]]:
    """Deterministically validate day count, overlaps, closed days, and catalog grounding."""
    if draft is None:
        return None, ["Itinerary draft was invalid or missing."], ["schema_fallback:itinerary"]

    by_id = {a.record_id: a for a in attractions}
    violations: list[str] = []
    validation_errors: list[str] = []

    day_slots: dict[int, list[ValidatedActivitySlot]] = {
        day_num: [] for day_num in range(1, profile.days + 1)
    }

    for slot in draft.slots:
        attraction = by_id.get(slot.attraction_record_id)
        if attraction is None:
            violations.append(f"grounding_violation:unknown_attraction:{slot.attraction_record_id}")
            continue

        if not (1 <= slot.day_number <= profile.days):
            validation_errors.append(f"Day {slot.day_number} out of trip bounds 1..{profile.days}.")
            continue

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
                group_entry_fee_inr=group_fee,
                latitude=attraction.latitude,
                longitude=attraction.longitude,
                provenance=attraction.provenance,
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
            ValidatedItineraryDay(
                day_number=day_num,
                trip_date=trip_date,
                weekday=trip_date.strftime("%A"),
                slots=slots,
            )
        )

    return ValidatedItineraryPlan(days=days_list, total_entry_fees_inr=total_entry), [], violations


def deterministic_itinerary_fallback(
    *,
    attractions: list[AttractionRecord],
    profile: TripProfile,
    warnings: list[str] | None = None,
) -> ValidatedItineraryPlan:
    """Build a conflict-free deterministic itinerary respecting closed days."""
    days_list: list[ValidatedItineraryDay] = []
    total_entry = Decimal("0.00")
    used_ids: set[str] = set()

    for day_num in range(1, profile.days + 1):
        trip_date = profile.start_date + timedelta(days=day_num - 1)
        weekday = trip_date.strftime("%A")
        open_attractions = [a for a in attractions if weekday not in a.closed_days]
        if not open_attractions:
            open_attractions = list(attractions)

        unused_first = [a for a in open_attractions if a.record_id not in used_ids]
        pool = unused_first if unused_first else open_attractions

        chosen_for_day = pool[:2] if len(pool) >= 2 else pool[:1]
        slots: list[ValidatedActivitySlot] = []
        hour_windows = [(9, 12), (14, 17)]
        for idx, attraction in enumerate(chosen_for_day):
            used_ids.add(attraction.record_id)
            start_h, end_h = hour_windows[idx]
            group_fee = quantize_inr(attraction.entry_fee_inr * Decimal(profile.num_travelers))
            total_entry = quantize_inr(total_entry + group_fee)
            slots.append(
                ValidatedActivitySlot(
                    attraction_record_id=attraction.record_id,
                    name=attraction.name,
                    category=attraction.category,
                    neighborhood=attraction.neighborhood,
                    day_number=day_num,
                    trip_date=trip_date,
                    start_hour=start_h,
                    end_hour=end_h,
                    entry_fee_per_person_inr=attraction.entry_fee_inr,
                    group_entry_fee_inr=group_fee,
                    latitude=attraction.latitude,
                    longitude=attraction.longitude,
                    provenance=attraction.provenance,
                    activity_note=f"Explore {attraction.name} ({attraction.neighborhood}).",
                )
            )

        days_list.append(
            ValidatedItineraryDay(
                day_number=day_num,
                trip_date=trip_date,
                weekday=weekday,
                slots=slots,
            )
        )

    return ValidatedItineraryPlan(
        days=days_list,
        total_entry_fees_inr=total_entry,
        warnings=list(warnings or []),
    )


def verify_and_render_final_prose(
    *,
    prose_output: FinalProseOutput | None,
    budget_summary: BudgetSummary,
    profile: TripProfile,
    allow_live_phrase: bool = False,
) -> tuple[str, list[str], list[str], list[str]]:
    """Verify safe placeholder prose (no raw currency digits or unknown placeholders)."""
    violations: list[str] = []
    use_fallback = prose_output is None
    template = FIXED_FINAL_TEMPLATE
    highlights = [
        f"{profile.origin_city_name} to {profile.destination_city_name} ({profile.days} days)",
        f"Selected {profile.stay_tier} stay tier with INR Decimal budgeting",
    ]
    tips = [
        "Verify attraction timings and local transit conditions before departure.",
        "Offline catalog figures are planning estimates, not live booking prices.",
    ]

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

        if not use_fallback:
            template = cleaned_tpl

        highlights = [
            sanitize_prose_text(h, allow_live_phrase=allow_live_phrase)[0]
            for h in prose_output.highlights
        ]
        tips = [
            sanitize_prose_text(t, allow_live_phrase=allow_live_phrase)[0]
            for t in prose_output.travel_tips
        ]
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
