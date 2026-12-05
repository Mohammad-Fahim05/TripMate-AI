# TripMate AI

TripMate AI is a grounded, budget-aware India trip planner built with **FastAPI**, **LangGraph**, **SQLite**, and **React + TypeScript**. It combines deterministic financial and geographic engines with structured LLM agents so every itinerary uses verified catalog or OpenStreetMap places, exact `Decimal` INR arithmetic, transparent data-provenance badges, and zero hallucinated prices.

---

## Table of Contents

1. [Core Design Philosophy](#core-design-philosophy)
2. [Tech Stack — What We Use & Why](#tech-stack--what-we-use--why)
3. [System Architecture & Agent Orchestration](#system-architecture--agent-orchestration)
4. [Step-by-Step Request Lifecycle](#step-by-step-request-lifecycle)
5. [Deterministic Guardrails & Provenance Model](#deterministic-guardrails--provenance-model)
6. [Key Features](#key-features)
7. [Project Structure](#project-structure)
8. [3-Minute Live Demo Walkthrough](#3-minute-live-demo-walkthrough)
9. [Quick Start (Local & Docker)](#quick-start-local--docker)
10. [Verification, Linting & Tests](#verification-linting--tests)

---

## Core Design Philosophy

LLM-only travel planners frequently invent hotel rates, quote nonexistent routes, double-book days, or drift on total costs. TripMate AI prevents this by enforcing a strict **separation of responsibilities**:

- **LLMs only select and narrate within grounded bounds:** Agents pick from server-supplied candidate IDs (`record_id`) and write editorial notes using only verified catalog/OSM metadata and numeric `{{placeholders}}`.
- **Python owns all math, routing, scoring, and validation:** All fares, seasonal hotel multipliers, contingencies, preset scores, opening-hour checks, and rainy-day reordering run deterministically in Python with `Decimal` arithmetic (`ROUND_HALF_UP`).
- **Zero-LLM instant adjustments:** Switching transport modes, changing hotels, applying `Fit My Budget` levers, toggling priority presets (`Balanced` / `Cheapest` / `Fastest`), and exporting `.ics` calendars execute without calling the LLM.

---

## Tech Stack — What We Use & Why

Ordered from data foundation through orchestration, security, and presentation:

| Layer | Technology / Source | Why We Use It | Key Modules |
| :--- | :--- | :--- | :--- |
| **1. Data & Geo Discovery** | Curated JSON (`data/`) + **OpenStreetMap** (`Nominatim` & `Overpass API`) | Curated data gives instant, verified coverage for 8 major destinations (`72` hotels, `104` attractions, `56` routes); OSM fallback resolves any other Indian city on demand without paid map APIs. | [`place_provider.py`](backend/app/agents/place_provider.py), [`cities.json`](data/cities/cities.json), [`hotels.json`](data/hotels/hotels.json), [`attractions.json`](data/attractions/attractions.json) |
| **2. Routing & Pricing** | **OSRM** Public Routing API + Haversine `× 1.25` + `data/rates.json` + Python `Decimal` | OSRM calculates realistic road distances (`km`) cached in SQLite; Haversine fallback ensures offline resilience; `Decimal` formulas compute exact INR ranges with zero floating-point drift. | [`distance_provider.py`](backend/app/agents/distance_provider.py), [`transport_provider.py`](backend/app/services/transport_provider.py), [`hotel_pricing.py`](backend/app/agents/hotel_pricing.py), [`rates.json`](data/rates.json) |
| **3. Weather & Holidays** | **Open-Meteo** + **Nager.Date** (`PublicHolidays/{year}/IN`) | Free, unauthenticated APIs provide daily `max°/min°C`, precipitation probability (`%`), and Indian public holidays; cached in memory with short timeouts and silent fallback so offline runs never fail. | [`context_providers.py`](backend/app/services/context_providers.py) |
| **4. Multi-Preset Scorer** | Pure Python `Decimal` Weighted Scorer | Scores transport & stay options on 4 normalized `0–100` axes (`Cost`, `Time`, `Comfort`, `Confidence`) across `balanced`, `cheapest`, and `fastest` presets so UI re-ranking is instantaneous. | [`scorer.py`](backend/app/agents/scorer.py) |
| **5. Persistence & State** | **SQLite** + **SQLAlchemy 2** + **Alembic** + `LangGraph SqliteSaver` | Single-file ACID storage for sessions, async job progress, `AgentEventModel` audit telemetry, 30-day city/route caches, and LangGraph state checkpoints—ideal for single-node Docker/Render deploys. | [`entities.py`](backend/app/models/entities.py), [`checkpointer.py`](backend/app/db/checkpointer.py), [`alembic/`](backend/alembic/versions) |
| **6. Agent Orchestration** | **LangGraph** `StateGraph` + **Gemini JSON Mode** / deterministic **`FakeLLM`** | Models parallel fan-out (`transport` + `hotel`), bounded retry/revision loops (`itinerary`), and strict JSON schemas (`responseSchema`)—while `FakeLLM` runs offline tests & CI with zero API keys. | [`graph.py`](backend/app/agents/graph.py), [`llm_provider.py`](backend/app/agents/llm_provider.py) |
| **7. Guardrails & Verification** | **Pydantic v2** (`extra="forbid"`) + Custom Input/Output Validators | Blocks prompt injection in notes, enforces per-job/daily LLM token caps, rejects hallucinated place IDs or ungrounded currency figures in prose, and recovers via deterministic fallbacks. | [`input_guardrails.py`](backend/app/guardrails/input_guardrails.py), [`output_verification.py`](backend/app/guardrails/output_verification.py) |
| **8. Backend API & Auth** | **FastAPI** + **Uvicorn** (single worker) + Signed `HttpOnly` Cookies + CSRF | Async REST API with background planning jobs, `HMAC-SHA256` anonymous sessions, `X-CSRF-Token` protection on mutations, and dynamic `${PORT:-8000}` binding for Render/Docker. | [`main.py`](backend/app/main.py), [`plans.py`](backend/app/api/plans.py), [`security.py`](backend/app/core/security.py), [`Dockerfile`](backend/Dockerfile) |
| **9. Frontend UI** | **React 19**, **TypeScript**, **Tailwind CSS v4**, **TanStack Query**, **Leaflet**, **Recharts**, **Vitest** | Responsive SPA polling job status with backoff, auto-scrolling to results, rendering `L.divIcon` map pins, interactive provenance tooltips, client preset sorting, booking deep-links, and `.ics` calendar export. | [`TripPlanResult.tsx`](frontend/src/components/TripPlanResult.tsx), [`TripMap.tsx`](frontend/src/components/TripMap.tsx), [`calendarExport.ts`](frontend/src/utils/calendarExport.ts) |

---

## System Architecture & Agent Orchestration

TripMate AI separates synchronous **validation/pre-check endpoints** from the asynchronous **4-Agent LangGraph Execution Pipeline** wrapped in deterministic Python pre-processing and post-processing.

```mermaid
flowchart TD
    UI["React SPA · Form, Pre-Check, Preset Toggle, Map & .ics Export"]
    UI -->|"GET /api/v1/catalog/estimate"| EST["Pre-Submit Budget & Smart Tier Engine"]
    UI -->|"POST /api/v1/plans (+ Signed Cookie & X-CSRF-Token)"| API["FastAPI · RequestParser & Input Guardrails"]

    API -->|"1. Resolve Cities"| PP["PlaceProvider (Curated 8 Cities -> 30d SQLite Cache -> OSM Nominatim/Overpass)"]
    API -->|"2. Compute Route & Options"| TP["DistanceProvider (OSRM -> cached_routes -> Haversine×1.25) + rates.json"]
    API -->|"3. Score Candidates"| SC["Deterministic Option Scorer (Balanced / Cheapest / Fastest)"]
    API -->|"4. Fetch Context (silent fallback)"| CTX["TripContextProvider (Open-Meteo Weather & Nager.Date India Holidays)"]

    PP & TP & SC & CTX -->|"Enqueue Background Job + Thread Checkpointer"| GRAPH

    subgraph GRAPH["4-Agent LangGraph StateGraph (SqliteSaver Checkpointed)"]
        direction TB
        START(["START"]) --> T["Agent 1: Transport Agent · picks from grounded IDs"]
        START --> H["Agent 2: Hotel Agent · picks from grounded city stays"]
        T --> I["Agent 3: Itinerary Agent · builds day slots avoiding overlaps & closed days"]
        H --> I
        I -->|"Validation failed & revisions <= 2"| I
        I -->|"Validated or deterministic fallback"| F["Agent 4: Final Response Agent · summary template, day strategy & stop narratives"]
        F --> DONE(["END"])
    end

    T -.->|"Validate ID + attach Decimal fares"| OV["Output Verification & Post-LLM Numeric Guardrail"]
    H -.->|"Validate ID + seasonal multiplier (Peak/Regular/Off)"| OV
    I -.->|"Enforce unique stops, hours & >=60% rain indoor ordering"| OV
    F -.->|"Reject any currency figure missing from Decimal ledger"| OV

    OV -->|"Persist FinalTripPlanPayload & AgentEvents"| DB[("SQLite Database")]
    UI <-->|"GET /api/v1/jobs/{id} & Zero-LLM PATCH Switchers"| API
```

### Inside the 4 Agents (`backend/app/agents/graph.py`)

| Step | Node | Execution Model | Input Given to LLM | Deterministic Guardrail After LLM |
| :--- | :--- | :--- | :--- | :--- |
| **1a** | `transport_agent` | Runs **in parallel** with `hotel_agent` from `START` | Grounded candidate IDs, mode labels, and duration (no price invention permitted) | Verifies `selected_record_id` against policy-filtered options; attaches exact `Decimal` range fares, `provenance_kind`, and `0–100` scores across all 3 presets. |
| **1b** | `hotel_agent` | Runs **in parallel** with `transport_agent` from `START` | Destination stays matching `city_id` with category, tier, and neighborhood | Verifies `selected_record_id`; applies seasonal multiplier (`Peak +25%`, `Regular`, `Off -15%`) and room rounding (`ceil(travelers / 2)`), plus builds up to 3 tier options + 1 cheaper alternative if over budget. |
| **2** | `itinerary_agent` | Joins after both `transport` & `hotel`; **max 2 revision loops** (`max_itinerary_revisions=2`) | `days_meta` (weekday, Open-Meteo `is_rainy`, public holiday) + open city attractions & pacing-block templates | Rejects unknown IDs, repeated attractions, overlapping windows, `end_hour <= start_hour`, or `closed_days` violations; reorders indoor attractions (`museum`, `palace`, `market`, `cultural`) earlier on days with `precip_prob >= 60%`; falls back cleanly if revisions exhaust. |
| **3** | `final_response_agent` | Runs once after itinerary passes | Validated ledger metadata, transport/hotel labels, and grounded `days_detail` facts | Parses structured JSON (`summary_template`, `highlights`, `travel_tips`, `day_strategies`, `stop_narratives`), enforces `{{placeholder}}` integrity, strips HTML/URLs/banned claims (`"booked"`, `"confirmed"`), and **rejects any currency figure not present in the `Decimal` ledger**, falling back to deterministic prose per day/stop if triggered. |

---

## Step-by-Step Request Lifecycle

1. **Anonymous Session & CSRF Bootstrap (`GET /api/v1/csrf`, `POST /api/v1/sessions`):** Issues an `HMAC-SHA256` signed `HttpOnly` session cookie paired with an `X-CSRF-Token`. Every session can only read, edit, or delete its own saved trip plans (`403` isolation).
2. **Pre-Submit Estimate (`GET /api/v1/catalog/estimate`):** As the user picks cities, dates, travelers, and budget in [`TripPlannerForm.tsx`](frontend/src/components/TripPlannerForm.tsx), the backend computes tier estimates (`budget`, `midrange`, `comfort`), recommends the best affordable tier, and warns early if total budget falls short.
3. **Structured Request Parsing & Guardrails (`POST /api/v1/plans`):** [`request_parser.py`](backend/app/services/request_parser.py) validates structured fields (`TripRequest`: origin, destination, ISO dates `<= 60` nights, `1–20` travelers, positive INR `Decimal` budget, stay tier, transport modes, pace), while [`input_guardrails.py`](backend/app/guardrails/input_guardrails.py) blocks prompt injection and off-topic abuse in travel notes before enqueuing.
4. **Background Execution & Event Auditing:** Runs the compiled LangGraph pipeline with `SqliteSaver` checkpointer (`thread_id = session_id`), recording per-agent status (`passed`, `revision_needed`, `fallback_recovered`), latency (`duration_ms`), violations, and token consumption into `agent_events` and `daily_token_usage`.
5. **Interactive Exploration & Zero-LLM Edits:**
   - Poll `GET /api/v1/jobs/{id}` with exponential backoff (`500ms -> 2000ms`), then fetch `GET /api/v1/plans/{id}`.
   - Switch transport (`PATCH /api/v1/plans/{id}/transport`), switch hotels (`PATCH /api/v1/plans/{id}/hotel`), apply cost-saving levers (`POST /api/v1/plans/{id}/apply-lever`), edit/delete day slots (`PATCH /api/v1/plans/{id}/days/{day}`), or regenerate a single day (`POST /api/v1/plans/{id}/days/{day}/regenerate`).
   - Re-sort options client-side with `Balanced` / `Cheapest` / `Fastest`, inspect calculation formulas via provenance tooltips, open external booking links (`Check live price →`), or download the full schedule via `Export Calendar (.ics)`.

---

## Deterministic Guardrails & Provenance Model

Every cost item in the API response carries both a **data source badge (`provenance`)** and an explicit **`provenance_kind` + `calculation_note`**:

| Cost Category | `provenance_kind` | How It Is Computed | UI Tooltip Label |
| :--- | :--- | :--- | :--- |
| **Intercity Rail (`train`)** | `RULE_BASED_ESTIMATE` | OSRM/Haversine distance × per-km class slabs (`SL` / `3AC` / `2AC`) × travelers × 2 legs (`data/rates.json`) | `Rule-based estimate` |
| **Curated Attractions** | `RULE_BASED_ESTIMATE` | Curated catalog tariff (`entry_fee_inr` / `foreign_fee_inr`) × travelers (free entries display `"Free"`) | `Rule-based estimate` |
| **Flights, Bus, Cab, Hotels, Meals & Local Transit** | `ASSUMPTION_ENVELOPE` | Airfare distance bands (`<600`, `600–1200`, `>1200 km`), road rate envelopes + tolls, seasonal hotel ranges (`Peak +25%`, `Regular`, `Off -15%`), city-tier daily food/transit rates, and `10%` contingency | `Assumption envelope` |
| **Unpublished OSM Venues** | `UNKNOWN` | Attractions resolved dynamically from OpenStreetMap (`OSM_ESTIMATE`) without published ticket prices | `Not published` |

---

## Key Features

- **Curated + Open-India Coverage:** Instant curated catalogs for Delhi, Jaipur, Agra, Manali, Rishikesh, Varanasi, Goa, and Udaipur, plus dynamic OSM Nominatim/Overpass discovery for other Indian destinations cached for 30 days in SQLite.
- **Distance-Band Policy & Weighted Scoring:** Automatically excludes impractical `> 800 km` bus/cab options (unless explicitly chosen) and `< 250 km` flights, and returns normalized `total_score`, `cost_score`, `time_score`, `comfort_score`, `confidence_score`, and `preset_scores` (`balanced`, `cheapest`, `fastest`).
- **Weather-Aware & Holiday-Aware Days:** Displays Open-Meteo `max° / min°C`, rain `%`, Indian public holiday pills, daily item count + INR subtotal, `day_strategy_note` banners, `Night X of Y` stay cards, collapsible card narratives with `contextual_tip` pills, and rainy-day (`>= 60%`) indoor prioritization.
- **Interactive Map, Cost Chart & Calendar Export:** Leaflet map with custom `STAY` pin and numbered day-colored route pins, Recharts cost breakdown, `"Check live price →"` deep-links (IRCTC, Google Flights, MakeMyTrip, Booking.com), and zero-backend RFC 5545 `.ics` export.
- **Offline-First & Budget-Safe:** Defaults to `LLM_PROVIDER=fake` (zero keys required) and enforces `MAX_TOKENS_PER_JOB` (`16,000`) and `MAX_DAILY_TOKENS` (`500,000`) when running live `gemini`.

---

## Project Structure

```text
backend/
  alembic/             Database migrations (sessions, planning_jobs, agent_events, trip_plans, caches)
  app/
    agents/            LangGraph DAG (graph.py), FakeLLM/Gemini (llm_provider.py), PlaceProvider, DistanceProvider, HotelPricing, Scorer
    api/               FastAPI routers (health, sessions, destinations, plans, jobs)
    core/              Config, Decimal helpers, logging, security/CSRF, rate limiting
    db/                SQLAlchemy engine setup & LangGraph SqliteSaver checkpointer
    guardrails/        Input sanitization/token caps (input_guardrails.py) & 5-stage output verification (output_verification.py)
    models/            SQLAlchemy ORM models
    schemas/           Strict Pydantic v2 request/response/agent contracts
    services/          Request parser, budget engine, transport provider, weather/holiday context, planning & session services
data/                  Offline curated JSON catalogs (cities, hotels, attractions, routes) & pricing config (rates.json, cost_assumptions.json)
evals/                 Automated 17-scenario guardrail & planning evaluation suite
frontend/
  src/
    components/        TripPlannerForm, JobProgressPanel, TripPlanResult, PriorityScoringControls, ProvenanceBadge, BudgetBreakdownChart, TripMap, SessionHistoryDrawer
    hooks/             TanStack Query API & polling hooks (useTripPlanner.ts)
    utils/             Currency formatter, external bookingLinks.ts, client scoring.ts, RFC 5545 calendarExport.ts
    types/             TypeScript mirrors of backend Pydantic contracts
scripts/               validate_data.py, run_evals.py, smoke_test.py, load_test.py, backup_sqlite.py
tests/                 Backend unit & integration test suites
```

---

## 3-Minute Live Demo Walkthrough

1. **0:00 – 0:45 · Input, Pre-Check & Smart Tiering:** Open `http://localhost:3001` (Docker) or `http://localhost:5173` (Vite dev). Choose **Delhi → Goa** (or type any Indian city like `Mumbai` or `Shimla`), select 3 nights in December (`Peak Season (+25%)`), `2` travelers, budget `30000`, and watch **Pre-Submit Budget Check** (`GET /api/v1/catalog/estimate`) recommend an affordable tier or warn if you select `Comfort`.
2. **0:45 – 1:45 · 4-Agent Execution, Scoring & Map:** Submit **Plan Trip** and watch live job progress auto-scroll into the completed plan. Toggle **Balanced / Cheapest / Fastest** above Transport & Hotel Selection to re-rank candidates instantaneously, and inspect custom `STAY` + numbered day pins on the Leaflet map.
3. **1:45 – 3:00 · Enriched Days, Provenance Tooltips & Export:** Browse day tabs with item counts, daily INR subtotals, weather (`max°/min°C`), `day_strategy_note` banners, `Night X of Y` stay cards, expandable stop narratives, and interactive provenance tooltips (`Rule-based estimate`, `Assumption envelope`, `Not published`). Switch options via zero-LLM `Switch` / `Fit My Budget` levers, open `"Check live price →"`, or click **Export Calendar (.ics)**.

---

## Quick Start (Local & Docker)

### Option A: Local Development (Python 3.11+ & Node.js 20+)

```bash
# 1. Backend
python -m venv .venv
# Windows: .\.venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate

pip install -e "./backend[dev]"
python scripts/validate_data.py --max-age-days 90

cd backend
alembic upgrade head
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

```bash
# 2. Frontend (in a second terminal)
cd frontend
npm ci
npm run dev
```

Open **http://localhost:5173** in your browser.

### Option B: Docker Compose (Recommended)

```bash
cp .env.example .env   # defaults to zero-key LLM_PROVIDER=fake
docker compose up --build -d
python scripts/smoke_test.py --base-url http://localhost:3001 --timeout 90
```

Open **http://localhost:3001** in your browser. For production deployments (e.g., Render), [`backend/Dockerfile`](backend/Dockerfile) automatically runs `alembic upgrade head` and binds Uvicorn to `0.0.0.0:${PORT:-8000}` (`--workers 1` for SQLite safety); set `APP_ENV=production` and a strong 32+ character `SECRET_KEY`.

---

## Verification, Linting & Tests

```bash
# Catalog schema & freshness validation
python scripts/validate_data.py --max-age-days 90

# Backend lint, strict mypy, and pytest suite
ruff check --config backend/pyproject.toml backend tests scripts
mypy --config-file backend/pyproject.toml backend/app scripts/validate_data.py scripts/run_evals.py scripts/load_test.py
pytest -c backend/pyproject.toml -v

# Evaluation suite (--provider fake | gemini)
python scripts/run_evals.py --provider fake

# Frontend lint, typecheck, Vitest unit tests, and production bundle
cd frontend
npm run lint
npm run typecheck
npm test
npm run build
```
