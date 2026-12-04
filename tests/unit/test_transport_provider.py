"""Unit tests for deterministic formula-driven LocalTransportProvider."""

from decimal import Decimal

from app.services.catalog_service import load_and_validate_catalog
from app.services.transport_provider import LocalTransportProvider


def test_local_transport_provider_serves_formula_options_with_estimate_provenance() -> None:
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

    for opt in options:
        assert opt.schedule_provenance == "ESTIMATE"
        assert opt.fare_provenance == "ESTIMATE"
        assert opt.round_trip_group_fare_inr > Decimal("0.00")
        assert opt.min_round_trip_inr is not None
        assert opt.max_round_trip_inr is not None
        assert opt.min_round_trip_inr <= opt.round_trip_group_fare_inr <= opt.max_round_trip_inr
        assert "km" in opt.rationale

    train = next(opt for opt in options if opt.mode == "train")
    assert "3AC" in train.rationale

    bus = next(opt for opt in options if opt.mode == "bus")
    assert bus.min_round_trip_inr < bus.round_trip_group_fare_inr or (
        bus.min_round_trip_inr == bus.round_trip_group_fare_inr
    )
