# TripMate AI — Master Prompt & Engineering Contract

> **Document Status:** Initialized (Contract Baseline — Pending Approval)  
> **Purpose:** Defines the binding architectural rules, agent behavioral invariants, data honesty guarantees, and engineering standards for TripMate AI.

---

## 1. Core System Mandate

TripMate AI is a structured, guardrail-enforced multi-agent travel planning system. Every component—backend API, LangGraph agents, budget calculator, database layer, and frontend UI—must prioritize **correctness, determinism, transparency of data provenance, and testability** over open-ended generative prose.

---

## 2. Confirmed Requirements Contract

1. **Four-Agent LangGraph Architecture**
   - **Transport Agent:** Selects/recommends inter-city and local transport options strictly from verified offline JSON datasets (and any approved free/open route metadata), returning structured options with explicit cost estimates (`Decimal`-compatible strings/numbers) and source provenance.
   - **Hotel Agent:** Selects/recommends accommodation options strictly from verified offline JSON datasets, enforcing nightly rate × nights consistency, occupancy/tier matching, and explicit provenance (`demo_estimate` / `offline_catalog`).
   - **Itinerary Agent:** Generates day-by-day activity schedules grounded in the offline attraction/city JSON datasets, respecting travel arrival/departure windows, geographic clustering, and daily budget limits.
   - **Final Response Agent:** Synthesizes validated outputs from Transport, Hotel, and Itinerary agents alongside the server-computed `Decimal` budget summary into a coherent user-facing response and structured JSON payload.

2. **Technology Stack**
   - **Backend:** FastAPI (Python)
   - **Agent Orchestration:** LangGraph
   - **Frontend:** React + TypeScript
   - **Database:** SQLite
   - **Money Arithmetic:** Python `decimal.Decimal` (quantized cleanly; never `float` for totals, subtotals, taxes, or budget comparisons)
   - **Containerization & CI/CD:** Docker + GitHub Actions, supporting staging and production deployment targets

3. **Data Honesty & Provenance Rules**
   - Never claim offline/demo/estimated data is live real-time pricing or live availability.
   - Every priced or schedule item returned by an agent or API must carry a `data_source` / `provenance` indicator (e.g., `offline_curated_estimate`, `open_dataset_reference`).
   - Never invent API integrations, booking links, confirmation codes, or credentials.

4. **Guardrails & Verification**
   - Every agent node emits schema-validated structured output (Pydantic models).
   - Guardrails check:
     - **Grounding:** Recommended transport, hotels, and attractions exist in retrieved dataset records (no hallucinated IDs/names/prices).
     - **Budget Consistency:** Agent-quoted prices match dataset records; final totals are computed deterministically by backend `Decimal` code, not by LLM mental math.
     - **Feasibility:** Dates, number of nights, transport arrival/departure order, and daily schedule bounds are logically consistent.
     - **Safety & Scope:** Prompt injection resistance and refusal/sanitization of unsupported booking/payment requests.

---

## 3. Engineering & Documentation Rules

- **No silent requirement drift:** Confirmed requirements may not be dropped or altered without explicit owner approval.
- **Explicit ADRs for undecided choices:** Any implementation choice not mandated by the requirements (e.g., LLM provider, ORM/migration tool, frontend bundler, hosting platform) must be documented as `Proposed` in `docs/decisions/` before adoption.
- **Truthful status tracking:** `PHASE_TRACKER.md` and `docs/PHASE_TRACKER.md` must never mark a phase or task complete until acceptance criteria and verification commands have actually passed.
- **No secrets in repo:** `.env` files with credentials are never committed; `.env.example` contains only blank placeholders and safe defaults.

---

## 4. Cross-References
- [ROADMAP.md](ROADMAP.md)
- [ARCHITECTURE.md](ARCHITECTURE.md)
- [SECURITY_AND_GUARDRAILS.md](SECURITY_AND_GUARDRAILS.md)
- [DATA_SOURCES.md](DATA_SOURCES.md)
