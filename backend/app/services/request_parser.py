"""Deterministic & Gemini-assisted trip request parser supporting form and NL inputs."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import ValidationError

from app.core.decimal_utils import quantize_inr, to_decimal
from app.providers.gemini import GeminiProvider
from app.schemas.catalog import TripCatalog
from app.schemas.trip import DietaryTag, TripProfile
from app.services.dietary import (
    DietaryPreferenceError,
    canonical_order,
    extract_dietary_tags_from_text,
    normalize_dietary_tags,
)

REQUIRED_FIELDS = (
    "origin_city",
    "destination_city",
    "start_date",
    "end_date",
    "num_travelers",
    "total_budget_inr",
)


class RequestParseError(ValueError):
    """Raised when a trip request has missing required fields or invalid constraints."""

    def __init__(
        self,
        *,
        missing_fields: list[str],
        invalid_fields: dict[str, str],
    ) -> None:
        self.missing_fields = missing_fields
        self.invalid_fields = invalid_fields

        parts: list[str] = []
        if missing_fields:
            parts.append(f"Missing required fields: {', '.join(missing_fields)}")
        if invalid_fields:
            details = "; ".join(f"{k}: {v}" for k, v in invalid_fields.items())
            parts.append(f"Invalid fields: {details}")
        super().__init__(" | ".join(parts) if parts else "Invalid trip request")


def _slugify_city(raw_name: str) -> tuple[str, str]:
    cleaned = " ".join(raw_name.strip().split())
    slug = re.sub(r"[^a-z0-9]+", "_", cleaned.lower()).strip("_") or "city"
    display = cleaned if any(ch.isupper() for ch in cleaned) else cleaned.title()
    return slug, display


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    return isinstance(value, str) and not value.strip()


def _parse_iso_date(raw: Any, field_name: str, invalid: dict[str, str]) -> date | None:
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str):
        try:
            return date.fromisoformat(raw.strip())
        except ValueError:
            invalid[field_name] = f"Expected ISO date YYYY-MM-DD, got {raw!r}"
            return None
    invalid[field_name] = f"Expected ISO date string YYYY-MM-DD, got {type(raw).__name__}"
    return None


def _normalize_aliases(raw: Mapping[str, Any]) -> dict[str, Any]:
    normalized = dict(raw)
    if _is_missing(normalized.get("origin_city")) and not _is_missing(normalized.get("origin")):
        normalized["origin_city"] = normalized["origin"]
    if _is_missing(normalized.get("destination_city")) and not _is_missing(
        normalized.get("destination")
    ):
        normalized["destination_city"] = normalized["destination"]
    alt_travelers = (
        normalized.get("passengers")
        if normalized.get("passengers") is not None
        else normalized.get("travelers")
    )
    if (
        normalized.get("num_travelers") is None
        or (normalized.get("num_travelers") == 1 and alt_travelers is not None)
    ) and alt_travelers is not None:
        normalized["num_travelers"] = alt_travelers
    if _is_missing(normalized.get("total_budget_inr")) and not _is_missing(
        normalized.get("budget_inr")
    ):
        normalized["total_budget_inr"] = normalized["budget_inr"]
    if not _is_missing(normalized.get("hotel_tier")):
        normalized["stay_tier"] = str(normalized["hotel_tier"]).strip().lower()
    elif isinstance(normalized.get("stay_tier"), str):
        normalized["stay_tier"] = normalized["stay_tier"].strip().lower()
    if normalized.get("allow_over_budget") is not None:
        normalized["continue_anyway"] = bool(normalized.get("continue_anyway", False)) or bool(
            normalized["allow_over_budget"]
        )
    raw_prefs = normalized.get("preferences")
    if isinstance(raw_prefs, str):
        parsed_prefs = [p.strip() for p in raw_prefs.split(",") if p.strip()]
        normalized["preferences"] = parsed_prefs
        if not normalized.get("interests"):
            normalized["interests"] = parsed_prefs
    elif not normalized.get("interests") and raw_prefs:
        normalized["interests"] = raw_prefs
    return normalized


def parse_trip_request(
    payload: Mapping[str, Any] | str,
    catalog: TripCatalog | None = None,
    *,
    gemini_provider: GeminiProvider | None = None,
) -> TripProfile:
    """Parse structured fields (canonical or UI aliases) or natural-language prompt text."""
    working: dict[str, Any] = (
        {"prompt": payload} if isinstance(payload, str) else _normalize_aliases(payload)
    )

    nl_prompt = str(working.get("prompt") or "").strip()
    if nl_prompt and any(
        _is_missing(working.get(f))
        for f in ("origin_city", "destination_city", "start_date", "end_date", "total_budget_inr")
    ):
        parser = gemini_provider or GeminiProvider(llm_provider="fake")
        try:
            parsed_nl = parser.parse_trip_request(nl_prompt)
        except (ValueError, ValidationError, RuntimeError) as exc:
            raise RequestParseError(
                missing_fields=[],
                invalid_fields={"prompt": str(exc)},
            ) from exc
        if _is_missing(working.get("origin_city")):
            working["origin_city"] = parsed_nl.origin
        if _is_missing(working.get("destination_city")):
            working["destination_city"] = parsed_nl.destination
        if _is_missing(working.get("start_date")):
            working["start_date"] = parsed_nl.start_date.isoformat()
        if _is_missing(working.get("end_date")):
            working["end_date"] = parsed_nl.end_date.isoformat()
        if working.get("passengers") is None and working.get("num_travelers") in (None, 1):
            working["num_travelers"] = parsed_nl.passengers
        if _is_missing(working.get("total_budget_inr")):
            working["total_budget_inr"] = str(parsed_nl.budget_inr)
        if not working.get("interests") and parsed_nl.preferences:
            working["interests"] = list(parsed_nl.preferences)

    missing: list[str] = [field for field in REQUIRED_FIELDS if _is_missing(working.get(field))]
    invalid: dict[str, str] = {}

    origin_id = ""
    origin_name = ""
    if "origin_city" not in missing:
        raw_origin = str(working["origin_city"])
        matched = catalog.resolve_city(raw_origin) if catalog is not None else None
        if matched is not None:
            origin_id, origin_name = matched.city_id, matched.name
        else:
            origin_id, origin_name = _slugify_city(raw_origin)

    dest_id = ""
    dest_name = ""
    if "destination_city" not in missing:
        raw_dest = str(working["destination_city"])
        matched = catalog.resolve_city(raw_dest) if catalog is not None else None
        if matched is not None:
            dest_id, dest_name = matched.city_id, matched.name
        else:
            dest_id, dest_name = _slugify_city(raw_dest)

    if origin_id and dest_id and origin_id == dest_id:
        invalid["destination_city"] = "destination_city must be different from origin_city"

    start_date = (
        _parse_iso_date(working["start_date"], "start_date", invalid)
        if "start_date" not in missing
        else None
    )
    end_date = (
        _parse_iso_date(working["end_date"], "end_date", invalid)
        if "end_date" not in missing
        else None
    )

    if start_date is not None and start_date < date.today():
        invalid["start_date"] = "start_date cannot be in the past"

    if start_date is not None and end_date is not None:
        if end_date <= start_date:
            invalid["end_date"] = "end_date must be strictly after start_date"
        elif (end_date - start_date).days > 60:
            invalid["end_date"] = "trip duration cannot exceed 60 nights"

    num_travelers: int | None = None
    if "num_travelers" not in missing:
        raw_travelers = working["num_travelers"]
        if isinstance(raw_travelers, (bool, float)):
            invalid["num_travelers"] = "num_travelers must be an integer >= 1"
        else:
            try:
                parsed_travelers = int(raw_travelers)
                if parsed_travelers < 1 or parsed_travelers > 20:
                    invalid["num_travelers"] = "num_travelers must be between 1 and 20"
                else:
                    num_travelers = parsed_travelers
            except (TypeError, ValueError):
                invalid["num_travelers"] = f"Invalid integer for num_travelers: {raw_travelers!r}"

    total_budget_inr: Decimal | None = None
    if "total_budget_inr" not in missing:
        try:
            parsed_budget = quantize_inr(
                to_decimal(working["total_budget_inr"], field_name="total_budget_inr")
            )
            if parsed_budget <= Decimal("0.00"):
                invalid["total_budget_inr"] = "total_budget_inr must be greater than 0"
            else:
                total_budget_inr = parsed_budget
        except ValueError as exc:
            invalid["total_budget_inr"] = str(exc)

    dietary_preferences: list[DietaryTag] = []
    try:
        explicit_diet = normalize_dietary_tags(working.get("dietary_preferences"))
    except DietaryPreferenceError as exc:
        invalid["dietary_preferences"] = str(exc)
        explicit_diet = []
    raw_interest_text = working.get("interests") or working.get("preferences") or []
    diet_text = " ".join(
        [
            str(working.get("prompt") or ""),
            str(working.get("notes") or ""),
            *(
                [str(i) for i in raw_interest_text]
                if isinstance(raw_interest_text, list)
                else [str(raw_interest_text)]
            ),
        ]
    )
    dietary_preferences = canonical_order(
        [*explicit_diet, *extract_dietary_tags_from_text(diet_text)]
    )
    if missing or invalid:
        raise RequestParseError(missing_fields=missing, invalid_fields=invalid)

    assert start_date is not None
    assert end_date is not None
    assert num_travelers is not None
    assert total_budget_inr is not None

    try:
        raw_modes = working.get("allowed_modes")
        parsed_modes = (
            [str(m).strip().lower() for m in raw_modes if str(m).strip()]
            if isinstance(raw_modes, list)
            else None
        )
        raw_interests = working.get("interests") or working.get("preferences") or []
        interests = (
            [str(i).strip() for i in raw_interests if str(i).strip()]
            if isinstance(raw_interests, list)
            else ([str(raw_interests).strip()] if str(raw_interests).strip() else [])
        )
        return TripProfile(
            origin_city_id=origin_id,
            origin_city_name=origin_name,
            destination_city_id=dest_id,
            destination_city_name=dest_name,
            start_date=start_date,
            end_date=end_date,
            num_travelers=num_travelers,
            total_budget_inr=total_budget_inr,
            stay_tier=working.get("stay_tier", "budget"),
            transport_preference=working.get("transport_preference", "any"),
            allowed_modes=parsed_modes,
            pace=working.get("pace", "balanced"),
            continue_anyway=bool(working.get("continue_anyway", False)),
            interests=interests,
            dietary_preferences=dietary_preferences,
        )
    except ValidationError as exc:
        field_errors = {
            ".".join(str(loc) for loc in err["loc"]): err["msg"] for err in exc.errors()
        }
        raise RequestParseError(missing_fields=[], invalid_fields=field_errors) from exc
