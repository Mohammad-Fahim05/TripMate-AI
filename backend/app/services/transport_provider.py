"""Layered Transport Provider: LocalTransportProvider + optional RailRadarAdapter."""

import logging
from decimal import Decimal
from typing import Literal, Protocol

import httpx
from pydantic import BaseModel, ConfigDict

from app.core.config import Settings
from app.core.decimal_utils import ceil_div, quantize_inr
from app.schemas.catalog import Provenance
from app.services.catalog_service import TripCatalog

logger = logging.getLogger("tripmate.transport_provider")


class TransportOption(BaseModel):
    """Normalized transport candidate with explicit schedule and fare provenance."""

    model_config = ConfigDict(extra="forbid")

    record_id: str
    mode: Literal["train", "bus", "cab", "flight"]
    label: str
    origin_city_id: str
    destination_city_id: str
    duration_minutes: int
    one_way_group_fare_inr: Decimal
    round_trip_group_fare_inr: Decimal
    currency: Literal["INR"] = "INR"
    schedule_provenance: Provenance
    fare_provenance: Provenance
    source_note: str


class TransportProvider(Protocol):
    """Interface for retrieving inter-city transport options."""

    def get_options(
        self,
        *,
        origin_city_id: str,
        destination_city_id: str,
        num_travelers: int,
        catalog: TripCatalog,
    ) -> list[TransportOption]: ...


class LocalTransportProvider:
    """Offline-first transport provider backed strictly by data/ JSON catalogs."""

    def get_options(
        self,
        *,
        origin_city_id: str,
        destination_city_id: str,
        num_travelers: int,
        catalog: TripCatalog,
    ) -> list[TransportOption]:
        route = catalog.get_route(origin_city_id, destination_city_id)
        if route is None:
            return []

        options: list[TransportOption] = []

        # 1. Curated train routes (DEMO schedule, ESTIMATE fare)
        for train in catalog.transport_options.train_routes:
            if (
                train.origin_city_id == origin_city_id
                and train.destination_city_id == destination_city_id
            ):
                one_way = quantize_inr(train.estimated_fare_inr * Decimal(num_travelers))
                round_trip = quantize_inr(one_way * Decimal("2"))
                options.append(
                    TransportOption(
                        record_id=train.record_id,
                        mode="train",
                        label=f"{train.train_name} ({train.travel_class})",
                        origin_city_id=origin_city_id,
                        destination_city_id=destination_city_id,
                        duration_minutes=train.duration_minutes,
                        one_way_group_fare_inr=one_way,
                        round_trip_group_fare_inr=round_trip,
                        schedule_provenance="DEMO",
                        fare_provenance="ESTIMATE",
                        source_note=train.source_note,
                    )
                )

        # 2. Per-km bus and cab options (ESTIMATE schedule, ESTIMATE fare)
        for rate in catalog.transport_options.per_km_rates:
            one_way_unit = rate.base_fare_inr + (route.distance_km * rate.rate_per_km_inr)
            if one_way_unit < rate.min_fare_inr:
                one_way_unit = rate.min_fare_inr
            units = ceil_div(num_travelers, rate.max_passengers_per_vehicle)
            one_way = quantize_inr(one_way_unit * Decimal(units))
            round_trip = quantize_inr(one_way * Decimal("2"))
            dur_min = max(30, int((float(route.distance_km) / rate.average_speed_kmph) * 60))
            options.append(
                TransportOption(
                    record_id=f"{rate.record_id}_{origin_city_id}_{destination_city_id}",
                    mode=rate.mode,
                    label=(
                        f"Intercity {'AC Bus' if rate.mode == 'bus' else 'Sedan Cab'} "
                        f"({route.distance_km} km)"
                    ),
                    origin_city_id=origin_city_id,
                    destination_city_id=destination_city_id,
                    duration_minutes=dur_min,
                    one_way_group_fare_inr=one_way,
                    round_trip_group_fare_inr=round_trip,
                    schedule_provenance="ESTIMATE",
                    fare_provenance="ESTIMATE",
                    source_note=rate.source_note,
                )
            )

        # 3. OpenFlights route existence (DEMO route discovery, ESTIMATE fare)
        for flight in catalog.transport_options.flight_routes:
            if (
                flight.origin_city_id == origin_city_id
                and flight.destination_city_id == destination_city_id
                and flight.has_direct_route
            ):
                one_way = quantize_inr(flight.estimated_base_fare_inr * Decimal(num_travelers))
                round_trip = quantize_inr(one_way * Decimal("2"))
                options.append(
                    TransportOption(
                        record_id=flight.record_id,
                        mode="flight",
                        label=f"Direct Flight ({flight.origin_iata} -> {flight.destination_iata})",
                        origin_city_id=origin_city_id,
                        destination_city_id=destination_city_id,
                        duration_minutes=90,
                        one_way_group_fare_inr=one_way,
                        round_trip_group_fare_inr=round_trip,
                        schedule_provenance="DEMO",
                        fare_provenance="ESTIMATE",
                        source_note=flight.source_note,
                    )
                )

        return options


class RailRadarAdapter:
    """Optional live train schedule adapter with strict 5s timeout and local fallback.

    Never trusts external prices; always attaches deterministic Decimal fares from
    data/transport_options.json.
    """

    def __init__(
        self,
        *,
        local_provider: LocalTransportProvider,
        enabled: bool = False,
        api_key: str = "",
        base_url: str = "https://api.railradar.example",
        timeout_seconds: float = 5.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.local_provider = local_provider
        self.enabled = enabled
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self._http_client = http_client

    def get_options(
        self,
        *,
        origin_city_id: str,
        destination_city_id: str,
        num_travelers: int,
        catalog: TripCatalog,
    ) -> list[TransportOption]:
        local_options = self.local_provider.get_options(
            origin_city_id=origin_city_id,
            destination_city_id=destination_city_id,
            num_travelers=num_travelers,
            catalog=catalog,
        )

        if not self.enabled or not self.api_key.strip():
            return local_options

        local_trains = [opt for opt in local_options if opt.mode == "train"]
        if not local_trains:
            return local_options

        try:
            live_trains = self._fetch_live_schedules(
                origin_city_id=origin_city_id,
                destination_city_id=destination_city_id,
            )
            if not live_trains:
                return local_options

            # Merge live schedule metadata onto deterministic local Decimal fares
            baseline_train = min(local_trains, key=lambda opt: opt.round_trip_group_fare_inr)
            merged_trains: list[TransportOption] = []
            for idx, item in enumerate(live_trains):
                matched = local_trains[idx] if idx < len(local_trains) else baseline_train
                train_name = str(item.get("train_name", "")).strip() or matched.label
                raw_dur = item.get("duration_minutes")
                try:
                    duration_min = (
                        int(raw_dur)
                        if isinstance(raw_dur, (int, str))
                        else matched.duration_minutes
                    )
                except ValueError:
                    duration_min = matched.duration_minutes
                if duration_min <= 0:
                    duration_min = matched.duration_minutes
                merged_trains.append(
                    TransportOption(
                        record_id=matched.record_id,
                        mode="train",
                        label=train_name,
                        origin_city_id=origin_city_id,
                        destination_city_id=destination_city_id,
                        duration_minutes=duration_min,
                        one_way_group_fare_inr=matched.one_way_group_fare_inr,
                        round_trip_group_fare_inr=matched.round_trip_group_fare_inr,
                        schedule_provenance="LIVE",
                        fare_provenance="ESTIMATE",
                        source_note=(
                            "RailRadar live schedule metadata paired with offline INR fare estimate"
                        ),
                    )
                )

            non_trains = [opt for opt in local_options if opt.mode != "train"]
            return merged_trains + non_trains
        except Exception as exc:
            logger.warning(
                "railradar_fallback_to_local",
                extra={
                    "extra_fields": {
                        "origin_city_id": origin_city_id,
                        "destination_city_id": destination_city_id,
                        "reason": str(exc),
                    }
                },
            )
            return local_options

    def _fetch_live_schedules(
        self, *, origin_city_id: str, destination_city_id: str
    ) -> list[dict[str, object]]:
        own_client = self._http_client is None
        client = self._http_client or httpx.Client(timeout=self.timeout_seconds)
        try:
            resp = client.get(
                f"{self.base_url}/v1/trains/search",
                params={"origin": origin_city_id, "destination": destination_city_id},
                headers={"Authorization": f"Bearer {self.api_key}"},
                timeout=self.timeout_seconds,
            )
            resp.raise_for_status()
            payload = resp.json()
            trains = payload.get("trains", [])
            if not isinstance(trains, list):
                return []
            return [row for row in trains if isinstance(row, dict)]
        finally:
            if own_client:
                client.close()


def build_transport_provider(settings: Settings) -> TransportProvider:
    """Construct the layered transport provider from runtime settings."""
    local = LocalTransportProvider()
    return RailRadarAdapter(
        local_provider=local,
        enabled=settings.railradar_enabled,
        api_key=settings.railradar_api_key,
        base_url=settings.railradar_base_url,
        timeout_seconds=settings.railradar_timeout_seconds,
    )
