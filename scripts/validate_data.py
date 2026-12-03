"""Validate all offline JSON datasets under data/ and check 90-day review freshness."""

from __future__ import annotations

import argparse
import sys
import warnings
from datetime import date
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.catalog_service import (  # noqa: E402
    TripCatalog,
    load_and_validate_catalog,
    validate_cost_assumptions_plausibility,
)


def check_data_freshness(
    catalog: TripCatalog,
    *,
    max_age_days: int = 90,
    reference_date: date | None = None,
) -> list[str]:
    """Return warning messages for any catalog record whose last_reviewed exceeds max_age_days."""
    ref = reference_date or date.today()
    items: list[tuple[str, date]] = []

    items.extend((f"city:{c.city_id}", c.last_reviewed) for c in catalog.cities)
    items.extend((f"hotel:{h.record_id}", h.last_reviewed) for h in catalog.hotels)
    items.extend((f"attraction:{a.record_id}", a.last_reviewed) for a in catalog.attractions)
    items.extend(
        (f"route:{r.origin_city_id}->{r.destination_city_id}", r.last_reviewed)
        for r in catalog.routes
    )
    items.extend(
        (f"train:{t.record_id}", t.last_reviewed) for t in catalog.transport_options.train_routes
    )
    items.extend(
        (f"rate:{r.record_id}", r.last_reviewed) for r in catalog.transport_options.per_km_rates
    )
    items.extend(
        (f"flight:{f.record_id}", f.last_reviewed) for f in catalog.transport_options.flight_routes
    )
    for city_id, tier_map in catalog.cost_assumptions.by_city.items():
        for tier_name, entry in tier_map.items():
            items.append((f"cost_assumptions:{city_id}:{tier_name}", entry.last_reviewed))

    stale_warnings: list[str] = []
    for label, reviewed in items:
        age_days = (ref - reviewed).days
        if age_days > max_age_days:
            stale_warnings.append(
                f"Stale data ({age_days} days > {max_age_days} days): {label} "
                f"(last_reviewed={reviewed.isoformat()})"
            )
    return stale_warnings


def main(argv: list[str] | None = None) -> int:
    """Validate offline catalogs, per-city cost bounds, freshness, and print dataset counts."""
    parser = argparse.ArgumentParser(description="Validate TripMate AI offline catalogs.")
    parser.add_argument(
        "--max-age-days",
        type=int,
        default=90,
        help="Warn if any record last_reviewed date exceeds this many days (default: 90).",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=ROOT_DIR / "data",
        help="Path to the data/ catalog directory.",
    )
    args = parser.parse_args(argv)

    catalog = load_and_validate_catalog(args.data_dir)
    validate_cost_assumptions_plausibility(
        catalog.cost_assumptions,
        {c.city_id for c in catalog.cities},
    )
    stale_warnings = check_data_freshness(catalog, max_age_days=args.max_age_days)
    for msg in stale_warnings:
        warnings.warn(msg, UserWarning, stacklevel=1)
        print(f"WARNING: {msg}", file=sys.stderr)

    print(
        "Validated offline data:",
        f"cities={len(catalog.cities)}",
        f"hotels={len(catalog.hotels)}",
        f"attractions={len(catalog.attractions)}",
        f"routes={len(catalog.routes)}",
        f"trains={len(catalog.transport_options.train_routes)}",
        f"rates={len(catalog.transport_options.per_km_rates)}",
        f"flights={len(catalog.transport_options.flight_routes)}",
        f"assumptions_version={catalog.cost_assumptions.version}",
        f"city_tier_entries={sum(len(v) for v in catalog.cost_assumptions.by_city.values())}",
        f"stale_warnings={len(stale_warnings)}",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
