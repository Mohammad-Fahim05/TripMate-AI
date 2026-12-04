# TripMate AI

TripMate AI is an India trip planner that builds realistic multi-day itineraries, compares transport options by route distance, and calculates INR trip budgets with honest low-to-high cost ranges, pre-submit budget feasibility checks, and instant zero-LLM transport, hotel, and budget-fit adjustments.

---

## Features

- **8 Supported Indian Destinations:** Delhi, Jaipur, Agra, Manali, Rishikesh, Varanasi, Goa, and Udaipur with offline hotel (`budget`, `midrange`, `comfort`), attraction, route, rail, and flight catalogs.
- **Pre-Submit Budget Check & Smart Tiering:** Estimates route totals across tiers before submission (`GET /api/v1/catalog/estimate`), auto-selects the highest affordable stay tier, and flags low budgets inline.
- **Distance-Aware Transport & Hotel Switchers:** Compares trains, flights, buses, and cabs by distance band and lists up to 3 tier-matched hotels plus a cheaper alternative when over budget, recalculating `Decimal` INR totals immediately without calling any LLM.
- **Per-City & Per-Tier INR Budgeting:** Computes itemized INR totals (`Decimal` math) using city- and tier-specific rates, 10% contingency, min/max estimate variance bands, and one-click `Fit My Budget` cost-saving levers.
- **Editable Multi-Day Itineraries:** Avoids attraction closed days and overlapping hours, marks free entries as `Free`, and supports removing/editing activities or regenerating any single day.
- **Interactive Map & Breakdown Chart:** Renders a custom `STAY` badge and numbered day-colored Leaflet pins with automatic bounds fitting alongside a Recharts cost breakdown chart and persistent session history.
- **Offline-First & Optional Live Gemini:** Runs zero-key in `fake` mode by default, with optional live `gemini` planning and bounded per-job and daily token/timeout guardrails.

---

## Brief -> Implementation

| Capability | Primary Implementation | Key Modules & Endpoints |
| :--- | :--- | :--- |
| Natural-language & request parsing | Parses and normalizes city aliases, dates, travelers, `Decimal` INR budget, and prompt-injection checks on travel notes before queuing | [request_parser.py](backend/app/services/request_parser.py), [input_guardrails.py](backend/app/guardrails/input_guardrails.py), `POST /api/v1/plans` |
| Pre-submit check & smart auto-tier | Fast deterministic tier breakdown (`comfort` > `midrange` > `budget`) and cheapest-total feasibility check before submission | [budget_service.py](backend/app/services/budget_service.py), [destinations.py](backend/app/api/destinations.py), [TripPlannerForm.tsx](frontend/src/components/TripPlannerForm.tsx), `GET /api/v1/catalog/estimate` |
| 4-Agent LangGraph orchestration | Parallel `transport_agent` + `hotel_agent` fan-out feeding `itinerary_agent` (with bounded revision loop) and `final_response_agent`, persisted via SQLite checkpointer | [graph.py](backend/app/agents/graph.py), [checkpointer.py](backend/app/db/checkpointer.py), [llm_provider.py](backend/app/agents/llm_provider.py) |
| Grounded catalog & `Decimal` INR math | Validates 72 hotels, 104 attractions, 56 routes, 42 trains, and 22 flights; all fares, room rounding, entry fees, and 10% contingency computed strictly in `Decimal` | [catalog_service.py](backend/app/services/catalog_service.py), [output_verification.py](backend/app/guardrails/output_verification.py), [validate_data.py](scripts/validate_data.py) |
| Instant transport, hotel & budget switchers | Switch transport mode, switch hotel (including cheaper lower-tier alternatives), apply `Fit My Budget` levers, or edit/remove day slots with zero LLM calls | [planning_service.py](backend/app/services/planning_service.py), [plans.py](backend/app/api/plans.py), `PATCH /plans/{id}/transport`, `PATCH /plans/{id}/hotel`, `POST /plans/{id}/apply-lever` |
| Session isolation & security | Signed `HttpOnly` session cookies (`HMAC-SHA256`), `X-CSRF-Token` validation on mutations, per-session plan ownership (`403`), and daily token quota | [security.py](backend/app/core/security.py), [session_service.py](backend/app/services/session_service.py), [middleware.py](backend/app/core/middleware.py) |
| Evaluation telemetry & E2E verification | Logs `AgentEventModel` timing/violation metadata, runs 17 eval scenarios (`fake` or `gemini`), and verifies full Docker flow via live HTTP smoke test | [run_evals.py](scripts/run_evals.py), [smoke_test.py](scripts/smoke_test.py), [load_test.py](scripts/load_test.py) |

---

## Architecture

```mermaid
flowchart TD
    UI["React UI · Pre-Check Form, Map & Switchers"] -->|POST /api/v1/plans + CSRF| API["FastAPI API · Session & Input Guardrails"]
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
    T -.->|"Distance Policy + Grounded Fares"| CAT["Offline JSON Catalog + Decimal Budget Engine"]
    H -.->|"Tier Match + Nightly INR Range"| CAT
    I -.->|"Closed Days, Hours & Entry Fees"| GUARD["Deterministic Output Verification"]
    F -.->|"Verified Narrative & Totals"| GUARD
    GUARD -->|Persist Plan & AgentEvents| DB["SQLite · TripPlan & AgentEvent"]
    UI -->|Poll Status & Instant PATCH Switchers| API
```

---

## 3-Minute Live Demo Script

Start from a single trip idea — for example:
> *"Plan a 3-night Delhi to Goa comfort getaway for 2 travelers on a ₹30,000 budget, mixing coastal heritage forts and beaches without closed-day surprises."*

1. **0:00 – 0:45 · Pre-Submit Check & Smart Tiering**
   - Open **http://localhost:3001** (Docker) or **http://localhost:5173** (local Vite dev).
   - Select **Origin:** `Delhi`, **Destination:** `Goa`, **Dates:** a 3-night window, **Travelers:** `2`, **Total Budget (INR):** `30000`.
   - Observe the **Pre-Submit Budget Check** (`GET /api/v1/catalog/estimate`) automatically recommend **Budget** tier; switch **Hotel Tier** manually to `Comfort` to showcase the live inline shortfall banner and the one-click **Switch to budget** recovery button (or keep `Comfort` to demonstrate low-budget flow).

2. **0:45 – 1:45 · 4-Agent Run, Auto-Scroll & Interactive Map**
   - Click **Plan Trip** (and **Continue Anyway** if proceeding above the budget threshold).
   - Highlight the smooth auto-scroll directly into the live **JobProgressPanel** immediately below the form, then inspect the completed **TripPlanResult**:
     - **Trip Cost Estimate:** itemized `Decimal` INR breakdown, 10% contingency, and honest low–high estimate range.
     - **Interactive Trip Map:** distinct dark-navy/gold `STAY` hotel badge and numbered, day-colored attraction pins auto-fitted to city bounds (`L.divIcon`).

3. **1:45 – 3:00 · Zero-LLM Switchers, Fit My Budget & Itinerary Editing**
   - Under **Hotel Selection**, click **Switch** on the **Cheaper alternative** property (`PATCH /api/v1/plans/{id}/hotel`) and watch hotel and total INR figures recalculate instantaneously.
   - Under **Transport Selection**, switch between Flight, Train, or Bus (`PATCH /api/v1/plans/{id}/transport`), or click an action under **Fit My Budget** (`POST /api/v1/plans/{id}/apply-lever`) to bring an over-budget trip back under ₹30,000.
   - Edit or remove a day activity slot, confirm updated entry fees, and open **Session History** to show saved session state and one-click **Delete My Session Data**.

---

## Folder Structure

```text
backend/     FastAPI API, SQLite/Alembic models, guardrails, budget & LangGraph pipeline
data/        Offline JSON catalogs for cities, hotels, attractions, routes, transport & costs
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
