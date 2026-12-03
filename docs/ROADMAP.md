# TripMate AI — Project Roadmap

> **Document Status:** ADRs Accepted — Phase 0 & Phase 1 Authorized  
> **Rule:** Confirmed requirements and accepted ADR decisions are binding across all phases.

---

## 1. Vision & Scope

**TripMate AI** is an offline-first, multi-agent travel planning application built on a four-agent **LangGraph** orchestration pipeline, a **FastAPI** backend, a **React + TypeScript** frontend, and a **SQLite** database.

### Confirmed Architectural Pillars & Accepted ADRs
- **Multi-Agent Orchestration:** Four-agent LangGraph workflow:
  1. **Transport Agent**
  2. **Hotel Agent**
  3. **Itinerary Agent**
  4. **Final Response Agent**
- **LLM Abstraction ([ADR-001](decisions/ADR-001-llm-provider-and-structured-output.md)):** Defaults to `fake` / deterministic mode (zero API keys) for local/CI, with optional `gemini`, `groq`, or `ollama` via `LLM_PROVIDER`.
- **Persistence ([ADR-002](decisions/ADR-002-sqlite-persistence-and-migrations.md)):** SQLAlchemy 2.x + Alembic with SQLite, plus LangGraph SQLite checkpointer where `session_id = thread_id`.
- **Offline Data & Currency ([ADR-003](decisions/ADR-003-offline-first-data-and-open-sources.md)):** Seeded offline JSON catalogs for **8 Indian cities** (`Delhi`, `Jaipur`, `Agra`, `Manali`, `Rishikesh`, `Varanasi`, `Goa`, `Udaipur`) in **INR** (`Decimal` only), tagged with `LIVE | ESTIMATE | DEMO` provenance labels and **zero live network calls during request handling**.
- **Frontend ([ADR-004](decisions/ADR-004-frontend-tooling-and-state.md)):** React + TypeScript (strict) + Vite + Tailwind CSS + TanStack Query + Leaflet + Recharts, tested with Vitest and Playwright.
- **Container & Deployment ([ADR-005](decisions/ADR-005-ci-cd-and-deployment-target.md)):** `ghcr.io` container registry and Docker Compose with a persistent SQLite volume (single backend instance).

---

## 2. Phase Overview

| Phase | Name | Goal | Status |
|---|---|---|---|
| **Phase 0** | Repo, Tooling, Linting & Typechecking Setup | Initialize Git, Python/Node toolchains, `ruff`, `mypy`, `pytest`, `eslint`, `tsc`, `vitest` | `COMPLETED` |
| **Phase 1** | FastAPI Health & React Skeleton + Observability | FastAPI `/api/v1/health`, structured logs, request IDs, global error handler, CORS + React skeleton calling health endpoint | `COMPLETED` |
| **Phase 2** | Offline Data Layer & Decimal Budget Engine | Seed 8 Indian cities in INR (`LIVE \| ESTIMATE \| DEMO`), catalog validation, `Decimal` budget engine | `COMPLETED` |
| **Phase 3** | SQLite Persistence, Sessions, Security & Checkpointer | SQLAlchemy 2.x + Alembic, cookie sessions, CSRF, rate limits, startup recovery, LangGraph SQLite checkpointer | `COMPLETED` |
| **Phase 4** | Layered Transport, 4-Agent LangGraph, Guardrails & Vertical Slice | `LocalTransportProvider` + `RailRadarAdapter`, 4-agent LangGraph + `FakeLLM`, guardrails, vertical slice UI + E2E | `COMPLETED` |
| **Phase 5** | Plan Management APIs & Cross-Session Ownership | Session plan history, day activity editing, single-day regeneration, enriched job telemetry, ownership checks | `COMPLETED` |
| **Phase 6** | Full `TraveLand` React + TypeScript Frontend | `TraveLand` design system, Leaflet map, Recharts INR budget chart, activity editing, day regen, session history | `COMPLETED` |
| **Phase 7** | Adversarial Testing & 18-Scenario Evaluations | Adversarial guardrail tests, >= 95% coverage, 18-scenario `evals/scenarios.yaml`, `docs/EVALUATION_RESULTS.md` | `COMPLETED` |
| **Phase 8** | Containerization & GitHub Actions CI/CD | Dockerfiles, Nginx, Docker Compose, security/smoke gates, and `ghcr.io` CI/CD workflows | `COMPLETED` |
| **Phase 9** | Staging & Production Deployment | Staging & Production Compose promotion workflow, backup runbook, smoke checks & rollback | `COMPLETED` |

---

## 3. Accepted Decisions (ADRs)
- [ADR-001](decisions/ADR-001-llm-provider-and-structured-output.md): LLM Provider (`fake` default + `gemini` / `groq` / `ollama`) `[Accepted]`
- [ADR-002](decisions/ADR-002-sqlite-persistence-and-migrations.md): SQLAlchemy 2.x + Alembic + LangGraph SQLite Checkpointer (`session_id = thread_id`) `[Accepted]`
- [ADR-003](decisions/ADR-003-offline-first-data-and-open-sources.md): 8 Indian Cities, INR (`Decimal`), `LIVE | ESTIMATE | DEMO` Provenance, No Request-Time Network Calls `[Accepted]`
- [ADR-004](decisions/ADR-004-frontend-tooling-and-state.md): React + TypeScript (strict) + Vite + Tailwind + TanStack Query + Leaflet + Recharts + Vitest + Playwright `[Accepted]`
- [ADR-005](decisions/ADR-005-ci-cd-and-deployment-target.md): `ghcr.io` + Docker Compose Persistent SQLite Volume (Single Backend Instance) `[Accepted]`

---

## 4. Cross-References
- [MASTER_PROMPT.md](MASTER_PROMPT.md)
- [ARCHITECTURE.md](ARCHITECTURE.md)
- [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md)
- [PHASE_TRACKER.md](PHASE_TRACKER.md)
