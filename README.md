# TripMate AI

TripMate AI is an India trip planner that builds realistic multi-day itineraries across both verified curated cities and dynamically discovered Indian destinations, computes distance-based transport and seasonally adjusted hotel INR estimates with honest low-to-high ranges, and supports instant zero-LLM transport, hotel, and budget-fit adjustments.

---

## Features

- **Verified 8-City Catalog & Dynamic OpenStreetMap Discovery:** Includes curated offline hotels (`72` stays across `budget`, `midrange`, `comfort`), `104` attractions, `56` routes, `42` trains, and `22` flights for Delhi, Jaipur, Agra, Manali, Rishikesh, Varanasi, Goa, and Udaipur — plus any other Indian city resolved on demand via OpenStreetMap `Nominatim` + `Overpass API` (`PlaceProvider`) and cached in SQLite (`cached_city_catalog`, 30-day TTL).
- **OSRM Driving Distances & Rate-Card Formulas (`data/rates.json`):** Uses `DistanceProvider` (OSRM public routing API + SQLite `cached_routes`, with `Haversine × 1.25` fallback) and deterministic `Decimal` per-km / airfare-band formulas across train (`SL`/`3AC`/`2AC`), bus (`Non-AC`/`AC`), cab (`Sedan`/`SUV` + tolls), and flights (`short`/`medium`/`long`), excluding bus/cab over 800 km and flights under 250 km unless explicitly requested.
- **City-Category Hotel Baselines & Seasonal Multipliers:** Determines travel season (`Peak Season (+25%)`, `Regular Season`, `Off-Season (-15%)`) by travel month and city category (`metro`, `tourist_town`, `hill_station`) with `ROUND_HALF_UP` `Decimal` precision, preserving seasonal rates across hotel switches.
- **Pre-Submit Budget Check & Smart Tiering:** Estimates route totals across tiers before submission (`GET /api/v1/catalog/estimate`), auto-selects the highest affordable stay tier, and flags low budgets inline.
- **Transparent INR Ranges & Live Booking Deep-Links:** Displays `₹X – ₹Y (estimate)` ranges paired with provenance/season badges and one-click `"Check live price →"` links (IRCTC, Google Flights, MakeMyTrip, Booking.com).
- **Editable Multi-Day Itineraries & Instant Switchers:** Avoids attraction closed days and overlapping hours, marks free entries as `Free`, and supports removing/editing activities, regenerating any single day, switching transport/hotel options, or applying `Fit My Budget` levers with zero LLM calls.
- **Interactive Map & Breakdown Chart:** Renders a custom `STAY` badge and numbered day-colored Leaflet pins with automatic bounds fitting alongside a Recharts cost breakdown chart and persistent session history.
- **Offline-First & Optional Live Gemini:** Runs zero-key in `fake` mode by default, with optional live `gemini` planning and bounded per-job and daily token/timeout guardrails.

---

## Architecture Overview

| Capability | Primary Implementation | Key Modules & Endpoints |
| :--- | :--- | :--- |
| Request validation & input guardrails | Validates origin/destination cities, ISO dates, travelers, `Decimal` INR budget, and prompt-injection checks on travel notes before queuing | [request_parser.py](backend/app/services/request_parser.py), [input_guardrails.py](backend/app/guardrails/input_guardrails.py), `POST /api/v1/plans` |
| Dynamic place discovery & SQLite cache | Resolves curated catalog cities immediately (`Verified Catalog`) or fetches & caches OSM Nominatim/Overpass places for 30 days | [place_provider.py](backend/app/agents/place_provider.py), [entities.py](backend/app/models/entities.py), [TripPlannerForm.tsx](frontend/src/components/TripPlannerForm.tsx) |
| Distance routing & transport formulas | Computes OSRM driving distances (`cached_routes` + `Haversine × 1.25` fallback) and `data/rates.json` `Decimal` fare ranges + exclusions | [distance_provider.py](backend/app/agents/distance_provider.py), [transport_provider.py](backend/app/services/transport_provider.py), [rates.json](data/rates.json) |
| Seasonal hotel & budget engine | Computes city-tier daily rates, `Peak`/`Regular`/`Off` hotel multipliers, 10% contingency, variance bands, and pre-submit estimates | [hotel_pricing.py](backend/app/agents/hotel_pricing.py), [budget_service.py](backend/app/services/budget_service.py), `GET /api/v1/catalog/estimate` |
| 4-Agent LangGraph orchestration | Parallel `transport_agent` + `hotel_agent` fan-out feeding `itinerary_agent` (with bounded revision loop) and `final_response_agent`, backed by SQLite checkpointer | [graph.py](backend/app/agents/graph.py), [checkpointer.py](backend/app/db/checkpointer.py), [llm_provider.py](backend/app/agents/llm_provider.py) |
| Instant switchers, editing & deep-links | Switch transport/hotel options, apply `Fit My Budget` levers, edit/remove day slots, and open pre-filled external booking links | [planning_service.py](backend/app/services/planning_service.py), [plans.py](backend/app/api/plans.py), [bookingLinks.ts](frontend/src/utils/bookingLinks.ts) |
| Session isolation & security | Signed `HttpOnly` session cookies (`HMAC-SHA256`), `X-CSRF-Token` validation on mutations, per-session plan ownership (`403`), and daily token quota | [security.py](backend/app/core/security.py), [session_service.py](backend/app/services/session_service.py), [middleware.py](backend/app/core/middleware.py) |
| Evaluation & smoke verification | Logs `AgentEventModel` timing/violation metadata, runs 17 eval scenarios (`fake` or `gemini`), and verifies full Docker flow via HTTP smoke test | [run_evals.py](scripts/run_evals.py), [smoke_test.py](scripts/smoke_test.py), [load_test.py](scripts/load_test.py) |

---

## Architecture Diagram

```mermaid
flowchart TD
    UI["React UI · Form, Pre-Check, Map & Deep-Links"] -->|POST /api/v1/plans + CSRF| API["FastAPI API · Session & Input Guardrails"]
    API -->|Resolve Cities| PP["PlaceProvider · Curated Catalog -> SQLite Cache -> OSM"]
    API -->|Enqueue Job| STATE["LangGraph State + SQLite Checkpointer"]

    subgraph ORCH["4-Agent Planning Graph"]
        direction TB
        START(["START"]) --> T["Transport Agent · transport_agent"]
        START --> H["Hotel Agent · hotel_agent"]
        T --> I["Itinerary Agent · itinerary_agent"]
        H --> I
        I -->|"Grounding or Pacing Retry (max 2)"| I
        I -->|"Validated Plan"| F["Final Summary Agent · final_response_agent"]
        F --> DONE(["END"])
    end

    STATE --> START
    T -.->|"OSRM / Haversine + rates.json Formulas"| DP["DistanceProvider + Decimal Budget Engine"]
    H -.->|"City-Tier Baselines + Seasonal Multipliers"| HP["hotel_pricing.py + data/rates.json"]
    I -.->|"Closed Days, Hours & Entry Fees"| GUARD["Deterministic Output Verification"]
    F -.->|"Verified Narrative & Totals"| GUARD
    GUARD -->|Persist Plan & AgentEvents| DB["SQLite · TripPlan, AgentEvent & Caches"]
    UI -->|Poll Status & Instant PATCH Switchers| API
```

---

## 3-Minute Live Demo Walkthrough

1. **0:00 – 0:45 · Curated or Open-City Input, Pre-Check & Smart Tiering**
   - Open **http://localhost:3001** (Docker) or **http://localhost:5173** (local Vite dev).
   - Select **Origin:** `Delhi` (`Verified Catalog`), **Destination:** `Goa` (`Verified Catalog` — or type any Indian city like `Mumbai` or `Shimla` to see `Live Map Data · Estimate`), choose a 3-night window in December (`Peak Season (+25%)`), **Travelers:** `2`, **Total Budget (INR):** `30000`.
   - Observe **Pre-Submit Budget Check** (`GET /api/v1/catalog/estimate`) recommend **Budget** tier automatically; switch **Hotel Tier** to `Comfort` to trigger the inline shortfall banner and quick **Switch to budget** recovery button.

2. **0:45 – 1:45 · 4-Agent Run, Auto-Scroll & Interactive Map**
   - Click **Plan Trip** (and **Continue Anyway** if exceeding the target budget) and observe smooth auto-scroll into **JobProgressPanel**, followed by **TripPlanResult**:
     - **Trip Cost Estimate:** itemized `Decimal` INR breakdown, 10% contingency, and honest low–high estimate range.
     - **Interactive Trip Map:** distinct dark-navy/gold `STAY` hotel badge and numbered, day-colored attraction pins auto-fitted to city bounds (`L.divIcon`).

3. **1:45 – 3:00 · Switchers, Seasonal Rates, Deep-Links & Fit My Budget**
   - Under **Hotel Selection**, note the active season badge (`Peak Season (+25%)`), inspect `₹X – ₹Y (estimate)` stay totals, click **Switch** on a **Cheaper alternative** (`PATCH /api/v1/plans/{id}/hotel`), and click **Check live price →** to open pre-filled Booking.com results.
   - Under **Transport Selection**, compare `> 800 km` bus/cab exclusion notice, switch between Flight and Train (`PATCH /api/v1/plans/{id}/transport`), or click a **Fit My Budget** lever (`POST /api/v1/plans/{id}/apply-lever`) and inspect **Session History**.

---

## Folder Structure

```text
backend/     FastAPI API, SQLite/Alembic models, guardrails, providers, budget & LangGraph pipeline
data/        Offline curated JSON catalogs and transport/hotel pricing rate card (rates.json)
evals/       Evaluation suite definitions and scenarios
frontend/    React + TypeScript + Tailwind UI, Vite config, Nginx config & Playwright E2E
scripts/     Catalog validator, evaluation runner, SQLite backup & smoke test scripts
tests/       Backend unit and integration tests
```

---

## Quick Start (Local Development)

### Prerequisites
- Python 3.11+
- Node.js 20+ and npm

### 1. Backend
```bash
python -m venv .venv
# Windows: .\.venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate

pip install -e "./backend[dev]"
python scripts/validate_data.py --max-age-days 90

cd backend
alembic upgrade head
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

### 2. Frontend
```bash
cd frontend
npm ci
npm run dev
```

Open **http://localhost:5173** in your browser.

---

## Run with Docker

```bash
cp .env.example .env   # optional; defaults to zero-key LLM_PROVIDER=fake
docker compose up --build -d
python scripts/smoke_test.py --base-url http://localhost:3001
```

Open **http://localhost:3001** in your browser (or configure `FRONTEND_PORT`). Set `APP_ENV=production` and a strong 32+ character `SECRET_KEY` when deploying beyond local development.

---

## Running Checks & Tests

```bash
# Data validation & freshness (90-day check)
python scripts/validate_data.py --max-age-days 90

# Backend lint, typecheck & pytest coverage
ruff check --config backend/pyproject.toml backend tests scripts
mypy --config-file backend/pyproject.toml backend/app scripts/validate_data.py scripts/run_evals.py
pytest -c backend/pyproject.toml --cov=app --cov-fail-under=80 --cov-report=term-missing -v

# Evaluation suite (--provider fake | gemini)
python scripts/run_evals.py --provider fake

# Frontend lint, typecheck, Vitest, build & Playwright E2E
cd frontend
npm run lint
npm run typecheck
npm test
npm run build
npx playwright test
```
