"""Deterministic Python Decimal budget and feasibility engine (INR only)."""

from decimal import Decimal

from app.core.decimal_utils import ceil_div, quantize_inr
from app.schemas.trip import BudgetBreakdown, BudgetSummary, FeasibilityStatus, TripProfile
from app.services.catalog_service import TripCatalog
from app.services.transport_provider import (
    LocalTransportProvider,
    apply_transport_policy,
)

TIGHT_BUFFER_RATIO = Decimal("0.10")


def _estimate_minimum_transport_inr(
    profile: TripProfile, catalog: TripCatalog
) -> tuple[Decimal, str]:
    route = catalog.get_route(profile.origin_city_id, profile.destination_city_id)
    if route is None:
        raise ValueError(
            f"No route entry for {profile.origin_city_id} -> {profile.destination_city_id}"
        )

    raw_options = LocalTransportProvider().get_options(
        origin_city_id=profile.origin_city_id,
        destination_city_id=profile.destination_city_id,
        num_travelers=profile.num_travelers,
        catalog=catalog,
    )
    policy_options, _warnings, _excluded = apply_transport_policy(
        options=raw_options,
        distance_km=route.distance_km,
        allowed_modes=set(profile.effective_allowed_modes),
        origin_name=profile.origin_city_name,
        destination_name=profile.destination_city_name,
    )

    if not policy_options:
        raise ValueError(
            f"No offline transport option for preference={profile.transport_preference!r} "
            f"between {profile.origin_city_name} and {profile.destination_city_name}"
        )

    cheapest = min(policy_options, key=lambda opt: opt.round_trip_group_fare_inr)
    return cheapest.round_trip_group_fare_inr, f"{cheapest.mode}:{cheapest.record_id}"


def evaluate_budget(profile: TripProfile, catalog: TripCatalog) -> BudgetSummary:
    """Compute INR category breakdown and feasibility using exact Decimal math."""
    assumptions = catalog.cost_assumptions
    stay_assumption = assumptions.stay_tiers[profile.stay_tier]
    daily_assumption = assumptions.daily_costs_per_person[profile.stay_tier]

    transport_inr, transport_label = _estimate_minimum_transport_inr(profile, catalog)

    rooms_required = ceil_div(profile.num_travelers, assumptions.occupancy.max_guests_per_room)
    hotel_inr = quantize_inr(
        Decimal(rooms_required) * stay_assumption.nightly_rate_inr * Decimal(profile.nights)
    )

    food_inr = quantize_inr(
        Decimal(profile.num_travelers) * daily_assumption.food_per_day_inr * Decimal(profile.days)
    )
    local_transit_inr = quantize_inr(
        Decimal(profile.num_travelers)
        * daily_assumption.local_transit_per_day_inr
        * Decimal(profile.days)
    )

    subtotal_inr = quantize_inr(transport_inr + hotel_inr + food_inr + local_transit_inr)
    contingency_inr = quantize_inr(subtotal_inr * assumptions.contingency_percent / Decimal("100"))
    estimated_minimum_total_inr = quantize_inr(subtotal_inr + contingency_inr)

    difference_inr = quantize_inr(profile.total_budget_inr - estimated_minimum_total_inr)
    per_person_estimated_inr = quantize_inr(
        estimated_minimum_total_inr / Decimal(profile.num_travelers)
    )

    is_feasible = profile.total_budget_inr >= estimated_minimum_total_inr
    tight_threshold = quantize_inr(estimated_minimum_total_inr * TIGHT_BUFFER_RATIO)

    feasibility_status: FeasibilityStatus
    warning_message: str | None = None
    requires_continue_anyway = False

    if not is_feasible:
        shortfall = quantize_inr(estimated_minimum_total_inr - profile.total_budget_inr)
        feasibility_status = "insufficient"
        requires_continue_anyway = True
        warning_message = (
            f"Budget INR {profile.total_budget_inr} is below the estimated minimum of "
            f"INR {estimated_minimum_total_inr} (shortfall INR {shortfall}) for "
            f"{profile.num_travelers} traveler(s) over {profile.nights} night(s). "
            "Set continue_anyway=true to proceed with an indicative plan anyway."
        )
    elif difference_inr < tight_threshold:
        feasibility_status = "tight"
        warning_message = (
            f"Budget INR {profile.total_budget_inr} leaves a slim buffer of "
            f"INR {difference_inr} above the estimated minimum INR {estimated_minimum_total_inr}."
        )
    else:
        feasibility_status = "feasible"

    can_proceed = is_feasible or profile.continue_anyway

    breakdown = BudgetBreakdown(
        transport_inr=transport_inr,
        hotel_inr=hotel_inr,
        food_inr=food_inr,
        local_transit_inr=local_transit_inr,
        contingency_inr=contingency_inr,
        subtotal_inr=subtotal_inr,
        estimated_minimum_total_inr=estimated_minimum_total_inr,
    )

    return BudgetSummary(
        currency="INR",
        breakdown=breakdown,
        requested_budget_inr=profile.total_budget_inr,
        estimated_minimum_total_inr=estimated_minimum_total_inr,
        difference_inr=difference_inr,
        per_person_estimated_inr=per_person_estimated_inr,
        rooms_required=rooms_required,
        nights=profile.nights,
        days=profile.days,
        num_travelers=profile.num_travelers,
        feasibility_status=feasibility_status,
        is_feasible=is_feasible,
        requires_continue_anyway=requires_continue_anyway,
        continue_anyway_acknowledged=profile.continue_anyway,
        can_proceed=can_proceed,
        warning_message=warning_message,
        transport_mode_assumed=transport_label,
        assumptions_version=assumptions.version,
        provenance="ESTIMATE",
    )
