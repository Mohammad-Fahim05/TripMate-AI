# ADR-005: Container Registry (`ghcr.io`) & Docker Compose Hosting

- **Status:** Accepted
- **Date:** 2026-12-03
- **Impacts:** Phase 8, Phase 9

## Context
Docker containerization, GitHub Actions CI/CD, and Staging/Production deployment are confirmed requirements, and SQLite is the single persistent database.

## Decision
1. Publish container images to **GitHub Container Registry (`ghcr.io`)** via GitHub Actions.
2. Deploy with **Docker Compose** running a **single backend instance** backed by a **persistent SQLite volume** (`/app/storage`).

## Consequences
- Avoids SQLite multi-writer lock contention across replicas while keeping Staging and Production deployments simple and consistent with local Docker Compose.
