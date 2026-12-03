"""Destinations and city attraction metadata API router."""

from decimal import Decimal

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel

from app.schemas.catalog import Provenance
from app.schemas.plans import DestinationSummary
from app.services.catalog_service import TripCatalog

router = APIRouter(prefix="/api/v1", tags=["destinations"])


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
        )
        for c in catalog.cities
    ]


@router.get(
    "/destinations/{city_id}/attractions",
    response_model=list[AttractionSummary],
    summary="List grounded attractions for a destination city",
)
def list_city_attractions(city_id: str, request: Request) -> list[AttractionSummary]:
    """Return offline catalog attractions for the given city_id."""
    catalog: TripCatalog = request.app.state.catalog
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
