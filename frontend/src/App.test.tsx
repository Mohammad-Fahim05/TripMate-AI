import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { HealthResponse } from "./types/health";
import type { DestinationSummary } from "./types/trip";

const MOCK_DESTINATIONS: DestinationSummary[] = [
  {
    city_id: "delhi",
    name: "Delhi",
    state: "Delhi",
    currency: "INR",
    airport_iata: "DEL",
    best_seasons: ["October"],
    provenance: "ESTIMATE",
  },
  {
    city_id: "jaipur",
    name: "Jaipur",
    state: "Rajasthan",
    currency: "INR",
    airport_iata: "JAI",
    best_seasons: ["November"],
    provenance: "ESTIMATE",
  },
];

describe("TripMate AI Phase 4 App", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders backend health metadata and destinations returned by API", async () => {
    const mockHealth: HealthResponse = {
      status: "ok",
      app_name: "TripMate AI",
      version: "0.1.0",
      environment: "development",
      data_mode: "offline_json",
      default_currency: "INR",
      llm_provider: "fake",
      request_id: "req-ui-001",
      timestamp_utc: "2026-12-03T05:00:00Z",
    };

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url =
        typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (url.endsWith("/api/v1/destinations")) {
        return Promise.resolve(
          new Response(JSON.stringify(MOCK_DESTINATIONS), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      return Promise.resolve(
        new Response(JSON.stringify(mockHealth), {
          status: 200,
          headers: {
            "Content-Type": "application/json",
            "X-Request-ID": "req-ui-001",
          },
        })
      );
    });

    render(<App />);

    expect(screen.getByText(/checking backend health/i)).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByText(/OK \(0\.1\.0\)/i)).toBeInTheDocument();
    });

    expect(screen.getByText("offline_json")).toBeInTheDocument();
    expect(screen.getByText("INR")).toBeInTheDocument();
    expect(screen.getByText("fake")).toBeInTheDocument();
    expect(screen.getByText("req-ui-001")).toBeInTheDocument();
    expect(screen.getByLabelText("Origin City")).toBeInTheDocument();
    expect(fetchSpy).toHaveBeenCalledWith(
      "/api/v1/health",
      expect.objectContaining({ method: "GET" })
    );
  });

  it("displays an error alert when the backend health endpoint fails", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url =
        typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (url.endsWith("/api/v1/destinations")) {
        return Promise.resolve(
          new Response(JSON.stringify(MOCK_DESTINATIONS), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      return Promise.resolve(
        new Response(
          JSON.stringify({
            error: {
              code: "http_503",
              message: "Service temporarily unavailable",
              request_id: "req-err-503",
            },
          }),
          {
            status: 503,
            headers: { "Content-Type": "application/json" },
          }
        )
      );
    });

    render(<App />);

    await waitFor(() => {
      expect(screen.getByRole("alert")).toBeInTheDocument();
    });

    expect(screen.getByText(/backend unreachable/i)).toBeInTheDocument();
    expect(screen.getByText(/service temporarily unavailable/i)).toBeInTheDocument();
  });
});
