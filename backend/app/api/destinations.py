"""Destinations metadata API router."""

from fastapi import APIRouter, Request

from app.schemas.plans import DestinationSummary
from app.services.catalog_service import TripCatalog

router = APIRouter(prefix="/api/v1", tags=["destinations"])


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
