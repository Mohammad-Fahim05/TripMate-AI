"""Unit tests for layered TransportProvider (LocalTransportProvider + RailRadarAdapter)."""

from decimal import Decimal

import httpx

from app.services.catalog_service import load_and_validate_catalog
from app.services.transport_provider import LocalTransportProvider, RailRadarAdapter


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


def test_railradar_disabled_does_not_call_network() -> None:
    catalog = load_and_validate_catalog()
    called = False

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={"trains": []})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        adapter = RailRadarAdapter(
            local_provider=LocalTransportProvider(),
            enabled=False,
            api_key="dummy",
            http_client=client,
        )
        options = adapter.get_options(
            origin_city_id="delhi",
            destination_city_id="jaipur",
            num_travelers=2,
            catalog=catalog,
        )

    assert called is False
    assert any(opt.mode == "train" and opt.schedule_provenance == "DEMO" for opt in options)


def test_railradar_live_schedule_uses_local_decimal_fares() -> None:
    catalog = load_and_validate_catalog()

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "trains": [
                    {
                        "train_name": "Live Shatabdi Express 12015",
                        "duration_minutes": 265,
                        "external_price": "1.00",  # Must be ignored!
                    }
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        adapter = RailRadarAdapter(
            local_provider=LocalTransportProvider(),
            enabled=True,
            api_key="test-key",
            http_client=client,
        )
        options = adapter.get_options(
            origin_city_id="delhi",
            destination_city_id="jaipur",
            num_travelers=2,
            catalog=catalog,
        )

    train = next(opt for opt in options if opt.mode == "train")
    assert train.label == "Live Shatabdi Express 12015"
    assert train.schedule_provenance == "LIVE"
    assert train.fare_provenance == "ESTIMATE"
    assert train.round_trip_group_fare_inr == Decimal("3400.00")


def test_railradar_falls_back_to_local_on_timeout_http_error_and_quota() -> None:
    catalog = load_and_validate_catalog()

    def timeout_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    def error_429_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": "quota exceeded"})

    for handler in (timeout_handler, error_429_handler):
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            adapter = RailRadarAdapter(
                local_provider=LocalTransportProvider(),
                enabled=True,
                api_key="test-key",
                timeout_seconds=5.0,
                http_client=client,
            )
            options = adapter.get_options(
                origin_city_id="delhi",
                destination_city_id="jaipur",
                num_travelers=2,
                catalog=catalog,
            )
        train = next(opt for opt in options if opt.mode == "train")
        assert train.schedule_provenance == "DEMO"
        assert train.fare_provenance == "ESTIMATE"
