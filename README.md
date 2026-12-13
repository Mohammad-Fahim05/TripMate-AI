# TripMate AI

TripMate AI is a streamlined, provenance-aware travel planner powered by **FastAPI**, **LangGraph** (`SqliteSaver`), **SQLite**, **React**, and **TypeScript**. Every itinerary combines live travel, geo, and weather APIs with **Gemini** reasoning and deterministic Python `Decimal` accounting so every flight quote, stay total, attraction slot, and budget subtotal carries explicit source provenance and never fabricates prices.

---

## Live Deployment

- **Frontend App:** https://tripmate-ai-frontend-mniy.onrender.com
- **Backend Health Check:** https://tripmate-ai-vfzq.onrender.com/api/v1/health

## Demo Video & Project Report

- **Demo video (2:38, with voiceover):** [docs/TripMate-AI-Demo.mp4](docs/TripMate-AI-Demo.mp4) · [Watch on Google Drive](https://drive.google.com/file/d/1ounIpO2qZTocJbM69TVUhyJtPLURgXik/view?usp=drivesdk)
- **Project report (PDF, 21 pages):** [docs/TripMate-AI-Project-Report.pdf](docs/TripMate-AI-Project-Report.pdf) · [Open on Google Drive](https://drive.google.com/file/d/1T8qqObV49kS730rE_DM3yfmcNkw4tVDS/view?usp=drivesdk)

> The demo was recorded with the app running locally in offline demo mode (`DATA_MODE=fixture`, `LLM_PROVIDER=fake`), so the flights, hotels and places shown are sample data.

--

## Table of Contents

1. [Architecture & 4-Agent LangGraph Workflow](#architecture--4-agent-langgraph-workflow)
2. [Truth-First Provenance & Guardrails](#truth-first-provenance--guardrails)
3. [Tech Stack & Live Providers](#tech-stack--live-providers)
4. [Runtime Modes (`LLM_PROVIDER` & `DATA_MODE`)](#runtime-modes-llm_provider--data_mode)
5. [Project Structure](#project-structure)
6. [Local Setup & Docker](#local-setup--docker)
7. [Verification & Test Commands](#verification--test-commands)

---

## Architecture & 4-Agent LangGraph Workflow

Users submit either a structured form (`origin`, `destination`, dates, travelers, INR budget, hotel tier, preferences) or a natural-language prompt to `POST /api/v1/plans`.

```mermaid
flowchart TD
    UI["React SPA (Structured Form / NL Prompt, Results, Map & Budget Card)"]
    UI -->|"POST /api/v1/plans (+ Cookie & X-CSRF-Token)"| API["FastAPI API Layer"]
    UI -->|"GET /api/v1/health"| HEALTH["Health, Provider Status & SerpApi Quota"]

    API --> PARSE["1. Request Parser (Gemini + Pydantic)"]
    PARSE -->|"Geoapify Geocode/Places/Routing + Open-Meteo + SerpApi Fetch"| GRAPH

    subgraph GRAPH["4-Agent LangGraph StateGraph (SqliteSaver)"]
        START(["START"]) --> T["2a. Transport Agent (SerpApi Flights)"]
        START --> H["2b. Hotel Agent (SerpApi Hotels)"]
        T & H --> I["3. Itinerary Agent (Geoapify Places/Routing + Open-Meteo Weather + Gemini)"]
        I -->|"Self-Correction Revisions <= 2"| I
        I --> F["4. Response Agent (Pure-Python Decimal Budget Engine + Post-LLM Numeric Verification)"]
        F --> END(["END"])
    end

    GRAPH -->|"Persist Plan, AgentEvents & Checkpoint"| DB[("SQLite Persistence")]
```

1. **Request Parser (`Gemini + Pydantic`):** Validates structured payloads or extracts origin, destination, dates, passenger count, INR budget, and interests from natural-language prompts via [`request_parser.py`](backend/app/services/request_parser.py) and [`gemini.py`](backend/app/providers/gemini.py).
2. **Parallel `Transport Agent` (`SerpApi Flights`) & `Hotel Agent` (`SerpApi Hotels`):** Select grounded `record_id` options strictly from retrieved `SerpApi` flight and hotel candidates in [`graph.py`](backend/app/agents/graph.py).
3. **`Itinerary Agent` (`Geoapify Places/Routing + Open-Meteo Weather + Gemini`):** Schedules non-overlapping daily slots around sanitized `Geoapify` attractions, route distances, and `Open-Meteo` daily weather forecasts, bounded by a 2-revision deterministic verification loop in [`output_verification.py`](backend/app/guardrails/output_verification.py).
4. **`Response Agent` (`Pure-Python Decimal Budget Engine + Post-LLM Numeric Verification`):** Computes exact `Decimal` totals (`ROUND_HALF_UP`) in [`budget_service.py`](backend/app/services/budget_service.py), scrubs raw LLM digits/URLs/HTML/banned claims, and writes final outputs and audit logs to **`SQLite Persistence`**.

---

## Truth-First Provenance & Guardrails

TripMate AI enforces strict separation between upstream quotes, cached lookups, deterministic calculations, and unavailable costs:

- **`LIVE_API`:** Fresh quote, geocode, place, or route retrieved from an upstream API during the active request.
- **`CACHED_API`:** Response served from SQLite TTL caches (`provider_cache_entries`) — **6-hour TTL** for SerpApi Flights and SerpApi Hotels, **7-day TTL** for Geoapify Geocoding, Places, and Routing — or offline fixture mode.
- **`COMPUTED`:** Deterministic Python calculation (e.g., multi-night/multi-room hotel totals, Verified Subtotal, 10% contingency buffer, and great-circle fallback distances).
- **`UNAVAILABLE` (`Not Available`):** Any category without upstream API pricing—including **Food & Dining**, **Local Transit**, and **Geoapify Entry Fees**—or missing quotes when upstream quotas apply is shown explicitly as **`Not Available`** rather than estimated with formulas.
- **240/250 Monthly SerpApi Quota Guard:** Every live SerpApi call increments `monthly_api_quotas` (`240` hard stop against the `250`/month free tier) in [`serpapi.py`](backend/app/providers/serpapi.py). Above `240`, live calls halt automatically and fall back to cached quotes or unavailable notices; current usage is reported by `GET /api/v1/health`.
- **Honest Geoapify Routing Fallback:** When Geoapify Routing is unavailable, distance falls back to pure great-circle coordinates tagged `distance_source="haversine_straight_line"` and labeled **`Straight-line distance (approximate)`**—never presented as driving or road distance.
- **Explicit Open-Meteo Weather-Unavailable Banner:** When Open-Meteo fails, returns empty data, or trip dates exceed the 16-day forecast window, `weather_available` is set to `false` and the UI surfaces **`"Weather forecast unavailable — itinerary not weather-adjusted."`**.
- **Security & Quota Guardrails:** Double-submit CSRF protection, `256 KB` max request size, per-session and per-IP sliding-window rate limits, cross-session HTTP `403` ownership isolation, prompt-injection & non-travel screening (`1,500`-char limit), and `MAX_LLM_CALLS_PER_JOB` / `MAX_TOKENS_PER_JOB` / `MAX_DAILY_TOKENS` caps.

---

## Tech Stack & Live Providers

| Layer | Provider / Stack | Purpose & Caching / Limits | Module |
| :--- | :--- | :--- | :--- |
| **Flights & Hotels** | **SerpApi** (`google_flights`, `google_hotels`) | Real INR flight & stay quotes, ratings, tax status, booking links; **6h SQLite cache** + **240/250 monthly cap**. | [`serpapi.py`](backend/app/providers/serpapi.py) |
| **Geo, Places & Routing** | **Geoapify** (`Geocode`, `Places`, `Routing`) | Global city resolution, sanitized tourist attractions (`"hours unverified"` fallback), road routing with `Straight-line distance (approximate)` fallback; **7d SQLite cache**. | [`geoapify.py`](backend/app/providers/geoapify.py) |
| **Daily Weather** | **Open-Meteo** (`/v1/forecast`) | Daily max/min temperature, precipitation probability, WMO condition (`2.5s` timeout + explicit unavailable notice). | [`open_meteo.py`](backend/app/providers/open_meteo.py) |
| **LLM Parsing & Prose** | **Gemini** (`gemini-3.5-flash-lite`) | NL/structured request parsing, itinerary selection, and narrative prose strictly constrained to grounded IDs. | [`gemini.py`](backend/app/providers/gemini.py) |
| **Backend & Storage** | **FastAPI**, **LangGraph**, **SQLAlchemy 2**, **Alembic**, **SQLite** | Async job execution, session isolation, Alembic migrations (`0001`–`0005`), TTL cache, quota tables, and `SqliteSaver`. | [`main.py`](backend/app/main.py) |
| **Frontend** | **React 19**, **TypeScript**, **Tailwind CSS v4**, **TanStack Query**, **Leaflet**, **Recharts** | Dual-mode form/NL planner, provenance tooltips, map view, `.ics` export, and session history drawer. | [`App.tsx`](frontend/src/App.tsx) |

---

## Runtime Modes (`LLM_PROVIDER` & `DATA_MODE`)

`LLM_PROVIDER` and `DATA_MODE` are cleanly decoupled in [`config.py`](backend/app/core/config.py):

- **`LLM_PROVIDER=fake` + `DATA_MODE=fixture`** *(default for local CI, unit/integration suites, evals, and E2E)*: Zero outbound HTTP calls and zero paid API usage.
- **`LLM_PROVIDER=gemini` + `DATA_MODE=live`**: Full live execution against Gemini, SerpApi, Geoapify, and Open-Meteo.
- Hybrid combinations (e.g., `LLM_PROVIDER=fake` + `DATA_MODE=live`) are also supported for isolated provider verification.

---

## Project Structure

```text
.
├── backend/
│   ├── alembic/                Alembic migrations (0001..0005: core, token cap, cache & quotas)
│   ├── app/
│   │   ├── agents/             LangGraph StateGraph (graph.py), LLM client & transport abstractions
│   │   ├── api/                FastAPI routers (health, sessions, jobs, plans, destinations)
│   │   ├── core/               Config, Decimal utils, security middleware, provider health registry
│   │   ├── db/                 SQLAlchemy session factory & LangGraph SqliteSaver checkpointer
│   │   ├── guardrails/         Input sanitization, prompt-injection screening & output verification
│   │   ├── models/             SQLAlchemy ORM entities (sessions, jobs, plans, caches, quotas)
│   │   ├── providers/          SerpApiProvider, GeoapifyProvider, OpenMeteoProvider, GeminiProvider
│   │   ├── schemas/            Strict Pydantic v2 request, plan, agent, catalog & health schemas
│   │   └── services/           provider_pipeline.py, planning_service.py, budget_service.py, request_parser.py
│   ├── Dockerfile
│   └── pyproject.toml
├── frontend/
│   ├── e2e/                    Playwright E2E spec (vertical_slice.spec.ts)
│   ├── src/
│   │   ├── components/         TripPlannerForm, TripPlanResult, BudgetBreakdownChart, ProvenanceBadge, TripMap, SessionHistoryDrawer, JobProgressPanel, Navbar, Footer
│   │   ├── hooks/              TanStack Query hooks (useTripPlanner.ts)
│   │   ├── services/           Typed API client (api.ts)
│   │   ├── types/              TypeScript interfaces aligned to backend schemas
│   │   └── utils/              Currency formatter, booking links, .ics export, 422 error parser
│   ├── package.json
│   └── playwright.config.ts
├── evals/
│   └── scenarios.yaml          17 end-to-end grounded & adversarial evaluation scenarios
├── scripts/                    run_evals.py, run_e2e_backend.py, smoke_test.py, load_test.py, backup_sqlite.*
├── tests/                      Backend unit & integration test suites (pytest)
├── docs/
│   └── interview.md            Architecture & engineering reference guide
├── docker-compose.yml
├── docker-compose.prod.yml
├── Caddyfile
└── Makefile
```

---

## Local Setup & Docker

### 1. Environment Variables

Copy `.env.example` to `.env` (never commit `.env` or `*.db` files):

```bash
cp .env.example .env
```

Key settings in [`.env.example`](.env.example):

```env
# Runtime switches (decoupled)
DATA_MODE=fixture
LLM_PROVIDER=fake

# Required for DATA_MODE=live & LLM_PROVIDER=gemini
GEMINI_API_KEY=
GEMINI_MODEL=gemini-3.5-flash-lite
SERPAPI_API_KEY=
GEOAPIFY_API_KEY=

# Optional overrides
OPEN_METEO_BASE_URL=https://api.open-meteo.com/v1/forecast
DB_PATH=./storage/tripmate.db
```

### 2. Local Backend & Frontend

```bash
# Backend (from repository root)
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
pip install -e "./backend[dev]"

cd backend
alembic upgrade head
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# Frontend (second terminal)
cd frontend
npm ci
npm run dev
```

Open **http://localhost:5173**. For Docker Compose:

```bash
docker compose up --build
```

---

## Verification & Test Commands

Run all offline verification gates (zero paid API keys required):

```bash
# Backend lint, strict type check, tests, and 17-scenario eval harness
ruff check --config backend/pyproject.toml backend tests scripts
mypy --config-file backend/pyproject.toml backend/app scripts
pytest -c backend/pyproject.toml -v
python scripts/run_evals.py --provider fake

# Frontend lint, type check, unit tests, dead-code check, build, and Playwright E2E
cd frontend
npm run lint
npm run typecheck
npm test
npx knip
npm run build
npx playwright test
```
