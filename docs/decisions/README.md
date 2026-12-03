# Architecture Decision Records (ADRs)

This directory tracks architectural decisions for **TripMate AI**.

## Status Legend
- **Proposed:** Recommended option documented for review.
- **Accepted:** Approved by project owner and binding for implementation.
- **Superseded:** Replaced by a newer ADR.

## Index

| ADR | Title | Status | Impacts Phase(s) |
|---|---|---|---|
| [ADR-001](ADR-001-llm-provider-and-structured-output.md) | LLM Provider, Model Selection & Fake/Deterministic Mode | **Accepted** | Phase 0, 4, 7 |
| [ADR-002](ADR-002-sqlite-persistence-and-migrations.md) | SQLite ORM, Migrations & LangGraph Checkpointer | **Accepted** | Phase 3, 5 |
| [ADR-003](ADR-003-offline-first-data-and-open-sources.md) | Offline JSON Catalogs (8 Indian Cities, INR) & Provenance Labels | **Accepted** | Phase 2, 4 |
| [ADR-004](ADR-004-frontend-tooling-and-state.md) | Frontend Stack (Vite, Tailwind, TanStack Query, Leaflet, Recharts) | **Accepted** | Phase 0, 1, 6, 7 |
| [ADR-005](ADR-005-ci-cd-and-deployment-target.md) | Container Registry (`ghcr.io`) & Docker Compose Hosting | **Accepted** | Phase 8, 9 |
| [ADR-006](ADR-006-layered-transport-provider.md) | Layered Transport Provider (`LocalTransportProvider` + Optional `RailRadarAdapter`) | **Accepted** | Phase 4, 5 |
