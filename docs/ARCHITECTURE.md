# TripMate AI — System Architecture

> **Document Status:** Initialized (Pre-Implementation — Pending Approval)  
> **Legend:** Items labeled **[Confirmed]** are mandated requirements. Items labeled **[Proposed - ADR-XXX]** await owner approval.

---

## 1. High-Level Architecture Overview

TripMate AI separates **user interaction**, **API & validation**, **multi-agent reasoning**, **deterministic financial/data logic**, and **local persistence** into cleanly bounded layers:

```
┌─────────────────────────────────────────────────────────────────────────┐
│                    React + TypeScript Frontend [Confirmed]              │
│   Trip Form │ Itinerary & Budget View │ Provenance Badges │ Sessions    │
└───────────────────────────────────┬─────────────────────────────────────┘
                                    │ HTTPS / REST JSON
                                    ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                       FastAPI Backend [Confirmed]                       │
│   API Routers │ Request Validation │ Session Service │ Decimal Budget   │
└───────────┬───────────────────────┬─────────────────────────┬───────────┘
            │                       │                         │
            ▼                       ▼                         ▼
┌───────────────────────┐ ┌──────────────────────┐ ┌──────────────────────┐
│ LangGraph 4-Agent     │ │ Guardrails & Output  │ │ SQLite Database      │
│ Pipeline [Confirmed]  │ │ Verification         │ │ [Confirmed]          │
│                       │ │ [Confirmed]          │ │                      │
│ 1. Transport Agent    │ │ - Schema Validation  │ │ - Trip Sessions      │
│ 2. Hotel Agent        │ │ - Grounding Check    │ │ - Generated Plans    │
│ 3. Itinerary Agent    │ │ - Decimal Audit      │ │ - Agent Traces       │
│ 4. Final Response     │ │ - Feasibility Check  │ │ - Guardrail Events   │
└───────────┬───────────┘ └──────────────────────┘ └──────────────────────┘
            │
            ▼
┌─────────────────────────────────────────────────────────────────────────┐
│              Offline-First JSON Data Layer [Confirmed]                  │
│   data/cities │ data/transport │ data/hotels │ data/attractions         │
│   + Optional Free/Open Data Adapters (e.g., OSM/Open-Meteo) [ADR-003]   │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Backend & Frontend Responsibilities

### Backend (`backend/`) — FastAPI [Confirmed]
- **API Layer (`backend/app/api/`):**
  - Expose REST endpoints for trip planning (`POST /api/v1/trips/plan`), session retrieval (`GET /api/v1/sessions`, `GET /api/v1/sessions/{id}`), reference destinations/datasets (`GET /api/v1/destinations`), and health/readiness (`GET /api/v1/health`).
  - Enforce strict Pydantic request/response schemas and structured HTTP error payloads.
- **Orchestration Layer (`backend/app/agents/`):**
  - Manage the LangGraph `StateGraph` connecting the four agents with bounded retries on guardrail failures.
- **Domain & Budget Services (`backend/app/services/`):**
  - Load and index offline JSON catalogs (`data/`).
  - Execute all monetary math (transport cost, hotel nightly rate × nights, attraction fees, buffer/contingency, budget remaining) using Python `decimal.Decimal` (`ROUND_HALF_UP`, 2 decimal places).
- **Guardrails Layer (`backend/app/guardrails/`):**
  - Validate agent outputs against catalog records, dates, and `Decimal` budget bounds before advancing state.
- **Persistence Layer (`backend/app/db/`, `backend/app/models/`):**
  - Store trip requests, validated plans, agent execution summaries, and provenance flags in SQLite.

### Frontend (`frontend/`) — React + TypeScript [Confirmed]
- **Trip Intake UI:** Collect origin, destination, start/end dates, travelers, total budget, currency (from supported offline set), and travel preferences with client-side validation.
- **Structured Results View:** Render transport options, hotel selection, day-by-day itinerary, and itemized `Decimal`-accurate budget breakdown.
- **Provenance & Honesty UI:** Display clear badges indicating offline/estimated/open-reference data sources so users never mistake estimates for live booking prices.
- **Session History View:** Browse and reload previously saved trip plans from SQLite via FastAPI.
- **Tooling [Proposed - ADR-004]:** Vite + React 18 + TypeScript, strict `tsc` checks, CSS Modules or Tailwind CSS (to be decided in ADR-004).

---

## 3. Four-Agent LangGraph Design [Confirmed]

### Shared Graph State (`TripGraphState`)
- `session_id: str`
- `trip_request: TripRequest` (validated input: origin, destination, dates, travelers, budget as `Decimal`, preferences)
- `candidate_data: dict` (filtered offline JSON records for transport, hotels, attractions, city metadata)
- `transport_output: TransportPlan | None`
- `hotel_output: HotelPlan | None`
- `itinerary_output: ItineraryPlan | None`
- `budget_summary: BudgetSummary | None` (computed deterministically by `BudgetService`, not by LLM)
- `final_response: FinalTripResponse | None`
- `validation_errors: list[GuardrailViolation]`
- `retry_counts: dict[str, int]`

### Agent Flow & Interactions

```
[Input & Offline Retrieval]
          │
          ▼
  (1) Transport Agent ──► [Guardrail: Grounding & Dates] ──(fail & retries < max)──┐
          │                                                                        │
          │ (pass)                                      ◄──────────────────────────┘
          ▼
  (2) Hotel Agent ──────► [Guardrail: Grounding & Nights] ─(fail & retries < max)──┐
          │                                                                        │
          │ (pass)                                      ◄──────────────────────────┘
          ▼
  (3) Itinerary Agent ──► [Guardrail: Schedule & Attractions]
          │
          │ (pass)
          ▼
  [Deterministic Decimal Budget Engine]  (Python service node — zero LLM math)
          │
          ▼
  (4) Final Response Agent ──► [Guardrail: Consistency & Provenance] ──► [SQLite Persist & Return]
```

1. **Transport Agent**
   - **Inputs:** Origin, destination, travel dates, passenger count, remaining budget cap, filtered `data/transport/` candidates.
   - **Responsibilities:** Choose best-fit route(s) from offline catalog; explain rationale; emit structured `TransportPlan` referencing exact catalog `record_id`s.
2. **Hotel Agent**
   - **Inputs:** Destination, check-in/check-out nights (derived from transport arrival/departure or request dates), guest count, remaining budget allocation, filtered `data/hotels/` candidates.
   - **Responsibilities:** Select hotel option(s) matching tier/occupancy; emit structured `HotelPlan` referencing catalog `record_id`s.
3. **Itinerary Agent**
   - **Inputs:** Destination city metadata, selected hotel area, transport arrival/departure times, trip duration, filtered `data/attractions/` records.
   - **Responsibilities:** Build realistic day-by-day plans avoiding closed-day conflicts or overpacked schedules; emit `ItineraryPlan` referencing catalog `record_id`s.
4. **Final Response Agent**
   - **Inputs:** Validated `TransportPlan`, `HotelPlan`, `ItineraryPlan`, plus the deterministic `Decimal` `BudgetSummary`.
   - **Responsibilities:** Produce user-friendly narrative summary, highlights, packing/travel tips grounded in city metadata, and explicit data-source disclaimers without altering any numbers in `BudgetSummary`.

*Note on LLM Execution & Offline Determinism [Proposed - ADR-001]:* To support zero-key local development and deterministic CI testing, an `LLMProvider` abstraction will support both a configured LLM provider and a deterministic `mock`/`rule_based` fallback mode.

---

## 4. Database & Session Design (SQLite) [Confirmed]

SQLite serves as the single transactional store for TripMate AI.

### Proposed Relational Schema [Proposed - ADR-002]
- **`sessions`**
  - `id` (TEXT PK, UUIDv4)
  - `created_at` (TEXT, ISO-8601 UTC)
  - `updated_at` (TEXT, ISO-8601 UTC)
  - `status` (TEXT: `pending | completed | failed | partial`)
  - `request_json` (TEXT, validated request payload)
- **`trip_plans`**
  - `id` (TEXT PK, UUIDv4)
  - `session_id` (TEXT FK -> `sessions.id`, indexed)
  - `transport_json` (TEXT)
  - `hotel_json` (TEXT)
  - `itinerary_json` (TEXT)
  - `budget_json` (TEXT — `Decimal` values serialized as exact decimal strings, e.g. `"1250.00"`)
  - `final_response_json` (TEXT)
  - `data_provenance_summary` (TEXT)
- **`agent_runs`**
  - `id` (TEXT PK, UUIDv4)
  - `session_id` (TEXT FK -> `sessions.id`, indexed)
  - `agent_name` (TEXT: `transport | hotel | itinerary | final_response`)
  - `attempt` (INTEGER)
  - `status` (TEXT: `passed | failed_guardrail | error`)
  - `latency_ms` (INTEGER)
  - `guardrail_notes` (TEXT, nullable)
  - `created_at` (TEXT, ISO-8601 UTC)

### Session & Concurrency Notes
- SQLite runs with `WAL` (Write-Ahead Logging) mode enabled and `foreign_keys = ON` for concurrent read reliability.
- In production/staging containers, the SQLite database file is mounted on a persistent volume (`/app/storage/tripmate.db` or configured via `DATABASE_URL`).

---

## 5. Offline-First Data & Budget Design [Confirmed]

- **Primary Source (`data/`):** Curated JSON catalogs (`cities/`, `transport/`, `hotels/`, `attractions/`) validated at startup against JSON Schema / Pydantic models.
- **Open Source Enrichment [Proposed - ADR-003]:** Optional, explicitly opt-in adapters for free/open APIs (e.g., Open-Meteo for seasonal/forecast weather, Nominatim/OpenStreetMap for coordinates) that cache responses locally and gracefully fall back to offline JSON when offline or rate-limited.
- **Budget Arithmetic:** All prices stored as strings or integer minor units in JSON and parsed directly into `decimal.Decimal` in Python. No `float` intermediate conversions are permitted.

---

## 6. Cross-References
- [ROADMAP.md](ROADMAP.md)
- [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md)
- [DATA_SOURCES.md](DATA_SOURCES.md)
- [SECURITY_AND_GUARDRAILS.md](SECURITY_AND_GUARDRAILS.md)
- [TESTING_STRATEGY.md](TESTING_STRATEGY.md)
- [DEPLOYMENT.md](DEPLOYMENT.md)
- [decisions/README.md](decisions/README.md)
