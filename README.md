# TripMate AI

TripMate AI is a streamlined, live-API travel planner built with **FastAPI**, **LangGraph**, **SQLite**, and **React + TypeScript**. It pairs live travel, geo, and weather providers with Gemini and a deterministic `Decimal` INR budget engine so every flight fare, stay rate, attraction, and daily schedule is backed by explicit source provenance and never invents fake prices.

---

## Table of Contents

1. [Core Design Philosophy](#core-design-philosophy)
2. [Tech Stack & Providers](#tech-stack--providers)
3. [System Architecture & Orchestration](#system-architecture--orchestration)
4. [Budget Honesty & Provenance Model](#budget-honesty--provenance-model)
5. [Project Structure](#project-structure)
6. [Quick Start (Local & Docker)](#quick-start-local--docker)
7. [Verification, Linting & Tests](#verification-linting--tests)

---

## Core Design Philosophy

- **Real APIs Only — Zero Fabricated Prices:** Flights and hotels come from SerpApi (`google_flights`, `google_hotels`); city geocoding, tourist attractions, and road routing come from Geoapify; daily weather forecasts come from Open-Meteo.
- **Honest Unpriced Handling:** Costs not published by upstream APIs (Food, Local Transit, Geoapify attraction gate fees) are surfaced explicitly as **`Not Available`** (`UNAVAILABLE`) rather than guessed via formulas.
- **Deterministic Python Math:** All INR arithmetic uses Python `Decimal` (`ROUND_HALF_UP`), computing a **Verified Subtotal** from quoted Flights + Hotel plus a 10% contingency buffer.
- **Decoupled Offline/Fixture Mode:** `DATA_MODE=fixture` and `LLM_PROVIDER=fake` run full integration suites with zero outbound HTTP calls or paid API keys, while `DATA_MODE=live` and `LLM_PROVIDER=gemini` activate live providers.

---

## Tech Stack & Providers

| Layer | Technology / API | Purpose & Caching / Quota Guard | Key Modules |
| :--- | :--- | :--- | :--- |
| **1. Flights & Hotels** | **SerpApi** (`google_flights`, `google_hotels`) | Real INR flight quotes (`airline`, `stops`, `duration_min`, booking link) and hotel quotes (`rating`, nightly/total rate, `tax_status`, link); **6-hour SQLite cache** and **240/250 monthly quota guard** with stale-cache fallback. | [`serpapi.py`](backend/app/providers/serpapi.py) |
| **2. Geocoding, Places & Routing** | **Geoapify** (`Geocode`, `Places`, `Routing`) | Resolves any origin/destination city worldwide (no 8-city limit), fetches real sanitized tourist attractions (`"hours unverified"` when absent), and computes road distance with Haversine fallback; **7-day SQLite cache**. | [`geoapify.py`](backend/app/providers/geoapify.py) |
| **3. Daily Weather** | **Open-Meteo** (`/v1/forecast`) | Returns daily `temp_max_c`, `temp_min_c`, `precip_prob`, and `condition` with short timeout (`2.5s`) and silent `{}` fallback. | [`open_meteo.py`](backend/app/providers/open_meteo.py) |
| **4. Request Parsing & Itinerary Prose** | **Gemini** (`gemini-3.5-flash-lite`) / **`fake` mode** | Parses natural-language trip prompts or structured forms into validated parameters and organizes retrieved attractions + weather into day-by-day plans without inventing venues or fares. | [`gemini.py`](backend/app/providers/gemini.py), [`request_parser.py`](backend/app/services/request_parser.py) |
| **5. Persistence & Checkpointing** | **SQLite** + **SQLAlchemy 2** + **Alembic** + `SqliteSaver` | Stores anonymous signed sessions, job progress, `agent_events`, `provider_cache_entries` (6h/7d TTL), `monthly_api_quotas`, and LangGraph checkpoints. | [`entities.py`](backend/app/models/entities.py), [`_cache.py`](backend/app/providers/_cache.py) |
| **6. Orchestration & API** | **FastAPI** + **LangGraph** + **Pydantic v2** | Async `POST /api/v1/plans` (structured form or NL prompt), `GET /api/v1/health` (provider statuses + remaining SerpApi quota), CSRF + session isolation, and deterministic budget math. | [`plans.py`](backend/app/api/plans.py), [`health.py`](backend/app/api/health.py), [`graph.py`](backend/app/agents/graph.py), [`budget_service.py`](backend/app/services/budget_service.py) |
| **7. Frontend UI** | **React 19**, **TypeScript**, **Tailwind CSS v4**, **TanStack Query**, **Leaflet**, **Recharts** | Free-text any-city planner + NL prompt mode, SerpApi flight & hotel comparison tables, Open-Meteo day cards, Geoapify attractions with opening-hours badges, Leaflet map, `.ics` export, and honest Budget Summary. | [`TripPlannerForm.tsx`](frontend/src/components/TripPlannerForm.tsx), [`TripPlanResult.tsx`](frontend/src/components/TripPlanResult.tsx), [`BudgetBreakdownChart.tsx`](frontend/src/components/BudgetBreakdownChart.tsx) |

---

## System Architecture & Orchestration

```mermaid
flowchart TD
    UI["React SPA · Structured Form / NL Prompt, Results, Map & Budget Card"]
    UI -->|"POST /api/v1/plans (+ Signed Cookie & X-CSRF-Token)"| API["FastAPI API Layer"]
    UI -->|"GET /api/v1/health"| HEALTH["Health + Provider Status + SerpApi Quota"]

    API -->|"1. Parse Form or NL Prompt"| GEM_PARSE["GeminiProvider.parse_trip_request"]
    API -->|"2. Geocode, Attractions, Distance (7d Cache)"| GEO["GeoapifyProvider"]
    API -->|"3. Flights & Hotels (6h Cache, 240/250 Cap)"| SERP["SerpApiProvider"]
    API -->|"4. Daily Forecast (2.5s Timeout)"| METEO["OpenMeteoProvider"]

    GEM_PARSE & GEO & SERP & METEO -->|"Preliminary Decimal Budget Check -> Enqueue Job"| GRAPH

    subgraph GRAPH["4-Agent LangGraph StateGraph (SqliteSaver)"]
        START(["START"]) --> T["Transport Agent · picks from SerpApi flights"]
        START --> H["Hotel Agent · picks from SerpApi hotels"]
        T & H --> I["Itinerary Agent · schedules Geoapify places + weather"]
        I -->|"Revisions <= 2"| I
        I --> F["Final Response Agent · summary, day strategy & stop tips"]
        F --> END(["END"])
    end

    GRAPH -->|"Persist FinalTripPlanPayload + AgentEvents"| DB[("SQLite DB")]
```

---

## Budget Honesty & Provenance Model

- **`LIVE_API`:** Retrieved directly from live SerpApi / Geoapify responses during the current request.
- **`CACHED_API`:** Served from SQLite TTL cache (6 hours for SerpApi; 7 days for Geoapify) or offline fixture mode.
- **`COMPUTED`:** Deterministically computed with Python `Decimal` (such as Verified Subtotal and 10% Contingency).
- **`UNAVAILABLE` (`Not Available`):** Unpriced categories not provided by external APIs (**Food & Dining**, **Local Transit**, **Geoapify Entry Fees**) or missing quotes when quota limits apply.

---

## Project Structure

```text
backend/
  alembic/             Alembic migrations (0001..0005 including provider cache & quota tables)
  app/
    agents/            LangGraph StateGraph (graph.py), LLM wrappers
    api/               FastAPI routers (health, sessions, jobs, plans, destinations)
    core/              Settings, Decimal utils, middleware, CSRF/session security, provider health
    db/                SQLAlchemy session factory & LangGraph SqliteSaver checkpointer
    guardrails/        Prompt injection / token guardrails & output grounding validators
    models/            SQLAlchemy ORM models
    providers/         SerpApiProvider, GeoapifyProvider, OpenMeteoProvider, GeminiProvider, _cache.py
    schemas/           Strict Pydantic v2 request, plan, agent & health models
    services/          provider_pipeline.py, planning_service.py, budget_service.py, request_parser.py
frontend/
  src/
    components/        TripPlannerForm, TripPlanResult, BudgetBreakdownChart, ProvenanceBadge, TripMap, JobProgressPanel, SessionHistoryDrawer, Navbar, Footer
    hooks/             TanStack Query hooks (useTripPlanner.ts)
    services/          Typed API client (api.ts)
    types/             TypeScript interfaces aligned to Pydantic schemas
    utils/             Currency formatter, booking links, RFC 5545 calendar export, error formatter
tests/                 Unit & integration test suites
```

---

## Quick Start (Local & Docker)

```bash
# 1. Backend
python -m venv .venv
# Windows: .\.venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
pip install -e "./backend[dev]"
cp .env.example .env

cd backend
alembic upgrade head
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# 2. Frontend (second terminal)
cd frontend
npm ci
npm run dev
```

Open **http://localhost:5173** in your browser. To enable live APIs, set `DATA_MODE=live`, `LLM_PROVIDER=gemini`, and populate `SERPAPI_API_KEY`, `GEOAPIFY_API_KEY`, and `GEMINI_API_KEY` in `.env`.

---

## Verification, Linting & Tests

```bash
# Backend lint, strict mypy, and pytest
ruff check --config backend/pyproject.toml backend tests scripts
mypy --config-file backend/pyproject.toml backend/app scripts/run_evals.py scripts/load_test.py
pytest -c backend/pyproject.toml -v

# Frontend lint, typecheck, Vitest, knip, and production build
cd frontend
npm run lint
npm run typecheck
npm test
npx knip
npm run build
```
