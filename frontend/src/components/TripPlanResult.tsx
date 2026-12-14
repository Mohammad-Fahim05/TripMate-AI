import {
  Calendar,
  ChevronDown,
  ChevronUp,
  Clock,
  CloudRain,
  Info,
  MapPin,
  Pencil,
  RefreshCw,
  Sparkles,
  Sun,
  Trash2,
} from "lucide-react";
import { useMemo, useState } from "react";
import {
  useApplyBudgetLever,
  useCityAttractions,
  useRegenerateDay,
  useSwitchHotel,
  useSwitchTransport,
  useUpdateDayActivities,
} from "../hooks/useTripPlanner";
import type {
  DayActivityEditItem,
  Provenance,
  ProvenanceKind,
  TransportOption,
  TripPlanDetailResponse,
  ValidatedItineraryDay,
} from "../types/trip";
import { buildHotelBookingUrl, buildTransportBookingUrl } from "../utils/bookingLinks";
import { downloadTripIcs } from "../utils/calendarExport";
import { formatActivityEntryFee, formatInr } from "../utils/currency";
import { BudgetBreakdownChart } from "./BudgetBreakdownChart";
import { FoodRecommendationsCard } from "./FoodRecommendationsCard";
import { ProvenanceBadge, ProvenanceKindBadge } from "./ProvenanceBadge";
import { TripMap } from "./TripMap";

function formatDurationHm(minutes: number): string {
  const hrs = Math.floor(minutes / 60);
  const mins = minutes % 60;
  if (hrs === 0) {
    return `~${mins}m`;
  }
  return mins === 0 ? `~${hrs}h 0m` : `~${hrs}h ${mins}m`;
}

function resolveTransportBadge(option: TransportOption): { label: Provenance; detail: string } {
  const label: Provenance =
    option.schedule_provenance === "LIVE"
      ? "LIVE"
      : option.schedule_provenance === "DEMO" || option.fare_provenance === "DEMO"
        ? "DEMO"
        : "ESTIMATE";
  return {
    label,
    detail: `Schedule: ${option.schedule_provenance} · Fare: ${option.fare_provenance}`,
  };
}

function formatUserWarning(warning: string): string {
  if (/fell back to deterministic(?: conflict-free)? scheduling/i.test(warning)) {
    return "We built a simplified schedule tailored to your route and hours.";
  }
  return warning;
}

function formatHourSlot(startHour: number, endHour: number): string {
  const startStr = `${String(startHour).padStart(2, "0")}:00`;
  const endStr = `${String(endHour).padStart(2, "0")}:00`;
  return `${startStr}–${endStr}`;
}

function formatTaxStatusLabel(status?: "included" | "excluded" | "unknown"): string {
  if (status === "included") {
    return "Taxes included";
  }
  if (status === "excluded") {
    return "Before taxes & fees";
  }
  return "Tax status unverified";
}

function formatFlightFareDisplay(amount: string, provenanceKind?: ProvenanceKind): string {
  if (provenanceKind === "UNAVAILABLE" || Number(amount) <= 0) {
    return "Not Available";
  }
  return formatInr(amount);
}

function resolveTransportProvenanceKind(option: TransportOption): ProvenanceKind {
  if (option.provenance_kind) {
    return option.provenance_kind;
  }
  return option.schedule_provenance === "LIVE" ? "LIVE_API" : "COMPUTED";
}

export function TripPlanResult({ detail }: { detail: TripPlanDetailResponse }) {
  const { plan } = detail;
  const { budget_summary: budget, transport, hotel, itinerary } = plan;
  const rankedOptions = useMemo(
    () => plan.ranked_transport_options ?? [],
    [plan.ranked_transport_options]
  );
  const hotelOptions = useMemo(() => plan.hotel_options ?? [], [plan.hotel_options]);
  const budgetLevers = detail.budget_levers ?? [];

  const attractionsQuery = useCityAttractions(plan.destination_city_id);
  const updateActivities = useUpdateDayActivities();
  const regenerateDay = useRegenerateDay();
  const switchTransport = useSwitchTransport();
  const switchHotel = useSwitchHotel();
  const applyLever = useApplyBudgetLever();

  const [selectedDayTab, setSelectedDayTab] = useState<number | "all">("all");
  const [transportDetailsOpen, setTransportDetailsOpen] = useState(false);
  const [hotelDetailsOpen, setHotelDetailsOpen] = useState(false);
  const [collapsedActivityIds, setCollapsedActivityIds] = useState<Record<string, boolean>>({});
  const [expandedStayDays, setExpandedStayDays] = useState<Record<number, boolean>>({});
  const [editingDay, setEditingDay] = useState<number | null>(null);
  const [draftSlots, setDraftSlots] = useState<DayActivityEditItem[]>([]);
  const [actionError, setActionError] = useState<string | null>(null);

  const sortedTransportOptions = rankedOptions;
  const sortedHotelOptions = hotelOptions;

  const nightlyStayGroupInr =
    (Number(hotel.nightly_rate_inr) || 0) * Math.max(1, hotel.rooms_required);
  const visibleDays =
    selectedDayTab === "all"
      ? itinerary.days
      : itinerary.days.filter((day) => day.day_number === selectedDayTab);

  function computeDaySubtotalInr(day: ValidatedItineraryDay): number {
    const slotSum = day.slots.reduce(
      (acc, slot) => acc + (Number(slot.group_entry_fee_inr) || 0),
      0
    );
    const stayContribution = day.day_number <= hotel.nights ? nightlyStayGroupInr : 0;
    return slotSum + stayContribution;
  }

  function toggleActivityDetails(key: string) {
    setCollapsedActivityIds((prev) => ({ ...prev, [key]: !prev[key] }));
  }

  function toggleStayDetails(dayNum: number) {
    setExpandedStayDays((prev) => ({ ...prev, [dayNum]: !prev[dayNum] }));
  }

  function startEditingDay(day: ValidatedItineraryDay) {
    setActionError(null);
    setEditingDay(day.day_number);
    setDraftSlots(
      day.slots.map((s) => ({
        attraction_record_id: s.attraction_record_id,
        start_hour: s.start_hour,
        end_hour: s.end_hour,
        activity_note: s.activity_note,
      }))
    );
  }

  function handleSaveDay(dayNumber: number) {
    setActionError(null);
    updateActivities.mutate(
      { planId: detail.id, dayNumber, activities: draftSlots },
      {
        onSuccess: () => setEditingDay(null),
        onError: (err) => setActionError(err.message),
      }
    );
  }

  function handleRemoveSlot(day: ValidatedItineraryDay, attractionId: string) {
    setActionError(null);
    const remaining: DayActivityEditItem[] = day.slots
      .filter((s) => s.attraction_record_id !== attractionId)
      .map((s) => ({
        attraction_record_id: s.attraction_record_id,
        start_hour: s.start_hour,
        end_hour: s.end_hour,
        activity_note: s.activity_note,
      }));
    updateActivities.mutate(
      { planId: detail.id, dayNumber: day.day_number, activities: remaining },
      { onError: (err) => setActionError(err.message) }
    );
  }

  function handleRegenerateDay(dayNumber: number) {
    setActionError(null);
    regenerateDay.mutate(
      { planId: detail.id, dayNumber },
      {
        onSuccess: () => setEditingDay(null),
        onError: (err) => setActionError(err.message),
      }
    );
  }

  function handleSwitchTransport(recordId: string) {
    setActionError(null);
    switchTransport.mutate(
      { planId: detail.id, recordId },
      {
        onError: (err) => setActionError(err.message),
      }
    );
  }

  function handleSwitchHotel(recordId: string) {
    setActionError(null);
    switchHotel.mutate(
      { planId: detail.id, recordId },
      {
        onError: (err) => setActionError(err.message),
      }
    );
  }

  function handleApplyBudgetLever(leverId: string) {
    setActionError(null);
    applyLever.mutate(
      { planId: detail.id, leverId },
      {
        onError: (err) => setActionError(err.message),
      }
    );
  }

  const selectedTransportBadge = resolveTransportBadge(transport.option);
  const weatherAvailable =
    plan.weather_available ??
    itinerary.days.some(
      (d) =>
        d.temp_max_c !== null &&
        d.temp_max_c !== undefined &&
        d.temp_min_c !== null &&
        d.temp_min_c !== undefined
    );

  const fallbackNotices = useMemo(() => {
    const items: string[] = [...(plan.data_notices ?? [])];
    const hasHoursUnverified = itinerary.days.some((d) =>
      d.slots.some((s) => s.opening_hours_text === "hours unverified")
    );
    if (
      hasHoursUnverified &&
      !items.some((n) => n.toLowerCase().includes("opening hours"))
    ) {
      items.push("Opening hours for some attractions are unverified; confirm gate timings locally.");
    }
    if (
      !weatherAvailable &&
      !items.some((n) => n.toLowerCase().includes("weather forecast unavailable"))
    ) {
      items.push("Weather forecast unavailable — itinerary not weather-adjusted.");
    }
    return items;
  }, [plan.data_notices, itinerary.days, weatherAvailable]);

  const visibleWarnings = useMemo(() => {
    const noticeSet = new Set(fallbackNotices.map((n) => n.trim().toLowerCase()));
    return plan.warnings.filter((w) => !noticeSet.has(w.trim().toLowerCase()));
  }, [plan.warnings, fallbackNotices]);

  return (
    <section aria-label="Generated Trip Plan" className="space-y-6">
      <div className="print-break-inside-avoid rounded-2xl border border-slate-100 bg-white p-5 shadow-traveland-card sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="min-w-0">
            <h2 className="text-xl font-bold text-[#38424D] sm:text-2xl">
              {plan.origin_city_name} → {plan.destination_city_name}
            </h2>
            <p className="mt-0.5 text-xs text-[#747E88]">
              {plan.start_date} to {plan.end_date} · {plan.num_travelers}{" "}
              {plan.num_travelers === 1 ? "traveler" : "travelers"}
            </p>
          </div>
          <ProvenanceBadge label={budget.provenance} />
        </div>

        <p className="mt-4 text-sm leading-relaxed text-[#38424D]">{plan.narrative}</p>

        <div
          role="note"
          className="mt-4 rounded-xl border border-[#EEC41E]/70 bg-[#EEC41E]/15 px-3.5 py-2.5 text-xs font-medium text-[#38424D]"
        >
          Estimates only — verify fares, schedules, and entry fees before booking.
        </div>

        {fallbackNotices.length > 0 ? (
          <div
            role="status"
            aria-label="Data source notice"
            className="mt-3 flex items-start gap-2 rounded-xl border border-slate-200 bg-[#F9FAFB] px-3.5 py-2.5 text-xs text-[#38424D]"
          >
            <Info className="mt-0.5 h-4 w-4 shrink-0 text-[#747E88]" aria-hidden="true" />
            <div className="space-y-0.5">
              {fallbackNotices.map((notice, idx) => (
                <p key={idx}>{notice}</p>
              ))}
            </div>
          </div>
        ) : null}

        {visibleWarnings.length > 0 ? (
          <div className="mt-4 space-y-1 rounded-xl border border-[#EEC41E] bg-[#EEC41E]/10 p-3 text-xs text-[#38424D]">
            {visibleWarnings.map((w, idx) => (
              <p key={idx}>{formatUserWarning(w)}</p>
            ))}
          </div>
        ) : null}

        {actionError ? (
          <div
            role="alert"
            className="mt-4 rounded-xl border border-rose-300 bg-rose-50 p-3 text-xs text-rose-800"
          >
            {actionError}
          </div>
        ) : null}
      </div>

      <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
        <div className="print-break-inside-avoid min-w-0 rounded-2xl border border-slate-100 bg-white p-5 shadow-traveland-card sm:p-6">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-base font-bold text-[#38424D]">Flight Selection</h3>
            <div className="flex flex-wrap items-center gap-1.5">
              <ProvenanceKindBadge
                kind={resolveTransportProvenanceKind(transport.option)}
                calculationNote={transport.option.calculation_note}
              />
              <ProvenanceBadge
                label={selectedTransportBadge.label}
                detail={selectedTransportBadge.detail}
              />
            </div>
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <p className="text-sm font-semibold text-[#8A6D05]">
              {transport.option.airline
                ? `${transport.option.airline}${transport.option.flight_number ? ` ${transport.option.flight_number}` : ""}`
                : transport.option.label}
            </p>
            {transport.option.stops !== null && transport.option.stops !== undefined ? (
              <span className="rounded-full bg-[#F9FAFB] px-2 py-0.5 text-[10px] font-semibold text-[#38424D] border border-slate-200">
                {transport.option.stops === 0
                  ? "Direct"
                  : `${transport.option.stops} ${transport.option.stops === 1 ? "stop" : "stops"}`}
              </span>
            ) : null}
            {transport.option.distance_is_approximate ||
            transport.option.distance_source === "haversine_straight_line" ? (
              <span className="rounded-full border border-slate-200 bg-[#F9FAFB] px-2 py-0.5 text-[10px] font-medium text-[#747E88]">
                Straight-line distance (approximate)
              </span>
            ) : null}
          </div>
          {transport.option.departure_time && transport.option.arrival_time ? (
            <p className="mt-0.5 font-mono text-[11px] text-[#747E88]">
              {transport.option.departure_time} → {transport.option.arrival_time}
            </p>
          ) : null}
          <p className="mt-1 text-xs text-[#747E88]">{transport.rationale}</p>
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
            <p className="font-mono text-sm font-bold text-[#38424D]">
              {formatFlightFareDisplay(
                transport.option.round_trip_group_fare_inr,
                resolveTransportProvenanceKind(transport.option)
              )}{" "}
              <span className="text-xs font-normal text-[#747E88]">
                ({formatDurationHm(transport.option.duration_minutes)})
              </span>
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                aria-expanded={transportDetailsOpen}
                onClick={() => setTransportDetailsOpen((prev) => !prev)}
                className="no-print inline-flex items-center gap-1 rounded-full border border-[#DBDBDB] bg-white px-2.5 py-1 text-[11px] font-semibold text-[#38424D] transition hover:border-[#EEC41E] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
              >
                {transportDetailsOpen ? (
                  <>
                    Hide details <ChevronUp className="h-3 w-3" />
                  </>
                ) : (
                  <>
                    Details <ChevronDown className="h-3 w-3" />
                  </>
                )}
              </button>
              <a
                href={
                  transport.option.booking_link ||
                  buildTransportBookingUrl({
                    mode: transport.option.mode,
                    originCity: plan.origin_city_name,
                    destinationCity: plan.destination_city_name,
                    startDate: plan.start_date,
                  })
                }
                target="_blank"
                rel="noopener noreferrer"
                className="no-print inline-flex items-center rounded-full border border-[#38424D]/25 bg-[#F9FAFB] px-3 py-1 text-[11px] font-semibold text-[#38424D] transition hover:border-[#EEC41E] hover:bg-[#EEC41E]/20 focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
              >
                {transport.option.source ? "SerpApi source →" : "Check live price →"}
              </a>
            </div>
          </div>

          {transportDetailsOpen ? (
            <div className="mt-3 rounded-xl border border-slate-100 bg-[#F9FAFB] px-3.5 py-2.5 text-xs text-[#38424D]">
              {transport.option.calculation_note ? (
                <p className="font-medium">{transport.option.calculation_note}</p>
              ) : null}
              <p className="mt-1 text-[11px] text-[#747E88]">{transport.option.source_note}</p>
            </div>
          ) : null}

          {sortedTransportOptions.length > 0 ? (
            <div className="mt-4 overflow-x-auto rounded-xl border border-slate-100">
              <table className="w-full text-left text-xs">
                <thead className="bg-[#F9FAFB] text-[11px] font-semibold text-[#38424D] uppercase">
                  <tr>
                    <th className="px-3 py-2">Mode</th>
                    <th className="px-3 py-2">Duration</th>
                    <th className="px-3 py-2">Round-Trip</th>
                    <th className="px-3 py-2">Source</th>
                    <th className="no-print px-3 py-2 text-right">Select</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {sortedTransportOptions.map((item, idx) => {
                    const isSelected = item.option.record_id === transport.option.record_id;
                    const rowBadge = resolveTransportBadge(item.option);
                    return (
                      <tr
                        key={item.option.record_id}
                        className={isSelected ? "bg-[#EEC41E]/10" : "bg-white"}
                      >
                        <td className="px-3 py-2 align-top">
                          <span className="font-semibold text-[#38424D] uppercase">
                            #{idx + 1} {item.option.mode}
                          </span>
                          <p className="text-[11px] text-[#747E88]">{item.option.label}</p>
                          {item.option.distance_is_approximate ||
                          item.option.distance_source === "haversine_straight_line" ? (
                            <span className="mt-0.5 inline-block rounded border border-slate-200 bg-[#F9FAFB] px-1.5 py-0.5 text-[10px] font-medium text-[#747E88]">
                              Straight-line distance (approximate)
                            </span>
                          ) : null}
                          <p className="mt-0.5 text-[10px] text-[#747E88]">
                            {item.comparison_reason}
                          </p>
                        </td>
                        <td className="px-3 py-2 align-top whitespace-nowrap font-mono text-[#38424D]">
                          {formatDurationHm(item.option.duration_minutes)}
                        </td>
                        <td className="px-3 py-2 align-top whitespace-nowrap font-mono font-semibold text-[#38424D]">
                          <div>
                            {formatFlightFareDisplay(
                              item.option.round_trip_group_fare_inr,
                              resolveTransportProvenanceKind(item.option)
                            )}
                          </div>
                          <div className="mt-1 font-sans">
                            <ProvenanceKindBadge
                              kind={resolveTransportProvenanceKind(item.option)}
                              calculationNote={item.option.calculation_note}
                            />
                          </div>
                          <a
                            href={
                              item.option.booking_link ||
                              buildTransportBookingUrl({
                                mode: item.option.mode,
                                originCity: plan.origin_city_name,
                                destinationCity: plan.destination_city_name,
                                startDate: plan.start_date,
                              })
                            }
                            target="_blank"
                            rel="noopener noreferrer"
                            className="no-print mt-1 inline-block font-sans text-[10px] font-semibold text-[#8A6D05] underline decoration-[#EEC41E] underline-offset-2 hover:text-[#38424D]"
                          >
                            {item.option.source ? "SerpApi source →" : "Check live price →"}
                          </a>
                        </td>
                        <td className="px-3 py-2 align-top">
                          <ProvenanceBadge label={rowBadge.label} detail={rowBadge.detail} />
                        </td>
                        <td className="no-print px-3 py-2 align-top text-right">
                          <button
                            type="button"
                            disabled={isSelected || switchTransport.isPending}
                            onClick={() => handleSwitchTransport(item.option.record_id)}
                            aria-label={`Select transport ${item.option.mode} ${item.option.record_id}`}
                            className={`rounded-full px-3 py-1 text-[11px] font-bold transition focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none ${
                              isSelected
                                ? "bg-[#38424D] text-white"
                                : "border border-[#EEC41E] bg-white text-[#38424D] hover:bg-[#EEC41E]"
                            } disabled:opacity-60`}
                          >
                            {isSelected ? "Selected" : "Switch"}
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : null}
        </div>

        <div className="print-break-inside-avoid min-w-0 rounded-2xl border border-slate-100 bg-white p-5 shadow-traveland-card sm:p-6">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-base font-bold text-[#38424D]">Hotel Selection</h3>
            <div className="flex flex-wrap items-center gap-1.5">
              {hotel.season_label ? (
                <span className="rounded-full bg-[#EEC41E]/20 px-2.5 py-0.5 text-[11px] font-semibold text-[#8A6D05]">
                  {hotel.season_label}
                </span>
              ) : null}
              <ProvenanceKindBadge
                kind={hotel.provenance_kind ?? "COMPUTED"}
                calculationNote={hotel.calculation_note}
              />
              <ProvenanceBadge label={hotel.provenance} />
            </div>
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <p className="text-sm font-semibold text-[#8A6D05]">
              {hotel.name} ({hotel.neighborhood}) ·{" "}
              <span className="capitalize">{hotel.tier}</span>
            </p>
            {hotel.rating !== null && hotel.rating !== undefined ? (
              <span className="rounded-full bg-[#EEC41E]/25 px-2 py-0.5 text-[10px] font-bold text-[#8A6D05]">
                ★ {hotel.rating.toFixed(1)}
              </span>
            ) : null}
            <span className="rounded-full border border-slate-200 bg-[#F9FAFB] px-2 py-0.5 text-[10px] font-medium text-[#747E88]">
              {formatTaxStatusLabel(hotel.tax_status)}
            </span>
          </div>
          <p className="mt-1 text-xs text-[#747E88]">{hotel.rationale}</p>
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
            <p className="font-mono text-sm font-bold text-[#38424D]">
              {Number(hotel.total_hotel_inr) > 0 && hotel.provenance_kind !== "UNAVAILABLE" ? (
                <>
                  {formatInr(hotel.total_hotel_inr)}{" "}
                  <span className="text-xs font-normal text-[#747E88]">
                    ({hotel.rooms_required} {hotel.rooms_required === 1 ? "room" : "rooms"} ×{" "}
                    {hotel.nights} {hotel.nights === 1 ? "night" : "nights"} ·{" "}
                    {formatInr(hotel.nightly_rate_inr)}/night)
                  </span>
                </>
              ) : (
                "Not Available"
              )}
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                aria-expanded={hotelDetailsOpen}
                onClick={() => setHotelDetailsOpen((prev) => !prev)}
                className="no-print inline-flex items-center gap-1 rounded-full border border-[#DBDBDB] bg-white px-2.5 py-1 text-[11px] font-semibold text-[#38424D] transition hover:border-[#EEC41E] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
              >
                {hotelDetailsOpen ? (
                  <>
                    Hide details <ChevronUp className="h-3 w-3" />
                  </>
                ) : (
                  <>
                    Details <ChevronDown className="h-3 w-3" />
                  </>
                )}
              </button>
              <a
                href={
                  hotel.booking_link ||
                  buildHotelBookingUrl({
                    hotelName: hotel.name,
                    city: plan.destination_city_name,
                    startDate: plan.start_date,
                    endDate: plan.end_date,
                    travelers: plan.num_travelers,
                  })
                }
                target="_blank"
                rel="noopener noreferrer"
                className="no-print inline-flex items-center rounded-full border border-[#38424D]/25 bg-[#F9FAFB] px-3 py-1 text-[11px] font-semibold text-[#38424D] transition hover:border-[#EEC41E] hover:bg-[#EEC41E]/20 focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
              >
                {hotel.booking_link ? "Booking source →" : "Check live price →"}
              </a>
            </div>
          </div>

          {hotelDetailsOpen ? (
            <div className="mt-3 rounded-xl border border-slate-100 bg-[#F9FAFB] px-3.5 py-2.5 text-xs text-[#38424D]">
              {hotel.calculation_note ? (
                <p className="font-medium">{hotel.calculation_note}</p>
              ) : null}
              <p className="mt-1 text-[11px] text-[#747E88]">{hotel.source_note}</p>
            </div>
          ) : null}

          {sortedHotelOptions.length > 0 ? (
            <div className="mt-4 overflow-x-auto rounded-xl border border-slate-100">
              <table className="w-full text-left text-xs">
                <thead className="bg-[#F9FAFB] text-[11px] font-semibold text-[#38424D] uppercase">
                  <tr>
                    <th className="px-3 py-2">Property</th>
                    <th className="px-3 py-2">Nightly</th>
                    <th className="px-3 py-2">Stay Total</th>
                    <th className="no-print px-3 py-2 text-right">Select</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {sortedHotelOptions.map((opt) => {
                    const isSelected = opt.is_selected || opt.record_id === hotel.record_id;
                    return (
                      <tr
                        key={opt.record_id}
                        className={isSelected ? "bg-[#EEC41E]/10" : "bg-white"}
                      >
                        <td className="px-3 py-2 align-top">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-semibold text-[#38424D]">{opt.name}</span>
                            {opt.rating !== null && opt.rating !== undefined ? (
                              <span className="rounded-full bg-[#EEC41E]/20 px-1.5 py-0.5 text-[10px] font-bold text-[#8A6D05]">
                                ★ {opt.rating.toFixed(1)}
                              </span>
                            ) : null}
                            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-[#38424D] capitalize">
                              {opt.tier}
                            </span>
                            {opt.is_cheaper_alternative ? (
                              <span className="rounded-full bg-[#EEC41E]/25 px-2 py-0.5 text-[10px] font-semibold text-[#8A6D05]">
                                Cheaper alternative
                              </span>
                            ) : null}
                          </div>
                          <p className="text-[11px] text-[#747E88]">{opt.neighborhood}</p>
                        </td>
                        <td className="px-3 py-2 align-top whitespace-nowrap font-mono text-[#38424D]">
                          <div>
                            {Number(opt.nightly_rate_inr) > 0 && opt.provenance_kind !== "UNAVAILABLE"
                              ? `${formatInr(opt.nightly_rate_inr)}/night`
                              : "Not Available"}
                          </div>
                          <p className="mt-0.5 font-sans text-[10px] text-[#747E88]">
                            {formatTaxStatusLabel(opt.tax_status)}
                          </p>
                          <div className="mt-1 flex flex-wrap items-center gap-1 font-sans">
                            <ProvenanceBadge label={opt.provenance} />
                            <ProvenanceKindBadge
                              kind={opt.provenance_kind ?? "COMPUTED"}
                              calculationNote={opt.calculation_note}
                            />
                          </div>
                        </td>
                        <td className="px-3 py-2 align-top whitespace-nowrap font-mono font-semibold text-[#38424D]">
                          <div>
                            {Number(opt.total_hotel_inr) > 0 && opt.provenance_kind !== "UNAVAILABLE"
                              ? formatInr(opt.total_hotel_inr)
                              : "Not Available"}
                          </div>
                          <a
                            href={
                              opt.booking_link ||
                              buildHotelBookingUrl({
                                hotelName: opt.name,
                                city: plan.destination_city_name,
                                startDate: plan.start_date,
                                endDate: plan.end_date,
                                travelers: plan.num_travelers,
                              })
                            }
                            target="_blank"
                            rel="noopener noreferrer"
                            className="no-print mt-1 inline-block font-sans text-[10px] font-semibold text-[#8A6D05] underline decoration-[#EEC41E] underline-offset-2 hover:text-[#38424D]"
                          >
                            {opt.booking_link ? "Booking source →" : "Check live price →"}
                          </a>
                        </td>
                        <td className="no-print px-3 py-2 align-top text-right">
                          <button
                            type="button"
                            disabled={isSelected || switchHotel.isPending}
                            onClick={() => handleSwitchHotel(opt.record_id)}
                            aria-label={`Select hotel ${opt.name} ${opt.record_id}`}
                            className={`rounded-full px-3 py-1 text-[11px] font-bold transition focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none ${
                              isSelected
                                ? "bg-[#38424D] text-white"
                                : "border border-[#EEC41E] bg-white text-[#38424D] hover:bg-[#EEC41E]"
                            } disabled:opacity-60`}
                          >
                            {isSelected ? "Selected" : "Switch"}
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : null}
        </div>
      </div>

      <BudgetBreakdownChart
        budget={budget}
        entryFeesInr={itinerary.total_entry_fees_inr}
      />

      {!budget.is_feasible && budgetLevers.length > 0 ? (
        <section
          aria-label="Fit My Budget Levers"
          className="no-print rounded-2xl border-2 border-[#EEC41E] bg-[#EEC41E]/10 p-6 shadow-traveland-card"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Sparkles className="h-5 w-5 text-[#8A6D05]" />
              <div>
                <h3 className="text-base font-bold text-[#38424D]">
                  Fit My Budget — Cost-Saving Options
                </h3>
                <p className="text-xs text-[#747E88]">
                  Smart adjustments based on curated rates to bring your trip closer to budget.
                </p>
              </div>
            </div>
          </div>

          <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-3">
            {budgetLevers.map((lever) => (
              <div
                key={lever.lever_id}
                className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-4"
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="rounded-full bg-[#38424D] px-2.5 py-0.5 text-[10px] font-semibold text-white uppercase">
                      Save {formatInr(lever.savings_inr)}
                    </span>
                    {lever.fits_budget ? (
                      <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-[10px] font-semibold text-emerald-700">
                        Fits Budget
                      </span>
                    ) : null}
                  </div>
                  <h4 className="mt-2 text-sm font-bold text-[#38424D]">{lever.title}</h4>
                  <p className="mt-1 text-xs text-[#747E88]">{lever.description}</p>
                </div>

                <div className="mt-4 space-y-2 border-t border-slate-100 pt-3">
                  <p className="font-mono text-xs font-bold text-[#38424D]">
                    New Verified Total: {formatInr(lever.new_total_inr)}
                  </p>
                  <button
                    type="button"
                    disabled={applyLever.isPending}
                    onClick={() => handleApplyBudgetLever(lever.lever_id)}
                    aria-label={`Apply lever ${lever.lever_id}`}
                    className="w-full rounded-full bg-[#EEC41E] px-4 py-1.5 text-xs font-bold text-[#38424D] shadow-traveland-gold transition hover:bg-[#D9B115] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none disabled:opacity-50"
                  >
                    {applyLever.isPending ? "Applying..." : "Apply Savings Lever"}
                  </button>
                </div>
              </div>
            ))}
          </div>
        </section>
      ) : null}

      <TripMap hotel={hotel} itinerary={itinerary} />

      <div className="rounded-2xl border border-slate-100 bg-white p-6 shadow-traveland-card">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-lg font-bold text-[#38424D]">Day-by-Day Itinerary</h3>
            {!weatherAvailable ? (
              <span className="rounded-full border border-slate-200 bg-[#F9FAFB] px-2.5 py-0.5 text-[11px] font-medium text-[#747E88]">
                Not weather-adjusted
              </span>
            ) : null}
          </div>
          <button
            type="button"
            onClick={() => downloadTripIcs(plan)}
            className="no-print inline-flex items-center gap-1.5 rounded-full border border-[#38424D]/25 bg-[#F9FAFB] px-3.5 py-1.5 text-xs font-semibold text-[#38424D] transition hover:border-[#EEC41E] hover:bg-[#EEC41E]/25 focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
          >
            <Calendar className="h-3.5 w-3.5 text-[#8A6D05]" />
            Export Calendar (.ics)
          </button>
        </div>

        {itinerary.days.length > 0 ? (
          <div
            role="tablist"
            aria-label="Itinerary Day Selector"
            className="no-print mt-3 flex flex-wrap gap-2"
          >
            <button
              type="button"
              role="tab"
              aria-selected={selectedDayTab === "all"}
              onClick={() => setSelectedDayTab("all")}
              className={`rounded-full border px-3 py-1 text-xs font-semibold transition focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none ${
                selectedDayTab === "all"
                  ? "border-[#38424D] bg-[#38424D] text-white"
                  : "border-[#DBDBDB] bg-[#F9FAFB] text-[#38424D] hover:border-[#EEC41E]"
              }`}
            >
              All Days ({itinerary.days.length})
            </button>
            {itinerary.days.map((day) => {
              const isTabActive = selectedDayTab === day.day_number;
              const tabItemCount =
                day.slots.length + (day.day_number <= hotel.nights ? 1 : 0);
              const tabSubtotal = computeDaySubtotalInr(day);
              const hasWeather =
                day.temp_max_c !== null &&
                day.temp_max_c !== undefined &&
                day.temp_min_c !== null &&
                day.temp_min_c !== undefined;
              return (
                <button
                  key={`tab-${day.day_number}`}
                  type="button"
                  role="tab"
                  aria-selected={isTabActive}
                  onClick={() => setSelectedDayTab(day.day_number)}
                  className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold transition focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none ${
                    isTabActive
                      ? "border-[#38424D] bg-[#38424D] text-white"
                      : "border-[#DBDBDB] bg-[#F9FAFB] text-[#38424D] hover:border-[#EEC41E]"
                  }`}
                >
                  <span>Day {day.day_number}</span>
                  <span className={isTabActive ? "text-slate-200" : "text-[#747E88]"}>
                    · {tabItemCount} {tabItemCount === 1 ? "item" : "items"} ·{" "}
                    {formatInr(tabSubtotal)}
                  </span>
                  {hasWeather ? (
                    <span className={isTabActive ? "text-[#EEC41E]" : "text-[#8A6D05]"}>
                      · {Math.round(day.temp_max_c!)}°/{Math.round(day.temp_min_c!)}°
                    </span>
                  ) : null}
                </button>
              );
            })}
          </div>
        ) : null}

        <div className="mt-4 space-y-4">
          {visibleDays.map((day) => {
            const isEditing = editingDay === day.day_number;
            const hasStayNight = day.day_number <= hotel.nights;
            const dayItemCount = day.slots.length + (hasStayNight ? 1 : 0);
            const daySubtotal = computeDaySubtotalInr(day);
            const hasTemp =
              day.temp_max_c !== null &&
              day.temp_max_c !== undefined &&
              day.temp_min_c !== null &&
              day.temp_min_c !== undefined;
            const isRainyDay =
              day.precip_prob !== null && day.precip_prob !== undefined && day.precip_prob >= 60;
            const stayOpen = Boolean(expandedStayDays[day.day_number]);

            return (
              <div
                key={day.day_number}
                className="print-break-inside-avoid rounded-xl border border-slate-200 bg-[#F9FAFB] p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <h4 className="text-sm font-bold text-[#38424D]">
                      Day {day.day_number} · {day.trip_date} ({day.weekday})
                    </h4>
                    <span className="rounded-full bg-white px-2.5 py-0.5 text-[11px] font-semibold text-[#38424D] shadow-2xs">
                      {dayItemCount} {dayItemCount === 1 ? "item" : "items"}
                    </span>
                    <span className="rounded-full bg-white px-2.5 py-0.5 font-mono text-[11px] font-semibold text-[#38424D] shadow-2xs">
                      {formatInr(daySubtotal)}
                    </span>
                    {hasTemp ? (
                      <span
                        className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                          isRainyDay
                            ? "bg-sky-50 text-sky-800 border border-sky-200"
                            : "bg-[#EEC41E]/20 text-[#8A6D05]"
                        }`}
                      >
                        {isRainyDay ? (
                          <CloudRain className="h-3 w-3" />
                        ) : (
                          <Sun className="h-3 w-3" />
                        )}
                        {Math.round(day.temp_max_c!)}° / {Math.round(day.temp_min_c!)}°C
                        {day.weather_condition ? ` · ${day.weather_condition}` : ""}
                        {day.precip_prob !== null && day.precip_prob !== undefined
                          ? ` · ${day.precip_prob}% rain`
                          : ""}
                      </span>
                    ) : null}
                    {day.holiday_name ? (
                      <span className="rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-800">
                        {day.holiday_name}
                      </span>
                    ) : null}
                  </div>

                  <div className="no-print flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() =>
                        isEditing ? setEditingDay(null) : startEditingDay(day)
                      }
                      className="inline-flex items-center gap-1 rounded-full border border-[#DBDBDB] bg-white px-3 py-1 text-xs font-semibold text-[#38424D] transition hover:border-[#EEC41E] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
                    >
                      <Pencil className="h-3 w-3" />
                      {isEditing ? "Cancel" : "Edit Day"}
                    </button>
                    <button
                      type="button"
                      aria-label={`Regenerate Day ${day.day_number}`}
                      disabled={regenerateDay.isPending}
                      onClick={() => handleRegenerateDay(day.day_number)}
                      className="inline-flex items-center gap-1 rounded-full bg-[#38424D] px-3 py-1 text-xs font-semibold text-white transition hover:bg-[#EEC41E] hover:text-[#38424D] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none disabled:opacity-50"
                    >
                      <RefreshCw className="h-3 w-3" />
                      Regenerate Day
                    </button>
                  </div>
                </div>

                {day.day_strategy_note ? (
                  <p className="mt-2 rounded-lg border-l-2 border-[#EEC41E] bg-white/90 px-3 py-1.5 text-xs italic text-[#5D6B7A]">
                    {day.day_strategy_note}
                  </p>
                ) : null}

                {isEditing ? (
                  <div className="mt-3 space-y-3 rounded-xl border border-[#EEC41E] bg-white p-3">
                    {draftSlots.map((slot, idx) => (
                      <div
                        key={idx}
                        className="grid grid-cols-1 gap-2 sm:grid-cols-12"
                      >
                        <select
                          aria-label={`Activity ${idx + 1} Attraction`}
                          value={slot.attraction_record_id}
                          onChange={(e) => {
                            const val = e.target.value;
                            setDraftSlots((prev) =>
                              prev.map((s, i) =>
                                i === idx ? { ...s, attraction_record_id: val } : s
                              )
                            );
                          }}
                          className="rounded-full border border-[#DBDBDB] px-3 py-1.5 text-xs text-[#38424D] sm:col-span-5"
                        >
                          {(attractionsQuery.data ?? []).map((attr) => (
                            <option key={attr.record_id} value={attr.record_id}>
                              {attr.name} (
                              {Number(attr.entry_fee_inr) === 0
                                ? "Free"
                                : formatInr(attr.entry_fee_inr)}
                              )
                            </option>
                          ))}
                        </select>
                        <input
                          type="number"
                          min={6}
                          max={21}
                          value={slot.start_hour}
                          onChange={(e) => {
                            const val = Number(e.target.value);
                            setDraftSlots((prev) =>
                              prev.map((s, i) => (i === idx ? { ...s, start_hour: val } : s))
                            );
                          }}
                          className="rounded-full border border-[#DBDBDB] px-3 py-1.5 text-xs text-[#38424D] sm:col-span-2"
                        />
                        <input
                          type="number"
                          min={7}
                          max={22}
                          value={slot.end_hour}
                          onChange={(e) => {
                            const val = Number(e.target.value);
                            setDraftSlots((prev) =>
                              prev.map((s, i) => (i === idx ? { ...s, end_hour: val } : s))
                            );
                          }}
                          className="rounded-full border border-[#DBDBDB] px-3 py-1.5 text-xs text-[#38424D] sm:col-span-2"
                        />
                        <input
                          type="text"
                          value={slot.activity_note}
                          onChange={(e) => {
                            const val = e.target.value;
                            setDraftSlots((prev) =>
                              prev.map((s, i) => (i === idx ? { ...s, activity_note: val } : s))
                            );
                          }}
                          className="rounded-full border border-[#DBDBDB] px-3 py-1.5 text-xs text-[#38424D] sm:col-span-3"
                        />
                      </div>
                    ))}
                    <div className="flex justify-end gap-2">
                      <button
                        type="button"
                        disabled={updateActivities.isPending}
                        onClick={() => handleSaveDay(day.day_number)}
                        className="rounded-full bg-[#EEC41E] px-4 py-1.5 text-xs font-bold text-[#38424D] hover:bg-[#D9B115] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
                      >
                        Save Day Changes
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="mt-3 space-y-2.5">
                    {day.slots.length === 0 ? (
                      <p className="text-xs text-[#747E88]">
                        No activities scheduled on this day.
                      </p>
                    ) : (
                      <ul className="space-y-2.5">
                        {day.slots.map((slot) => {
                          const feeDisplay = formatActivityEntryFee(
                            slot.group_entry_fee_inr,
                            slot.entry_fee_per_person_inr,
                            slot.foreign_fee_inr
                          );
                          const cardKey = `${day.day_number}-${slot.attraction_record_id}`;
                          const isExpanded = !collapsedActivityIds[cardKey];
                          const slotDurationHrs = Math.max(1, slot.end_hour - slot.start_hour);
                          const slotKind: ProvenanceKind =
                            slot.provenance_kind ??
                            (slot.provenance === "OSM_ESTIMATE"
                              ? "UNAVAILABLE"
                              : "COMPUTED");
                          const slotNarrative = slot.narrative || slot.activity_note;

                          return (
                            <li
                              key={cardKey}
                              className="rounded-lg border border-slate-100 bg-white px-3.5 py-3 text-xs shadow-xs"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <div className="flex min-w-0 flex-wrap items-center gap-2">
                                  <span className="inline-flex items-center gap-1 rounded-full bg-[#38424D]/10 px-2.5 py-0.5 font-mono text-[11px] font-semibold text-[#38424D]">
                                    <Clock className="h-3 w-3 text-[#8A6D05]" />
                                    {formatHourSlot(slot.start_hour, slot.end_hour)}
                                  </span>
                                  <span className="font-semibold text-[#38424D]">{slot.name}</span>
                                  <span className="text-[#747E88]">({slot.neighborhood})</span>
                                </div>

                                <div className="flex flex-wrap items-center gap-1.5">
                                  <span className="font-mono font-semibold text-[#38424D]">
                                    {feeDisplay.primaryLabel}
                                  </span>
                                  <ProvenanceKindBadge
                                    kind={slotKind}
                                    calculationNote={slot.calculation_note}
                                  />
                                  <ProvenanceBadge label={slot.provenance} />
                                  <button
                                    type="button"
                                    aria-expanded={isExpanded}
                                    aria-label={`Toggle details for ${slot.name}`}
                                    onClick={() => toggleActivityDetails(cardKey)}
                                    className="no-print inline-flex items-center rounded-full p-1 text-[#747E88] transition hover:bg-slate-100 hover:text-[#38424D] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
                                  >
                                    {isExpanded ? (
                                      <ChevronUp className="h-3.5 w-3.5" />
                                    ) : (
                                      <ChevronDown className="h-3.5 w-3.5" />
                                    )}
                                  </button>
                                  <button
                                    type="button"
                                    aria-label={`Remove ${slot.name}`}
                                    disabled={updateActivities.isPending}
                                    onClick={() => handleRemoveSlot(day, slot.attraction_record_id)}
                                    className="no-print inline-flex items-center rounded-full p-1 text-slate-400 transition hover:bg-rose-50 hover:text-rose-600 focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
                                  >
                                    <Trash2 className="h-3.5 w-3.5" />
                                  </button>
                                </div>
                              </div>

                              {isExpanded ? (
                                <div className="mt-2 space-y-2 border-t border-slate-100 pt-2">
                                  {feeDisplay.foreignNote ? (
                                    <p className="text-[11px] text-[#747E88]">
                                      {feeDisplay.foreignNote}
                                    </p>
                                  ) : null}
                                  {slotNarrative ? (
                                    <p className="text-xs leading-relaxed text-[#38424D]">
                                      {slotNarrative}
                                    </p>
                                  ) : null}
                                  <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-[#747E88]">
                                    <div className="flex flex-wrap items-center gap-2">
                                      <span className="inline-flex items-center gap-1">
                                        <MapPin className="h-3 w-3 text-[#8A6D05]" />~
                                        {slotDurationHrs}h · {slot.neighborhood},{" "}
                                        {plan.destination_city_name}
                                      </span>
                                      <span className="rounded-full border border-slate-200 bg-[#F9FAFB] px-2 py-0.5 text-[10px] font-medium text-[#747E88]">
                                        {slot.opening_hours_text || "hours unverified"}
                                      </span>
                                    </div>
                                    {slot.contextual_tip ? (
                                      <span className="inline-flex items-center rounded-full bg-[#EEC41E]/20 px-2.5 py-0.5 text-[10px] font-semibold text-[#8A6D05]">
                                        {slot.contextual_tip}
                                      </span>
                                    ) : null}
                                  </div>
                                </div>
                              ) : null}
                            </li>
                          );
                        })}
                      </ul>
                    )}

                    {hasStayNight ? (
                      <div className="rounded-lg border border-slate-200 bg-white px-3.5 py-2.5 text-xs">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="rounded-full bg-[#38424D] px-2.5 py-0.5 text-[10px] font-bold text-white">
                              Night {day.day_number} of {hotel.nights}
                            </span>
                            <span className="font-semibold text-[#38424D]">{hotel.name}</span>
                            <span className="text-[#747E88]">({hotel.neighborhood})</span>
                          </div>
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-mono font-semibold text-[#38424D]">
                              {formatInr(nightlyStayGroupInr)}
                            </span>
                            <ProvenanceKindBadge
                              kind={hotel.provenance_kind ?? "COMPUTED"}
                              calculationNote={hotel.calculation_note}
                            />
                            <button
                              type="button"
                              aria-expanded={stayOpen}
                              aria-label={`Toggle stay details for Night ${day.day_number}`}
                              onClick={() => toggleStayDetails(day.day_number)}
                              className="no-print inline-flex items-center rounded-full p-1 text-[#747E88] transition hover:bg-slate-100 hover:text-[#38424D] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
                            >
                              {stayOpen ? (
                                <ChevronUp className="h-3.5 w-3.5" />
                              ) : (
                                <ChevronDown className="h-3.5 w-3.5" />
                              )}
                            </button>
                          </div>
                        </div>
                        {stayOpen ? (
                          <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2 text-[11px] text-[#747E88]">
                            <span>
                              {hotel.calculation_note ||
                                `${hotel.rooms_required} room(s) × ${formatInr(hotel.nightly_rate_inr)}/night (${hotel.tier} tier)`}
                            </span>
                            <a
                              href={buildHotelBookingUrl({
                                hotelName: hotel.name,
                                city: plan.destination_city_name,
                                startDate: plan.start_date,
                                endDate: plan.end_date,
                                travelers: plan.num_travelers,
                              })}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="no-print font-semibold text-[#8A6D05] underline decoration-[#EEC41E] underline-offset-2 hover:text-[#38424D]"
                            >
                              Check live price →
                            </a>
                          </div>
                        ) : null}
                      </div>
                    ) : null}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>

      <FoodRecommendationsCard food={plan.food} destination={plan.destination_city_name} />
    </section>
  );
}
