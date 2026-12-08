# TripMate AI — Engineering Architecture & Interview Guide

> Grounded technical reference reflecting the simplified real-API TripMate AI repository (`backend/`, `frontend/`, `evals/`, `.github/workflows/ci.yml`).

---

## 1. 30-Second Pitch

TripMate AI is a **budget-verified, provenance-aware multi-agent travel planner** built with FastAPI, LangGraph (`SqliteSaver`), React, TypeScript, Tailwind CSS, and Leaflet. Users submit either structured trip fields or a natural-language prompt (`origin`, `destination`, dates, travelers, INR budget, stay tier, preferences), and a bounded 4-agent LangGraph pipeline plans grounded flight, stay, and non-overlapping daily itineraries for **any destination city worldwide** using live `SerpApi` (Google Flights + Google Hotels), `Geoapify` (Geocoding, Places, Routing), `Open-Meteo` (Weather), and `Gemini` prose, while Python `Decimal` math verifies totals without inventing unverified food, local transit, or gate prices.

---

## 2. Real-API Data & Provenance Architecture

TripMate AI cleanly decouples **`DATA_MODE`** (`live` vs `fixture`) from **`LLM_PROVIDER`** (`gemini` vs `fake`), backed by SQLite TTL caching (`provider_cache_entries`) and monthly quota enforcement (`monthly_api_quotas`):

- **Live Mode (`DATA_MODE=live`):** Queries `Geoapify` (`7-day` SQLite cache) for global city geocoding, sanitized tourist attractions, and road routing (`Straight-line distance (approximate)` `haversine_straight_line` fallback if routing fails); `SerpApi` (`6-hour` SQLite cache + `240/250` monthly hard limit) for live Google Flights and Google Hotels INR quotes; and `Open-Meteo` for daily weather forecasts.
- **Fixture Mode (`DATA_MODE=fixture`):** Executes deterministically with offline fixtures and zero outbound network calls for automated CI, unit/integration tests, evals, and Playwright E2E.

```mermaid
flowchart TD
    UI["Frontend UI (React + TS + Leaflet + Booking Deep-Links)"] --> API["FastAPI API + Security Middleware (CSRF, Rate Limit, 256 KB Cap)"]
    API --> Modes{"DATA_MODE Runtime Switch"}
    Modes -->|"fixture (CI & Offline)"| Fixtures["Deterministic Provider Fixtures"]
    Modes -->|"live"| Cache["SQLite TTL Caches (6h SerpApi, 7d Geoapify) + 240/250 Monthly Quota"]
    Cache -->|"Cache Miss / Expired"| Sem["Global Outbound Semaphore (Max 3 Concurrent)"]
    Sem --> Geo["Geoapify (Geocode, Places, Routing -> Haversine Straight-Line Fallback)"]
    Sem --> Serp["SerpApi (Google Flights + Google Hotels)"]
    Sem --> Weather["Open-Meteo Daily Forecast (-> Explicit Unavailable Notice)"]
    Fixtures --> LG["4-Node LangGraph Pipeline (LLM_PROVIDER=fake or gemini)"]
    Cache --> LG
    Geo --> LG
    Serp --> LG
    Weather --> LG
    LG --> Budget["Python Decimal Budget Engine + Deterministic Guardrails & Output Verification"]
```

### Provenance & Transparency Model (`Provenance` + `ProvenanceKind`)

Every flight option, hotel stay, attraction slot, and budget line item carries transparent provenance metadata rendered via `ProvenanceBadge` and `ProvenanceKindBadge`:

1. **`LIVE_API` / `LIVE`:** Fresh quote or place/route record retrieved directly from `SerpApi` or `Geoapify`.
2. **`CACHED_API`:** Validated response served from persistent SQLite TTL cache (`6 hours` for SerpApi flights/hotels, `7 days` for Geoapify geocodes/places/routes) or offline fixture data.
3. **`COMPUTED`:** Deterministic Python calculation (e.g., `10%` contingency, multi-room/multi-night stay totals, or great-circle `Straight-line distance (approximate)` fallback flagged `distance_source="haversine_straight_line"`).
4. **`UNAVAILABLE`:** Unpriced or unavailable items—specifically **Food & Dining**, **Local Transit**, Geoapify attractions without published entry fees, or flights/hotels when SerpApi quotes are unavailable—displayed explicitly as **`Not Available`** rather than guessed.

---

## 3. Five Core Engineering Pillars

### Pillar 1 — Grounding & Two-Way Prompt Sanitization
- **Input & External Place Sanitization (`backend/app/guardrails/input_guardrails.py`):** User prompts/notes are capped at `1,500` characters, stripped of control characters and HTML tags, screened against non-travel safety patterns (`malware_exploit`, `coding_unrelated`, `medical_legal`, `crypto_trading`), and flagged on prompt-injection patterns (`ignore_instructions`, `reveal_prompt`, `system_tag`, `role_override`, `override_budget`). External `Geoapify` venue names/addresses pass through `sanitize_external_place_text()` before entering LLM prompts.
- **Output Verification (`backend/app/guardrails/output_verification.py`):** LLM nodes return **grounded `record_id` selections and templated prose only**—never pricing arithmetic or arbitrary URLs. Verification enforces valid `record_id` membership, `ceil_div` room counts, closed-weekday rules, non-overlapping day schedules, prose scrubbing (`BANNED_PHRASES_ALWAYS` + URL/HTML removal), and automatic fallback to `FIXED_FINAL_TEMPLATE` when raw currency digits appear.

### Pillar 2 — Real-API Cache & Honest Fallback Chains
- **Flights & Hotels (`backend/app/providers/serpapi.py`):** Checks fresh `6-hour` `provider_cache_entries` SQLite cache -> checks `monthly_api_quotas` (`SERPAPI_MONTHLY_HARD_LIMIT = 240` of `250`) -> queries `SerpApi` -> falls back cleanly to stale cache or unavailable items with calm notices in `data_notices`.
- **Geocoding, Places & Routing (`backend/app/providers/geoapify.py`):** Resolves any city worldwide via `7-day` SQLite cache -> `Geoapify`. Missing opening hours default honestly to `"hours unverified"`, and Geoapify routing failures fall back to pure great-circle distance flagged `distance_source="haversine_straight_line"` and labeled **`Straight-line distance (approximate)`** (never misrepresented as road distance).
- **Weather (`backend/app/providers/open_meteo.py`):** Fetches daily max/min temperatures, precipitation probability, and WMO condition with a `2.5s` timeout. Errors, empty responses, or dates beyond 16 days set `weather_available=False` and surface **`"Weather forecast unavailable — itinerary not weather-adjusted."`** in `data_notices` and the UI.
- **Bounded Concurrency & Health Telemetry (`backend/app/core/provider_health.py`):** Outbound calls acquire `GLOBAL_OUTBOUND_SEMAPHORE = asyncio.Semaphore(3)` / `GLOBAL_OUTBOUND_SYNC_SEMAPHORE`, and `GET /api/v1/health` reports `gemini`, `serpapi_flights`, `serpapi_hotels`, `geoapify`, and `open_meteo` statuses alongside `remaining_serpapi_quota`, `serpapi_monthly_used`, and `serpapi_monthly_limit`.

### Pillar 3 — Exact `Decimal` INR Budget Engine
- **Zero-Float Financial Arithmetic (`backend/app/services/budget_service.py` & `core/decimal_utils.py`):** All INR totals use `decimal.Decimal` (`quantize_inr` with `ROUND_HALF_UP`). Verified subtotal equals `Flights + Hotel + Entry Fees` (never hallucinating restaurant or cab/auto costs) plus a deterministic `10%` contingency buffer.
- **Over-Budget Transparency:** When verified `SerpApi` quotes exceed the target budget without `continue_anyway=true`, `POST /api/v1/plans` returns `HTTP 422` (`budget_insufficient`) with itemized verified totals and a one-click **Continue Anyway** recovery path + post-plan `Fit My Budget` savings levers.

### Pillar 4 — 4-Node LangGraph Orchestration (`LLM_PROVIDER` Decoupled from `DATA_MODE`)
- **Graph Topology (`backend/app/agents/graph.py`):** Compiled `StateGraph` backed by `SqliteSaver` checkpoints keyed by `session_id`:
  1. `START` fans out in parallel to `transport_agent` (flights) and `hotel_agent` (stays).
  2. Both join into `itinerary_agent`, which schedules non-overlapping attraction slots with up to `max_itinerary_revisions = 2` deterministic repair retries.
  3. `final_response_agent` synthesizes grounded summary, day strategies, and per-stop narratives, emitting `FinalTripPlanPayload` and `AgentEventModel` audit logs.
- **Quota Guardrails (`backend/app/core/config.py`):** Enforces `MAX_LLM_CALLS_PER_JOB=12`, `MAX_TOKENS_PER_JOB=16,000`, and `MAX_DAILY_TOKENS=500,000` (`daily_token_usage` SQLite table).

### Pillar 5 — Security & CI Quality Gates
- **Application Hardening (`backend/app/core/middleware.py`, `main.py`):** Double-submit `CSRFMiddleware` on mutating endpoints, `MaxRequestSizeMiddleware` (`262,144` bytes / `256 KB`), per-session and per-IP `SlidingWindowRateLimiter` (`60 req / 60s`), `X-Request-ID` tracing, HTTP `403` cross-session isolation on all jobs and plans, and startup checks enforcing `SECRET_KEY >= 32` chars in production.
- **Automated Verification:** `ruff check`, `mypy`, `pytest` (`66` unit/integration tests), `scripts/run_evals.py --provider fake` (`17/17` scenarios), frontend `eslint`, `tsc --noEmit`, `vitest run` (`13` tests), `vite build`, `npx knip`, and Playwright E2E (`frontend/e2e/vertical_slice.spec.ts`).

---

## 4. Interview Q&A Matrix

| Question | Concise, Grounded Answer |
|---|---|
| **Why 4 LangGraph agents instead of a single mega-prompt?** | Separating transport, hotel, itinerary, and final prose isolates strict Pydantic schema contracts and lets flight and stay selection run in parallel before scheduling daily attractions. Each agent picks strictly from pre-filtered `record_id` candidates verified deterministically before downstream steps, and itinerary planning gets a bounded 2-revision repair loop. |
| **How do you stay within SerpApi's 250/month free quota?** | `SerpApiProvider` caches Google Flights and Google Hotels payloads in SQLite (`provider_cache_entries`) for `6 hours` and atomically increments `monthly_api_quotas` on live requests, halting new live SerpApi calls at `240/250` (`SERPAPI_MONTHLY_HARD_LIMIT = 240`) and exposing remaining quota on `GET /api/v1/health`. |
| **Why enforce Python `Decimal` and show `Not Available` for meals/local transit?** | `float` introduces binary rounding drift across multi-pax, multi-night, and percentage-contingency math, and hardcoded meal/auto estimates silently invent numbers that aren't backed by any live source. `core/decimal_utils.py` computes exact paisa totals for verified Flights + Accommodation + Contingency while labeling Food, Local Transit, and unpriced gate fees honestly as `UNAVAILABLE` (`Not Available`). |
| **What happens when Geoapify routing or Open-Meteo fails?** | If Geoapify Routing fails, `geoapify.py` falls back to pure great-circle `haversine_km` flagged `distance_source="haversine_straight_line"` and labeled **`Straight-line distance (approximate)`** (never misrepresented as road distance). If Open-Meteo fails, times out, returns empty, or dates exceed 16 days, `weather_available` is `false` and the UI displays **`Weather forecast unavailable — itinerary not weather-adjusted.`** |
| **How do you handle prompt injection and hallucinated prices?** | User inputs pass `input_guardrails.py`, external Geoapify text passes `sanitize_external_place_text()`, and `output_verification.py` validates every ID against grounded candidates, strips HTML/URLs/banned sales phrases, and falls back to `FIXED_FINAL_TEMPLATE` whenever raw currency digits appear. |
| **What are the current scaling limits?** | Single-node SQLite (`tripmate.db`) + FastAPI `BackgroundTasks` suit single-instance deployments; horizontal scaling would move state, TTL caches, and LangGraph checkpoints to PostgreSQL + Redis and offload jobs to dedicated worker queues while retaining the same `Decimal` and verification layer. |
