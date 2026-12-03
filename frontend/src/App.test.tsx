import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { HealthResponse } from "./types/health";

describe("TripMate AI Phase 1 App", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders backend health metadata returned by /api/v1/health", async () => {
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

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify(mockHealth), {
        status: 200,
        headers: {
          "Content-Type": "application/json",
          "X-Request-ID": "req-ui-001",
        },
      })
    );

    render(<App />);

    expect(screen.getByText(/checking backend health/i)).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByText(/OK \(0\.1\.0\)/i)).toBeInTheDocument();
    });

    expect(screen.getByText("offline_json")).toBeInTheDocument();
    expect(screen.getByText("INR")).toBeInTheDocument();
    expect(screen.getByText("fake")).toBeInTheDocument();
    expect(screen.getByText("req-ui-001")).toBeInTheDocument();
    expect(fetchSpy).toHaveBeenCalledWith(
      "/api/v1/health",
      expect.objectContaining({ method: "GET" })
    );
  });

  it("displays an error alert when the backend health endpoint fails", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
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

    render(<App />);

    await waitFor(() => {
      expect(screen.getByRole("alert")).toBeInTheDocument();
    });

    expect(screen.getByText(/backend unreachable/i)).toBeInTheDocument();
    expect(screen.getByText(/service temporarily unavailable/i)).toBeInTheDocument();
  });
});
