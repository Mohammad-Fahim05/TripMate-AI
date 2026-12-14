"""Grounded, diet-verified restaurant recommendations for the Food Agent.

Invariants enforced here (independent of what the LLM returns):
1. Every pick's ``record_id`` exists in the search results handed to the agent.
2. Every pick carries explicit listing evidence for *all* requested dietary tags.
3. Notes never contain digits, prices, URLs, markup, or dietary claims beyond evidence.
4. Shortfalls are reported via ``status`` + ``notices``; gaps are never padded.
"""

from __future__ import annotations

import re

from app.guardrails.input_guardrails import sanitize_external_place_text
from app.guardrails.output_verification import sanitize_prose_text
from app.providers.geoapify import RestaurantPlace
from app.schemas.agents import (
    FoodRecommendations,
    FoodSelectionOutput,
    FoodStatus,
    RestaurantPick,
)
from app.schemas.trip import DietaryTag
from app.services.dietary import (
    DIETARY_LABELS,
    describe_tags,
    matched_tags,
    venue_satisfies_all,
)

MIN_FOOD_PICKS = 2
MAX_FOOD_PICKS = 6
MAX_NOTE_CHARS = 160

_DIGIT_OR_CURRENCY_RE = re.compile(r"[0-9₹$€£]")
_DIET_CLAIM_RE = re.compile(
    r"\b(vegetarian|veg|vegan|plant[- ]based|halal|kosher|gluten[- ]?free|celiac|"
    r"allergen|allergy|nut[- ]free|dairy[- ]free)\b",
    re.I,
)

NOTICE_VERIFY_DIET = (
    "Dietary tags come from public map listings (OpenStreetMap via Geoapify). "
    "Confirm with the restaurant before ordering, especially for allergies."
)
NOTICE_UNAVAILABLE = (
    "Restaurant search is unavailable right now, so no restaurants are suggested. "
    "Nothing here was guessed."
)
NOTICE_NOT_RUN = "Restaurant search was not run for this plan."
NOTICE_PRICES = "Food costs are not included in the budget estimate."


def target_pick_count(days: int) -> int:
    """How many restaurants a complete answer should contain for a trip length."""
    return max(MIN_FOOD_PICKS, min(MAX_FOOD_PICKS, days))


def filter_compliant(
    places: list[RestaurantPlace], dietary: list[DietaryTag]
) -> list[RestaurantPlace]:
    """Keep only venues whose own listing evidences every requested dietary tag."""
    return [p for p in places if venue_satisfies_all(p.diet_evidence, dietary)]


def deterministic_note(place: RestaurantPlace, dietary: list[DietaryTag]) -> str:
    """Factual note built only from fields present in the search result."""
    parts: list[str] = []
    if place.cuisine:
        parts.append(f"{place.cuisine.title()} cuisine")
    matches = matched_tags(place.diet_evidence, dietary)
    if matches:
        labels = ", ".join(DIETARY_LABELS[t].lower() for t in matches)
        parts.append(f"listed with {labels} options")
    if not parts:
        parts.append("Listed in local search results")
    return "; ".join(parts) + "."


def _verified_note(raw_note: str, place: RestaurantPlace, dietary: list[DietaryTag]) -> str:
    """Accept an LLM note only if it adds no numbers, links, or unsupported diet claims."""
    cleaned, violations = sanitize_prose_text(raw_note or "")
    cleaned = sanitize_external_place_text(cleaned, max_length=MAX_NOTE_CHARS)
    if (
        not cleaned
        or violations
        or _DIGIT_OR_CURRENCY_RE.search(cleaned)
        or _DIET_CLAIM_RE.search(cleaned)
    ):
        return deterministic_note(place, dietary)
    return cleaned


def _to_pick(place: RestaurantPlace, note: str, dietary: list[DietaryTag]) -> RestaurantPick:
    return RestaurantPick(
        record_id=place.place_id,
        name=place.name,
        cuisine=place.cuisine,
        address=place.address,
        latitude=place.lat,
        longitude=place.lng,
        opening_hours_text=place.opening_hours,
        dietary_matches=matched_tags(place.diet_evidence, dietary),
        note=note,
        source=place.source,
        retrieved_at=place.retrieved_at,
        provenance_kind=place.provenance_kind,
    )


def build_food_recommendations(
    *,
    selection: FoodSelectionOutput | None,
    candidates: list[RestaurantPlace] | None,
    dietary: list[DietaryTag],
    search_ok: bool,
    days: int,
) -> tuple[FoodRecommendations, list[str]]:
    """Verify an (optional) LLM selection and build grounded recommendations.

    ``candidates=None`` means the search never ran; ``search_ok=False`` means it failed.
    Returns the recommendations plus guardrail violation codes for the audit log.
    """
    target = target_pick_count(days)
    violations: list[str] = []
    base_notices: list[str] = [NOTICE_PRICES]
    if dietary:
        base_notices.insert(0, NOTICE_VERIFY_DIET)

    if candidates is None or (not search_ok and not candidates):
        return (
            FoodRecommendations(
                status="unavailable",
                dietary_preferences=dietary,
                target_count=target,
                notices=[NOTICE_NOT_RUN if candidates is None else NOTICE_UNAVAILABLE],
            ),
            violations,
        )

    compliant = filter_compliant(candidates, dietary)
    dropped = len(candidates) - len(compliant)
    if dropped:
        violations.append(f"dietary_filter_dropped:{dropped}")

    if not compliant:
        diet_text = describe_tags(dietary)
        message = (
            f"No restaurants in the search results are listed as {diet_text}. "
            "We did not substitute places that might not meet your requirements."
            if dietary
            else "The restaurant search returned no usable results for this destination."
        )
        return (
            FoodRecommendations(
                status="no_matches",
                dietary_preferences=dietary,
                target_count=target,
                candidates_considered=len(candidates),
                notices=[message, *base_notices],
            ),
            violations,
        )

    by_id = {p.place_id: p for p in compliant}
    all_ids = {p.place_id for p in candidates}
    picks: list[RestaurantPick] = []
    used: set[str] = set()

    if selection is not None:
        for item in selection.selections:
            rec_id = item.record_id.strip()
            if rec_id in used:
                violations.append("duplicate_food_pick")
                continue
            place = by_id.get(rec_id)
            if place is None:
                code = "dietary_violation" if rec_id in all_ids else "grounding_violation"
                violations.append(f"{code}:food_record_id")
                continue
            picks.append(_to_pick(place, _verified_note(item.note, place, dietary), dietary))
            used.add(rec_id)
            if len(picks) >= target:
                break

    if len(picks) < target:
        for place in compliant:
            if len(picks) >= target:
                break
            if place.place_id in used:
                continue
            picks.append(_to_pick(place, deterministic_note(place, dietary), dietary))
            used.add(place.place_id)
        if selection is not None and picks:
            violations.append("food_picks_topped_up_deterministically")

    status: FoodStatus = "complete" if len(picks) >= target else "partial"
    notices = list(base_notices)
    if status == "partial":
        diet_suffix = f" listed as {describe_tags(dietary)}" if dietary else ""
        notices.insert(
            0,
            f"Only {len(picks)} of {target} suggested restaurants could be found{diet_suffix} "
            "in the search results. We did not fill the gap with unverified places.",
        )
    return (
        FoodRecommendations(
            status=status,
            dietary_preferences=dietary,
            picks=picks,
            target_count=target,
            candidates_considered=len(candidates),
            notices=notices,
        ),
        violations,
    )
