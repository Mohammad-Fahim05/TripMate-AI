# TripMate AI — Testing & Evaluation Strategy

> **Document Status:** Initialized (Pre-Implementation — Pending Approval)  
> **Scope:** Automated testing pyramid (`tests/`) and AI agent evaluation suite (`evals/`).

---

## 1. Testing Pyramid (`tests/`)

### 1.1 Unit Tests (`tests/unit/`)
- **Decimal Budget Engine:** Test exact addition, multiplication (`nightly_rate * nights`), rounding (`ROUND_HALF_UP`), currency mismatch rejection, zero/negative input rejection, and overflow/over-budget detection. No `float` usage anywhere.
- **Catalog Loader & Data Integrity:** Validate every JSON file in `data/` for schema compliance, unique `record_id`s, valid `Decimal` strings, and mandatory `provenance` fields.
- **Guardrails:** Test each validator independently against valid payloads, hallucinated IDs, tampered prices, invalid date ranges, and prompt-injection payloads.
- **Agent Node Logic:** Test Transport, Hotel, Itinerary, and Final Response agent nodes using deterministic mock LLM responses.

### 1.2 Integration Tests (`tests/integration/`)
- **LangGraph End-to-End Flow:** Execute the full 4-agent `StateGraph` with deterministic/mock LLM provider, verifying state transitions, guardrail retry loops, and `BudgetSummary` accuracy.
- **FastAPI + SQLite:** Test API endpoints (`POST /api/v1/trips/plan`, `GET /api/v1/sessions`, `GET /api/v1/sessions/{id}`, `GET /api/v1/health`) against a temporary SQLite test database, verifying persistence, `Decimal` JSON serialization, and HTTP error codes.

### 1.3 End-to-End Tests (`tests/e2e/`)
- **Full-Stack Workflow:** Exercise the React + TypeScript UI talking to the FastAPI backend (Playwright [Proposed - ADR-004] or Docker Compose smoke tests): submit trip form, inspect rendered itinerary & budget totals, verify offline estimate disclaimers, and reload saved session history.

---

## 2. Agent Evaluation Suite (`evals/`)

Because TripMate AI uses LLM agents alongside strict financial and grounding rules, traditional unit tests are paired with structured evaluations:

- **`evals/datasets/`:** Golden scenarios covering tight budgets, multi-day trips, impossible/over-constrained budgets, invalid destinations, and adversarial prompt-injection inputs.
- **`evals/rubrics/`:** Deterministic & rule-based grading metrics:
  1. **100% Grounding Rate:** Every `record_id` and price quoted by Transport, Hotel, and Itinerary agents must exist verbatim in `data/`.
  2. **100% Budget Arithmetic Accuracy:** Final `BudgetSummary` equals deterministic `Decimal` recalculation with zero drift.
  3. **Temporal Feasibility:** Check-in/check-out nights match trip dates; itinerary days match trip length; closed attraction days are respected.
  4. **Provenance Compliance:** No output claims live booking prices or confirmation numbers.

---

## 3. Quality Gates (Target for Phase 6 & CI)

- All unit + integration tests must pass with zero network calls required (`offline_json` + deterministic mock LLM).
- Zero `mypy`/`pyright` type errors on backend; zero `tsc --noEmit` errors on frontend.
- Eval smoke suite must score 100% on grounding and `Decimal` arithmetic invariants before merge.
