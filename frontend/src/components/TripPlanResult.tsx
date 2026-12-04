import { Pencil, RefreshCw, Sparkles, Trash2 } from "lucide-react";
import { useState } from "react";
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
  TransportOption,
  TripPlanDetailResponse,
  ValidatedItineraryDay,
} from "../types/trip";
import { formatActivityEntryFee, formatInr, formatInrRange } from "../utils/currency";
import { buildHotelBookingUrl, buildTransportBookingUrl } from "../utils/bookingLinks";
import { BudgetBreakdownChart } from "./BudgetBreakdownChart";
import { ProvenanceBadge } from "./ProvenanceBadge";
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

function formatTransportRangeLabel(
  pointInr: string,
  minInr?: string | null,
  maxInr?: string | null
): string {
  if (minInr && maxInr) {
    return `${formatInrRange(minInr, maxInr)} (estimate)`;
  }
  const base = Number(pointInr) || 0;
  return `${formatInrRange(base * 0.9, base * 1.15)} (estimate)`;
}

function formatHotelStayRangeLabel(
  nightlyPoint: string,
  rooms: number,
  nights: number,
  minNightly?: string | null,
  maxNightly?: string | null
): string {
  const nMin = minNightly ? Number(minNightly) : (Number(nightlyPoint) || 0) * 0.9;
  const nMax = maxNightly ? Number(maxNightly) : (Number(nightlyPoint) || 0) * 1.15;
  const mult = Math.max(1, rooms) * Math.max(1, nights);
  return `${formatInrRange(nMin * mult, nMax * mult)} (estimate)`;
}

function formatUserWarning(warning: string): string {
  if (/fell back to deterministic(?: conflict-free)? scheduling/i.test(warning)) {
    return "We built a simplified schedule tailored to your route and hours.";
  }
  return warning;
}

export function TripPlanResult({ detail }: { detail: TripPlanDetailResponse }) {
  const { plan } = detail;
  const { budget_summary: budget, transport, hotel, itinerary } = plan;
  const rankedOptions = plan.ranked_transport_options ?? [];
  const hotelOptions = plan.hotel_options ?? [];
  const budgetLevers = detail.budget_levers ?? [];

  const attractionsQuery = useCityAttractions(plan.destination_city_id);
  const updateActivities = useUpdateDayActivities();
  const regenerateDay = useRegenerateDay();
  const switchTransport = useSwitchTransport();
  const switchHotel = useSwitchHotel();
  const applyLever = useApplyBudgetLever();

  const [editingDay, setEditingDay] = useState<number | null>(null);
  const [draftSlots, setDraftSlots] = useState<DayActivityEditItem[]>([]);
  const [actionError, setActionError] = useState<string | null>(null);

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

        {plan.warnings.length > 0 ? (
          <div className="mt-4 space-y-1 rounded-xl border border-[#EEC41E] bg-[#EEC41E]/10 p-3 text-xs text-[#38424D]">
            {plan.warnings.map((w, idx) => (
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
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-base font-bold text-[#38424D]">Transport Selection</h3>
            <ProvenanceBadge
              label={selectedTransportBadge.label}
              detail={selectedTransportBadge.detail}
            />
          </div>
          <p className="mt-2 text-sm font-semibold text-[#8A6D05]">{transport.option.label}</p>
          <p className="mt-1 text-xs text-[#747E88]">{transport.rationale}</p>
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
            <p className="font-mono text-sm font-bold text-[#38424D]">
              {formatTransportRangeLabel(
                transport.option.round_trip_group_fare_inr,
                transport.option.min_round_trip_inr,
                transport.option.max_round_trip_inr
              )}{" "}
              <span className="text-xs font-normal text-[#747E88]">
                ({formatDurationHm(transport.option.duration_minutes)} one-way · base{" "}
                {formatInr(transport.option.round_trip_group_fare_inr)})
              </span>
            </p>
            <a
              href={buildTransportBookingUrl({
                mode: transport.option.mode,
                originCity: plan.origin_city_name,
                destinationCity: plan.destination_city_name,
                startDate: plan.start_date,
              })}
              target="_blank"
              rel="noopener noreferrer"
              className="no-print inline-flex items-center rounded-full border border-[#38424D]/25 bg-[#F9FAFB] px-3 py-1 text-[11px] font-semibold text-[#38424D] transition hover:border-[#EEC41E] hover:bg-[#EEC41E]/20 focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
            >
              Check live price →
            </a>
          </div>

          {rankedOptions.length > 0 ? (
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
                  {rankedOptions.map((item) => {
                    const isSelected = item.option.record_id === transport.option.record_id;
                    const rowBadge = resolveTransportBadge(item.option);
                    return (
                      <tr
                        key={item.option.record_id}
                        className={isSelected ? "bg-[#EEC41E]/10" : "bg-white"}
                      >
                        <td className="px-3 py-2 align-top">
                          <span className="font-semibold text-[#38424D] uppercase">
                            #{item.rank} {item.option.mode}
                          </span>
                          <p className="text-[11px] text-[#747E88]">{item.option.label}</p>
                          <p className="mt-0.5 text-[10px] text-[#747E88]">
                            {item.comparison_reason}
                          </p>
                        </td>
                        <td className="px-3 py-2 align-top whitespace-nowrap font-mono text-[#38424D]">
                          {formatDurationHm(item.option.duration_minutes)}
                        </td>
                        <td className="px-3 py-2 align-top whitespace-nowrap font-mono font-semibold text-[#38424D]">
                          <div>
                            {formatTransportRangeLabel(
                              item.option.round_trip_group_fare_inr,
                              item.option.min_round_trip_inr,
                              item.option.max_round_trip_inr
                            )}
                          </div>
                          <a
                            href={buildTransportBookingUrl({
                              mode: item.option.mode,
                              originCity: plan.origin_city_name,
                              destinationCity: plan.destination_city_name,
                              startDate: plan.start_date,
                            })}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="no-print mt-1 inline-block font-sans text-[10px] font-semibold text-[#8A6D05] underline decoration-[#EEC41E] underline-offset-2 hover:text-[#38424D]"
                          >
                            Check live price →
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
            <div className="flex items-center gap-2">
              {hotel.season_label ? (
                <span className="rounded-full bg-[#EEC41E]/20 px-2.5 py-0.5 text-[11px] font-semibold text-[#8A6D05]">
                  {hotel.season_label}
                </span>
              ) : null}
              <ProvenanceBadge label={hotel.provenance} />
            </div>
          </div>
          <p className="mt-2 text-sm font-semibold text-[#8A6D05]">
            {hotel.name} ({hotel.neighborhood}) ·{" "}
            <span className="capitalize">{hotel.tier}</span>
          </p>
          <p className="mt-1 text-xs text-[#747E88]">{hotel.rationale}</p>
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
            <p className="font-mono text-sm font-bold text-[#38424D]">
              {formatHotelStayRangeLabel(
                hotel.nightly_rate_inr,
                hotel.rooms_required,
                hotel.nights,
                hotel.nightly_range_inr?.[0] ?? hotel.min_nightly_rate_inr,
                hotel.nightly_range_inr?.[1] ?? hotel.max_nightly_rate_inr
              )}{" "}
              <span className="text-xs font-normal text-[#747E88]">
                ({hotel.rooms_required} {hotel.rooms_required === 1 ? "room" : "rooms"} ×{" "}
                {hotel.nights} {hotel.nights === 1 ? "night" : "nights"} · point{" "}
                {formatInr(hotel.total_hotel_inr)})
              </span>
            </p>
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
              className="no-print inline-flex items-center rounded-full border border-[#38424D]/25 bg-[#F9FAFB] px-3 py-1 text-[11px] font-semibold text-[#38424D] transition hover:border-[#EEC41E] hover:bg-[#EEC41E]/20 focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
            >
              Check live price →
            </a>
          </div>

          {hotelOptions.length > 0 ? (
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
                  {hotelOptions.map((opt) => {
                    const isSelected = opt.is_selected || opt.record_id === hotel.record_id;
                    return (
                      <tr
                        key={opt.record_id}
                        className={isSelected ? "bg-[#EEC41E]/10" : "bg-white"}
                      >
                        <td className="px-3 py-2 align-top">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-semibold text-[#38424D]">{opt.name}</span>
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
                            {formatInrRange(
                              opt.nightly_range_inr?.[0] ?? opt.min_nightly_rate_inr,
                              opt.nightly_range_inr?.[1] ?? opt.max_nightly_rate_inr
                            )}
                          </div>
                          <div className="mt-1 flex items-center gap-1 font-sans">
                            <ProvenanceBadge label={opt.provenance} />
                          </div>
                        </td>
                        <td className="px-3 py-2 align-top whitespace-nowrap font-mono font-semibold text-[#38424D]">
                          <div>
                            {formatHotelStayRangeLabel(
                              opt.nightly_rate_inr,
                              hotel.rooms_required,
                              hotel.nights,
                              opt.nightly_range_inr?.[0] ?? opt.min_nightly_rate_inr,
                              opt.nightly_range_inr?.[1] ?? opt.max_nightly_rate_inr
                            )}
                          </div>
                          <a
                            href={buildHotelBookingUrl({
                              hotelName: opt.name,
                              city: plan.destination_city_name,
                              startDate: plan.start_date,
                              endDate: plan.end_date,
                              travelers: plan.num_travelers,
                            })}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="no-print mt-1 inline-block font-sans text-[10px] font-semibold text-[#8A6D05] underline decoration-[#EEC41E] underline-offset-2 hover:text-[#38424D]"
                          >
                            Check live price →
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
                    New Total: {formatInr(lever.new_total_inr)}
                  </p>
                  <p className="font-mono text-[11px] text-[#747E88]">
                    Range: {formatInrRange(lever.new_min_estimate_inr, lever.new_max_estimate_inr)}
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
        <h3 className="text-lg font-bold text-[#38424D]">Day-by-Day Itinerary</h3>
        <div className="mt-4 space-y-4">
          {itinerary.days.map((day) => {
            const isEditing = editingDay === day.day_number;
            return (
              <div
                key={day.day_number}
                className="print-break-inside-avoid rounded-xl border border-slate-200 bg-[#F9FAFB] p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h4 className="text-sm font-bold text-[#38424D]">
                    Day {day.day_number} · {day.trip_date} ({day.weekday})
                  </h4>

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
                ) : day.slots.length === 0 ? (
                  <p className="mt-2 text-xs text-[#747E88]">
                    No activities scheduled on this day.
                  </p>
                ) : (
                  <ul className="mt-3 space-y-2">
                    {day.slots.map((slot) => {
                      const feeDisplay = formatActivityEntryFee(
                        slot.group_entry_fee_inr,
                        slot.entry_fee_per_person_inr,
                        slot.foreign_fee_inr
                      );
                      return (
                        <li
                          key={`${day.day_number}-${slot.attraction_record_id}`}
                          className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-white px-3.5 py-2.5 text-xs shadow-xs"
                        >
                          <div className="min-w-0">
                            <span className="font-mono font-semibold text-[#38424D]">
                              {slot.start_hour}:00–{slot.end_hour}:00
                            </span>{" "}
                            <span className="font-semibold text-[#38424D]">{slot.name}</span>{" "}
                            <span className="text-[#747E88]">({slot.neighborhood})</span>
                            {feeDisplay.foreignNote ? (
                              <p className="mt-0.5 text-[11px] text-[#747E88]">
                                {feeDisplay.foreignNote}
                              </p>
                            ) : null}
                          </div>

                          <div className="flex items-center gap-2">
                            <span className="font-mono font-semibold text-[#38424D]">
                              {feeDisplay.primaryLabel}
                            </span>
                            <ProvenanceBadge label={slot.provenance} />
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
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
