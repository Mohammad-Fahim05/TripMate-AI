"""Validate all offline JSON datasets under data/."""

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.catalog_service import load_and_validate_catalog  # noqa: E402


def main() -> int:
    """Validate offline catalogs and print dataset counts."""
    catalog = load_and_validate_catalog(ROOT_DIR / "data")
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
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
