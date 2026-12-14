import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { BudgetSummary, ProvenanceKind } from "../types/trip";
import { BudgetBreakdownChart } from "./BudgetBreakdownChart";

function budget(
  difference: string,
  transportKind: ProvenanceKind,
  hotelKind: ProvenanceKind,
): BudgetSummary {
  const item = (key: string, kind: ProvenanceKind) => ({
    key,
    label: key,
    amount: kind === "UNAVAILABLE" ? null : "5000.00",
    provenance_kind: kind,
    calculation_note: "",
  });
  return {
    currency: "INR",
    breakdown: {
      transport_inr: "0.00",
      hotel_inr: "0.00",
      food_inr: "0.00",
      local_transit_inr: "0.00",
      contingency_inr: "0.00",
      subtotal_inr: "0.00",
      estimated_minimum_total_inr: "0.00",
      line_items: [item("transport", transportKind), item("hotel", hotelKind)],
    },
    requested_budget_inr: "25000.00",
    estimated_minimum_total_inr: "0.00",
    difference_inr: difference,
    per_person_estimated_inr: "0.00",
    rooms_required: 1,
    nights: 34,
    days: 34,
    num_travelers: 2,
    feasibility_status: "feasible",
    is_feasible: true,
    requires_continue_anyway: false,
    continue_anyway_acknowledged: false,
  } as BudgetSummary;
}

describe("BudgetBreakdownChart budget comparison", () => {
  it("does not claim under-budget when flight and stay are unpriced", () => {
    render(
      <BudgetBreakdownChart
        budget={budget("25000.00", "UNAVAILABLE", "UNAVAILABLE")}
        entryFeesInr="0"
      />,
    );
    expect(screen.queryByText(/under your/i)).not.toBeInTheDocument();
    expect(
      screen.getByText(
        /Can't compare with your ₹25,000 budget yet — flight and stay prices unavailable/i,
      ),
    ).toBeInTheDocument();
  });

  it("names the single missing price", () => {
    render(
      <BudgetBreakdownChart
        budget={budget("15000.00", "UNAVAILABLE", "LIVE_API")}
        entryFeesInr="0"
      />,
    );
    expect(
      screen.getByText(/the flight price unavailable/i),
    ).toBeInTheDocument();
  });

  it("still reports over-budget even with a missing price", () => {
    render(
      <BudgetBreakdownChart
        budget={budget("-1200.00", "LIVE_API", "UNAVAILABLE")}
        entryFeesInr="0"
      />,
    );
    expect(
      screen.getByText(/₹1,200 over your ₹25,000 budget/i),
    ).toBeInTheDocument();
  });

  it("reports under-budget when both are priced", () => {
    render(
      <BudgetBreakdownChart
        budget={budget("15000.00", "LIVE_API", "LIVE_API")}
        entryFeesInr="0"
      />,
    );
    expect(
      screen.getByText(/₹15,000 under your ₹25,000 budget/i),
    ).toBeInTheDocument();
  });
});
