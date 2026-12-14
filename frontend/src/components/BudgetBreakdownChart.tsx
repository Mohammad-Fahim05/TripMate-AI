import { Info } from "lucide-react";
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";
import type { BudgetSummary, ProvenanceKind } from "../types/trip";
import { formatInr } from "../utils/currency";
import { ProvenanceBadge, ProvenanceKindBadge } from "./ProvenanceBadge";

interface BudgetBreakdownChartProps {
  budget: BudgetSummary;
  entryFeesInr: string;
}

const SLICE_COLORS = ["#EEC41E", "#38424D", "#5D6B7A", "#D9B115"];

type VarianceTone = "over" | "under" | "unknown";

function formatBudgetVariance(budget: BudgetSummary): { label: string; tone: VarianceTone } {
  const rawDiff = budget.difference_inr.trim();
  const isOver = rawDiff.startsWith("-") && Number(rawDiff) < 0;
  if (isOver) {
    // Over budget even counting only the priced items, so this holds regardless.
    const absAmount = rawDiff.slice(1);
    return {
      label: `${formatInr(absAmount)} over your ${formatInr(budget.requested_budget_inr)} budget`,
      tone: "over",
    };
  }
  // An unpriced flight or stay counts as ₹0 in the subtotal, so "under budget" would
  // be a false reassurance (e.g. "₹25,000 under" with nothing priced at all).
  const unpriced = (budget.breakdown.line_items ?? []).filter(
    (item) =>
      (item.key === "transport" || item.key === "hotel") && item.provenance_kind === "UNAVAILABLE"
  );
  if (unpriced.length > 0) {
    const what =
      unpriced.length === 2
        ? "flight and stay prices"
        : unpriced[0].key === "transport"
          ? "the flight price"
          : "the stay price";
    const target = formatInr(budget.requested_budget_inr);
    return {
      label: `Can't compare with your ${target} budget yet — ${what} unavailable`,
      tone: "unknown",
    };
  }
  return {
    label: `${formatInr(rawDiff)} under your ${formatInr(budget.requested_budget_inr)} budget`,
    tone: "under",
  };
}

export function BudgetBreakdownChart({ budget, entryFeesInr }: BudgetBreakdownChartProps) {
  const { breakdown } = budget;
  const variance = formatBudgetVariance(budget);

  const flightsNum = Number(breakdown.transport_inr) || 0;
  const hotelNum = Number(breakdown.hotel_inr) || 0;
  const entryNum = Number(entryFeesInr) || 0;
  const contingencyNum = Number(breakdown.contingency_inr) || 0;

  const chartData = [
    { name: "Flights", value: flightsNum },
    { name: "Accommodation", value: hotelNum },
    { name: "Entry Fees", value: entryNum },
    { name: "Contingency (10%)", value: contingencyNum },
  ].filter((item) => item.value > 0);

  const lineItems = breakdown.line_items ?? [];
  const findItem = (key: string) => lineItems.find((item) => item.key === key);

  const transportItem = findItem("transport");
  const hotelItem = findItem("hotel");
  const entryItem = findItem("entry_fees");
  const foodItem = findItem("food");
  const transitItem = findItem("local_transit");
  const contingencyItem = findItem("contingency");

  const verifiedItems: Array<{
    key: string;
    label: string;
    amount: string | null;
    kind: ProvenanceKind;
    note?: string;
  }> = [
    {
      key: "transport",
      label: "Flights (SerpApi)",
      amount: flightsNum > 0 ? breakdown.transport_inr : null,
      kind: transportItem?.provenance_kind ?? (flightsNum > 0 ? "LIVE_API" : "UNAVAILABLE"),
      note: transportItem?.calculation_note,
    },
    {
      key: "hotel",
      label: "Accommodation (SerpApi)",
      amount: hotelNum > 0 ? breakdown.hotel_inr : null,
      kind: hotelItem?.provenance_kind ?? (hotelNum > 0 ? "LIVE_API" : "UNAVAILABLE"),
      note: hotelItem?.calculation_note,
    },
    {
      key: "contingency",
      label: "Contingency Buffer (10%)",
      amount: breakdown.contingency_inr,
      kind: contingencyItem?.provenance_kind ?? "COMPUTED",
      note: contingencyItem?.calculation_note,
    },
  ];

  const unpricedItems: Array<{
    key: string;
    label: string;
    amount: string | null;
    kind: ProvenanceKind;
    note: string;
  }> = [
    {
      key: "food",
      label: "Food & Dining",
      amount: null,
      kind: foodItem?.provenance_kind ?? "UNAVAILABLE",
      note: foodItem?.calculation_note ?? "Not published via live APIs; budget separately on-site.",
    },
    {
      key: "local_transit",
      label: "Local Transit",
      amount: null,
      kind: transitItem?.provenance_kind ?? "UNAVAILABLE",
      note:
        transitItem?.calculation_note ??
        "Not published via live APIs; local transit fares vary on-site.",
    },
    {
      key: "entry_fees",
      label: "Entry Fees",
      amount: entryNum > 0 ? entryFeesInr : null,
      kind: entryItem?.provenance_kind ?? (entryNum > 0 ? "COMPUTED" : "UNAVAILABLE"),
      note:
        entryItem?.calculation_note ??
        "Ticket prices not published via Geoapify Places; confirm at gate.",
    },
  ];

  const honestyTooltip =
    "Verified Subtotal sums live/cached SerpApi Flights + Accommodation totals only. Food, Local Transit, and Geoapify attraction gate fees are marked Not Available rather than invented.";

  return (
    <div className="print-break-inside-avoid min-w-0 rounded-2xl border border-slate-100 bg-white p-5 shadow-traveland-card sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-lg font-bold text-[#38424D]">Budget Summary</h3>
          <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs text-[#747E88]">
            <span>
              {budget.rooms_required} {budget.rooms_required === 1 ? "room" : "rooms"} ·{" "}
              {budget.nights} {budget.nights === 1 ? "night" : "nights"} · Flights + Stay only
            </span>
            <span className="group relative inline-flex items-center">
              <button
                type="button"
                aria-label="Explain Verified Subtotal vs Not Available items"
                title={honestyTooltip}
                className="inline-flex h-4 w-4 items-center justify-center rounded-full text-[#38424D] transition hover:bg-slate-100 focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
              >
                <Info className="h-3.5 w-3.5" />
              </button>
              <span
                role="tooltip"
                className="pointer-events-none absolute bottom-full left-1/2 z-30 mb-1.5 hidden w-64 -translate-x-1/2 rounded-xl bg-[#38424D] px-3 py-2 text-[11px] font-normal leading-snug text-white shadow-lg group-focus-within:block group-hover:block"
              >
                {honestyTooltip}
              </span>
            </span>
          </div>
        </div>
        <ProvenanceBadge label={budget.provenance} />
      </div>

      <div className="mt-5 grid grid-cols-1 items-center gap-6 lg:grid-cols-12">
        <div className="h-52 min-w-0 w-full lg:col-span-4" aria-label="Budget Breakdown Chart">
          {chartData.length > 0 ? (
            <ResponsiveContainer width="100%" height={208} minWidth={0}>
              <PieChart>
                <Pie
                  data={chartData}
                  dataKey="value"
                  nameKey="name"
                  innerRadius={48}
                  outerRadius={76}
                  paddingAngle={2}
                >
                  {chartData.map((entry, idx) => (
                    <Cell key={entry.name} fill={SLICE_COLORS[idx % SLICE_COLORS.length]} />
                  ))}
                </Pie>
                <Tooltip
                  formatter={(val) =>
                    typeof val === "number" ? formatInr(val) : String(val ?? "")
                  }
                />
              </PieChart>
            </ResponsiveContainer>
          ) : (
            <div className="flex h-full items-center justify-center rounded-xl border border-dashed border-slate-200 bg-[#F9FAFB] p-4 text-center text-xs text-[#747E88]">
              Live flight &amp; hotel quotes unavailable for chart
            </div>
          )}
        </div>

        <div className="min-w-0 space-y-4 lg:col-span-8">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="rounded-xl bg-[#F9FAFB] p-3">
              <p className="text-[11px] font-medium text-[#747E88]">
                Verified Subtotal (Flights + Hotel)
              </p>
              <p className="mt-1 font-mono text-base font-bold text-[#38424D]">
                {formatInr(breakdown.subtotal_inr)}
              </p>
              <p className="mt-0.5 font-mono text-[11px] text-[#747E88]">
                With 10% buffer: {formatInr(budget.estimated_minimum_total_inr)}
              </p>
            </div>
            <div className="rounded-xl bg-[#F9FAFB] p-3">
              <p className="text-[11px] font-medium text-[#747E88]">Per Person (Verified)</p>
              <p className="mt-1 font-mono text-base font-bold text-[#38424D]">
                {formatInr(budget.per_person_estimated_inr)}
              </p>
            </div>
            <div className="rounded-xl bg-[#F9FAFB] p-3">
              <p className="text-[11px] font-medium text-[#747E88]">Budget Comparison</p>
              <p
                className={`mt-1 text-xs font-bold leading-snug ${
                  variance.tone === "over"
                    ? "text-rose-700"
                    : variance.tone === "unknown"
                      ? "text-amber-700"
                      : "text-emerald-700"
                }`}
              >
                {variance.label}
              </p>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="rounded-xl border border-slate-100 bg-[#F9FAFB] p-3.5">
              <p className="mb-2 text-[11px] font-bold tracking-wide text-[#38424D] uppercase">
                Verified Costs (Flights &amp; Stay)
              </p>
              <dl className="space-y-2 text-xs">
                {verifiedItems.map((row) => (
                  <div
                    key={row.key}
                    className="flex items-center justify-between gap-2 border-b border-slate-200/70 pb-1.5 last:border-b-0 last:pb-0"
                  >
                    <dt className="flex items-center gap-1.5 text-[#38424D]">
                      <span>{row.label}</span>
                      <ProvenanceKindBadge kind={row.kind} calculationNote={row.note} />
                    </dt>
                    <dd className="font-mono font-semibold text-[#38424D]">
                      {row.amount !== null ? formatInr(row.amount) : "Not Available"}
                    </dd>
                  </div>
                ))}
              </dl>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-3.5">
              <p className="mb-2 text-[11px] font-bold tracking-wide text-[#747E88] uppercase">
                Not Available / Unpriced (Budget Separately)
              </p>
              <dl className="space-y-2 text-xs">
                {unpricedItems.map((row) => (
                  <div
                    key={row.key}
                    className="flex items-center justify-between gap-2 border-b border-slate-100 pb-1.5 last:border-b-0 last:pb-0"
                  >
                    <dt className="flex items-center gap-1.5 text-[#747E88]">
                      <span>{row.label}</span>
                      <ProvenanceKindBadge kind={row.kind} calculationNote={row.note} />
                    </dt>
                    <dd className="font-mono text-[11px] font-semibold text-[#747E88]">
                      {row.amount !== null ? formatInr(row.amount) : "Not Available"}
                    </dd>
                  </div>
                ))}
              </dl>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
