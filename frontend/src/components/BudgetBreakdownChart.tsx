import { Info } from "lucide-react";
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";
import type { BudgetSummary } from "../types/trip";
import { formatInr, formatInrRange } from "../utils/currency";
import { ProvenanceBadge } from "./ProvenanceBadge";

interface BudgetBreakdownChartProps {
  budget: BudgetSummary;
  entryFeesInr: string;
}

const SLICE_COLORS = [
  "#EEC41E",
  "#38424D",
  "#5D6B7A",
  "#D9B115",
  "#94A3B8",
  "#CBD5E1",
];

function formatBudgetVariance(budget: BudgetSummary): { label: string; isOver: boolean } {
  const rawDiff = budget.difference_inr.trim();
  const isOver = rawDiff.startsWith("-") && Number(rawDiff) < 0;
  if (isOver) {
    const absAmount = rawDiff.slice(1);
    return {
      label: `${formatInr(absAmount)} over your ${formatInr(budget.requested_budget_inr)} budget`,
      isOver: true,
    };
  }
  return {
    label: `${formatInr(rawDiff)} under your ${formatInr(budget.requested_budget_inr)} budget`,
    isOver: false,
  };
}

export function BudgetBreakdownChart({ budget, entryFeesInr }: BudgetBreakdownChartProps) {
  const { breakdown } = budget;
  const variance = formatBudgetVariance(budget);

  const breakdownRows = [
    { name: "Transport", value: Number(breakdown.transport_inr), amount: breakdown.transport_inr },
    { name: "Hotel", value: Number(breakdown.hotel_inr), amount: breakdown.hotel_inr },
    { name: "Food", value: Number(breakdown.food_inr), amount: breakdown.food_inr },
    {
      name: "Local Transit",
      value: Number(breakdown.local_transit_inr),
      amount: breakdown.local_transit_inr,
    },
    { name: "Entry Fees", value: Number(entryFeesInr), amount: entryFeesInr },
    {
      name: "Contingency (10%)",
      value: Number(breakdown.contingency_inr),
      amount: breakdown.contingency_inr,
    },
  ];
  const chartData = breakdownRows.filter((item) => item.value > 0);

  const minRange = budget.min_estimate_inr ?? budget.estimated_minimum_total_inr;
  const maxRange = budget.max_estimate_inr ?? budget.estimated_minimum_total_inr;

  const rateTooltip =
    "ESTIMATE reflects typical local transport, stay, and dining rates; DEMO reflects representative offline sample schedules rather than live booking quotes.";

  return (
    <div className="print-break-inside-avoid min-w-0 rounded-2xl border border-slate-100 bg-white p-5 shadow-traveland-card sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-lg font-bold text-[#38424D]">Trip Cost Estimate</h3>
          <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs text-[#747E88]">
            <span>
              Based on typical local rates · Reviewed Dec 2026 · {budget.rooms_required}{" "}
              {budget.rooms_required === 1 ? "room" : "rooms"} · {budget.nights}{" "}
              {budget.nights === 1 ? "night" : "nights"}
            </span>
            <span className="group relative inline-flex items-center">
              <button
                type="button"
                aria-label="Explain ESTIMATE vs DEMO rate labels"
                title={rateTooltip}
                className="inline-flex h-4 w-4 items-center justify-center rounded-full text-[#38424D] transition hover:bg-slate-100 focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
              >
                <Info className="h-3.5 w-3.5" />
              </button>
              <span
                role="tooltip"
                className="pointer-events-none absolute bottom-full left-1/2 z-30 mb-1.5 hidden w-64 -translate-x-1/2 rounded-xl bg-[#38424D] px-3 py-2 text-[11px] font-normal leading-snug text-white shadow-lg group-focus-within:block group-hover:block"
              >
                {rateTooltip}
              </span>
            </span>
          </div>
        </div>
        <ProvenanceBadge label={budget.provenance} />
      </div>

      <div className="mt-5 grid grid-cols-1 items-center gap-6 lg:grid-cols-12">
        <div className="h-56 min-w-0 w-full lg:col-span-5" aria-label="Budget Breakdown Chart">
          <ResponsiveContainer width="100%" height={224} minWidth={0}>
            <PieChart>
              <Pie
                data={chartData}
                dataKey="value"
                nameKey="name"
                innerRadius={52}
                outerRadius={82}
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
        </div>

        <div className="min-w-0 space-y-4 lg:col-span-7">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="rounded-xl bg-[#F9FAFB] p-3">
              <p className="text-[11px] font-medium text-[#747E88]">Estimated Total</p>
              <p className="mt-1 font-mono text-base font-bold text-[#38424D]">
                {formatInr(budget.estimated_minimum_total_inr)}
              </p>
              <p className="mt-0.5 font-mono text-[11px] text-[#747E88]">
                Range: {formatInrRange(minRange, maxRange)}
              </p>
            </div>
            <div className="rounded-xl bg-[#F9FAFB] p-3">
              <p className="text-[11px] font-medium text-[#747E88]">Per Person</p>
              <p className="mt-1 font-mono text-base font-bold text-[#38424D]">
                {formatInr(budget.per_person_estimated_inr)}
              </p>
            </div>
            <div className="rounded-xl bg-[#F9FAFB] p-3">
              <p className="text-[11px] font-medium text-[#747E88]">Budget Comparison</p>
              <p
                className={`mt-1 text-xs font-bold leading-snug ${
                  variance.isOver ? "text-rose-700" : "text-emerald-700"
                }`}
              >
                {variance.label}
              </p>
            </div>
          </div>

          <dl className="grid grid-cols-1 gap-x-4 gap-y-2 text-xs sm:grid-cols-2 md:grid-cols-3">
            {breakdownRows.map((row, idx) => (
              <div
                key={row.name}
                className="flex items-center justify-between gap-2 border-b border-slate-100 pb-1"
              >
                <dt className="flex items-center gap-1.5 text-[#747E88]">
                  <span
                    className="inline-block h-2.5 w-2.5 shrink-0 rounded-full"
                    style={{ backgroundColor: SLICE_COLORS[idx % SLICE_COLORS.length] }}
                  />
                  {row.name}
                </dt>
                <dd className="font-mono font-semibold text-[#38424D]">
                  {formatInr(row.amount)}
                </dd>
              </div>
            ))}
          </dl>
        </div>
      </div>
    </div>
  );
}
