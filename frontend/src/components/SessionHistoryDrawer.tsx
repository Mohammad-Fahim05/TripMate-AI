import { Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";
import type { TripPlanSummaryItem } from "../types/trip";
import { formatInr } from "../utils/currency";
import { ProvenanceBadge } from "./ProvenanceBadge";

interface SessionHistoryDrawerProps {
  open: boolean;
  plans: TripPlanSummaryItem[];
  activePlanId: string | null;
  userEmail?: string | null;
  onClose: () => void;
  onSelectPlan: (planId: string) => void;
  onDeleteSession?: () => void;
  isDeleting?: boolean;
  deleteSuccessMessage?: string | null;
  deleteError?: string | null;
}

export function SessionHistoryDrawer({
  open,
  plans,
  activePlanId,
  userEmail = null,
  onClose,
  onSelectPlan,
  onDeleteSession,
  isDeleting = false,
  deleteSuccessMessage = null,
  deleteError = null,
}: SessionHistoryDrawerProps) {
  const [confirmingDelete, setConfirmingDelete] = useState(false);

  useEffect(() => {
    if (!open) {
      setConfirmingDelete(false);
    }
  }, [open]);

  useEffect(() => {
    if (deleteSuccessMessage) {
      setConfirmingDelete(false);
    }
  }, [deleteSuccessMessage]);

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
              {userEmail
                ? `Saved itineraries synced to ${userEmail}`
                : "Saved itineraries for your anonymous browser session"}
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
          {deleteSuccessMessage ? (
            <div
              role="status"
              className="rounded-xl border border-emerald-200 bg-emerald-50 p-3.5 text-xs font-medium text-emerald-800"
            >
              {deleteSuccessMessage}
            </div>
          ) : null}

          {deleteError ? (
            <div
              role="alert"
              className="rounded-xl border border-rose-200 bg-rose-50 p-3.5 text-xs font-medium text-rose-800"
            >
              {deleteError}
            </div>
          ) : null}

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
                    Est. Total: {formatInr(item.estimated_minimum_total_inr)} (
                    {item.feasibility_status})
                  </p>
                </button>
              );
            })
          )}
        </div>

        {onDeleteSession ? (
          <div className="mt-4 border-t border-slate-100 pt-4">
            {confirmingDelete ? (
              <div
                role="region"
                aria-label="Confirm session data deletion"
                className="space-y-3 rounded-xl border border-rose-200 bg-rose-50 p-3.5 text-xs"
              >
                <p className="font-medium text-rose-900">
                  Permanently delete all saved trip plans and history for this browser session?
                </p>
                <div className="flex items-center justify-end gap-2">
                  <button
                    type="button"
                    disabled={isDeleting}
                    onClick={() => setConfirmingDelete(false)}
                    className="rounded-full border border-slate-300 bg-white px-3.5 py-1.5 font-semibold text-[#38424D] transition hover:bg-slate-50 focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    disabled={isDeleting}
                    onClick={onDeleteSession}
                    className="rounded-full bg-rose-600 px-3.5 py-1.5 font-semibold text-white transition hover:bg-rose-700 focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none disabled:opacity-60"
                  >
                    {isDeleting ? "Deleting..." : "Confirm Delete"}
                  </button>
                </div>
              </div>
            ) : (
              <button
                type="button"
                disabled={isDeleting}
                onClick={() => setConfirmingDelete(true)}
                className="inline-flex w-full items-center justify-center gap-2 rounded-full border border-rose-300 bg-white px-4 py-2 text-xs font-semibold text-rose-700 transition hover:bg-rose-50 focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none disabled:opacity-50"
              >
                <Trash2 className="h-3.5 w-3.5" />
                <span>Delete My Session Data</span>
              </button>
            )}
          </div>
        ) : null}
      </div>
    </aside>
  );
}
