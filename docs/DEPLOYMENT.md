# TripMate AI — Deployment & CI/CD Strategy

> **Document Status:** Initialized (Pre-Implementation — Pending Approval)  
> **Scope:** Docker containerization, GitHub Actions CI/CD, and Staging/Production deployment architecture.

---

## 1. Containerization Strategy (Docker) [Confirmed]

The application is packaged as two containerized services orchestrated locally/in staging via `docker-compose.yml`:

1. **`backend` Container (FastAPI + LangGraph + SQLite client)**
   - Multi-stage Python slim image (`python:3.12-slim` [Proposed - ADR-005]).
   - Non-root runtime user.
   - Mounts persistent storage volume for SQLite (`tripmate.db`) and read-only/packaged `data/` JSON catalogs.
   - Exposes port `8000` with `/api/v1/health` container healthcheck.
2. **`frontend` Container (React + TypeScript)**
   - Build stage (`node:20-alpine` [Proposed - ADR-005]) compiling static TypeScript/React assets.
   - Runtime stage (`nginx:alpine`) serving static SPA assets and proxying `/api/` requests to the `backend` service.
   - Exposes port `80` (mapped to `3000` or `8080` locally).

---

## 2. GitHub Actions CI/CD Pipeline [Confirmed]

Workflows live in `.github/workflows/` and run automatically on pull requests and `main` branch pushes:

### CI Workflow (`ci.yml` — planned for Phase 7)
1. **Backend Checks:** Formatting/lint (`ruff`), static type checking (`mypy`), unit & integration tests (`pytest`), and offline JSON catalog validation.
2. **Frontend Checks:** Lint (`eslint`), TypeScript check (`tsc --noEmit`), unit/component tests, and production bundle build.
3. **Eval Smoke Gate:** Run deterministic offline `evals/` suite against mock/rule-based LLM mode to verify zero regressions in grounding and `Decimal` budget math.
4. **Container Build Verification:** Build both Docker images and verify healthcheck startup.

### CD Workflow (`cd.yml` — planned for Phase 7/8)
1. **Image Publish:** Push tagged images (SHA + semver) to container registry (`GHCR` [Proposed - ADR-005]).
2. **Staging Deployment:** Auto-deploy `main` builds to Staging environment, run SQLite migrations, and execute post-deploy smoke tests (`/api/v1/health`, sample offline plan request).
3. **Production Deployment:** Manual approval gate (GitHub Environment protection rule) before promoting verified Staging image digest to Production.

---

## 3. Staging & Production Environments [Confirmed]

| Aspect | Local Dev | Staging | Production |
|---|---|---|---|
| **Purpose** | Feature development & tests | Pre-release integration & smoke checks | End-user deployment |
| **Data Mode** | `offline_json` | `offline_json` (+ optional open weather) | `offline_json` (+ optional open weather) |
| **SQLite Storage** | Local `./storage/tripmate.db` | Persistent attached volume + daily backup | Persistent attached volume + automated snapshot |
| **LLM Mode** | Mock or dev key via `.env` | Secret manager env var | Secret manager env var + strict rate/cost caps |
| **Deployment Trigger** | `docker compose up` | Merge to `main` | Manual promotion from Staging |

---

## 4. Unresolved Deployment Decisions
See [ADR-005](decisions/ADR-005-ci-cd-and-deployment-target.md) for proposed hosting platform, container registry (`ghcr.io`), and SQLite backup mechanism awaiting approval.
