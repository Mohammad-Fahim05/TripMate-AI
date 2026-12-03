import { X } from "lucide-react";
import type { TripPlanSummaryItem } from "../types/trip";
import { formatInr } from "../utils/currency";
import { ProvenanceBadge } from "./ProvenanceBadge";

interface SessionHistoryDrawerProps {
  open: boolean;
  plans: TripPlanSummaryItem[];
  activePlanId: string | null;
  onClose: () => void;
  onSelectPlan: (planId: string) => void;
}

export function SessionHistoryDrawer({
  open,
  plans,
  activePlanId,
  onClose,
  onSelectPlan,
}: SessionHistoryDrawerProps) {
  if (!open) {
    return null;
  }

  return (
    <aside
      aria-label="Session History"
      className="no-print fixed inset-0 z-50 flex justify-end bg-[#38424D]/40 backdrop-blur-xs"
    >
      <div className="flex h-full w-full max-w-md flex-col bg-white p-6 shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-100 pb-4">
          <div>
            <h2 className="text-lg font-bold text-[#38424D]">Session Trip History</h2>
            <p className="text-xs text-[#747E88]">
              Saved itineraries for your anonymous browser session
            </p>
          </div>
          <button
            type="button"
            aria-label="Close Session History"
            onClick={onClose}
            className="rounded-full p-1.5 text-[#747E88] hover:bg-slate-100 hover:text-[#38424D] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="mt-4 flex-1 space-y-3 overflow-y-auto">
          {plans.length === 0 ? (
            <p className="rounded-xl bg-[#F9FAFB] p-4 text-xs text-[#747E88]">
              No saved trip plans in this session yet. Submit a trip to save it automatically.
            </p>
          ) : (
            plans.map((item) => {
              const isActive = item.id === activePlanId;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => {
                    onSelectPlan(item.id);
                    onClose();
                  }}
                  className={`w-full rounded-2xl border p-4 text-left transition hover:border-[#EEC41E] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none ${
                    isActive
                      ? "border-[#EEC41E] bg-[#EEC41E]/10"
                      : "border-slate-200 bg-white"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-bold text-[#38424D]">
                      {item.origin_city_name} → {item.destination_city_name}
                    </span>
                    <ProvenanceBadge label={item.provenance} />
                  </div>
                  <p className="mt-1 text-xs text-[#747E88]">
                    {item.start_date} to {item.end_date} · {item.num_travelers}{" "}
                    {item.num_travelers === 1 ? "traveler" : "travelers"}
                  </p>
                  <p className="mt-2 font-mono text-xs font-semibold text-[#38424D]">
                    Est. Total: {formatInr(item.estimated_minimum_total_inr)} ({item.feasibility_status})
                  </p>
                </button>
              );
            })
          )}
        </div>
      </div>
    </aside>
  );
}
