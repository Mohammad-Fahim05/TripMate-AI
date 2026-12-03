# ADR-003: Offline JSON Catalogs (8 Indian Cities, INR) & Provenance Labels

- **Status:** Accepted
- **Date:** 2026-12-03
- **Impacts:** Phase 2, Phase 4

## Context
TripMate AI follows an offline-first JSON data strategy using free/open data sources and must never fabricate live prices or make unrequested network calls during trip planning.

## Decision
1. Seed offline JSON catalogs (`data/cities/`, `data/transport/`, `data/hotels/`, `data/attractions/`) covering **8 Indian cities**:
   - **Delhi**, **Jaipur**, **Agra**, **Manali**, **Rishikesh**, **Varanasi**, **Goa**, **Udaipur**.
2. Standardize all monetary amounts in **INR** using Python `decimal.Decimal` only (stored as exact decimal strings in JSON, never floats).
3. Tag every item and API response with explicit provenance labels from the enum: **`LIVE | ESTIMATE | DEMO`**.
4. Enforce **zero live network calls during request handling** (`POST /api/v1/trips/plan` and related planning endpoints operate strictly against local `data/` catalogs).

## Consequences
- Planning requests are fast, deterministic, and completely functional offline.
- Users always see transparent `LIVE | ESTIMATE | DEMO` provenance indicators on transport, hotel, and attraction items.
