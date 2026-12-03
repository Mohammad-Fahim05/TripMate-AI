"""Deterministic trip request parser with explicit missing/invalid field reporting."""

from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import ValidationError

from app.core.decimal_utils import quantize_inr, to_decimal
from app.schemas.trip import TripProfile
from app.services.catalog_service import TripCatalog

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


def parse_trip_request(payload: Mapping[str, Any], catalog: TripCatalog) -> TripProfile:
    """Parse and validate a raw trip request against the 8-city offline catalog.

    Never silently defaults missing required fields such as dates or budget.
    """
    missing: list[str] = [field for field in REQUIRED_FIELDS if _is_missing(payload.get(field))]
    invalid: dict[str, str] = {}

    supported_names = ", ".join(c.name for c in catalog.cities)

    origin_city = None
    if "origin_city" not in missing:
        origin_city = catalog.resolve_city(str(payload["origin_city"]))
        if origin_city is None:
            invalid["origin_city"] = (
                f"Unsupported city {payload['origin_city']!r}. Supported: {supported_names}"
            )

    destination_city = None
    if "destination_city" not in missing:
        destination_city = catalog.resolve_city(str(payload["destination_city"]))
        if destination_city is None:
            invalid["destination_city"] = (
                f"Unsupported city {payload['destination_city']!r}. Supported: {supported_names}"
            )

    if (
        origin_city is not None
        and destination_city is not None
        and origin_city.city_id == destination_city.city_id
    ):
        invalid["destination_city"] = "destination_city must be different from origin_city"

    start_date = (
        _parse_iso_date(payload["start_date"], "start_date", invalid)
        if "start_date" not in missing
        else None
    )
    end_date = (
        _parse_iso_date(payload["end_date"], "end_date", invalid)
        if "end_date" not in missing
        else None
    )

    if start_date is not None and start_date < date.today():
        invalid["start_date"] = "start_date cannot be in the past"

    if start_date is not None and end_date is not None:
        if end_date <= start_date:
            invalid["end_date"] = "end_date must be strictly after start_date"
        elif (end_date - start_date).days > 30:
            invalid["end_date"] = "trip duration cannot exceed 30 nights"

    num_travelers: int | None = None
    if "num_travelers" not in missing:
        raw_travelers = payload["num_travelers"]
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
                to_decimal(payload["total_budget_inr"], field_name="total_budget_inr")
            )
            if parsed_budget <= Decimal("0.00"):
                invalid["total_budget_inr"] = "total_budget_inr must be greater than 0"
            else:
                total_budget_inr = parsed_budget
        except ValueError as exc:
            invalid["total_budget_inr"] = str(exc)

    if missing or invalid:
        raise RequestParseError(missing_fields=missing, invalid_fields=invalid)

    assert origin_city is not None
    assert destination_city is not None
    assert start_date is not None
    assert end_date is not None
    assert num_travelers is not None
    assert total_budget_inr is not None

    try:
        raw_modes = payload.get("allowed_modes")
        parsed_modes = (
            [str(m).strip().lower() for m in raw_modes if str(m).strip()]
            if isinstance(raw_modes, list)
            else None
        )
        return TripProfile(
            origin_city_id=origin_city.city_id,
            origin_city_name=origin_city.name,
            destination_city_id=destination_city.city_id,
            destination_city_name=destination_city.name,
            start_date=start_date,
            end_date=end_date,
            num_travelers=num_travelers,
            total_budget_inr=total_budget_inr,
            stay_tier=payload.get("stay_tier", "budget"),
            transport_preference=payload.get("transport_preference", "any"),
            allowed_modes=parsed_modes,
            pace=payload.get("pace", "balanced"),
            continue_anyway=bool(payload.get("continue_anyway", False)),
            interests=list(payload.get("interests") or []),
        )
    except ValidationError as exc:
        field_errors = {
            ".".join(str(loc) for loc in err["loc"]): err["msg"] for err in exc.errors()
        }
        raise RequestParseError(missing_fields=[], invalid_fields=field_errors) from exc
