# ADR-004: Frontend Stack (Vite, Tailwind, TanStack Query, Leaflet, Recharts)

- **Status:** Accepted
- **Date:** 2026-12-03
- **Impacts:** Phase 0, Phase 1, Phase 6, Phase 7

## Context
React + TypeScript is confirmed for the frontend. We need a cohesive set of libraries for bundling, styling, server state, map visualization, budget charts, and testing.

## Decision
1. **Framework & Build:** React + TypeScript (`strict: true`) + **Vite**.
2. **Styling:** **Tailwind CSS**.
3. **Data Fetching / Server State:** **TanStack Query** (`@tanstack/react-query`).
4. **Visualizations:** **Leaflet** (destination/itinerary maps) and **Recharts** (INR `Decimal`-backed budget breakdown charts).
5. **Testing:** **Vitest** (+ React Testing Library) for unit/component tests, and **Playwright** for end-to-end tests.

## Consequences
- Phase 0/1 establishes Vite, strict TypeScript, ESLint, Tailwind CSS, TanStack Query, and Vitest right from the project skeleton.
- Leaflet and Recharts integrate cleanly in Phase 6 without architectural rewrites.
