# ADR-006: Layered Transport Provider (`LocalTransportProvider` + Optional `RailRadarAdapter`)

- **Status:** Accepted
- **Date:** 2026-12-03
- **Impacts:** Phase 4, Phase 5

## Context
TripMate AI must remain 100% functional offline using curated JSON catalogs (`data/`), while allowing optional live train schedule enrichment without ever trusting external prices or breaking offline reliability.

## Decision
1. Define a `TransportProvider` interface returning normalized `TransportOption` items.
2. **`LocalTransportProvider`** (enabled by default) serves offline trains (`schedule_provenance="DEMO"`, `fare_provenance="ESTIMATE"`), buses (`ESTIMATE`), cabs (`ESTIMATE`), and OpenFlights routes (`schedule_provenance="DEMO"`, `fare_provenance="ESTIMATE"`).
3. **`RailRadarAdapter`** (disabled by default via `RAILRADAR_ENABLED=false`) optionally fetches live train schedule metadata with a strict `5s` timeout when `RAILRADAR_ENABLED=true` and `RAILRADAR_API_KEY` is configured:
   - Automatically falls back to `LocalTransportProvider` on timeout, HTTP error, or quota exhaustion.
   - Always attaches deterministic `Decimal` INR fares from `data/transport_options.json` (never trusting external or LLM-provided prices).

## Consequences
- Zero network calls are required in default/CI mode.
- Live schedule enrichment, when enabled, stays strictly bounded by a 5-second timeout and cannot corrupt `Decimal` fare integrity.
