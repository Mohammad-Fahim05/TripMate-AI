# TripMate AI — Data Sources & Offline-First Strategy

> **Document Status:** Aligned with Accepted ADR-003  
> **Contract Alignment:** Offline-first JSON storage in INR (`Decimal`), 8 Indian cities, `LIVE | ESTIMATE | DEMO` provenance labels, and zero live network calls during request handling.

---

## 1. Core Data Policy (Accepted ADR-003)

1. **Offline-First Primary Source:** TripMate AI operates strictly against curated JSON files stored under `data/` during request handling. **No live network calls are permitted during trip-planning requests.**
2. **Seeded Destinations (8 Indian Cities):**
   - `Delhi`, `Jaipur`, `Agra`, `Manali`, `Rishikesh`, `Varanasi`, `Goa`, `Udaipur`.
3. **INR & Decimal Only:** All monetary amounts are denominated in **INR**, stored as exact decimal strings in JSON (e.g., `"2400.00"`), and parsed exclusively into Python `decimal.Decimal`.
4. **Provenance Labels (`LIVE | ESTIMATE | DEMO`):**
   - Every priced or schedule item carries a mandatory provenance enum value:
     - `LIVE`: Only permitted when verified from an explicitly synced/approved live feed (not used for static offline catalogs).
     - `ESTIMATE`: Curated offline cost/duration estimates grounded in open reference benchmarks.
     - `DEMO`: Illustrative sample catalog entries used for offline planning and testing.

---

## 2. Offline JSON Dataset Layout (`data/`)

| Folder | Contents | Key Fields (Phase 2) |
|---|---|---|
| `data/cities/` | Metadata for the 8 Indian cities | `city_id`, `name`, `state`, `currency` (`"INR"`), `coordinates`, `best_seasons`, `provenance` (`LIVE \| ESTIMATE \| DEMO`) |
| `data/transport/` | Inter-city & local transport options | `record_id`, `origin_city_id`, `destination_city_id`, `mode`, `provider_label`, `duration_minutes`, `estimated_price_inr` (string), `provenance` |
| `data/hotels/` | Curated accommodation options | `record_id`, `city_id`, `name`, `tier`, `neighborhood`, `nightly_rate_inr` (string), `max_guests`, `amenities`, `provenance` |
| `data/attractions/` | Curated points of interest & activities | `record_id`, `city_id`, `name`, `category`, `neighborhood`, `entry_fee_inr` (string), `typical_duration_hours`, `closed_days`, `coordinates`, `provenance` |

---

## 3. Validation & Maintenance (Phase 2)

- Every JSON file under `data/` will be validated by `scripts/validate_data.py` and unit tests (`tests/unit/`).
- All records require unique `record_id` values, valid `Decimal`-parseable INR prices `>= 0`, and valid `LIVE | ESTIMATE | DEMO` provenance tags.
