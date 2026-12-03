import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";
import type { BudgetSummary } from "../types/trip";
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

export function BudgetBreakdownChart({ budget, entryFeesInr }: BudgetBreakdownChartProps) {
  const { breakdown } = budget;

  const chartData = [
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
      name: "Contingency",
      value: Number(breakdown.contingency_inr),
      amount: breakdown.contingency_inr,
    },
  ].filter((item) => item.value > 0);

  return (
    <div className="print-break-inside-avoid rounded-2xl border border-slate-100 bg-white p-6 shadow-traveland-card">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-lg font-bold text-[#38424D]">
            Budget Summary (INR Decimal)
          </h3>
          <p className="text-xs text-[#747E88]">
            Assumptions v{budget.assumptions_version} · {budget.rooms_required} room(s) ·{" "}
            {budget.nights} night(s)
          </p>
        </div>
        <ProvenanceBadge label={budget.provenance} />
      </div>

      <div className="mt-5 grid grid-cols-1 items-center gap-6 lg:grid-cols-12">
        <div className="h-56 w-full lg:col-span-5" aria-label="Budget Breakdown Chart">
          <ResponsiveContainer width="100%" height={224} minWidth={240}>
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
                  typeof val === "number" ? `INR ${val.toFixed(2)}` : String(val ?? "")
                }
              />
            </PieChart>
          </ResponsiveContainer>
        </div>

        <div className="space-y-4 lg:col-span-7">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            <div className="rounded-xl bg-[#F9FAFB] p-3">
              <p className="text-[11px] font-medium text-[#747E88]">Estimated Total</p>
              <p className="mt-1 font-mono text-base font-bold text-[#38424D]">
                INR {budget.estimated_minimum_total_inr}
              </p>
            </div>
            <div className="rounded-xl bg-[#F9FAFB] p-3">
              <p className="text-[11px] font-medium text-[#747E88]">Per Person</p>
              <p className="mt-1 font-mono text-base font-bold text-[#38424D]">
                INR {budget.per_person_estimated_inr}
              </p>
            </div>
            <div className="rounded-xl bg-[#F9FAFB] p-3">
              <p className="text-[11px] font-medium text-[#747E88]">Remaining / Variance</p>
              <p
                className={`mt-1 font-mono text-base font-bold ${
                  Number(budget.difference_inr) < 0 ? "text-rose-600" : "text-emerald-700"
                }`}
              >
                INR {budget.difference_inr}
              </p>
            </div>
          </div>

          <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-xs sm:grid-cols-3">
            {chartData.map((row, idx) => (
              <div key={row.name} className="flex items-center justify-between gap-2 border-b border-slate-100 pb-1">
                <dt className="flex items-center gap-1.5 text-[#747E88]">
                  <span
                    className="inline-block h-2.5 w-2.5 rounded-full"
                    style={{ backgroundColor: SLICE_COLORS[idx % SLICE_COLORS.length] }}
                  />
                  {row.name}
                </dt>
                <dd className="font-mono font-semibold text-[#38424D]">₹{row.amount}</dd>
              </div>
            ))}
          </dl>
        </div>
      </div>
    </div>
  );
}
