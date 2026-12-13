import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { JobProgressPanel } from "./components/JobProgressPanel";
import { ProvenanceBadge } from "./components/ProvenanceBadge";
import { TripPlanResult } from "./components/TripPlanResult";
import { computeJobPollingDelay } from "./hooks/useTripPlanner";
import { ApiClientError } from "./services/api";
import { buildHotelBookingUrl, buildTransportBookingUrl } from "./utils/bookingLinks";
import { buildTripIcsContent } from "./utils/calendarExport";
import { formatUserFriendlyError } from "./utils/errors";
import type { HealthResponse } from "./types/health";
import type {
  TripPlanDetailResponse,
  TripPlanSummaryItem,
} from "./types/trip";

const MOCK_HEALTH: HealthResponse = {
  status: "ok",
  app_name: "TripMate AI",
  version: "0.1.0",
  environment: "development",
  data_mode: "fixture",
  default_currency: "INR",
  llm_provider: "fake",
  remaining_serpapi_quota: 240,
  serpapi_monthly_used: 0,
  serpapi_monthly_limit: 240,
  request_id: "req-ui-001",
  timestamp_utc: "2026-12-03T05:00:00Z",
};

const MOCK_PLAN_DETAIL: TripPlanDetailResponse = {
  id: "plan-1",
  session_id: "sess-1",
  job_id: "job-1",
  created_at: "2026-12-03T05:00:00Z",
  events: [],
  plan: {
    origin_city_id: "delhi",
    origin_city_name: "Delhi",
    destination_city_id: "jaipur",
    destination_city_name: "Jaipur",
    start_date: "2026-12-10",
    end_date: "2026-12-12",
    num_travelers: 2,
    transport: {
      option: {
        record_id: "trn_del_jai",
        mode: "flight",
        label: "IndiGo 6E-204 (DEL -> JAI)",
        origin_city_id: "delhi",
        destination_city_id: "jaipur",
        duration_minutes: 60,
        one_way_group_fare_inr: "1700.00",
        round_trip_group_fare_inr: "3400.00",
        currency: "INR",
        schedule_provenance: "DEMO",
        fare_provenance: "ESTIMATE",
        source_note: "Flight estimate",
      },
      rationale: "Grounded flight selection.",
    },
    ranked_transport_options: [
      {
        rank: 1,
        option: {
          record_id: "trn_del_jai",
          mode: "flight",
          label: "IndiGo 6E-204 (DEL -> JAI)",
          origin_city_id: "delhi",
          destination_city_id: "jaipur",
          duration_minutes: 60,
          one_way_group_fare_inr: "1700.00",
          round_trip_group_fare_inr: "3400.00",
          currency: "INR",
          schedule_provenance: "DEMO",
          fare_provenance: "ESTIMATE",
          source_note: "Flight estimate",
        },
        score: "10000.00",
        comparison_reason: "Recommended flight for Delhi–Jaipur route",
      },
      {
        rank: 2,
        option: {
          record_id: "rate_bus_intercity_delhi_jaipur",
          mode: "flight",
          label: "SpiceJet SG-108 (DEL -> JAI)",
          origin_city_id: "delhi",
          destination_city_id: "jaipur",
          duration_minutes: 65,
          one_way_group_fare_inr: "670.62",
          round_trip_group_fare_inr: "1341.24",
          currency: "INR",
          schedule_provenance: "ESTIMATE",
          fare_provenance: "ESTIMATE",
          source_note: "Economy flight fare",
        },
        score: "15333.00",
        comparison_reason: "Lowest-fare alternative flight saves INR 2058.76",
      },
    ],
    hotel: {
      record_id: "htl_jai_01",
      city_id: "jaipur",
      name: "Moustache Hostel Jaipur",
      category: "hostel",
      tier: "budget",
      neighborhood: "MI Road",
      nightly_rate_inr: "950.00",
      rooms_required: 1,
      nights: 2,
      total_hotel_inr: "1900.00",
      currency: "INR",
      latitude: 26.9165,
      longitude: 75.8035,
      provenance: "ESTIMATE",
      source_note: "Curated offline estimate",
      rationale: "Budget stay near MI Road.",
    },
    itinerary: {
      total_entry_fees_inr: "200.00",
      warnings: [],
      days: [
        {
          day_number: 1,
          trip_date: "2026-12-10",
          weekday: "Thursday",
          slots: [
            {
              attraction_record_id: "att_jai_01",
              name: "Amer Fort",
              category: "heritage",
              neighborhood: "Amer",
              day_number: 1,
              trip_date: "2026-12-10",
              start_hour: 9,
              end_hour: 12,
              entry_fee_per_person_inr: "100.00",
              foreign_fee_inr: "550.00",
              group_entry_fee_inr: "200.00",
              latitude: 26.9855,
              longitude: 75.8513,
              provenance: "ESTIMATE",
              activity_note: "Visit Amer Fort.",
            },
            {
              attraction_record_id: "att_free_sample",
              name: "Hawa Mahal Exterior Walk",
              category: "heritage",
              neighborhood: "Old City",
              day_number: 1,
              trip_date: "2026-12-10",
              start_hour: 14,
              end_hour: 16,
              entry_fee_per_person_inr: "0.00",
              foreign_fee_inr: "1100.00",
              group_entry_fee_inr: "0.00",
              latitude: 26.9239,
              longitude: 75.8267,
              provenance: "ESTIMATE",
              activity_note: "Free architectural walk for Indian citizens.",
            },
          ],
        },
      ],
    },
    budget_summary: {
      currency: "INR",
      breakdown: {
        transport_inr: "3400.00",
        hotel_inr: "1900.00",
        food_inr: "2200.00",
        local_transit_inr: "1000.00",
        contingency_inr: "870.00",
        subtotal_inr: "8700.00",
        estimated_minimum_total_inr: "9570.00",
      },
      requested_budget_inr: "20000.00",
      estimated_minimum_total_inr: "9570.00",
      min_estimate_inr: "8613.00",
      max_estimate_inr: "11005.50",
      difference_inr: "10430.00",
      per_person_estimated_inr: "4785.00",
      rooms_required: 1,
      nights: 2,
      days: 2,
      num_travelers: 2,
      feasibility_status: "feasible",
      is_feasible: true,
      requires_continue_anyway: false,
      continue_anyway_acknowledged: false,
      can_proceed: true,
      warning_message: null,
      transport_mode_assumed: "train:trn_del_jai",
      assumptions_version: "2026.12.0",
      provenance: "ESTIMATE",
    },
    narrative: "Planned 2-day estimate for 2 traveler(s): total INR 9570.00.",
    highlights: ["Delhi to Jaipur"],
    travel_tips: ["Carry photo ID"],
    warnings: [],
    provenance_summary: {
      transport_schedule: "DEMO",
      transport_fare: "ESTIMATE",
      hotel: "ESTIMATE",
      budget: "ESTIMATE",
    },
  },
};

describe("TripMate AI Phase 6 TraveLand Frontend", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders LIVE, ESTIMATE, and DEMO provenance badges distinctly", () => {
    render(
      <div>
        <ProvenanceBadge label="LIVE" />
        <ProvenanceBadge label="ESTIMATE" />
        <ProvenanceBadge label="DEMO" />
      </div>
    );
    expect(screen.getByText("LIVE")).toBeInTheDocument();
    expect(screen.getByText("ESTIMATE")).toBeInTheDocument();
    expect(screen.getByText("DEMO")).toBeInTheDocument();
  });

  it("shows human-friendly progress and hides telemetry inside collapsed Technical Details drawer", () => {
    render(
      <JobProgressPanel
        job={{
          id: "job-ui-1",
          session_id: "sess-1",
          status: "completed",
          progress_percent: 100,
          current_step: "completed",
          plan_id: "plan-1",
          progress_metadata: {},
          revision_count: 1,
          total_duration_ms: 42,
          guardrail_audit: [
            {
              agent_name: "itinerary_agent",
              step_status: "repaired",
              attempt: 2,
              violations: ["grounding_violation:fake_id"],
              created_at: "2026-12-03T05:00:00Z",
            },
          ],
          error_message: null,
          events: [
            {
              id: "evt-1",
              agent_name: "transport_agent",
              step_status: "passed",
              attempt: 1,
              duration_ms: 15,
              guardrail_violations: [],
              metadata: {},
              created_at: "2026-12-03T05:00:00Z",
            },
          ],
          created_at: "2026-12-03T05:00:00Z",
          updated_at: "2026-12-03T05:00:00Z",
          started_at: "2026-12-03T05:00:00Z",
          completed_at: "2026-12-03T05:00:00Z",
        }}
      />
    );

    expect(screen.getByText("Trip Plan Ready")).toBeInTheDocument();
    expect(screen.getByText("Finding best routes...")).toBeInTheDocument();
    expect(screen.getByText("Selecting stays...")).toBeInTheDocument();
    expect(screen.getByText("Building daily itinerary...")).toBeInTheDocument();

    // Raw millisecond and guardrail details remain collapsed initially
    expect(screen.queryByText(/Total time: 42 ms/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/grounding_violation:fake_id/i)).not.toBeInTheDocument();

    const toggleBtn = screen.getByRole("button", { name: /Technical & Guardrail Details/i });
    expect(toggleBtn).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(toggleBtn);
    expect(toggleBtn).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText(/Revisions: 1 · Total time: 42 ms/i)).toBeInTheDocument();
    expect(screen.getByText(/grounding_violation:fake_id/i)).toBeInTheDocument();
  });

  it("renders user-friendly fallback notice instead of technical validation error string", () => {
    const queryClient = new QueryClient();
    const detailWithFallback: TripPlanDetailResponse = {
      ...MOCK_PLAN_DETAIL,
      plan: {
        ...MOCK_PLAN_DETAIL.plan,
        warnings: [
          "Itinerary fell back to deterministic conflict-free scheduling after validation errors: Itinerary draft was invalid or missing.",
        ],
      },
    };
    render(
      <QueryClientProvider client={queryClient}>
        <TripPlanResult detail={detailWithFallback} />
      </QueryClientProvider>
    );
    expect(
      screen.getByText("We built a simplified schedule tailored to your route and hours.")
    ).toBeInTheDocument();
    expect(
      screen.queryByText(/Itinerary fell back to deterministic conflict-free scheduling/i)
    ).not.toBeInTheDocument();
  });

  it("renders free-text any-city planner, NL prompt toggle, consumer copy, and validates missing dates", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url =
        typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (url.endsWith("/api/v1/plans")) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      return Promise.resolve(new Response(JSON.stringify(MOCK_HEALTH), { status: 200 }));
    });

    render(<App />);

    expect(
      screen.getByRole("heading", {
        name: /Plan a Realistic, Budget-Checked India Trip in Minutes/i,
      })
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Real flight & hotel quotes, Geoapify attractions, and Open-Meteo weather/i)
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Plan Trip" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Destinations" })).not.toBeInTheDocument();
    expect(screen.queryByText(/LangGraph|FastAPI|SQLite|Python Decimal/i)).not.toBeInTheDocument();
    expect(
      screen.getByText("Plan smart, budget-checked trips across India.")
    ).toBeInTheDocument();

    // Destination City accepts any city freely without 8-city dropdown restriction
    const destInput = screen.getByLabelText<HTMLInputElement>("Destination City");
    fireEvent.change(destInput, { target: { value: "Kochi" } });
    expect(destInput.value).toBe("Kochi");

    // Submitting without dates shows inline validation instead of silently defaulting
    fireEvent.click(screen.getByRole("button", { name: "Plan Trip" }));
    expect(
      await screen.findByText(/please select both a start date and an end date/i)
    ).toBeInTheDocument();

    // Toggle to Natural-Language Prompt mode
    fireEvent.click(screen.getByRole("button", { name: /Describe in Plain Text/i }));
    const promptArea = screen.getByLabelText<HTMLTextAreaElement>("Trip Prompt");
    expect(promptArea).toBeInTheDocument();
    fireEvent.change(promptArea, {
      target: { value: "Plan Delhi to Kochi 2026-12-20 to 2026-12-23 for 2 travelers under 35000 INR" },
    });
    expect(promptArea.value).toContain("Kochi");
  });

  it("applies exponential polling backoff and renders actionable error banners with Retry", async () => {
    expect(computeJobPollingDelay(0, "pending")).toBe(500);
    expect(computeJobPollingDelay(1, "running")).toBe(1000);
    expect(computeJobPollingDelay(2, "running")).toBe(1500);
    expect(computeJobPollingDelay(3, "running")).toBe(2000);
    expect(computeJobPollingDelay(8, "running")).toBe(2000);
    expect(computeJobPollingDelay(0, "completed")).toBe(false);
    expect(computeJobPollingDelay(2, "failed")).toBe(false);

    let mode: "offline" | "429" | "422" | "500" | "ok" = "offline";
    let postAttempts = 0;

    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url =
        typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/plans") && method === "GET") {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      if (url.endsWith("/api/v1/sessions/current")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              session_id: "sess-err",
              thread_id: "sess-err",
              csrf_token: "csrf-err",
              expires_at: "2026-12-04T05:00:00Z",
              created_at: "2026-12-03T05:00:00Z",
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/api/v1/plans") && method === "POST") {
        postAttempts += 1;
        if (mode === "offline") {
          return Promise.reject(new TypeError("Failed to fetch"));
        }
        if (mode === "429") {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                error: {
                  code: "rate_limit_exceeded",
                  message: "Too many requests from this IP address.",
                  request_id: "req-429",
                },
              }),
              { status: 429 }
            )
          );
        }
        if (mode === "422") {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                error: {
                  code: "request_parse_error",
                  message: "start_date cannot be in the past",
                  request_id: "req-422",
                },
              }),
              { status: 422 }
            )
          );
        }
        if (mode === "500") {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                error: {
                  code: "internal_error",
                  message: "Database busy during planning.",
                  request_id: "req-500",
                },
              }),
              { status: 500 }
            )
          );
        }
        return Promise.resolve(
          new Response(
            JSON.stringify({
              job_id: "job-ok",
              session_id: "sess-err",
              status: "pending",
              preliminary_budget: MOCK_PLAN_DETAIL.plan.budget_summary,
            }),
            { status: 202 }
          )
        );
      }
      if (url.endsWith("/api/v1/jobs/job-ok")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              id: "job-ok",
              session_id: "sess-err",
              status: "failed",
              progress_percent: 50,
              current_step: "failed",
              plan_id: null,
              progress_metadata: {},
              revision_count: 0,
              total_duration_ms: 10,
              guardrail_audit: [],
              error_message: "Planner execution timed out.",
              events: [],
              created_at: "2026-12-03T05:00:00Z",
              updated_at: "2026-12-03T05:00:00Z",
              started_at: "2026-12-03T05:00:00Z",
              completed_at: "2026-12-03T05:00:00Z",
            }),
            { status: 200 }
          )
        );
      }
      return Promise.resolve(new Response(JSON.stringify(MOCK_HEALTH), { status: 200 }));
    });

    render(<App />);
    await screen.findByLabelText("Start Date");

    fireEvent.change(screen.getByLabelText("Start Date"), { target: { value: "2026-12-10" } });
    fireEvent.change(screen.getByLabelText("End Date"), { target: { value: "2026-12-12" } });
    fireEvent.click(screen.getByRole("button", { name: "Plan Trip" }));

    expect(await screen.findByText("Backend Offline or Unreachable")).toBeInTheDocument();
    const retryOffline = screen.getByRole("button", { name: "Retry" });

    mode = "429";
    fireEvent.click(retryOffline);
    expect(await screen.findByText("Rate-Limit Cooldown")).toBeInTheDocument();
    expect(screen.getByText(/Too many requests from this IP address/i)).toBeInTheDocument();

    mode = "422";
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Invalid Trip Request (422)")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();

    mode = "500";
    fireEvent.click(screen.getByRole("button", { name: "Plan Trip" }));
    expect(await screen.findByText("Server Error (500)")).toBeInTheDocument();

    mode = "ok";
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Planner execution timed out.")).toBeInTheDocument();
    expect(postAttempts).toBe(5);
  });

  it("displays low-budget warning with Continue Anyway toggle and restores session history", async () => {
    const savedPlans: TripPlanSummaryItem[] = [
      {
        id: "plan-1",
        session_id: "sess-1",
        job_id: "job-1",
        origin_city_id: "delhi",
        origin_city_name: "Delhi",
        destination_city_id: "jaipur",
        destination_city_name: "Jaipur",
        start_date: "2026-12-10",
        end_date: "2026-12-12",
        num_travelers: 2,
        requested_budget_inr: "20000.00",
        estimated_minimum_total_inr: "9570.00",
        feasibility_status: "feasible",
        provenance: "ESTIMATE",
        created_at: "2026-12-03T05:00:00Z",
      },
    ];

    const updatedPlan: TripPlanDetailResponse = {
      ...MOCK_PLAN_DETAIL,
      plan: {
        ...MOCK_PLAN_DETAIL.plan,
        itinerary: {
          ...MOCK_PLAN_DETAIL.plan.itinerary,
          total_entry_fees_inr: "0.00",
          days: [{ ...MOCK_PLAN_DETAIL.plan.itinerary.days[0], slots: [] }],
        },
        budget_summary: {
          ...MOCK_PLAN_DETAIL.plan.budget_summary,
          estimated_minimum_total_inr: "9350.00",
          breakdown: {
            ...MOCK_PLAN_DETAIL.plan.budget_summary.breakdown,
            estimated_minimum_total_inr: "9350.00",
          },
        },
      },
    };

    const switchedPlan: TripPlanDetailResponse = {
      ...updatedPlan,
      plan: {
        ...updatedPlan.plan,
        transport: {
          option: MOCK_PLAN_DETAIL.plan.ranked_transport_options![1].option,
          rationale: "Switched to bus.",
        },
        budget_summary: {
          ...updatedPlan.plan.budget_summary,
          requested_budget_inr: "6000.00",
          estimated_minimum_total_inr: "7185.00",
          min_estimate_inr: "6466.50",
          max_estimate_inr: "8262.75",
          difference_inr: "-1185.00",
          is_feasible: false,
          feasibility_status: "insufficient",
          breakdown: {
            ...updatedPlan.plan.budget_summary.breakdown,
            transport_inr: "1341.24",
            estimated_minimum_total_inr: "7185.00",
          },
        },
      },
      budget_levers: [
        {
          lever_id: "switch_transport:trn_del_jai",
          kind: "switch_transport",
          title: "Switch to Train (Ajmer Shatabdi)",
          description: "Lower transport cost option.",
          target_record_id: "trn_del_jai",
          target_tier: null,
          target_nights: null,
          new_total_inr: "5500.00",
          new_min_estimate_inr: "4950.00",
          new_max_estimate_inr: "6325.00",
          savings_inr: "1685.00",
          fits_budget: true,
        },
      ],
    };

    const leverAppliedPlan: TripPlanDetailResponse = {
      ...MOCK_PLAN_DETAIL,
      plan: {
        ...MOCK_PLAN_DETAIL.plan,
        budget_summary: {
          ...MOCK_PLAN_DETAIL.plan.budget_summary,
          requested_budget_inr: "6000.00",
          estimated_minimum_total_inr: "5500.00",
          min_estimate_inr: "4950.00",
          max_estimate_inr: "6325.00",
          difference_inr: "500.00",
          is_feasible: true,
          feasibility_status: "tight",
        },
      },
      budget_levers: [],
    };

    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url =
        typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/health")) {
        return Promise.resolve(new Response(JSON.stringify(MOCK_HEALTH), { status: 200 }));
      }
      if (url.endsWith("/api/v1/destinations/jaipur/attractions")) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      if (url.endsWith("/api/v1/sessions/current") && method === "DELETE") {
        return Promise.resolve(new Response(null, { status: 204 }));
      }
      if (url.endsWith("/api/v1/sessions/current")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              session_id: "sess-1",
              thread_id: "sess-1",
              csrf_token: "csrf-123",
              expires_at: "2026-12-04T05:00:00Z",
              created_at: "2026-12-03T05:00:00Z",
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/api/v1/plans") && method === "GET") {
        return Promise.resolve(new Response(JSON.stringify(savedPlans), { status: 200 }));
      }
      if (url.endsWith("/api/v1/plans/plan-1")) {
        return Promise.resolve(new Response(JSON.stringify(MOCK_PLAN_DETAIL), { status: 200 }));
      }
      if (url.endsWith("/api/v1/plans/plan-1/days/1/activities") && method === "PATCH") {
        return Promise.resolve(new Response(JSON.stringify(updatedPlan), { status: 200 }));
      }
      if (url.endsWith("/api/v1/plans/plan-1/transport") && method === "PATCH") {
        return Promise.resolve(new Response(JSON.stringify(switchedPlan), { status: 200 }));
      }
      if (url.endsWith("/api/v1/plans/plan-1/apply-lever") && method === "POST") {
        return Promise.resolve(new Response(JSON.stringify(leverAppliedPlan), { status: 200 }));
      }
      if (url.endsWith("/api/v1/plans") && method === "POST") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              error: {
                code: "budget_insufficient",
                message: "Budget INR 2000.00 is below estimated minimum INR 14000.00.",
                request_id: "req-low-1",
                details: {
                  budget_summary: {
                    ...MOCK_PLAN_DETAIL.plan.budget_summary,
                    requested_budget_inr: "2000.00",
                    estimated_minimum_total_inr: "14000.00",
                    difference_inr: "-12000.00",
                    feasibility_status: "insufficient",
                    is_feasible: false,
                    requires_continue_anyway: true,
                    can_proceed: false,
                    warning_message: "Budget INR 2000.00 is below estimated minimum INR 14000.00.",
                  },
                },
              },
            }),
            { status: 422 }
          )
        );
      }
      return Promise.resolve(new Response(JSON.stringify({}), { status: 404 }));
    });

    render(<App />);

    // Auto-restored plan from session history renders Trip Cost Estimate, Indian INR formatting & Free label
    await waitFor(() => {
      expect(screen.getAllByText(/₹9,570/i).length).toBeGreaterThanOrEqual(1);
    });
    expect(
      screen.getByText(
        "Estimates only — verify fares, schedules, and entry fees before booking."
      )
    ).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Budget Summary" })).toBeInTheDocument();
    expect(screen.getByText(/Verified Subtotal \(Flights \+ Hotel\)/i)).toBeInTheDocument();
    expect(screen.getAllByText("Not Available").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText(/Contingency Buffer \(10%\)/i)).toBeInTheDocument();
    expect(screen.getByText(/₹10,430 under your ₹20,000 budget/i)).toBeInTheDocument();
    expect(screen.getByText("Amer Fort")).toBeInTheDocument();
    expect(screen.getByText("Free")).toBeInTheDocument();
    expect(
      screen.getByText(/Free for Indian citizens · Foreign nationals: ₹1,100/i)
    ).toBeInTheDocument();
    expect(
      screen.getByRole("region", { name: /Interactive trip map showing Moustache Hostel Jaipur/i })
    ).toBeInTheDocument();

    // Open Session History drawer, verify saved plan, and test Delete My Session Data flow
    fireEvent.click(screen.getByRole("button", { name: /session history/i }));
    expect(await screen.findByText(/session trip history/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /close session history/i }));

    // Remove activity and verify PATCH updates INR total in UI
    fireEvent.click(screen.getByRole("button", { name: "Remove Amer Fort" }));
    await waitFor(() => {
      expect(screen.getAllByText(/₹9,350/i).length).toBeGreaterThanOrEqual(1);
    });

    // Switch flight option -> triggers over-budget positive phrasing + Fit My Budget levers
    fireEvent.click(
      screen.getByRole("button", { name: "Select transport flight rate_bus_intercity_delhi_jaipur" })
    );
    await waitFor(() => {
      expect(screen.getAllByText(/₹7,185/i).length).toBeGreaterThanOrEqual(1);
    });
    expect(screen.getByText(/₹1,185 over your ₹6,000 budget/i)).toBeInTheDocument();
    expect(screen.getByText(/Fit My Budget/i)).toBeInTheDocument();

    // Apply savings lever via POST /apply-lever -> updates total to ₹5,500
    fireEvent.click(
      screen.getByRole("button", { name: "Apply lever switch_transport:trn_del_jai" })
    );
    await waitFor(() => {
      expect(screen.getAllByText(/₹5,500/i).length).toBeGreaterThanOrEqual(1);
    });

    // Delete My Session Data inside Session History drawer clears cache & confirms deletion
    fireEvent.click(screen.getByRole("button", { name: /session history/i }));
    fireEvent.click(await screen.findByRole("button", { name: "Delete My Session Data" }));
    expect(screen.getByText(/Permanently delete all saved trip plans/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Confirm Delete" }));
    expect(
      await screen.findByText("Your session data has been permanently deleted.")
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /close session history/i }));

    // Submit a ₹2,000 low-budget request and verify Continue Anyway warning banner
    fireEvent.change(screen.getByLabelText("Start Date"), { target: { value: "2026-12-10" } });
    fireEvent.change(screen.getByLabelText("End Date"), { target: { value: "2026-12-13" } });
    fireEvent.change(screen.getByLabelText("Travelers"), { target: { value: "3" } });
    fireEvent.change(screen.getByLabelText("Total Budget (INR)"), { target: { value: "2000" } });
    fireEvent.click(screen.getByRole("button", { name: "Plan Trip" }));

    expect(await screen.findByText(/Budget Below Verified Quotes/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Continue Anyway" })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalled();
  });

  it("displays SerpApi hotel rating, tax status, booking link, and supports instant hotel switching", async () => {
    const planWithHotels: TripPlanDetailResponse = {
      ...MOCK_PLAN_DETAIL,
      plan: {
        ...MOCK_PLAN_DETAIL.plan,
        hotel: {
          ...MOCK_PLAN_DETAIL.plan.hotel,
          rating: 4.6,
          tax_status: "excluded",
          booking_link: "https://example.com/hotel/moustache",
          provenance_kind: "LIVE_API",
        },
        hotel_options: [
          {
            record_id: "htl_jai_01",
            name: "Moustache Hostel Jaipur",
            category: "hostel",
            tier: "budget",
            neighborhood: "MI Road",
            nightly_rate_inr: "950.00",
            min_nightly_rate_inr: "950.00",
            max_nightly_rate_inr: "950.00",
            total_hotel_inr: "1900.00",
            provenance: "LIVE",
            provenance_kind: "LIVE_API",
            rating: 4.6,
            tax_status: "excluded",
            booking_link: "https://example.com/hotel/moustache",
            rationale: "Budget stay near MI Road.",
            is_selected: true,
            is_cheaper_alternative: false,
          },
          {
            record_id: "htl_jai_02",
            name: "Pearl Palace Heritage",
            category: "hotel",
            tier: "budget",
            neighborhood: "Hathroi Fort",
            nightly_rate_inr: "1200.00",
            min_nightly_rate_inr: "1200.00",
            max_nightly_rate_inr: "1200.00",
            total_hotel_inr: "2400.00",
            provenance: "LIVE",
            provenance_kind: "LIVE_API",
            rating: 4.8,
            tax_status: "included",
            booking_link: "https://example.com/hotel/pearl",
            rationale: "Heritage stay near station.",
            is_selected: false,
            is_cheaper_alternative: true,
          },
        ],
      },
    };

    const switchedHotelPlan: TripPlanDetailResponse = {
      ...planWithHotels,
      plan: {
        ...planWithHotels.plan,
        hotel: {
          ...planWithHotels.plan.hotel,
          record_id: "htl_jai_02",
          name: "Pearl Palace Heritage",
          category: "hotel",
          neighborhood: "Hathroi Fort",
          nightly_rate_inr: "1200.00",
          min_nightly_rate_inr: "1080.00",
          max_nightly_rate_inr: "1380.00",
          total_hotel_inr: "2400.00",
        },
        hotel_options: (planWithHotels.plan.hotel_options ?? []).map((opt) => ({
          ...opt,
          is_selected: opt.record_id === "htl_jai_02",
        })),
        budget_summary: {
          ...MOCK_PLAN_DETAIL.plan.budget_summary,
          estimated_minimum_total_inr: "10120.00",
        },
      },
    };

    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url =
        typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/health")) {
        return Promise.resolve(new Response(JSON.stringify(MOCK_HEALTH), { status: 200 }));
      }
      if (url.endsWith("/api/v1/destinations/jaipur/attractions")) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      if (url.endsWith("/api/v1/sessions/current")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              session_id: "sess-1",
              thread_id: "sess-1",
              csrf_token: "csrf-123",
              expires_at: "2026-12-04T05:00:00Z",
              created_at: "2026-12-03T05:00:00Z",
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/api/v1/plans") && method === "GET") {
        return Promise.resolve(
          new Response(
            JSON.stringify([
              {
                id: "plan-1",
                session_id: "sess-1",
                job_id: "job-1",
                origin_city_id: "delhi",
                origin_city_name: "Delhi",
                destination_city_id: "jaipur",
                destination_city_name: "Jaipur",
                start_date: "2026-12-10",
                end_date: "2026-12-12",
                num_travelers: 2,
                requested_budget_inr: "20000.00",
                estimated_minimum_total_inr: "9570.00",
                feasibility_status: "feasible",
                provenance: "ESTIMATE",
                created_at: "2026-12-03T05:00:00Z",
              },
            ]),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/api/v1/plans/plan-1")) {
        return Promise.resolve(new Response(JSON.stringify(planWithHotels), { status: 200 }));
      }
      if (url.endsWith("/api/v1/plans/plan-1/hotel") && method === "PATCH") {
        return Promise.resolve(new Response(JSON.stringify(switchedHotelPlan), { status: 200 }));
      }
      return Promise.resolve(new Response(JSON.stringify({}), { status: 404 }));
    });

    render(<App />);

    // Renders SerpApi hotel metadata (rating, tax status, booking source link) and cheaper alternative
    await waitFor(() => {
      expect(screen.getAllByText(/★ 4\.6/i).length).toBeGreaterThanOrEqual(1);
    });
    expect(screen.getAllByText(/Before taxes & fees/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/Taxes included/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Cheaper alternative")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Select hotel Pearl Palace Heritage htl_jai_02" }));
    await waitFor(() => {
      expect(screen.getAllByText(/₹10,120/i).length).toBeGreaterThanOrEqual(1);
    });
  });

  it("renders trip results above destinations section, auto-scrolls on submit, and filters [0, 0] map pins", async () => {
    const scrollIntoViewMock = vi.fn();
    Element.prototype.scrollIntoView = scrollIntoViewMock;

    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url =
        typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/health")) {
        return Promise.resolve(new Response(JSON.stringify(MOCK_HEALTH), { status: 200 }));
      }
      if (url.endsWith("/api/v1/destinations/jaipur/attractions")) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      if (url.endsWith("/api/v1/sessions/current")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              session_id: "sess-1",
              thread_id: "sess-1",
              csrf_token: "csrf-123",
              expires_at: "2026-12-04T05:00:00Z",
              created_at: "2026-12-03T05:00:00Z",
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/api/v1/plans") && method === "GET") {
        return Promise.resolve(
          new Response(
            JSON.stringify([
              {
                id: "plan-1",
                session_id: "sess-1",
                job_id: "job-1",
                origin_city_id: "delhi",
                origin_city_name: "Delhi",
                destination_city_id: "jaipur",
                destination_city_name: "Jaipur",
                start_date: "2026-12-10",
                end_date: "2026-12-12",
                num_travelers: 2,
                requested_budget_inr: "20000.00",
                estimated_minimum_total_inr: "9570.00",
                feasibility_status: "feasible",
                provenance: "ESTIMATE",
                created_at: "2026-12-03T05:00:00Z",
              },
            ]),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/api/v1/plans/plan-1")) {
        return Promise.resolve(new Response(JSON.stringify(MOCK_PLAN_DETAIL), { status: 200 }));
      }
      if (url.endsWith("/api/v1/plans") && method === "POST") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              job_id: "job-scroll-1",
              session_id: "sess-1",
              status: "queued",
              preliminary_budget: MOCK_PLAN_DETAIL.plan.budget_summary,
            }),
            { status: 202 }
          )
        );
      }
      if (url.endsWith("/api/v1/jobs/job-scroll-1")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              job_id: "job-scroll-1",
              session_id: "sess-1",
              status: "running",
              current_step: "itinerary_agent",
              attempt_count: 1,
              plan_id: null,
              error_code: null,
              error_message: null,
              events: [],
              created_at: "2026-12-03T05:00:00Z",
              updated_at: "2026-12-03T05:00:05Z",
            }),
            { status: 200 }
          )
        );
      }
      return Promise.resolve(new Response(JSON.stringify({}), { status: 404 }));
    });

    const { container } = render(<App />);

    await waitFor(() => {
      expect(screen.getAllByText(/₹9,570/i).length).toBeGreaterThanOrEqual(1);
    });

    // Verify #trip-results is rendered and #destinations section is removed
    const resultsEl = container.querySelector("#trip-results");
    expect(resultsEl).not.toBeNull();
    expect(container.querySelector("#destinations")).toBeNull();

    // Submit form -> triggers smooth scroll into #trip-results
    fireEvent.change(screen.getByLabelText("Start Date"), { target: { value: "2026-12-10" } });
    fireEvent.change(screen.getByLabelText("End Date"), { target: { value: "2026-12-12" } });
    fireEvent.click(screen.getByRole("button", { name: "Plan Trip" }));

    await waitFor(() => {
      expect(scrollIntoViewMock).toHaveBeenCalledWith({ behavior: "smooth" });
    });
  });

  it("builds external booking deep-links safely and renders INR ranges with Check live price links", () => {
    const flightUrl = buildTransportBookingUrl({
      mode: "flight",
      originCity: "Delhi",
      destinationCity: "Goa",
      startDate: "2026-12-10",
    });
    expect(flightUrl).toContain("https://www.google.com/travel/flights?");
    expect(flightUrl).toContain("Delhi");
    expect(flightUrl).toContain("Goa");
    expect(flightUrl).toContain("2026-12-10");

    const hotelUrl = buildHotelBookingUrl({
      hotelName: "Moustache Hostel",
      city: "Jaipur",
      startDate: "2026-12-10",
      endDate: "2026-12-12",
      travelers: 2,
    });
    expect(hotelUrl).toContain("https://www.booking.com/searchresults.html?");
    expect(hotelUrl).toContain("checkin=2026-12-10");
    expect(hotelUrl).toContain("checkout=2026-12-12");
    expect(hotelUrl).toContain("group_adults=2");

    const queryClient = new QueryClient();
    const detailWithRanges: TripPlanDetailResponse = {
      ...MOCK_PLAN_DETAIL,
      plan: {
        ...MOCK_PLAN_DETAIL.plan,
        hotel: {
          ...MOCK_PLAN_DETAIL.plan.hotel,
          min_nightly_rate_inr: "855.00",
          max_nightly_rate_inr: "1093.00",
          nightly_range_inr: ["855.00", "1093.00"],
          season_label: "Peak Season (+25%)",
        },
      },
    };
    render(
      <QueryClientProvider client={queryClient}>
        <TripPlanResult detail={detailWithRanges} />
      </QueryClientProvider>
    );

    expect(screen.getByText("Peak Season (+25%)")).toBeInTheDocument();
    const links = screen.getAllByRole("link", { name: /Check live price/i });
    expect(links.length).toBeGreaterThanOrEqual(3);
    for (const link of links) {
      expect(link).toHaveAttribute("target", "_blank");
      expect(link).toHaveAttribute("rel", "noopener noreferrer");
    }
  });

  it("renders enriched day weather, Night X of Y stay badge, provenance tooltips, and .ics export", () => {
    const createObjectUrlMock = vi.fn(() => "blob:mock-ics-url");
    const revokeObjectUrlMock = vi.fn();
    Object.defineProperty(URL, "createObjectURL", {
      configurable: true,
      value: createObjectUrlMock,
    });
    Object.defineProperty(URL, "revokeObjectURL", {
      configurable: true,
      value: revokeObjectUrlMock,
    });

    const enrichedDetail: TripPlanDetailResponse = {
      ...MOCK_PLAN_DETAIL,
      plan: {
        ...MOCK_PLAN_DETAIL.plan,
        hotel: {
          ...MOCK_PLAN_DETAIL.plan.hotel,
          provenance_kind: "LIVE_API",
          calculation_note: "1 room(s) × 2 night(s) × ₹950/night",
        },
        itinerary: {
          ...MOCK_PLAN_DETAIL.plan.itinerary,
          days: [
            {
              ...MOCK_PLAN_DETAIL.plan.itinerary.days[0],
              day_strategy_note:
                "Day 1 is deliberately light — arrival day, nothing heavy before afternoon.",
              temp_max_c: 28.4,
              temp_min_c: 15.2,
              precip_prob: 70,
              holiday_name: "Heritage Day",
              slots: [
                {
                  ...MOCK_PLAN_DETAIL.plan.itinerary.days[0].slots[0],
                  provenance_kind: "COMPUTED",
                  calculation_note: "Ticket tariff ₹100.00/person × 2 traveler(s).",
                  narrative:
                    "Spend morning exploring Amer Fort in Jaipur. Hilltop Rajput palace complex. Arrive early to beat queues.",
                  contextual_tip: "Rain likely (70%): carry compact umbrella.",
                },
                {
                  ...MOCK_PLAN_DETAIL.plan.itinerary.days[0].slots[1],
                  provenance: "OSM_ESTIMATE",
                  provenance_kind: "UNAVAILABLE",
                  calculation_note: "Unpublished entry fee; confirm on-site.",
                  narrative: "Evening stroll past Hawa Mahal in the Old City.",
                  contextual_tip: "Verify gate timings locally.",
                },
              ],
            },
          ],
        },
      },
    };

    const queryClient = new QueryClient();
    render(
      <QueryClientProvider client={queryClient}>
        <TripPlanResult detail={enrichedDetail} />
      </QueryClientProvider>
    );

    // Day weather badge, holiday, strategy banner, and Night 1 of 2 badge
    expect(screen.getAllByText(/28° \/ 15°C/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Heritage Day")).toBeInTheDocument();
    expect(
      screen.getByText("Day 1 is deliberately light — arrival day, nothing heavy before afternoon.")
    ).toBeInTheDocument();
    expect(screen.getByText("Night 1 of 2")).toBeInTheDocument();

    // Provenance tooltips & narrative / contextual_tip pills
    expect(screen.getAllByRole("button", { name: /Live API/i }).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByRole("button", { name: /Computed/i }).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByRole("button", { name: /Unavailable/i }).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/Spend morning exploring Amer Fort in Jaipur/i)).toBeInTheDocument();
    expect(screen.getByText("Rain likely (70%): carry compact umbrella.")).toBeInTheDocument();

    // Collapse & expand activity card details
    const toggleSlotBtn = screen.getByRole("button", { name: "Toggle details for Amer Fort" });
    expect(toggleSlotBtn).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(toggleSlotBtn);
    expect(toggleSlotBtn).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText(/Spend morning exploring Amer Fort in Jaipur/i)).not.toBeInTheDocument();
    fireEvent.click(toggleSlotBtn);
    expect(screen.getByText(/Spend morning exploring Amer Fort in Jaipur/i)).toBeInTheDocument();

    // .ics export generates valid VCALENDAR & invokes URL.createObjectURL + anchor download click
    const icsText = buildTripIcsContent(enrichedDetail.plan);
    expect(icsText).toContain("BEGIN:VCALENDAR");
    expect(icsText).toContain("SUMMARY:Amer Fort (Jaipur)");
    expect(icsText).toContain("DTSTART:20261210T090000");

    const anchorClickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    fireEvent.click(screen.getByRole("button", { name: /Export Calendar \(\.ics\)/i }));
    expect(createObjectUrlMock).toHaveBeenCalledTimes(1);
    expect(anchorClickSpy).toHaveBeenCalledTimes(1);
    expect(revokeObjectUrlMock).toHaveBeenCalledWith("blob:mock-ics-url");
  });

  it("renders calm fallback data banner and hours unverified Geoapify badge", () => {
    const queryClient = new QueryClient();
    const fallbackDetail: TripPlanDetailResponse = {
      ...MOCK_PLAN_DETAIL,
      plan: {
        ...MOCK_PLAN_DETAIL.plan,
        data_notices: [
          "SerpApi quota reached; showing cached flight quotes.",
          "Opening hours for some Geoapify attractions are unverified; confirm gate timings locally.",
        ],
      },
    };

    render(
      <QueryClientProvider client={queryClient}>
        <TripPlanResult detail={fallbackDetail} />
      </QueryClientProvider>
    );

    expect(
      screen.getByText(/SerpApi quota reached; showing cached flight quotes\./i)
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Opening hours for some Geoapify attractions are unverified/i)
    ).toBeInTheDocument();
    expect(screen.getAllByText("hours unverified").length).toBeGreaterThanOrEqual(1);
  });

  it("renders straight-line distance fallback label and weather forecast unavailable notice", () => {
    const queryClient = new QueryClient();
    const fallbackDetail: TripPlanDetailResponse = {
      ...MOCK_PLAN_DETAIL,
      plan: {
        ...MOCK_PLAN_DETAIL.plan,
        weather_available: false,
        data_notices: [],
        transport: {
          ...MOCK_PLAN_DETAIL.plan.transport,
          option: {
            ...MOCK_PLAN_DETAIL.plan.transport.option,
            distance_source: "haversine_straight_line",
            distance_is_approximate: true,
          },
        },
        itinerary: {
          ...MOCK_PLAN_DETAIL.plan.itinerary,
          days: MOCK_PLAN_DETAIL.plan.itinerary.days.map((d) => ({
            ...d,
            temp_max_c: null,
            temp_min_c: null,
            precip_prob: null,
            weather_condition: "",
          })),
        },
      },
    };

    render(
      <QueryClientProvider client={queryClient}>
        <TripPlanResult detail={fallbackDetail} />
      </QueryClientProvider>
    );

    expect(
      screen.getByText(/Straight-line distance \(approximate\)/i)
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Weather forecast unavailable — itinerary not weather-adjusted/i)
    ).toBeInTheDocument();
  });

  it("extracts specific 422 field and reason from FastAPI validation details", () => {
    const apiErr = new ApiClientError("Request validation failed.", 422, "validation_error", "req-v1", [
      { loc: ["body", "preferences"], msg: "Input should be a valid list" },
      { loc: ["body", "stay_tier"], msg: "Input should be 'budget', 'midrange' or 'comfort'" },
    ]);
    const banner = formatUserFriendlyError(apiErr);
    expect(banner.title).toBe("Invalid Trip Request (422)");
    expect(banner.message).toContain("preferences: Input should be a valid list");
    expect(banner.message).toContain(
      "stay_tier: Input should be 'budget', 'midrange' or 'comfort'"
    );
    expect(banner.retryable).toBe(false);
  });

  it("supports Sign Up, Log In, displaying user badge, and Log Out", async () => {
    let signedInUser: {
      id: string;
      email: string;
      full_name: string;
      created_at: string;
    } | null = null;

    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url =
        typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/auth/me")) {
        return Promise.resolve(
          new Response(JSON.stringify(signedInUser ?? { user: null }), { status: 200 })
        );
      }
      if (url.endsWith("/api/v1/csrf")) {
        return Promise.resolve(
          new Response(JSON.stringify({ csrf_token: "csrf-auth-1" }), { status: 200 })
        );
      }
      if (url.endsWith("/api/v1/auth/signup") && method === "POST") {
        const rawBody = typeof init?.body === "string" ? init.body : "{}";
        const parsed = JSON.parse(rawBody) as {
          full_name: string;
          email: string;
        };
        signedInUser = {
          id: "usr-1",
          email: parsed.email,
          full_name: parsed.full_name,
          created_at: "2026-12-13T10:00:00Z",
        };
        return Promise.resolve(new Response(JSON.stringify(signedInUser), { status: 201 }));
      }
      if (url.endsWith("/api/v1/auth/login") && method === "POST") {
        const rawBody = typeof init?.body === "string" ? init.body : "{}";
        const parsed = JSON.parse(rawBody) as { email: string };
        signedInUser = {
          id: "usr-1",
          email: parsed.email,
          full_name: "Aarav Sharma",
          created_at: "2026-12-13T10:00:00Z",
        };
        return Promise.resolve(new Response(JSON.stringify(signedInUser), { status: 200 }));
      }
      if (url.endsWith("/api/v1/auth/logout") && method === "POST") {
        signedInUser = null;
        return Promise.resolve(new Response(null, { status: 204 }));
      }
      if (url.endsWith("/api/v1/plans")) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      return Promise.resolve(new Response(JSON.stringify(MOCK_HEALTH), { status: 200 }));
    });

    render(<App />);

    // Signed out navbar shows Log In and Sign Up buttons
    const signUpNavBtn = await screen.findByRole("button", { name: "Sign Up" });
    expect(screen.getByRole("button", { name: "Log In" })).toBeInTheDocument();

    // Open Sign Up view -> validate mismatched passwords inline -> submit valid signup
    fireEvent.click(signUpNavBtn);
    expect(screen.getByRole("heading", { name: "Create Your Account" })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Full Name"), {
      target: { value: "Aarav Sharma" },
    });
    fireEvent.change(screen.getByLabelText("Email Address"), {
      target: { value: "aarav@example.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "SecretPass!1" },
    });
    fireEvent.change(screen.getByLabelText("Confirm Password"), {
      target: { value: "DifferentPass!1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create Account" }));
    expect(screen.getByText(/Passwords do not match/i)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Confirm Password"), {
      target: { value: "SecretPass!1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create Account" }));

    // Signed in navbar shows user badge and Log Out
    await screen.findByLabelText("Signed in as Aarav Sharma");
    const logOutBtn = screen.getByRole("button", { name: "Log Out" });
    expect(logOutBtn).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sign Up" })).not.toBeInTheDocument();

    // Log out restores Log In & Sign Up buttons
    fireEvent.click(logOutBtn);
    await screen.findByRole("button", { name: "Log In" });
    expect(screen.getByRole("button", { name: "Sign Up" })).toBeInTheDocument();

    // Open Log In view and sign back in
    fireEvent.click(screen.getByRole("button", { name: "Log In" }));
    expect(screen.getByRole("heading", { name: "Welcome Back" })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Email Address"), {
      target: { value: "aarav@example.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "SecretPass!1" },
    });
    const submitBtns = screen.getAllByRole("button", { name: "Log In" });
    fireEvent.click(submitBtns[submitBtns.length - 1]);

    await screen.findByLabelText("Signed in as Aarav Sharma");
  });
});
