# TripMate AI

> **Status:** Workspace initialized (`Pre-Phase 0`). Architecture and documentation are ready for review; application implementation has not started yet.

**TripMate AI** is an offline-first, multi-agent travel planning application powered by a four-agent **LangGraph** workflow, a **FastAPI** backend, a **React + TypeScript** frontend, and a **SQLite** database.

## Confirmed Architecture Highlights
- **Four-Agent LangGraph Pipeline:** Transport Agent → Hotel Agent → Itinerary Agent → Final Response Agent.
- **Deterministic Financials:** All monetary calculations use Python `decimal.Decimal` (never `float`).
- **Offline-First & Honest Data:** Curated JSON catalogs (`data/`) and optional free/open data sources only, with explicit provenance labels distinguishing estimates/demo data from live feeds.
- **Strict Guardrails:** Schema validation, catalog grounding, temporal feasibility, and budget consistency checks.
- **Delivery Pipeline:** Automated tests (`tests/`), agent evaluations (`evals/`), Docker containerization, GitHub Actions CI/CD, and Staging/Production deployment.

## Project Documentation
- [Roadmap](docs/ROADMAP.md)
- [Master Prompt & Contract](docs/MASTER_PROMPT.md)
- [System Architecture](docs/ARCHITECTURE.md)
- [Implementation Plan](docs/IMPLEMENTATION_PLAN.md)
- [Phase Tracker](PHASE_TRACKER.md) ([mirror in docs](docs/PHASE_TRACKER.md))
- [Data Sources Strategy](docs/DATA_SOURCES.md)
- [Security & Guardrails](docs/SECURITY_AND_GUARDRAILS.md)
- [Testing & Evaluation Strategy](docs/TESTING_STRATEGY.md)
- [Deployment & CI/CD Strategy](docs/DEPLOYMENT.md)
- [Architecture Decision Records (ADRs)](docs/decisions/README.md)

## Next Step
Review the proposed decisions in [docs/decisions/README.md](docs/decisions/README.md) and approve **Phase 0** in [PHASE_TRACKER.md](PHASE_TRACKER.md) before implementation begins.
