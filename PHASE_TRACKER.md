# TripMate AI — Implementation Phase Tracker

> **Synchronization Note:** Kept identical with [docs/PHASE_TRACKER.md](docs/PHASE_TRACKER.md).  
> **Current Project State:** Phases 0, 1, 2, 3, 4, 5, 6, and 7 **`COMPLETED`** and verified. Waiting for owner approval before starting **Phase 8**.

---

## Status Legend
- `NOT_STARTED` — Work has not begun.
- `IN_PROGRESS` — Currently being implemented.
- `COMPLETED` — All tasks implemented and every verification command has passed.
- `BLOCKED` — Waiting on an unresolved prerequisite.

---

## Phase 0 — Repo, Tooling, Linting & Typechecking Setup
**Status:** `COMPLETED`

### Tasks
- [x] Accept all 5 ADRs (`ADR-001` through `ADR-005`) in `docs/decisions/`
- [x] Initialize Git repository (`main` branch) and `.gitignore` / `.env.example`
- [x] Initialize Python `.venv` and `backend/pyproject.toml` (`fastapi`, `uvicorn`, `pydantic-settings`, `ruff`, `mypy`, `pytest`, `httpx`)
- [x] Initialize React + strict TypeScript + Vite + Tailwind CSS + TanStack Query + ESLint + Vitest in `frontend/`
- [x] Configure `ruff` (backend lint), `mypy --strict` (backend types), `eslint` (frontend lint), and `tsc --noEmit` (frontend strict types)

### Acceptance Criteria
- Git repository initialized cleanly with no secrets committed
- Backend `ruff` and `mypy` pass with zero errors
- Frontend `eslint`, `tsc --noEmit`, `vitest`, and `vite build` pass with zero errors

### Verification Commands
```powershell
.\.venv\Scripts\ruff.exe check --config backend\pyproject.toml backend tests
.\.venv\Scripts\mypy.exe --config-file backend\pyproject.toml backend\app tests
Push-Location frontend; npm run lint; npm run typecheck; Pop-Location
```

---

## Phase 1 — FastAPI Health Endpoint + React Skeleton & Observability
**Status:** `COMPLETED`

### Tasks
- [x] Implement `Settings` configuration in `backend/app/core/config.py`
- [x] Implement structured JSON logging with `request_id` context in `backend/app/core/logging.py`
- [x] Implement `RequestIDMiddleware` (`X-Request-ID` generation/echo + access logging) in `backend/app/core/middleware.py`
- [x] Implement global exception handlers (`HTTPException`, `RequestValidationError`, unhandled `Exception`) in `backend/app/core/errors.py`
- [x] Configure `CORSMiddleware` exposing `X-Request-ID` and `GET /api/v1/health` in `backend/app/main.py` & `backend/app/api/health.py`
- [x] Build React + TanStack Query skeleton (`HealthStatusCard`, `fetchHealth`, `useHealth`) calling `/api/v1/health`
- [x] Write backend unit tests (`tests/unit/test_health_and_middleware.py`) and frontend Vitest tests (`frontend/src/App.test.tsx`)

### Acceptance Criteria
- `GET /api/v1/health` returns `200 OK` with runtime metadata (`offline_json`, `INR`, `fake`) and `X-Request-ID`
- Structured JSON logs include `request_id`
- Unhandled exceptions return structured `500` JSON with `request_id` and no traceback leakage
- CORS allows configured origins and blocks unconfigured origins
- React skeleton renders health status and error states cleanly

### Verification Commands
```powershell
.\.venv\Scripts\pytest.exe -c backend\pyproject.toml -v
Push-Location frontend; npm test; npm run build; Pop-Location
```

---

## Phase 2 — Offline Data Layer & Decimal Budget Engine
**Status:** `COMPLETED`

### Tasks
- [x] Define Pydantic & JSON schemas for `cities`, `transport`, `hotels`, and `attractions` (`LIVE | ESTIMATE | DEMO` provenance)
- [x] Seed curated offline JSON datasets in INR (`Decimal` strings only) for the 8 Indian cities: Delhi, Jaipur, Agra, Manali, Rishikesh, Varanasi, Goa, Udaipur (`scripts/build_data.py`, `data/`)
- [x] Implement `CatalogService` to load, index, and validate `data/` with zero network calls during request handling
- [x] Implement deterministic `TripProfile` request parser (`backend/app/services/request_parser.py`) without silently defaulting missing dates
- [x] Implement `BudgetService` using Python `decimal.Decimal` (`ROUND_HALF_UP`, zero `float` arithmetic) with low-budget warning + `continue_anyway` flag
- [x] Add `scripts/validate_data.py` and unit tests for catalog validation, `build_data.py`, `request_parser`, & `Decimal` math

### Acceptance Criteria
- All `data/` JSON files pass schema validation with unique `record_id` values, coordinates inside India, `INR` currency, and `LIVE | ESTIMATE | DEMO` provenance
- `BudgetService` enforces exact `Decimal` arithmetic and over-budget checks with zero floating-point drift

### Verification Commands
```powershell
.\.venv\Scripts\python.exe scripts/validate_data.py
.\.venv\Scripts\pytest.exe -c backend\pyproject.toml -v
```

---

## Phase 3 — SQLite Persistence, Sessions, Security & LangGraph Checkpointer
**Status:** `COMPLETED`

### Tasks
- [x] Configure SQLAlchemy 2.x + SQLite engine (`DB_PATH`, `WAL` mode, `foreign_keys = ON`, `busy_timeout`) and Alembic (`backend/alembic.ini`, `backend/alembic/env.py`)
- [x] Create models and initial Alembic migration (`0001_initial_phase3`) for `sessions`, `planning_jobs`, `agent_events`, and `trip_plans`
- [x] Implement anonymous `HttpOnly` cookie sessions (SHA-256 hashed tokens, expiration enforcement, cross-session ownership checks, `session_id = thread_id`)
- [x] Implement `CSRFMiddleware` on all mutating routes (`POST`, `PUT`, `PATCH`, `DELETE`), per-session `RateLimitMiddleware`, and `MaxRequestSizeMiddleware`
- [x] Implement startup `lifespan` stale-job recovery (`pending`/`running` -> `failed` + audit event)
- [x] Wire `langgraph-checkpoint-sqlite` (`SqliteSaver`) keyed by `session_id = thread_id`
- [x] Write integration tests verifying migrations, session isolation, expiration, CSRF, rate limits, request size, startup recovery, and checkpointer persistence

### Acceptance Criteria
- Alembic migrations apply cleanly to a fresh SQLite DB with WAL mode enabled
- Session A cannot read/modify Session B; expired sessions and missing/invalid CSRF tokens are rejected
- Rate limits, max request size, stale-job startup recovery, and LangGraph checkpointer persistence pass all tests

### Verification Commands
```powershell
.\.venv\Scripts\pytest.exe -c backend\pyproject.toml tests/integration/test_phase3_db_and_checkpointer.py tests/integration/test_phase3_sessions_and_security.py -v
```

---

## Phase 4 — Layered Transport Provider, 4-Agent LangGraph Pipeline, Guardrails & Vertical Slice
**Status:** `COMPLETED`

### Tasks
- [x] Document `ADR-006` (`docs/decisions/ADR-006-layered-transport-provider.md`) and implement `TransportProvider` (`LocalTransportProvider` + optional `RailRadarAdapter` with 5s timeout & deterministic `Decimal` local fares)
- [x] Implement input guardrails (`backend/app/guardrails/input_guardrails.py`: max 1,500 chars, control-char stripping, prompt-injection detection/logging, non-travel rejection, per-job LLM-call hard cap)
- [x] Implement 5-stage agent output verification (`backend/app/guardrails/output_verification.py`: strict `extra="forbid"` + 1 retry + fallback, `data/` ID grounding, price stripping/re-attachment, banned phrases & URL/HTML sanitization, deterministic itinerary validator with max 2 revisions)
- [x] Implement `FakeLLM` (supporting `valid`, `malformed_json`, `missing_field`, `schema_violation`, `timeout`, `prompt_injection`, `hallucinated_place_id`, `hallucinated_price`) + optional `gemini`/`groq`/`ollama` clients (`backend/app/agents/llm_provider.py`)
- [x] Build 4-agent LangGraph `StateGraph` (`Transport`, `Hotel` parallel branches -> `Itinerary` revision loop -> `Final Response` safe placeholder template) wired to `SqliteSaver` (`thread_id = session_id`), recording `agent_events` and persisting `trip_plans`
- [x] Wire vertical slice API (`GET /api/v1/destinations`, `POST /api/v1/plans`, `GET /api/v1/jobs/{job_id}`, `GET /api/v1/plans/{plan_id}`) and React UI + Playwright E2E (`Delhi -> Jaipur` in `fake` mode)

### Acceptance Criteria
- `RailRadarAdapter` falls back cleanly to `LocalTransportProvider` on disabled state, timeout, HTTP error, or quota exhaustion while always using local `Decimal` INR fares
- All `FakeLLM` fault/guardrail scenarios recover safely with zero hallucinated IDs, prices, banned phrases, or XSS/URLs
- Full `Delhi -> Jaipur` vertical slice passes via Vitest, FastAPI integration tests, and Playwright E2E with zero API keys

### Verification Commands
```powershell
.\.venv\Scripts\pytest.exe -c backend\pyproject.toml -v
Push-Location frontend; npm run lint; npm run typecheck; npm test; npm run build; npm run test:e2e; Pop-Location
```

---

## Phase 5 — Full Job & Plan Management APIs + Cross-Session Ownership Hardening
**Status:** `COMPLETED`

### Tasks
- [x] Implement `GET /api/v1/plans` and `GET /api/v1/sessions/current/plans` listing all saved `trip_plans` for the active session ordered newest first
- [x] Harden `get_owned_plan` and `get_owned_job` enforcing strict cross-session ownership (`403`/`404`) across all job and plan endpoints
- [x] Implement `PATCH /api/v1/plans/{plan_id}/days/{day_number}/activities` for editing/removing day activities with `data/attractions/` grounding, overlap/closed-day validation, and full Python `Decimal` `BudgetSummary` recalculation
- [x] Implement `POST /api/v1/plans/{plan_id}/days/{day_number}/regenerate` regenerating a single day via Itinerary Agent + deterministic validator while preserving other days and recalculating `BudgetSummary`
- [x] Enrich `GET /api/v1/jobs/{job_id}` with `progress_metadata`, `revision_count`, `total_duration_ms`, `guardrail_audit`, and real `agent_events` timings
- [x] Write integration tests (`tests/integration/test_phase5_plan_management.py`) verifying listing, editing, removing, single-day regeneration, and cross-session denial

### Acceptance Criteria
- Session history restores newest-first plans and blocks cross-session reads/writes (`403`/`404`)
- Editing/removing activities or regenerating a single day keeps `Decimal` `BudgetSummary` 100% consistent

### Verification Commands
```powershell
.\.venv\Scripts\pytest.exe -c backend\pyproject.toml -v
Push-Location frontend; npm run lint; npm run typecheck; npm test; npm run build; npm run test:e2e; Pop-Location
```

---

## Phase 6 — Full `TraveLand` React + TypeScript Frontend (Leaflet, Recharts, Editing & Session History)
**Status:** `COMPLETED`

### Tasks
- [x] Extract real `TraveLand` template assets (`hero-area.jpg`, `about_image.jpg`, `favicon.png`) into `frontend/public/images/` and configure `Poppins` font + `TraveLand` palette (`#EEC41E`, `#38424D`, `#747E88`, `#F9FAFB`) + `@media print` stylesheet
- [x] Implement `TraveLand` hero banner (`rounded-bl-[85px] md:rounded-bl-[120px] lg:rounded-bl-[165px]`), sticky navbar, 8 Indian destination quick-select cards, asymmetric Data & Trust section, 4-Agent pipeline showcase, and deep slate footer with `/api/v1/health` + OSM (ODbL) / OpenFlights attribution
- [x] Build Screen 1 (Trip Planner with pill inputs, explicit missing-date validation, and low-budget `Decimal` warning banner + "Continue Anyway" toggle)
- [x] Build Screen 2 (Live 4-agent polling progress tracker with `revision_count`, `total_duration_ms`, `agent_events`, and `guardrail_audit`)
- [x] Build Screen 3 (Validated itinerary, `LIVE | ESTIMATE | DEMO` badges, Recharts budget donut chart, interactive Leaflet map, inline activity editing/removal via `PATCH`, and single-day regeneration via `POST`)
- [x] Build Screen 4 (Session History drawer restoring saved plans on reload via `GET /api/v1/plans` + `GET /api/v1/plans/{plan_id}`)
- [x] Write Vitest component tests (`frontend/src/App.test.tsx`) and expand Playwright E2E (`frontend/e2e/vertical_slice.spec.ts`)

### Acceptance Criteria
- Strict TypeScript (`tsc --noEmit`), ESLint, Vitest (`3 passed`), Vite build, and Playwright E2E (Delhi → Jaipur creation, activity removal budget update, reload restoration) all pass
- All priced items display clear `LIVE | ESTIMATE | DEMO` provenance indicators

### Verification Commands
```powershell
.\.venv\Scripts\pytest.exe -c backend\pyproject.toml -v
Push-Location frontend; npm run lint; npm run typecheck; npm test; npm run build; npm run test:e2e; Pop-Location
```

---

## Phase 7 — Comprehensive Testing, Adversarial Guardrail Suite & 18-Scenario Evaluation Harness
**Status:** `COMPLETED`

### Tasks
- [x] Expand adversarial & failure-mode unit/integration tests (`tests/unit/test_phase7_adversarial_and_coverage.py`) covering malformed JSON, missing fields, schema violations, LLM timeout, prompt injection, hallucinated IDs/prices, raw currency/unknown placeholder leakage, revision cap (`<= 2`), and cross-session isolation
- [x] Create 18-scenario evaluation suite in `evals/scenarios.yaml` across all 8 Indian cities
- [x] Create `scripts/run_evals.py` running all 18 scenarios offline in `fake` mode against FastAPI/LangGraph/SQLite and generating `docs/EVALUATION_RESULTS.md`
- [x] Enforce backend coverage gate (`pytest --cov=app`: overall $\ge 80\%$, `budget_service.py` + `output_verification.py` $\ge 90\%$)

### Acceptance Criteria
- Full backend (`55 passed`, 95% overall coverage, 97% `budget_service.py`, 99% `output_verification.py`), frontend (`eslint`, `tsc`, `vitest`, `build`), and Playwright E2E pass
- 18/18 eval scenarios pass with 100% grounding, 100% `Decimal` budget consistency, 100% session isolation, and max revisions `<= 2`

### Verification Commands
```powershell
.\.venv\Scripts\pytest.exe -c backend\pyproject.toml --cov=app --cov-report=term-missing -v
.\.venv\Scripts\python.exe scripts/run_evals.py --mode fake
Push-Location frontend; npm run lint; npm run typecheck; npm test; npm run build; npm run test:e2e; Pop-Location
```

---

## Phase 8 — Containerization & GitHub Actions CI/CD
**Status:** `COMPLETED`

### Tasks
- [x] Create `backend/Dockerfile` and `frontend/Dockerfile` (multi-stage, non-root backend, Nginx security headers + `/api/` reverse proxy)
- [x] Finalize `docker-compose.yml` (single backend instance, `/data/db` persistent SQLite volume `tripmate_sqlite`, zero-key defaults) and `scripts/backup_sqlite.py` / `scripts/backup_sqlite.sh`
- [x] Fail-fast production `SECRET_KEY` check in `backend/app/core/config.py` and end-to-end `scripts/smoke_test.py`
- [x] Create `.github/workflows/ci.yml` and `.github/workflows/deploy.yml` pushing SHA-tagged images to `ghcr.io` with Staging & Production smoke checks + rollback
- [x] Complete `README.md`, `docs/RUNBOOK.md`, and `docs/DEMO_SCRIPT.md`

### Acceptance Criteria
- `docker compose config`, `docker compose build && docker compose up -d`, and `scripts/smoke_test.py` pass cleanly
- CI/CD workflows cover backend/frontend quality gates, security scans (`gitleaks`, `pip-audit`, `npm audit`, Trivy), and gated `ghcr.io` Staging/Production promotion

### Verification Commands
```powershell
docker compose config -q
docker compose up --build -d
python scripts/smoke_test.py --base-url http://localhost:3000
docker compose down -v
```

---

## Phase 9 — Staging & Production Deployment
**Status:** `COMPLETED`

### Tasks
- [x] Provision Staging and Production Docker Compose configuration & promotion workflow (`.github/workflows/deploy.yml` with `ghcr.io` SHA promotion, persistent SQLite volume, and hot `.backup` scripts)
- [x] Document Staging/Production deployment, SQLite backup/restore, and one-command rollback in `docs/RUNBOOK.md` and `docs/DEMO_SCRIPT.md`
- [x] Verify end-to-end smoke test suite (`scripts/smoke_test.py`) against containerized Nginx + FastAPI + SQLite stack

### Acceptance Criteria
- Healthcheck, CSRF/session bootstrapping, planning workflow, `Decimal` budget math, and `LIVE | ESTIMATE | DEMO` provenance checks pass via `scripts/smoke_test.py`

### Verification Commands
```powershell
curl -f "$TARGET_URL/api/v1/health"
python scripts/smoke_test.py --base-url "$TARGET_URL"
```
