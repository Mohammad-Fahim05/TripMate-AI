import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { FoodRecommendations, RestaurantPick } from "../types/trip";
import { FoodRecommendationsCard } from "./FoodRecommendationsCard";

const pick = (id: string, name: string): RestaurantPick => ({
  record_id: id,
  name,
  cuisine: "indian, thali",
  address: "Old Quarter",
  latitude: 26.9,
  longitude: 75.8,
  opening_hours_text: "hours unverified",
  dietary_matches: ["vegetarian"],
  note: "Indian cuisine; listed with vegetarian options.",
  source: "Geoapify Places",
  retrieved_at: "2026-12-14T00:00:00Z",
  provenance_kind: "LIVE_API",
});

const base: FoodRecommendations = {
  status: "complete",
  dietary_preferences: ["vegetarian"],
  picks: [pick("a", "Green Leaf Thali House"), pick("b", "Courtyard Dhaba")],
  target_count: 2,
  candidates_considered: 4,
  notices: ["Food costs are not included in the budget estimate."],
};

describe("FoodRecommendationsCard", () => {
  it("renders grounded picks with the dietary filter on success", () => {
    render(<FoodRecommendationsCard food={base} destination="Jaipur" />);
    expect(screen.getByText("Where to eat")).toBeInTheDocument();
    expect(screen.getByText("Filtered for: Vegetarian")).toBeInTheDocument();
    expect(screen.getByText("Green Leaf Thali House")).toBeInTheDocument();
    expect(screen.getAllByText("Listed as vegetarian")).toHaveLength(2);
    expect(screen.getByText(/Showing 2 of 2 suggested places/)).toBeInTheDocument();
  });

  it("flags partial results as a shortfall instead of padding them", () => {
    const partial: FoodRecommendations = {
      ...base,
      status: "partial",
      dietary_preferences: ["vegan"],
      picks: [{ ...pick("v", "Sprout Vegan Kitchen"), dietary_matches: ["vegan"] }],
      target_count: 3,
      notices: ["Only 1 of 3 suggested restaurants could be found listed as Vegan."],
    };
    render(<FoodRecommendationsCard food={partial} destination="Jaipur" />);
    expect(screen.getByText(/fewer matches than requested/)).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Only 1 of 3");
    expect(screen.getAllByRole("listitem").filter((li) => li.textContent?.includes("Sprout"))).toHaveLength(1);
  });

  it("shows an explicit empty state for no matches with no venue cards", () => {
    const none: FoodRecommendations = {
      ...base,
      status: "no_matches",
      dietary_preferences: ["kosher"],
      picks: [],
      notices: ["No restaurants in the search results are listed as Kosher."],
    };
    render(<FoodRecommendationsCard food={none} destination="Jaipur" />);
    expect(screen.getByText("No matching restaurants found")).toBeInTheDocument();
    expect(screen.queryByText(/Showing/)).not.toBeInTheDocument();
  });

  it("shows unavailable state on provider failure", () => {
    const down: FoodRecommendations = {
      ...base,
      status: "unavailable",
      picks: [],
      notices: ["Restaurant search is unavailable right now."],
    };
    render(<FoodRecommendationsCard food={down} destination="Jaipur" />);
    expect(screen.getByText("Restaurant suggestions unavailable")).toBeInTheDocument();
  });

  it("renders nothing for legacy plans without a food block", () => {
    const { container } = render(<FoodRecommendationsCard food={undefined} destination="Jaipur" />);
    expect(container).toBeEmptyDOMElement();
  });

  it("labels fixture data as sample data", () => {
    const sample = { ...base, picks: [{ ...pick("f", "Fixture Cafe"), source: "Geoapify Places (Fixture)" }] };
    render(<FoodRecommendationsCard food={sample} destination="Jaipur" />);
    expect(screen.getByText(/sample data/)).toBeInTheDocument();
  });
});
