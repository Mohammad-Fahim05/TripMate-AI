# TripMate AI — Engineering Architecture & Interview Guide

> Grounded technical reference reflecting the actual TripMate AI repository (`backend/`, `frontend/`, `data/`, `evals/`, `.github/workflows/ci.yml`).

---

## 1. 30-Second Pitch

TripMate AI is a **budget-verified, provenance-aware multi-agent travel planner for India** built with FastAPI, LangGraph (`SqliteSaver`), React, TypeScript, Tailwind CSS, and Leaflet. Users submit structured trip parameters (`TripProfile`: origin, destination, dates, travelers, INR budget, stay tier, transport preference, pace), and four bounded agents select grounded routes, stays, and non-overlapping daily itineraries while Python `Decimal` math guarantees arithmetic consistency. Every single cost figure carries explicit data-source provenance and formula notes, backed by persistent SQLite caches, live OpenStreetMap/OSRM/Open-Meteo/Nager.Date adapters, and instant external booking deep-links.

---

## 2. Hybrid Data & Provenance Architecture

TripMate AI separates **static domain tariffs & verified local datasets** (`data/` JSON, validated with 90-day `last_reviewed` staleness checks by `scripts/validate_data.py`) from **dynamic city discovery and route context** (`DATA_MODE=live` vs `DATA_MODE=catalog`):

- **Curated Core (`data/`):** 8 curated Indian cities (`cities.json`), 72 curated hotels (`hotels.json`), 104 curated attractions (`attractions.json`), 56 routes (`route_data.json`), 42 train routes + 2 per-km rate cards + 22 flight routes (`transport_options.json`), `rates.json` (IRCA SL/3AC/2AC rail slabs, AC/Non-AC bus slabs, Sedan/SUV cab + toll slabs, airfare bands, and Indian peak/regular/off-season hotel multipliers), and 24 per-city-tier daily food/transit estimates (`cost_assumptions.json`).
- **Live Discovery & Context (`DATA_MODE=live`):** Expands beyond the 8 curated cities to Indian destinations nationwide via OpenStreetMap (`Nominatim` + `Overpass` with automatic secondary mirror failover), `OSRM` driving distances, `Open-Meteo` daily min/max temperatures & precipitation probabilities, `Nager.Date` Indian public holidays, and optional `RailRadar` live train schedules (`RAILRADAR_API_KEY`).
- **Catalog Mode (`DATA_MODE=catalog`):** Restricts execution to local `data/` JSON with zero outbound HTTP calls (default for automated tests and CI).

```mermaid
flowchart TD
    UI["Frontend UI (React + TS + Leaflet + Booking Deep-Links)"] --> API["FastAPI API + Security Middleware (CSRF, Rate Limit, 256 KB Cap)"]
    API --> Modes{"DATA_MODE Runtime Switch"}
    Modes -->|"catalog (CI & Offline)"| Catalog["Curated JSON Catalog (data/: 8 Cities, 72 Hotels, 104 Attractions, rates.json)"]
    Modes -->|"live"| Cache["SQLite TTL Caches (30d Place, Route Distance, 24h RailRadar)"]
    Cache -->|"Cache Miss / Expired"| Sem["Global Outbound Semaphore (Max 3 Concurrent)"]
    Sem --> OSM["Nominatim (1 req/s) + Overpass Primary -> Kumi Mirror"]
    Sem --> OSRM["OSRM Routing -> Haversine x1.25 Fallback"]
    Sem --> Context["Open-Meteo Weather + Nager.Date Holidays + Optional RailRadar"]
    OSM -->|"Timeout / 429 / 5xx"| OfflineFB["Stale Cache -> Synthetic India Fallback Cities"]
    Catalog --> LG["4-Node LangGraph Pipeline (LLM_PROVIDER=fake or gemini)"]
    Cache --> LG
    OfflineFB --> LG
    OSRM --> LG
    Context --> LG
    LG --> Budget["Python Decimal Budget Engine + Deterministic Scorer + Output Verification"]
```

### Dual Provenance Model (`Provenance` + `ProvenanceKind`)

Every candidate option, itinerary activity, stay, and final budget attaches two orthogonal transparency signals:

1. **Source Provenance (`Provenance`):**
   - `VERIFIED` (`Verified Catalog`) — Curated city/attraction/hotel records from `data/`.
   - `LIVE` (`LIVE`) — Real-time upstream schedule lookup (e.g., `RailRadarProvider` when `RAILRADAR_API_KEY` is active and live request succeeds).
   - `ESTIMATE` (`ESTIMATE`) — Deterministic formula estimates (e.g., IRCA rail slabs, cab/bus per-km rates, curated `cost_assumptions.json` food/local transit).
   - `OSM_ESTIMATE` (`Live Map Data · Estimate`) — Venues discovered dynamically via OpenStreetMap (`osm_*` IDs) with city-category & seasonal baseline INR rates, or Haversine fallback routes.
   - `DEMO` (`DEMO`) — Offline sample schedule/fixture entries.
2. **Calculation Transparency (`ProvenanceKind` rendered by `ProvenanceKindBadge`):**
   - `RULE_BASED_ESTIMATE` (*"Rule-based estimate"*) — Published rail slab calculations or curated entry fee rules.
   - `ASSUMPTION_ENVELOPE` (*"Assumption envelope"*) — Seasonal/city-tier hotel rate bands, flight distance bands, bus/cab road envelopes, or Haversine `×1.25` distance approximations (`distance_is_approximate=True`).
   - `UNKNOWN` (*"Not published"*) — OpenStreetMap venues lacking published entry fees, prompting on-site confirmation.

---

## 3. Five Core Engineering Pillars

### Pillar 1 — Grounding & Two-Way Prompt Sanitization
- **Input & Untrusted External Place Sanitization (`backend/app/guardrails/input_guardrails.py`):** User notes are capped at `1,500` characters, stripped of control characters and `<script>` / HTML tags, screened against non-travel safety patterns (`malware_exploit`, `coding_unrelated`, `medical_legal`, `crypto_trading`), and flagged on prompt-injection regexes (`ignore_instructions`, `reveal_prompt`, `system_tag`, `role_override`, `override_budget`). External OSM venue strings pass through `sanitize_external_place_text()` before reaching any LLM prompt.
- **Output Verification (`backend/app/guardrails/output_verification.py`):** LLM agents output **ID selections and sanitized templates only**—never pricing math or arbitrary URLs. Five deterministic verification stages enforce valid `record_id` membership, hotel `stay_tier` capacity/room counts (`ceil_div`), closed-weekday filtering (e.g., Taj Mahal closed Fridays), non-overlapping time slots, prose scrubbing (`BANNED_PHRASES_ALWAYS` such as `"confirmed"`, `"booked"`, `"guaranteed price"`, plus URL/HTML stripping), and automatic fallback to `FIXED_FINAL_TEMPLATE` whenever ungrounded raw digits appear.

### Pillar 2 — Cache -> Live API -> Catalog Fallback Chains
- **Place Discovery (`backend/app/agents/place_provider.py`):** Resolves `Curated Catalog` -> `30-day SQLite Cache (cached_city_catalog)` -> `Nominatim` (1.1s rate-limit spacing + descriptive `User-Agent`) & `Overpass` primary (`overpass-api.de`, 25s timeout) with automatic failover to `overpass.kumi.systems` on timeouts, HTTP `429`, or `5xx` -> `stale SQLite cache` -> `_OFFLINE_INDIA_FALLBACK_CITIES`.
- **Routing (`backend/app/agents/distance_provider.py`):** Checks `cached_routes` SQLite cache -> live `OSRM` driving geometry -> great-circle `Haversine × 1.25` fallback flagged with `distance_source="haversine_1.25_fallback"` and `is_approximate=True` (`"Approximate road distance"` badge in UI).
- **Rail Schedule Enrichment (`backend/app/services/railradar_provider.py`):** Optional `RAILRADAR_API_KEY` queries `RailRadar` with a 24-hour `cached_rail_schedules` SQLite TTL cache for live train durations (`schedule_provenance="LIVE"`), falling back silently to `65 km/h` formula durations on missing key, timeout, or upstream errors while keeping `Decimal` IRCA slab fares intact.
- **Bounded Concurrency & Health Telemetry (`backend/app/core/provider_health.py`):** All outbound HTTP requests acquire `GLOBAL_OUTBOUND_SEMAPHORE = asyncio.Semaphore(3)` / `GLOBAL_OUTBOUND_SYNC_SEMAPHORE`, and `GET /api/v1/health` exposes `status`, `last_success_at` (`"not_called_yet"` or UTC ISO timestamp), and `last_error` across `nominatim_overpass`, `osrm`, `open_meteo`, `nager_date`, and `railradar`.

### Pillar 3 — Exact `Decimal` INR Pricing & Deterministic Weighted Scorer
- **Zero-Float Financial Arithmetic (`backend/app/services/budget_service.py` & `hotel_pricing.py`):** All monetary calculations use `decimal.Decimal` (`quantize_inr` with `ROUND_HALF_UP`). Transport rates pull from `data/rates.json` (e.g., Train `3AC ₹1.65/km` with `[SL ₹0.75, 2AC ₹2.45]` range; Sedan cab `₹12.00/km + ₹1.60/km toll`). Hotel rates apply city category (`metro`, `tourist_town`, `hill_station`) and seasonal multipliers (`Peak +25%` (`1.25`), `Regular` (`1.00`), `Off-Season -15%` (`0.85`)) plus variance multipliers (`0.90x–1.15x`) to output `[min_estimate_inr, max_estimate_inr]`.
- **Multi-Preset Option Scorer (`backend/app/agents/scorer.py`):** Computes normalized `0–100` `cost_score`, `time_score`, `comfort_score`, and `confidence_score`, producing instant pre-computed totals across three UI presets:
  - **Balanced:** `0.35 cost + 0.30 time + 0.20 comfort + 0.15 confidence`
  - **Cheapest:** `0.60 cost + 0.10 time + 0.10 comfort + 0.20 confidence`
  - **Fastest:** `0.20 cost + 0.60 time + 0.10 comfort + 0.10 confidence`

### Pillar 4 — 4-Node LangGraph Orchestration (`LLM_PROVIDER` Decoupled from `DATA_MODE`)
- **Graph Topology (`backend/app/agents/graph.py`):** Compiled `StateGraph` backed by `SqliteSaver` checkpoints keyed by `session_id` (`thread_id`):
  1. `START` fans out in parallel to `transport_agent` (subject to deterministic `<250 km` / `250–800 km` / `>800 km` `apply_transport_policy`) and `hotel_agent`.
  2. Both join into `itinerary_agent`, which constructs weather-aware and holiday-aware daily slots with a conditional self-correction loop (up to `max_itinerary_revisions = 2`).
  3. `final_response_agent` synthesizes templated executive narrative, `day_strategy_note` subtitles, `stop_narratives`, and `contextual_tip` pills, emitting verified `FinalTripPlanPayload` and `AgentEventModel` audit rows.
- **Clean Provider Decoupling (`backend/app/core/config.py`):** `LLM_PROVIDER` (`"fake"` | `"gemini"`) controls reasoning only, while `DATA_MODE` (`"catalog"` | `"live"`) controls external geo/context APIs—allowing `fake + live` testing as cleanly as `gemini + live`. Enforced token guardrails cap jobs at `MAX_LLM_CALLS_PER_JOB=12`, `MAX_TOKENS_PER_JOB=16,000`, and `MAX_DAILY_TOKENS=500,000` (`daily_token_usage` SQLite table).

### Pillar 5 — Security & CI Quality Gates
- **Application Hardening (`backend/app/core/middleware.py`, `main.py`):** Double-submit `CSRFMiddleware` on mutating endpoints, `MaxRequestSizeMiddleware` (262,144 bytes / 256 KB), per-session and per-IP `SlidingWindowRateLimiter` (`60 req / 60s`), `X-Request-ID` tracing, HTTP `403` cross-session isolation on all jobs and plans, and startup validation requiring `SECRET_KEY >= 32` chars in production.
- **Automated CI Pipeline (`.github/workflows/ci.yml`):** Enforces `scripts/validate_data.py --max-age-days 90`, `ruff check`, `mypy`, `pytest --cov=app --cov-fail-under=80` (`106 passed` offline tests + 1 `@pytest.mark.live` integration test), `scripts/run_evals.py --provider fake` (all 17 scenarios), frontend ESLint + `tsc --noEmit` + Vitest (`11 passed`) + Vite build, `gitleaks`, `pip-audit`, `npm audit`, Trivy container scans, and `docker compose` + `scripts/smoke_test.py` end-to-end health verification.

---

## 4. Interview Q&A Matrix

| Question | Concise, Grounded Answer |
|---|---|
| **Why 4 LangGraph agents instead of a single mega-prompt?** | Separating transport, hotel, itinerary, and final prose isolates schema contracts and lets `transport_agent` and `hotel_agent` run in parallel before `itinerary_agent`. Each node selects strictly from pre-filtered `record_id` candidates (verified deterministically before downstream steps), and `itinerary_agent` gets a bounded 2-revision repair loop without re-generating transport or hotel choices. |
| **What happens during a Gemini or Overpass API outage?** | If Overpass primary (`overpass-api.de`) times out at 25s or returns `429`/`5xx`, `PlaceProvider` automatically fails over to `overpass.kumi.systems`, then stale SQLite cache, then synthetic India fallback cities—surfacing a calm `Data source notice` banner in the UI. If Gemini fails, times out, or exceeds `MAX_TOKENS_PER_JOB` / `MAX_DAILY_TOKENS`, deterministic fallbacks recover valid grounded plans (`fallback_recovered`). |
| **Why enforce Python `Decimal` instead of `float` for INR math?** | `float` introduces binary rounding drift across multi-pax, multi-night, and percentage-contingency aggregations (e.g., subtotal + contingency vs itemized sum checks). `core/decimal_utils.py` (`quantize_inr` with `ROUND_HALF_UP`) keeps every budget summary, lever savings calculation, and test assertion exact to the paisa—verified by `decimal_budget_consistency=100.0%` in evals. |
| **How do you measure quality beyond unit tests?** | `scripts/run_evals.py` executes 17 end-to-end HTTP + Alembic SQLite + `SqliteSaver` scenarios (`evals/scenarios.yaml`) plus adversarial prompt-injection and hallucinated-ID suites. Latest verified run (`LLM_PROVIDER=fake`): **`17/17 (100.0%) passed`**, `100.0% (13/13)` grounded-place rate, `100.0% (13/13)` Decimal consistency, `100.0% (13/13)` cross-session isolation, `7.7%` schema retry rate, `243 ms` median / `337 ms` p95 latency. |
| **What are the honest limitations of the system today?** | (1) Single-node SQLite (`tripmate.db`) limits horizontal multi-replica scaling. (2) Dynamically discovered OSM venues lack verified gate timings or ticket prices (`"Live OSM venues included; opening hours unconfirmed"` / `"Not published"` tooltips). (3) Transport/hotel rates are transparent planning estimates unless users click `"Check live price →"` external booking deep-links (optional `RailRadar` supplies schedules only, not booking APIs). (4) Trip inputs are strictly structured `TripProfile` forms (deliberately no unconstrained NLP free-text endpoint). |
| **What are your next production scaling steps?** | Move OLTP state, `cached_city_catalog`, and LangGraph checkpointing from SQLite to managed PostgreSQL + Redis rate limiting/caching; move background `planning_jobs` off FastAPI `BackgroundTasks` onto dedicated worker queues (ARQ/Celery); and add scheduled `RAILRADAR` / live flight fare feed workers while preserving deterministic `Decimal` auditability. |

---

## 5. 3-Minute Live Demo Script (Jodhpur)

Use a **non-curated destination (`Jodhpur`)** so interviewers immediately see live discovery beyond the 8 curated JSON cities:

1. **0:00–0:40 — Structured Form & Pre-Submit Budget Check:**
   - Select Origin `Delhi` and type Destination **`Jodhpur`** (not in `data/cities/cities.json`), pick future 3-night dates, `2 travelers`, budget `₹28,000`, `Midrange` stay tier.
   - Highlight the live pre-submit estimate panel (`GET /api/v1/catalog/estimate`) and explain that Jodhpur is being resolved dynamically (`Nominatim` -> `Overpass` with `overpass.kumi.systems` failover -> 30-day SQLite cache) with seasonal hotel bands from `data/rates.json`.
   - Click **Plan My Trip**.
2. **0:40–1:25 — Calm Transparency Banners & Provenance Tooltips:**
   - Point out the top **Plan Header**, the `"Estimates only — verify fares, schedules, and entry fees before booking"` banner, and the calm **`Data source notice`** banner (*"Live OSM venues included; opening hours unconfirmed."* or catalog fallback notice).
   - Hover/click the **`Rule-based estimate`**, **`Assumption envelope`**, and **`Not published`** pills (`ProvenanceKindBadge`) to reveal exact calculation formulas (`calculation_note`, e.g., rail slab formula, seasonal multiplier, or unconfirmed OSM fee warning).
   - Point out the **`Live Map Data · Estimate`** badge (`OSM_ESTIMATE`) and Leaflet destination map pins.
3. **1:25–2:15 — Instant Preset Re-Ranking & Booking Deep-Links:**
   - Toggle the **Priority Scoring Preset** bar between **`Balanced`**, **`Cheapest`**, and **`Fastest`**. Explain that all component scores (`Cost · Time · Comfort · Confidence`) and `Score 0–100` totals come pre-computed from Python (`backend/app/agents/scorer.py`), so re-ranking transport & hotels on the client requires zero API round-trips.
   - Point out `"Approximate road distance"` if OSRM fell back to Haversine `×1.25`, and click **`Check live price →`** to demonstrate safe external deep-links (`IRCTC`, `Google Flights`, `Booking.com` with `noopener noreferrer`).
4. **2:15–3:00 — Weather-Aware Day Cards & `.ics` Calendar Export:**
   - Switch between Day tabs showing `item count · daily INR subtotal · max°/min°` weather badges (`Open-Meteo`) and holiday pills (`Nager.Date`).
   - Expand a Day card to show the italicized **`day_strategy_note`**, the **`Night 1 of 3`** stay badge, and an activity card's `narrative` + `contextual_tip` pill.
   - Click **`Export Calendar (.ics)`** to download a valid `.ics` file ready for Google Calendar or Apple Calendar.
