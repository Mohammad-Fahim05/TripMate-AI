export type Provenance = "LIVE" | "ESTIMATE" | "DEMO" | "VERIFIED" | "OSM_ESTIMATE";
export type ProvenanceKind = "LIVE_API" | "CACHED_API" | "COMPUTED" | "UNAVAILABLE";

export interface AttractionSummary {
  record_id: string;
  city_id: string;
  name: string;
  category: string;
  neighborhood: string;
  entry_fee_inr: string;
  foreign_fee_inr?: string | null;
  closed_days: string[];
  provenance: Provenance;
}

export type DietaryTag = "vegetarian" | "vegan" | "halal" | "kosher" | "gluten_free";

export type FoodStatus = "complete" | "partial" | "no_matches" | "unavailable";

export interface RestaurantPick {
  record_id: string;
  name: string;
  cuisine: string;
  address: string;
  latitude: number;
  longitude: number;
  opening_hours_text: string;
  dietary_matches: DietaryTag[];
  note: string;
  source: string;
  retrieved_at: string;
  provenance_kind: ProvenanceKind;
}

export interface FoodRecommendations {
  status: FoodStatus;
  dietary_preferences: DietaryTag[];
  picks: RestaurantPick[];
  target_count: number;
  candidates_considered: number;
  notices: string[];
}

export interface SessionInfoResponse {
  session_id: string;
  thread_id: string;
  csrf_token: string;
  expires_at: string;
  created_at: string;
}

export interface TripPlanCreateRequest {
  prompt?: string;
  origin?: string;
  origin_city: string;
  destination?: string;
  destination_city: string;
  start_date: string;
  end_date: string;
  passengers?: number;
  travelers?: number;
  num_travelers: number;
  budget_inr?: string | number;
  total_budget_inr: string | number;
  preferences?: string[] | string;
  stay_tier: "budget" | "midrange" | "comfort";
  hotel_tier?: string;
  transport_preference: "any" | "flight";
  allowed_modes?: "flight"[];
  pace: "relaxed" | "balanced" | "packed";
  continue_anyway: boolean;
  allow_over_budget?: boolean;
  notes: string;
  dietary_preferences?: DietaryTag[];
}

interface CostLineItem {
  key: string;
  label: string;
  amount?: string | null;
  amount_inr?: string;
  provenance_kind: ProvenanceKind;
  calculation_note: string;
  source?: string | null;
  retrieved_at?: string | null;
  tax_status?: "included" | "excluded" | "unknown";
}

interface BudgetBreakdown {
  transport_inr: string;
  hotel_inr: string;
  food_inr: string;
  local_transit_inr: string;
  contingency_inr: string;
  subtotal_inr: string;
  estimated_minimum_total_inr: string;
  line_items?: CostLineItem[];
}

export interface BudgetSummary {
  currency: "INR";
  breakdown: BudgetBreakdown;
  requested_budget_inr: string;
  estimated_minimum_total_inr: string;
  min_estimate_inr?: string;
  max_estimate_inr?: string;
  difference_inr: string;
  per_person_estimated_inr: string;
  rooms_required: number;
  nights: number;
  days: number;
  num_travelers: number;
  feasibility_status: "feasible" | "tight" | "insufficient";
  is_feasible: boolean;
  requires_continue_anyway: boolean;
  continue_anyway_acknowledged: boolean;
  can_proceed: boolean;
  warning_message: string | null;
  transport_mode_assumed: string;
  assumptions_version: string;
  provenance: Provenance;
}

export interface TripPlanCreateResponse {
  job_id: string;
  session_id: string;
  status: string;
  preliminary_budget: BudgetSummary;
}

interface AgentEventItem {
  id: string;
  agent_name: string;
  step_status: string;
  attempt: number;
  duration_ms: number;
  guardrail_violations: string[];
  metadata: Record<string, unknown>;
  created_at: string;
}

interface GuardrailAuditEntry {
  agent_name: string;
  step_status: string;
  attempt: number;
  violations: string[];
  created_at: string;
}

export interface PlanningJobResponse {
  id: string;
  session_id: string;
  status: string;
  progress_percent: number;
  current_step: string | null;
  plan_id: string | null;
  progress_metadata: Record<string, unknown>;
  revision_count: number;
  total_duration_ms: number;
  guardrail_audit: GuardrailAuditEntry[];
  error_message: string | null;
  events: AgentEventItem[];
  created_at: string;
  updated_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface TransportOption {
  record_id: string;
  mode: "flight";
  label: string;
  origin_city_id: string;
  destination_city_id: string;
  duration_minutes: number;
  one_way_group_fare_inr: string;
  round_trip_group_fare_inr: string;
  min_round_trip_inr?: string | null;
  max_round_trip_inr?: string | null;
  currency: "INR";
  schedule_provenance: Provenance;
  fare_provenance: Provenance;
  provenance_kind?: ProvenanceKind;
  distance_source?: "geoapify" | "osrm" | "haversine_straight_line";
  distance_is_approximate?: boolean;
  calculation_note?: string;
  source_note: string;
  rationale?: string;
  airline?: string;
  flight_number?: string;
  departure_time?: string;
  arrival_time?: string;
  stops?: number | null;
  booking_link?: string;
  source?: string;
  retrieved_at?: string;
}

interface ValidatedTransportPlan {
  option: TransportOption;
  rationale: string;
}

interface RankedTransportOption {
  rank: number;
  option: TransportOption;
  score: string;
  comparison_reason: string;
}

export interface ValidatedHotelPlan {
  record_id: string;
  city_id: string;
  name: string;
  category: "hotel" | "guest_house" | "hostel";
  tier: "budget" | "midrange" | "comfort";
  neighborhood: string;
  nightly_rate_inr: string;
  min_nightly_rate_inr?: string | null;
  max_nightly_rate_inr?: string | null;
  nightly_range_inr?: string[];
  season_label?: string;
  season_multiplier?: string;
  rooms_required: number;
  nights: number;
  total_hotel_inr: string;
  currency: "INR";
  latitude: number;
  longitude: number;
  provenance: Provenance;
  provenance_kind?: ProvenanceKind;
  distance_source?: "geoapify" | "osrm" | "haversine_straight_line";
  distance_is_approximate?: boolean;
  calculation_note?: string;
  source_note: string;
  rationale: string;
  rating?: number | null;
  tax_status?: "included" | "excluded" | "unknown";
  booking_link?: string;
  retrieved_at?: string;
}

interface HotelOptionSummary {
  record_id: string;
  name: string;
  category: "hotel" | "guest_house" | "hostel";
  tier: "budget" | "midrange" | "comfort";
  neighborhood: string;
  nightly_rate_inr: string;
  min_nightly_rate_inr: string;
  max_nightly_rate_inr: string;
  nightly_range_inr?: string[];
  season_label?: string;
  season_multiplier?: string;
  total_hotel_inr: string;
  provenance: Provenance;
  provenance_kind?: ProvenanceKind;
  distance_source?: "geoapify" | "osrm" | "haversine_straight_line";
  distance_is_approximate?: boolean;
  calculation_note?: string;
  rationale: string;
  rating?: number | null;
  tax_status?: "included" | "excluded" | "unknown";
  booking_link?: string;
  retrieved_at?: string;
  is_selected: boolean;
  is_cheaper_alternative: boolean;
}

interface ValidatedActivitySlot {
  attraction_record_id: string;
  name: string;
  category: string;
  neighborhood: string;
  day_number: number;
  trip_date: string;
  start_hour: number;
  end_hour: number;
  entry_fee_per_person_inr: string;
  foreign_fee_inr?: string | null;
  group_entry_fee_inr: string;
  latitude: number;
  longitude: number;
  provenance: Provenance;
  provenance_kind?: ProvenanceKind;
  distance_source?: "geoapify" | "osrm" | "haversine_straight_line";
  distance_is_approximate?: boolean;
  calculation_note?: string;
  opening_hours_text?: string;
  activity_note: string;
  narrative?: string;
  contextual_tip?: string;
}

export interface ValidatedItineraryDay {
  day_number: number;
  trip_date: string;
  weekday: string;
  day_strategy_note?: string;
  temp_max_c?: number | null;
  temp_min_c?: number | null;
  precip_prob?: number | null;
  weather_condition?: string;
  holiday_name?: string | null;
  slots: ValidatedActivitySlot[];
}

export interface ValidatedItineraryPlan {
  days: ValidatedItineraryDay[];
  total_entry_fees_inr: string;
  warnings: string[];
}

export interface FinalTripPlanPayload {
  origin_city_id: string;
  origin_city_name: string;
  destination_city_id: string;
  destination_city_name: string;
  start_date: string;
  end_date: string;
  num_travelers: number;
  transport: ValidatedTransportPlan;
  ranked_transport_options?: RankedTransportOption[];
  hotel: ValidatedHotelPlan;
  hotel_options?: HotelOptionSummary[];
  itinerary: ValidatedItineraryPlan;
  budget_summary: BudgetSummary;
  narrative: string;
  highlights: string[];
  travel_tips: string[];
  warnings: string[];
  data_notices?: string[];
  weather_available?: boolean;
  provenance_summary: Record<string, Provenance>;
  /** Absent on plans saved before the Food Agent existed. */
  food?: FoodRecommendations | null;
}

interface BudgetLever {
  lever_id: string;
  kind: "switch_transport" | "downgrade_hotel_tier" | "shorten_trip";
  title: string;
  description: string;
  target_record_id: string | null;
  target_tier: "budget" | "midrange" | "comfort" | null;
  target_nights: number | null;
  new_total_inr: string;
  new_min_estimate_inr: string;
  new_max_estimate_inr: string;
  savings_inr: string;
  fits_budget: boolean;
}

export interface TripPlanDetailResponse {
  id: string;
  session_id: string;
  job_id: string | null;
  created_at: string;
  plan: FinalTripPlanPayload;
  events: AgentEventItem[];
  budget_levers?: BudgetLever[];
}

export interface TripPlanSummaryItem {
  id: string;
  session_id: string;
  job_id: string | null;
  origin_city_id: string;
  origin_city_name: string;
  destination_city_id: string;
  destination_city_name: string;
  start_date: string;
  end_date: string;
  num_travelers: number;
  requested_budget_inr: string;
  estimated_minimum_total_inr: string;
  feasibility_status: "feasible" | "tight" | "insufficient";
  provenance: Provenance;
  created_at: string;
}

export interface DayActivityEditItem {
  attraction_record_id: string;
  start_hour: number;
  end_hour: number;
  activity_note: string;
}

export interface UserPublic {
  id: string;
  email: string;
  full_name: string;
  created_at: string;
}

export interface SignupPayload {
  full_name: string;
  email: string;
  password: string;
}

export interface LoginPayload {
  email: string;
  password: string;
}
