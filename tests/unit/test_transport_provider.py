"""Unit tests for deterministic offline LocalTransportProvider."""

from decimal import Decimal

from app.services.catalog_service import load_and_validate_catalog
from app.services.transport_provider import LocalTransportProvider


def test_local_transport_provider_serves_offline_options_with_provenance() -> None:
    catalog = load_and_validate_catalog()
    provider = LocalTransportProvider()

    options = provider.get_options(
        origin_city_id="delhi",
        destination_city_id="jaipur",
        num_travelers=2,
        catalog=catalog,
    )

    modes = {opt.mode for opt in options}
    assert {"train", "bus", "cab", "flight"}.issubset(modes)

    train = next(opt for opt in options if opt.mode == "train")
    assert train.schedule_provenance == "DEMO"
    assert train.fare_provenance == "ESTIMATE"
    assert train.round_trip_group_fare_inr == Decimal("3400.00")

    bus = next(opt for opt in options if opt.mode == "bus")
    assert bus.schedule_provenance == "ESTIMATE"
    assert bus.fare_provenance == "ESTIMATE"
