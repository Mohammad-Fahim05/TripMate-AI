# TripMate AI

TripMate AI is an India trip planner that builds realistic multi-day itineraries, compares transport options by route distance, and calculates INR trip budgets with honest low-to-high cost ranges and one-click budget-fit adjustments.

---

## Features

- **8 Supported Indian Destinations:** Delhi, Jaipur, Agra, Manali, Rishikesh, Varanasi, Goa, and Udaipur with offline hotel, attraction, route, rail, and flight catalogs.
- **Distance-Aware Transport Selection:** Compares trains, flights, buses, and cabs by distance band (excluding bus/cab over 800 km unless explicitly chosen) and lets you switch modes with instant cost recalculation.
- **Per-City & Per-Tier INR Budgeting:** Computes itemized INR totals (`Decimal` math) using city- and tier-specific rates (`budget`, `midrange`, `comfort`), min/max estimate bands, and one-click `Fit My Budget` cost-saving levers.
- **Editable Multi-Day Itineraries:** Avoids attraction closed days and overlapping hours, marks free entries as `Free`, and supports removing/editing activities or regenerating any single day.
- **Interactive Map & Breakdown Chart:** Renders hotel and daily stops on a Leaflet map and cost shares on a Recharts chart, with session history saved automatically.
- **Offline-First & Optional Live Providers:** Runs zero-key in `fake` mode by default, with optional `gemini`, `groq`, or `ollama` LLM providers and bounded token/timeout limits.

---

## Folder Structure

```text
backend/     FastAPI API, SQLite/Alembic models, guardrails, budget & LangGraph pipeline
data/        Offline JSON catalogs for cities, hotels, attractions, routes, transport & costs
evals/       18-scenario evaluation suite definitions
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
python scripts/smoke_test.py --base-url http://localhost:3000
```

Open **http://localhost:3000** in your browser. Set `APP_ENV=production` and a strong 32+ character `SECRET_KEY` when deploying beyond local development.

---

## Running Checks & Tests

```bash
# Data validation & freshness (90-day check)
python scripts/validate_data.py --max-age-days 90

# Backend lint, typecheck & pytest coverage
ruff check --config backend/pyproject.toml backend tests scripts
mypy --config-file backend/pyproject.toml backend/app scripts/validate_data.py scripts/run_evals.py
pytest -c backend/pyproject.toml --cov=app --cov-fail-under=80 --cov-report=term-missing -v

# 18-scenario evaluation suite (--provider fake | gemini | groq | ollama)
python scripts/run_evals.py --provider fake

# Frontend lint, typecheck, Vitest, build & Playwright E2E
cd frontend
npm run lint
npm run typecheck
npm test
npm run build
npx playwright test
```
