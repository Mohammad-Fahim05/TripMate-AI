# ADR-001: LLM Provider, Model Selection & Fake/Deterministic Mode

- **Status:** Accepted
- **Date:** 2026-12-03
- **Impacts:** Phase 0, Phase 4, Phase 7

## Context
TripMate AI uses a four-agent LangGraph pipeline (`Transport`, `Hotel`, `Itinerary`, `Final Response`), while requiring offline-first execution, zero-key local/CI testing, and strict structured outputs.

## Decision
1. Default `LLM_PROVIDER` to `fake` (deterministic offline mode requiring zero API keys) for local development and CI.
2. Support optional providers `gemini`, `groq`, or `ollama` configured via `LLM_PROVIDER`, `LLM_MODEL`, and `LLM_API_KEY` (never committed to source control).
3. All agent nodes interact through a provider-agnostic interface returning Pydantic-validated structured outputs.

## Consequences
- Every unit, integration, and CI test suite runs offline without credentials.
- Switching between `fake`, `gemini`, `groq`, and `ollama` requires only environment configuration.
