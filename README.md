# TripMate AI

> **Offline-First, Guardrailed Multi-Agent India Travel Planner** powered by **FastAPI**, a **4-Agent LangGraph** pipeline, deterministic Python `Decimal` INR budgeting, **SQLite + Alembic**, and a **React + TypeScript (`TraveLand`)** frontend.

---

## Key Capabilities
- **Four-Agent LangGraph Pipeline (`session_id = thread_id`):**
  1. **Transport Agent** (distance-banded routing policy + `LocalTransportProvider` offline catalog + optional `RailRadarAdapter` fallback, excluding >800 km bus/cab unless forced).
  2. **Hotel Agent** (tier-matched hotels/hostels/guest houses from offline catalog).
  3. **Itinerary Agent** (conflict-free schedule with zero duplicate attractions across days, non-attraction pacing blocks, weekday closures, max 2 revisions).
  4. **Final Response Agent** (user summary with placeholder checks so no unverified prices leak).
- **Deterministic Financial Precision & Honest Ranges:** Per-city × per-tier (`budget`, `midrange`, `comfort`) daily rates in `data/cost_assumptions.json` (`v2026.12.2`) drive Python `decimal.Decimal` arithmetic (`ROUND_HALF_UP`) with `min_estimate_inr` / `max_estimate_inr` uncertainty bands and one-click `Fit My Budget` cost-saving levers.
- **Explicit Data Provenance & Consumer UI:** Every transport leg, hotel stay, attraction slot, and summary carries a single `LIVE | ESTIMATE | DEMO` badge with tooltip, Indian `₹` grouping (`Intl.NumberFormat('en-IN')`), `"Free"` labels (plus `foreign_fee_inr` sub-labels), human progress steps, and a collapsed `"Technical & Guardrail Details"` audit drawer.
- **Zero-Key Quickstart & Bounded Budgets (`LLM_PROVIDER=fake`):** Works offline with zero external API keys, optional Gemini/Groq/Ollama adapters bounded by `MAX_TOKENS_PER_JOB` and `LLM_REQUEST_TIMEOUT_SECONDS`, cookie sessions + CSRF double-submit tokens, cross-session ownership isolation, Leaflet maps, and Recharts breakdowns.

---

## System Architecture

```mermaid
flowchart LR
    U["Browser SPA (React 19 + Vite + Leaflet + Recharts)"] -->|"/api/* & static SPA"| N["Nginx Reverse Proxy (:3000 -> :80)"]
    N -->|"HTTP /api/v1/*"| F["FastAPI Backend (:8000, 1 worker)"]
    F --> G["Input Guardrails & RequestParser"]
    F --> LG["LangGraph 4-Agent StateGraph"]
    LG --> T["1. Transport Agent"]
    LG --> H["2. Hotel Agent"]
    LG --> I["3. Itinerary Agent (<= 2 revisions)"]
    LG --> R["4. Final Response Agent"]
    F --> B["Decimal BudgetService (INR ROUND_HALF_UP)"]
    F --> DB["SQLite + WAL + Alembic + SqliteSaver (/data/db/tripmate.db)"]
    F --> D["Read-Only Offline Catalogs (/app/data JSON)"]
```

---

## Quick Start (`docker compose up` — Zero API Keys)

```bash
# Optional: copy .env.example to .env if you want custom settings
cp .env.example .env

# Build backend & frontend images and start the stack
docker compose up --build -d

# Verify health, CSRF + session creation, Delhi -> Jaipur plan & Decimal math
python scripts/smoke_test.py --base-url http://localhost:3000
```

Then open **http://localhost:3000** in your browser.  
*(If host port `3000` is occupied locally, set `FRONTEND_PORT=3001` before running `docker compose up --build -d`.)*

---

## Local Development Setup

### Prerequisites
- Python 3.11+ (`3.12` / `3.13`)
- Node.js 20+ and npm

### 1. Backend
```bash
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# Linux/macOS:        source .venv/bin/activate

pip install -e "./backend[dev]"
python scripts/validate_data.py

# Initialize/migrate SQLite DB and run FastAPI locally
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

Visit **http://localhost:5173** (Vite proxies `/api/*` to `http://127.0.0.1:8000`).

---

## Quality, Evaluation & E2E Commands

```bash
# Offline catalog verification + 90-day data freshness check
python scripts/validate_data.py --max-age-days 90

# Backend lint, typecheck, tests & coverage (80% gate; currently 95%)
ruff check --config backend/pyproject.toml backend tests scripts
mypy --config-file backend/pyproject.toml backend/app
pytest -c backend/pyproject.toml --cov=app --cov-fail-under=80 --cov-report=term-missing -v

# 18-scenario evaluation suite -> docs/EVALUATION_RESULTS.md
# Supports --provider fake (default CI) | gemini | groq | ollama
python scripts/run_evals.py --provider fake

# Frontend lint, typecheck, Vitest unit tests, production bundle & Playwright E2E
cd frontend
npm run lint
npm run typecheck
npm test
npm run build
npm run test:e2e
```

---

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `APP_ENV` / `ENVIRONMENT` | `development` | `development \| staging \| production` (`production` requires strong `SECRET_KEY`) |
| `SECRET_KEY` | `""` | Signing secret (>= 32 chars). **Startup fails fast if missing/insecure in `production`** |
| `LOG_LEVEL` | `INFO` | Structured JSON log level |
| `BACKEND_PORT` | `8000` | Exposed Uvicorn port in Compose |
| `FRONTEND_PORT` | `3000` | Exposed Nginx host port mapped to container `:80` |
| `CORS_ORIGINS` | `http://localhost:5173,http://localhost:3000` | Allowed comma-separated CORS origins |
| `DB_PATH` | `./storage/tripmate.db` (Docker: `/data/db/tripmate.db`) | SQLite database file path (WAL enabled) |
| `DATA_DIR` | repo `data/` (Docker: `/app/data`) | Read-only offline JSON catalog directory |
| `SESSION_COOKIE_NAME` | `tripmate_session` | `HttpOnly` anonymous session cookie |
| `CSRF_COOKIE_NAME` | `tripmate_csrf` | Double-submit CSRF cookie name |
| `CSRF_HEADER_NAME` | `X-CSRF-Token` | CSRF header validated on all mutating HTTP requests |
| `SESSION_TTL_HOURS` | `24` | Anonymous cookie session expiration |
| `SESSION_COOKIE_SECURE` | `false` | Set `true` behind HTTPS in Staging/Production |
| `MAX_REQUEST_SIZE_BYTES` | `262144` | 256 KB max HTTP request payload guard |
| `RATE_LIMIT_REQUESTS` | `60` | Sliding-window request limit per session/IP |
| `RATE_LIMIT_WINDOW_SECONDS` | `60` | Rate limiter window in seconds |
| `DATA_MODE` | `offline_json` | Request-time data isolation mode |
| `DEFAULT_CURRENCY` | `INR` | Canonical currency for all `Decimal` budget math |
| `LLM_PROVIDER` | `fake` | `fake` (zero keys) \| `gemini` \| `groq` \| `ollama` |
| `LLM_MODEL` | `""` | Provider model override |
| `LLM_API_KEY` | `""` | API key for `gemini` or `groq` (never commit) |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Local Ollama endpoint when `LLM_PROVIDER=ollama` |
| `MAX_LLM_CALLS_PER_JOB` | `12` | Hard per-job LLM call cap |
| `MAX_TOKENS_PER_JOB` | `16000` | Per-job prompt + completion token budget (triggers deterministic fallback if exceeded) |
| `LLM_REQUEST_TIMEOUT_SECONDS` | `15.0` | Upstream timeout for real Gemini/Groq/Ollama requests before fallback |
| `MAX_AGENT_RETRIES` | `1` | Schema/guardrail retry cap per agent node |
| `MAX_ITINERARY_REVISIONS` | `2` | Bounded Itinerary Agent revision loop cap |
| `RAILRADAR_ENABLED` | `false` | Enables optional `RailRadarAdapter` (auto-falls back to offline data) |
| `RAILRADAR_API_KEY` | `""` | Optional RailRadar API key |
| `RAILRADAR_BASE_URL` | `https://api.railradar.example` | RailRadar upstream URL |
| `RAILRADAR_TIMEOUT_SECONDS` | `5.0` | Strict upstream timeout before falling back cleanly |

---

## Data Sources & Attribution
All starter travel catalogs cover **8 Indian cities** (`Delhi`, `Jaipur`, `Agra`, `Manali`, `Rishikesh`, `Varanasi`, `Goa`, `Udaipur`) and reside under [data/](data/) with provenance metadata (`source_note`, `last_reviewed`, and `LIVE | ESTIMATE | DEMO` labels):
- **OpenStreetMap / Overpass & Nominatim:** Map data, hotels, and POIs © OpenStreetMap contributors, licensed under **ODbL 1.0**.
- **Wikidata / Wikimedia:** Structured descriptions & metadata licensed under **CC0 / CC BY-SA 4.0**.
- **OpenFlights:** Airport & route existence metadata (`data/transport_options.json`, `DEMO` route discovery / `ESTIMATE` INR fares).
- **OSRM / Haversine Formula:** Intercity road distances (`data/route_data.json`, fallback `haversine * 1.3`).
- Full provenance notes: [data/README.md](data/README.md) & [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md).

---

## Honest Limitations
- **Estimated / Demo Pricing:** Train, bus, cab, flight, hotel nightly rates, and attraction fees come from curated offline INR assumptions (`ESTIMATE` / `DEMO`) rather than live GDS/IRCTC booking APIs. Do not treat totals as guaranteed checkout fares.
- **No Booking or Payments:** TripMate AI plans, validates, edits, and stores itineraries — it does not reserve tickets or process payments.
- **Single-Writer SQLite Topology:** Runs intentionally with 1 Uvicorn worker (`--workers 1`) and WAL mode for reliable local/single-VPS SQLite persistence without distributed lock contention.

---

## Documentation Index
- [System Architecture](docs/ARCHITECTURE.md)
- [18-Scenario Evaluation Results](docs/EVALUATION_RESULTS.md)
- [Operations Runbook](docs/RUNBOOK.md)
- [Live Demo & Viva Script](docs/DEMO_SCRIPT.md)
- [Security & Guardrails](docs/SECURITY_AND_GUARDRAILS.md)
- [Roadmap](docs/ROADMAP.md) & [Phase Tracker](PHASE_TRACKER.md)
