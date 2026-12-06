"""Deterministic Python Decimal budget, feasibility, range, and lever engine (INR only)."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from app.agents.distance_provider import DistanceProvider
from app.agents.hotel_pricing import resolve_travel_season
from app.core.decimal_utils import ceil_div, quantize_inr
from app.schemas.agents import FinalTripPlanPayload
from app.schemas.plans import (
    BudgetLever,
    BudgetOptionsResponse,
    CatalogEstimateResponse,
    CatalogTierEstimate,
)
from app.schemas.trip import (
    BudgetBreakdown,
    BudgetSummary,
    CostLineItem,
    FeasibilityStatus,
    ProvenanceKind,
    StayTier,
    TripProfile,
)
from app.services.catalog_service import TripCatalog
from app.services.transport_provider import (
    LocalTransportProvider,
    TransportProvider,
    apply_transport_policy,
)

TIGHT_BUFFER_RATIO = Decimal("0.10")


def _estimate_minimum_transport_inr(
    profile: TripProfile,
    catalog: TripCatalog,
    *,
    transport_provider: TransportProvider | None = None,
) -> tuple[Decimal, str]:
    route = catalog.get_route(profile.origin_city_id, profile.destination_city_id)
    if route is None:
        raise ValueError(
            f"No route entry for {profile.origin_city_id} -> {profile.destination_city_id}"
        )

    provider = transport_provider or LocalTransportProvider(
        distance_provider=DistanceProvider(allow_live_network=False)
    )
    raw_options = provider.get_options(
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


def build_budget_summary(
    *,
    profile: TripProfile,
    transport_inr: Decimal,
    hotel_inr: Decimal,
    rooms_required: int,
    entry_fees_inr: Decimal,
    transport_mode_assumed: str,
    catalog: TripCatalog,
    insufficient_mode: str = "preliminary",
    transport_provenance_kind: ProvenanceKind | None = None,
    transport_calc_note: str | None = None,
    hotel_calc_note: str | None = None,
    has_unknown_entry_fee: bool = False,
) -> BudgetSummary:
    """Compute itemized Decimal BudgetSummary + honest low/high variance bands."""
    assumptions = catalog.cost_assumptions
    city_tier = assumptions.for_city_tier(profile.destination_city_id, profile.stay_tier)

    food_inr = quantize_inr(
        Decimal(profile.num_travelers) * city_tier.food_per_day_inr * Decimal(profile.days)
    )
    local_transit_inr = quantize_inr(
        Decimal(profile.num_travelers)
        * city_tier.local_transit_per_day_inr
        * Decimal(profile.days)
    )

    subtotal_inr = quantize_inr(
        transport_inr + hotel_inr + food_inr + local_transit_inr + entry_fees_inr
    )
    contingency_inr = quantize_inr(subtotal_inr * assumptions.contingency_percent / Decimal("100"))
    estimated_total_inr = quantize_inr(subtotal_inr + contingency_inr)

    min_estimate_inr = quantize_inr(
        estimated_total_inr * assumptions.variance_bands.low_multiplier
    )
    max_estimate_inr = quantize_inr(
        estimated_total_inr * assumptions.variance_bands.high_multiplier
    )

    difference_inr = quantize_inr(profile.total_budget_inr - estimated_total_inr)
    per_person_estimated_inr = quantize_inr(estimated_total_inr / Decimal(profile.num_travelers))

    is_feasible = profile.total_budget_inr >= estimated_total_inr
    tight_threshold = quantize_inr(estimated_total_inr * TIGHT_BUFFER_RATIO)

    feasibility_status: FeasibilityStatus
    warning_message: str | None = None
    requires_continue_anyway = False

    if not is_feasible:
        shortfall = quantize_inr(estimated_total_inr - profile.total_budget_inr)
        feasibility_status = "insufficient"
        requires_continue_anyway = True
        if insufficient_mode == "preliminary":
            warning_message = (
                f"Budget INR {profile.total_budget_inr} is below the estimated minimum of "
                f"INR {estimated_total_inr} (shortfall INR {shortfall}) for "
                f"{profile.num_travelers} traveler(s) over {profile.nights} night(s). "
                "Set continue_anyway=true to proceed with an indicative plan anyway."
            )
        else:
            warning_message = (
                f"Budget INR {profile.total_budget_inr} is below the planned "
                f"INR {estimated_total_inr} (INR {shortfall} over your INR "
                f"{profile.total_budget_inr} budget)."
            )
    elif difference_inr < tight_threshold:
        feasibility_status = "tight"
        warning_message = (
            f"Budget INR {profile.total_budget_inr} leaves a slim buffer of "
            f"INR {difference_inr} under your target budget."
        )
    else:
        feasibility_status = "feasible"

    resolved_transport_kind: ProvenanceKind = transport_provenance_kind or (
        "RULE_BASED_ESTIMATE"
        if transport_mode_assumed.startswith("train:")
        else "ASSUMPTION_ENVELOPE"
    )
    season = resolve_travel_season(profile.start_date, profile.destination_city_id)
    resolved_transport_note = transport_calc_note or (
        f"Round-trip {transport_mode_assumed.split(':', 1)[0]} rate estimate "
        f"for {profile.num_travelers} traveler(s)."
    )
    resolved_hotel_note = hotel_calc_note or (
        f"{rooms_required} room(s) × {profile.nights} night(s) × "
        f"{profile.stay_tier}-tier assumption ({season.label}, {season.multiplier}×)"
    )
    line_items = [
        CostLineItem(
            key="transport",
            label="Intercity Transport",
            amount_inr=transport_inr,
            provenance_kind=resolved_transport_kind,
            calculation_note=resolved_transport_note,
        ),
        CostLineItem(
            key="hotel",
            label="Accommodation",
            amount_inr=hotel_inr,
            provenance_kind="ASSUMPTION_ENVELOPE",
            calculation_note=resolved_hotel_note,
        ),
        CostLineItem(
            key="food",
            label="Meals & Dining",
            amount_inr=food_inr,
            provenance_kind="ASSUMPTION_ENVELOPE",
            calculation_note=(
                f"{profile.num_travelers} traveler(s) × ₹{city_tier.food_per_day_inr}/day "
                f"× {profile.days} day(s)"
            ),
        ),
        CostLineItem(
            key="local_transit",
            label="Local Sightseeing Transit",
            amount_inr=local_transit_inr,
            provenance_kind="ASSUMPTION_ENVELOPE",
            calculation_note=(
                f"{profile.num_travelers} traveler(s) × "
                f"₹{city_tier.local_transit_per_day_inr}/day × {profile.days} day(s)"
            ),
        ),
        CostLineItem(
            key="entry_fees",
            label="Attraction Entry Fees",
            amount_inr=entry_fees_inr,
            provenance_kind="UNKNOWN" if has_unknown_entry_fee else "RULE_BASED_ESTIMATE",
            calculation_note=(
                "Includes OpenStreetMap attractions with unpublished gate fees; confirm locally."
                if has_unknown_entry_fee
                else f"Validated attraction tariff totals for {profile.num_travelers} traveler(s)."
            ),
        ),
        CostLineItem(
            key="contingency",
            label="Contingency Buffer",
            amount_inr=contingency_inr,
            provenance_kind="ASSUMPTION_ENVELOPE",
            calculation_note=(
                f"{assumptions.contingency_percent}% buffer on ₹{subtotal_inr} subtotal."
            ),
        ),
    ]

    breakdown = BudgetBreakdown(
        transport_inr=transport_inr,
        hotel_inr=hotel_inr,
        food_inr=food_inr,
        local_transit_inr=local_transit_inr,
        contingency_inr=contingency_inr,
        subtotal_inr=subtotal_inr,
        estimated_minimum_total_inr=estimated_total_inr,
        line_items=line_items,
    )

    return BudgetSummary(
        currency="INR",
        breakdown=breakdown,
        requested_budget_inr=profile.total_budget_inr,
        estimated_minimum_total_inr=estimated_total_inr,
        min_estimate_inr=min_estimate_inr,
        max_estimate_inr=max_estimate_inr,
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
        can_proceed=is_feasible or profile.continue_anyway,
        warning_message=warning_message,
        transport_mode_assumed=transport_mode_assumed,
        assumptions_version=assumptions.version,
        provenance="ESTIMATE",
    )


def evaluate_budget(
    profile: TripProfile,
    catalog: TripCatalog,
    *,
    transport_provider: TransportProvider | None = None,
) -> BudgetSummary:
    """Compute preliminary INR category breakdown and feasibility using city/tier Decimal math."""
    assumptions = catalog.cost_assumptions
    city_tier = assumptions.for_city_tier(profile.destination_city_id, profile.stay_tier)

    transport_inr, transport_label = _estimate_minimum_transport_inr(
        profile, catalog, transport_provider=transport_provider
    )
    rooms_required = ceil_div(profile.num_travelers, assumptions.occupancy.max_guests_per_room)
    season = resolve_travel_season(profile.start_date, profile.destination_city_id)
    seasonal_room_night = quantize_inr(city_tier.room_night_inr * season.multiplier)
    hotel_inr = quantize_inr(
        Decimal(rooms_required) * seasonal_room_night * Decimal(profile.nights)
    )

    return build_budget_summary(
        profile=profile,
        transport_inr=transport_inr,
        hotel_inr=hotel_inr,
        rooms_required=rooms_required,
        entry_fees_inr=Decimal("0.00"),
        transport_mode_assumed=transport_label,
        catalog=catalog,
        insufficient_mode="preliminary",
    )


def format_budget_status_label(budget: BudgetSummary) -> str:
    """Return human-friendly positive variance phrasing for over/under budget states."""
    if budget.difference_inr < Decimal("0.00"):
        over_by = quantize_inr(-budget.difference_inr)
        return f"₹{over_by} over your ₹{budget.requested_budget_inr} budget"
    return f"₹{budget.difference_inr} under your ₹{budget.requested_budget_inr} budget"


def compute_budget_levers(
    *,
    plan: FinalTripPlanPayload,
    catalog: TripCatalog,
) -> list[BudgetLever]:
    """Compute deterministic Decimal savings levers whenever a plan exceeds requested budget."""
    current_budget = plan.budget_summary
    requested = current_budget.requested_budget_inr
    current_total = current_budget.estimated_minimum_total_inr
    if current_total <= requested:
        return []

    base_profile = TripProfile(
        origin_city_id=plan.origin_city_id,
        origin_city_name=plan.origin_city_name,
        destination_city_id=plan.destination_city_id,
        destination_city_name=plan.destination_city_name,
        start_date=plan.start_date,
        end_date=plan.end_date,
        num_travelers=plan.num_travelers,
        total_budget_inr=requested,
        stay_tier=plan.hotel.tier,
        transport_preference=plan.transport.option.mode,
        continue_anyway=current_budget.continue_anyway_acknowledged,
    )

    levers: list[BudgetLever] = []

    # 1. Switch to cheaper valid transport mode from ranked_transport_options
    cheaper_transports = [
        item
        for item in plan.ranked_transport_options
        if item.option.record_id != plan.transport.option.record_id
        and item.option.round_trip_group_fare_inr < plan.transport.option.round_trip_group_fare_inr
    ]
    if cheaper_transports:
        best_alt = min(cheaper_transports, key=lambda x: x.option.round_trip_group_fare_inr)
        sim_budget = build_budget_summary(
            profile=base_profile,
            transport_inr=best_alt.option.round_trip_group_fare_inr,
            hotel_inr=plan.hotel.total_hotel_inr,
            rooms_required=plan.hotel.rooms_required,
            entry_fees_inr=plan.itinerary.total_entry_fees_inr,
            transport_mode_assumed=f"{best_alt.option.mode}:{best_alt.option.record_id}",
            catalog=catalog,
            insufficient_mode="final",
        )
        savings = quantize_inr(current_total - sim_budget.estimated_minimum_total_inr)
        if savings > Decimal("0.00"):
            levers.append(
                BudgetLever(
                    lever_id=f"switch_transport:{best_alt.option.record_id}",
                    kind="switch_transport",
                    title=f"Switch to {best_alt.option.mode.title()} ({best_alt.option.label})",
                    description=(
                        f"Replace {plan.transport.option.mode} with {best_alt.option.mode} "
                        "while keeping your hotel and itinerary intact."
                    ),
                    target_record_id=best_alt.option.record_id,
                    new_total_inr=sim_budget.estimated_minimum_total_inr,
                    new_min_estimate_inr=sim_budget.min_estimate_inr,
                    new_max_estimate_inr=sim_budget.max_estimate_inr,
                    savings_inr=savings,
                    fits_budget=sim_budget.estimated_minimum_total_inr <= requested,
                )
            )

    # 2. Step down one hotel tier (comfort -> midrange -> budget)
    next_tier: StayTier | None = None
    if plan.hotel.tier == "comfort":
        next_tier = "midrange"
    elif plan.hotel.tier == "midrange":
        next_tier = "budget"

    if next_tier is not None:
        tier_hotels = [
            h
            for h in catalog.hotels
            if h.city_id == plan.destination_city_id and h.tier == next_tier
        ]
        if tier_hotels:
            target_hotel = min(tier_hotels, key=lambda h: h.nightly_rate_inr)
            rooms_req = plan.hotel.rooms_required
            season = resolve_travel_season(plan.start_date, plan.destination_city_id)
            eff_nightly = quantize_inr(target_hotel.nightly_rate_inr * season.multiplier)
            new_hotel_inr = quantize_inr(
                Decimal(rooms_req) * eff_nightly * Decimal(base_profile.nights)
            )
            stepped_profile = base_profile.model_copy(update={"stay_tier": next_tier})
            sim_budget = build_budget_summary(
                profile=stepped_profile,
                transport_inr=plan.transport.option.round_trip_group_fare_inr,
                hotel_inr=new_hotel_inr,
                rooms_required=rooms_req,
                entry_fees_inr=plan.itinerary.total_entry_fees_inr,
                transport_mode_assumed=f"{plan.transport.option.mode}:{plan.transport.option.record_id}",
                catalog=catalog,
                insufficient_mode="final",
            )
            savings = quantize_inr(current_total - sim_budget.estimated_minimum_total_inr)
            if savings > Decimal("0.00"):
                levers.append(
                    BudgetLever(
                        lever_id=f"downgrade_hotel_tier:{next_tier}:{target_hotel.record_id}",
                        kind="downgrade_hotel_tier",
                        title=f"Step down to {next_tier.title()} tier ({target_hotel.name})",
                        description=(
                            f"Move from {plan.hotel.tier} to {next_tier} hotel tier "
                            f"(₹{target_hotel.nightly_rate_inr}/night) and city-tier daily rates."
                        ),
                        target_record_id=target_hotel.record_id,
                        target_tier=next_tier,
                        new_total_inr=sim_budget.estimated_minimum_total_inr,
                        new_min_estimate_inr=sim_budget.min_estimate_inr,
                        new_max_estimate_inr=sim_budget.max_estimate_inr,
                        savings_inr=savings,
                        fits_budget=sim_budget.estimated_minimum_total_inr <= requested,
                    )
                )

    # 3. Shorten trip by 1 night (when days > 2)
    if base_profile.days > 2:
        target_nights = base_profile.days - 1
        new_end = plan.start_date + timedelta(days=target_nights)
        kept_days = plan.itinerary.days[:target_nights]
        new_entry_fees = quantize_inr(
            sum(
                (slot.group_entry_fee_inr for day in kept_days for slot in day.slots),
                Decimal("0.00"),
            )
        )
        new_hotel_inr = quantize_inr(
            Decimal(plan.hotel.rooms_required)
            * plan.hotel.nightly_rate_inr
            * Decimal(target_nights)
        )
        shorter_profile = base_profile.model_copy(update={"end_date": new_end})
        sim_budget = build_budget_summary(
            profile=shorter_profile,
            transport_inr=plan.transport.option.round_trip_group_fare_inr,
            hotel_inr=new_hotel_inr,
            rooms_required=plan.hotel.rooms_required,
            entry_fees_inr=new_entry_fees,
            transport_mode_assumed=f"{plan.transport.option.mode}:{plan.transport.option.record_id}",
            catalog=catalog,
            insufficient_mode="final",
        )
        savings = quantize_inr(current_total - sim_budget.estimated_minimum_total_inr)
        if savings > Decimal("0.00"):
            levers.append(
                BudgetLever(
                    lever_id=f"shorten_trip:{target_nights}",
                    kind="shorten_trip",
                    title=f"Shorten trip from {base_profile.days} to {target_nights} nights",
                    description=(
                        f"Remove Day {base_profile.days} to save 1 hotel night, daily food, "
                        "local transit, and final-day entry fees."
                    ),
                    target_nights=target_nights,
                    new_total_inr=sim_budget.estimated_minimum_total_inr,
                    new_min_estimate_inr=sim_budget.min_estimate_inr,
                    new_max_estimate_inr=sim_budget.max_estimate_inr,
                    savings_inr=savings,
                    fits_budget=sim_budget.estimated_minimum_total_inr <= requested,
                )
            )

    return levers


def build_budget_options_response(
    *,
    plan_id: str,
    plan: FinalTripPlanPayload,
    catalog: TripCatalog,
) -> BudgetOptionsResponse:
    """Build structured BudgetOptionsResponse with over/under status and levers."""
    budget = plan.budget_summary
    over_budget = budget.estimated_minimum_total_inr > budget.requested_budget_inr
    return BudgetOptionsResponse(
        plan_id=plan_id,
        requested_budget_inr=budget.requested_budget_inr,
        estimated_total_inr=budget.estimated_minimum_total_inr,
        min_estimate_inr=budget.min_estimate_inr,
        max_estimate_inr=budget.max_estimate_inr,
        over_budget=over_budget,
        budget_status_label=format_budget_status_label(budget),
        levers=compute_budget_levers(plan=plan, catalog=catalog),
    )


def estimate_trip_precheck(
    *,
    origin_city_query: str,
    destination_city_query: str,
    nights: int,
    travelers: int,
    budget_inr: Decimal,
    transport_preference: Literal["any", "train", "bus", "cab", "flight"] = "any",
    catalog: TripCatalog,
    transport_provider: TransportProvider | None = None,
) -> CatalogEstimateResponse:
    """Fast deterministic pre-submit estimate across stay tiers with zero LLM calls."""
    origin_city = catalog.resolve_city(origin_city_query)
    if origin_city is None:
        raise ValueError(f"Unsupported origin city: '{origin_city_query}'")
    dest_city = catalog.resolve_city(destination_city_query)
    if dest_city is None:
        raise ValueError(f"Unsupported destination city: '{destination_city_query}'")
    if origin_city.city_id == dest_city.city_id:
        raise ValueError("Origin and destination cities must be different.")

    assumptions = catalog.cost_assumptions
    rooms_required = ceil_div(travelers, assumptions.occupancy.max_guests_per_room)
    start_date = date.today() + timedelta(days=7)
    end_date = start_date + timedelta(days=nights)
    days = nights + 1

    base_profile = TripProfile(
        origin_city_id=origin_city.city_id,
        origin_city_name=origin_city.name,
        destination_city_id=dest_city.city_id,
        destination_city_name=dest_city.name,
        start_date=start_date,
        end_date=end_date,
        num_travelers=travelers,
        total_budget_inr=budget_inr,
        stay_tier="budget",
        transport_preference=transport_preference,
        continue_anyway=True,
    )
    transport_inr, transport_label = _estimate_minimum_transport_inr(
        base_profile, catalog, transport_provider=transport_provider
    )

    dest_hotels = [h for h in catalog.hotels if h.city_id == dest_city.city_id]
    tier_estimates: list[CatalogTierEstimate] = []
    tiers: tuple[StayTier, ...] = ("budget", "midrange", "comfort")

    season = resolve_travel_season(start_date, dest_city.city_id)
    for tier in tiers:
        city_tier = assumptions.for_city_tier(dest_city.city_id, tier)
        tier_hotels = [h for h in dest_hotels if h.tier == tier]
        if tier_hotels:
            min_rate = quantize_inr(
                min(h.nightly_rate_inr for h in tier_hotels) * season.multiplier
            )
            max_rate = quantize_inr(
                max(h.nightly_rate_inr for h in tier_hotels) * season.multiplier
            )
            # Budget baseline uses cheapest grounded hotel so pre-check reflects real options.
            hotel_rate_for_est = (
                min_rate
                if tier == "budget"
                else quantize_inr(city_tier.room_night_inr * season.multiplier)
            )
        else:
            adj = quantize_inr(city_tier.room_night_inr * season.multiplier)
            min_rate = adj
            max_rate = adj
            hotel_rate_for_est = adj

        hotel_inr = quantize_inr(Decimal(rooms_required) * hotel_rate_for_est * Decimal(nights))
        tier_profile = base_profile.model_copy(update={"stay_tier": tier})
        summary = build_budget_summary(
            profile=tier_profile,
            transport_inr=transport_inr,
            hotel_inr=hotel_inr,
            rooms_required=rooms_required,
            entry_fees_inr=Decimal("0.00"),
            transport_mode_assumed=transport_label,
            catalog=catalog,
            insufficient_mode="preliminary",
        )
        tier_estimates.append(
            CatalogTierEstimate(
                tier=tier,
                estimated_total_inr=summary.estimated_minimum_total_inr,
                min_nightly_rate_inr=quantize_inr(min_rate),
                max_nightly_rate_inr=quantize_inr(max_rate),
                fits_budget=budget_inr >= summary.estimated_minimum_total_inr,
            )
        )

    recommended_tier: StayTier = "budget"
    for item in reversed(tier_estimates):
        if item.fits_budget:
            recommended_tier = item.tier
            break

    cheapest_total = tier_estimates[0].estimated_total_inr
    fits_cheapest = budget_inr >= cheapest_total
    per_person_per_day = quantize_inr(budget_inr / Decimal(travelers * days))
    warning_message: str | None = None
    if not fits_cheapest:
        shortfall = quantize_inr(cheapest_total - budget_inr)
        warning_message = (
            f"Budget ₹{budget_inr} is ₹{shortfall} below the cheapest realistic estimate "
            f"(₹{cheapest_total}) for {travelers} traveler(s) over {nights} night(s)."
        )

    return CatalogEstimateResponse(
        origin_city_id=origin_city.city_id,
        origin_city_name=origin_city.name,
        destination_city_id=dest_city.city_id,
        destination_city_name=dest_city.name,
        nights=nights,
        days=days,
        travelers=travelers,
        budget_inr=quantize_inr(budget_inr),
        per_person_per_day_inr=per_person_per_day,
        recommended_tier=recommended_tier,
        cheapest_realistic_total_inr=cheapest_total,
        fits_cheapest=fits_cheapest,
        warning_message=warning_message,
        tier_estimates=tier_estimates,
    )
