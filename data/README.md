# TripMate AI — Offline Travel Datasets (`data/`)

All trip planning requests in TripMate AI run **100% offline** against the JSON catalogs stored in this directory. **No live network calls are made during request handling.**

---

## Covered Cities (8 Indian Destinations)
1. **Delhi** (`delhi`) — Airport: `DEL`
2. **Jaipur** (`jaipur`) — Airport: `JAI`
3. **Agra** (`agra`) — Airport: `AGR`
4. **Manali** (`manali`) — Nearest Airport: `KUU` (Bhuntar)
5. **Rishikesh** (`rishikesh`) — Nearest Airport: `DED` (Dehradun)
6. **Varanasi** (`varanasi`) — Airport: `VNS`
7. **Goa** (`goa`) — Airport: `GOI`
8. **Udaipur** (`udaipur`) — Airport: `UDR`

---

## Dataset Inventory

| File | Description | Currency | Provenance |
|---|---|---|---|
| `data/cities/cities.json` | Canonical metadata and India-bounded coordinates for the 8 cities | `INR` | `ESTIMATE` / `DEMO` |
| `data/hotels/hotels.json` | Curated accommodation entries (`hotel`, `guest_house`, `hostel`) by tier | `INR` | `ESTIMATE` / `DEMO` |
| `data/attractions/attractions.json` | Points of interest, categories, closed days, and entry fee estimates | `INR` | `ESTIMATE` / `DEMO` |
| `data/route_data.json` | Pairwise inter-city distances and road durations (OSRM or `haversine * 1.3` fallback) | N/A | `ESTIMATE` / `DEMO` |
| `data/transport_options.json` | Curated train routes (~10 routes), bus/cab per-km INR rate tables, and flight route existence | `INR` | `ESTIMATE` / `DEMO` |
| `data/cost_assumptions.json` | Versioned INR room-night, food/day, local transit/day, room occupancy, and contingency % assumptions | `INR` | `ESTIMATE` |

---

## Provenance Labels (`LIVE | ESTIMATE | DEMO`)

Every record in `data/` includes:
- `provenance`: `"LIVE"` | `"ESTIMATE"` | `"DEMO"`
- `source_note`: Explicit explanation of the upstream open dataset or offline curation basis.
- `last_reviewed`: ISO-8601 date (`YYYY-MM-DD`) when the record was last reviewed.

> **Important Honesty Guarantee:** Static fares, hotel nightly rates, and daily food/transit figures in `data/` are **offline estimates** for travel budgeting and planning. They are **never** live booking inventory or real-time airline/IRCTC/hotel prices.

---

## Open Data Attributions

When refreshed via `scripts/build_data.py`, open geographic and routing metadata comes from:

- **OpenStreetMap / Overpass API & Nominatim** — Map data, city coordinates, accommodation POIs, and attraction POIs are © OpenStreetMap contributors, available under the **Open Database License (ODbL)**. Attribution: *"© OpenStreetMap contributors (ODbL)"*.
- **OSRM (Open Source Routing Machine)** — Road distance and duration calculations derived from OpenStreetMap data (ODbL). When OSRM is unavailable, distances fall back deterministically to `haversine_km * 1.3` (`distance_source: "haversine_1.3_fallback"`).
- **OpenFlights** — Airport and airline route existence reference data licensed under **ODbL / CC-BY-SA** (`https://openflights.org/data.html`).
- **Curated INR Cost Assumptions & Train Schedules** — Hand-curated planning estimates (`ESTIMATE` / `DEMO`) based on publicly documented Indian travel budget bands; not affiliated with IRCTC or any booking provider.
