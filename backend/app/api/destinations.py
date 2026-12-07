"""Destinations and city attraction metadata API router."""

from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel

from app.agents.place_provider import CityNotFoundError, PlaceProvider
from app.core.config import Settings
from app.schemas.catalog import Provenance, TripCatalog
from app.schemas.plans import CatalogEstimateResponse, DestinationSummary
from app.services.budget_service import estimate_trip_precheck
from app.services.provider_pipeline import resolve_city_catalog_via_geoapify

router = APIRouter(prefix="/api/v1", tags=["destinations"])


def _catalog_with_cities(
    request: Request, *city_queries: str, raise_on_not_found: bool = False
) -> TripCatalog:
    base_catalog: TripCatalog = request.app.state.catalog
    if base_catalog.cities:
        return base_catalog
    dest_query = city_queries[-1] if city_queries else ""
    orig_query = city_queries[0] if len(city_queries) > 1 else None
    if dest_query:
        try:
            settings: Settings = request.app.state.settings
            return resolve_city_catalog_via_geoapify(
                destination_query=dest_query,
                origin_query=orig_query,
                settings=settings,
                session_factory=getattr(request.app.state, "session_factory", None),
                geoapify_provider=getattr(request.app.state, "geoapify_provider", None),
            )
        except Exception as exc:
            if raise_on_not_found:
                raise CityNotFoundError(str(exc)) from exc
            return base_catalog
    place_provider: PlaceProvider | None = getattr(request.app.state, "place_provider", None)
    if place_provider is None:
        return base_catalog
    return place_provider.build_catalog_for_queries(
        *city_queries, raise_on_not_found=raise_on_not_found
    )


class AttractionSummary(BaseModel):
    """Grounded attraction metadata for a destination city."""

    record_id: str
    city_id: str
    name: str
    category: str
    neighborhood: str
    entry_fee_inr: Decimal
    foreign_fee_inr: Decimal | None = None
    closed_days: list[str]
    provenance: Provenance


@router.get(
    "/destinations",
    response_model=list[DestinationSummary],
    summary="List supported Indian destinations",
)
def list_destinations(request: Request) -> list[DestinationSummary]:
    """Return the 8 seeded Indian cities from the offline catalog."""
    catalog: TripCatalog = request.app.state.catalog
    return [
        DestinationSummary(
            city_id=c.city_id,
            name=c.name,
            state=c.state,
            currency=c.currency,
            airport_iata=c.airport_iata,
            best_seasons=c.best_seasons,
            provenance=c.provenance,
            is_verified=True,
        )
        for c in catalog.cities
    ]


@router.get(
    "/destinations/{city_id}/attractions",
    response_model=list[AttractionSummary],
    summary="List grounded attractions for a destination city",
)
def list_city_attractions(city_id: str, request: Request) -> list[AttractionSummary]:
    """Return curated or OSM-cached attractions for the given city_id."""
    catalog = _catalog_with_cities(request, city_id)
    city = catalog.resolve_city(city_id)
    if city is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Destination '{city_id}' not found.",
        )
    return [
        AttractionSummary(
            record_id=a.record_id,
            city_id=a.city_id,
            name=a.name,
            category=a.category,
            neighborhood=a.neighborhood,
            entry_fee_inr=a.entry_fee_inr,
            foreign_fee_inr=a.foreign_fee_inr,
            closed_days=a.closed_days,
            provenance=a.provenance,
        )
        for a in catalog.attractions
        if a.city_id == city.city_id
    ]


@router.get(
    "/catalog/estimate",
    response_model=CatalogEstimateResponse,
    summary="Fast deterministic pre-submit budget estimate across stay tiers",
)
def get_catalog_estimate(
    request: Request,
    origin_city: Annotated[str, Query(min_length=1)],
    destination_city: Annotated[str, Query(min_length=1)],
    budget_inr: Annotated[Decimal, Query(gt=0)],
    nights: Annotated[int, Query(ge=1, le=21)] = 2,
    travelers: Annotated[int, Query(ge=1, le=20)] = 1,
    transport_preference: Annotated[Literal["any", "flight"], Query()] = "any",
) -> CatalogEstimateResponse:
    """Compute deterministic INR tier estimates and recommended tier with zero LLM calls."""
    try:
        catalog = _catalog_with_cities(
            request, origin_city, destination_city, raise_on_not_found=True
        )
        return estimate_trip_precheck(
            origin_city_query=origin_city,
            destination_city_query=destination_city,
            nights=nights,
            travelers=travelers,
            budget_inr=budget_inr,
            transport_preference=transport_preference,
            catalog=catalog,
            transport_provider=getattr(request.app.state, "transport_provider", None),
        )
    except CityNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "city_not_found",
                "message": str(exc),
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "invalid_estimate_request",
                "message": str(exc),
            },
        ) from exc
