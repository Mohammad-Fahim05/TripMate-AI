# TripMate AI — Implementation Plan

> **Document Status:** ADRs Accepted — Phase 0 & Phase 1 Authorized  
> **Rule:** Only Phase 0 and Phase 1 may be implemented now. Phase 2+ requires explicit review and approval after Phase 1 verification.

---

## 1. Project Folder Structure

```text
TripMate AI/
├── .env.example                    # Safe environment variable template (no real keys)
├── .gitignore                      # Python, Node, SQLite, Docker, and IDE ignores
├── Makefile                        # Developer task shortcuts
├── PHASE_TRACKER.md                # Root live phase & verification tracker
├── README.md                       # Project overview, setup, and documentation index
├── docker-compose.yml              # Single-instance SQLite + frontend/backend orchestration
├── .github/
│   └── workflows/                  # GitHub Actions CI/CD pipelines (Phase 8)
├── backend/
│   ├── pyproject.toml              # Python dependencies, ruff, mypy, and pytest config
│   └── app/
│       ├── main.py                 # FastAPI entrypoint (health, middleware, error handler, CORS)
│       ├── agents/                 # LangGraph state & 4 agents (Phase 4)
│       ├── api/                    # FastAPI routers & dependency wiring
│       ├── core/                   # Settings, structured logging, request ID, Decimal utils
│       ├── db/                     # SQLAlchemy 2.x + Alembic + SQLite checkpointer (Phase 3)
│       ├── guardrails/             # Output validators, grounding & feasibility checks (Phase 4)
│       ├── models/                 # SQLAlchemy models (Phase 3)
│       ├── schemas/                # Pydantic request/response & health schemas
│       └── services/               # Catalog loader, Decimal budget engine (Phase 2)
├── frontend/
│   ├── package.json                # React, TypeScript, Vite, Tailwind, TanStack Query, Vitest
│   ├── tsconfig.json               # Strict TypeScript config
│   ├── vite.config.ts              # Vite + Vitest configuration & API proxy
│   └── src/
│       ├── components/             # UI components (HealthBadge, layouts, cards, maps, charts)
│       ├── hooks/                  # TanStack Query hooks
│       ├── pages/                  # Route/page views
│       ├── services/               # Typed FastAPI HTTP client
│       └── types/                  # TypeScript interfaces aligned with backend schemas
├── data/
│   ├── cities/                     # 8 Indian cities metadata JSON
│   ├── transport/                  # Inter-city & local transport INR estimate JSON
│   ├── hotels/                     # Hotel INR estimate JSON
│   └── attractions/                # Attractions & activity INR estimate JSON
├── scripts/                        # Data validation, seeding, and eval runner scripts
├── tests/
│   ├── unit/                       # Unit tests (health, logging, request IDs, budget, guardrails)
│   ├── integration/                # FastAPI + SQLite + LangGraph integration tests
│   └── e2e/                        # Playwright full-stack tests
├── evals/
│   ├── datasets/                   # Golden trip-planning scenarios & expected bounds
│   └── rubrics/                    # Grounding, budget adherence, and provenance rubrics
└── docs/                           # Architecture, roadmap, security, testing, deployment, ADRs
```

---

## 2. Phased Implementation Plan (Aligned with Accepted ADRs)

- **Phase 0 — Repo, Tooling, Linting & Typechecking Setup:** Git init, Python `.venv` + `pyproject.toml` (`fastapi`, `uvicorn`, `pydantic-settings`, `ruff`, `mypy`, `pytest`, `httpx`), React + strict TypeScript + Vite + Tailwind + TanStack Query + ESLint + Vitest setup.
- **Phase 1 — FastAPI Health Endpoint + React Skeleton:** `GET /api/v1/health`, structured JSON logging (`structlog`/JSON formatter), `X-Request-ID` middleware, global exception handler returning structured JSON with `request_id`, CORS configuration, and React skeleton calling `/api/v1/health` via TanStack Query + unit tests on both sides.
- **Phase 2 — Offline Data Layer & Decimal Budget Engine:** Seed 8 Indian cities (`Delhi`, `Jaipur`, `Agra`, `Manali`, `Rishikesh`, `Varanasi`, `Goa`, `Udaipur`) in INR (`Decimal` only) with `LIVE | ESTIMATE | DEMO` provenance labels, `scripts/validate_data.py`, and `BudgetService`.
- **Phase 3 — SQLite Persistence & LangGraph Checkpointer:** SQLAlchemy 2.x + Alembic migrations (`sessions`, `trip_plans`, `agent_runs`) + LangGraph SQLite checkpointer (`session_id = thread_id`).
- **Phase 4 — Four-Agent LangGraph Pipeline & Guardrails:** Transport, Hotel, Itinerary, and Final Response agents supporting `LLM_PROVIDER=fake` (default) + optional `gemini`/`groq`/`ollama`, plus deterministic guardrails.
- **Phase 5 — Trip Planning & Session API Endpoints:** `POST /api/v1/trips/plan`, `GET /api/v1/sessions`, `GET /api/v1/sessions/{id}`, `GET /api/v1/destinations`.
- **Phase 6 — Full React + TypeScript Frontend:** Planner form, Leaflet map, Recharts INR budget breakdown, `LIVE | ESTIMATE | DEMO` provenance badges, and session history.
- **Phase 7 — Comprehensive Testing & Agent Evaluations:** Full unit, integration, Playwright E2E suites, and deterministic `evals/`.
- **Phase 8 — Containerization & GitHub Actions CI/CD:** Dockerfiles, Docker Compose, and GitHub Actions pushing to `ghcr.io`.
- **Phase 9 — Staging & Production Deployment:** Single-instance Docker Compose with persistent SQLite volume, smoke tests, and production release gate.

---

## 3. Cross-References
- [ROADMAP.md](ROADMAP.md)
- [ARCHITECTURE.md](ARCHITECTURE.md)
- [PHASE_TRACKER.md](PHASE_TRACKER.md)
- [decisions/README.md](decisions/README.md)
