import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { HealthStatusCard } from "./components/HealthStatusCard";
import { JobProgressPanel } from "./components/JobProgressPanel";
import { TripPlanResult } from "./components/TripPlanResult";
import { TripPlannerForm } from "./components/TripPlannerForm";
import {
  useDestinations,
  useJobPolling,
  useSubmitTripPlan,
  useTripPlan,
} from "./hooks/useTripPlanner";
import type { TripPlanCreateRequest } from "./types/trip";

export function AppShell() {
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const destinationsQuery = useDestinations();
  const submitMutation = useSubmitTripPlan();
  const jobQuery = useJobPolling(activeJobId);
  const planId = jobQuery.data?.plan_id ?? null;
  const planQuery = useTripPlan(planId);

  function handleSubmit(payload: TripPlanCreateRequest) {
    setActiveJobId(null);
    submitMutation.mutate(payload, {
      onSuccess: (res) => {
        setActiveJobId(res.job_id);
      },
    });
  }

  return (
    <main className="mx-auto min-h-screen max-w-4xl space-y-6 px-6 py-10">
      <header className="space-y-2">
        <span className="inline-flex items-center rounded-full border border-emerald-500/30 bg-emerald-500/10 px-3 py-1 text-xs font-medium text-emerald-300">
          Phase 4 Vertical Slice · Offline-First 4-Agent LangGraph
        </span>
        <h1 className="text-3xl font-bold tracking-tight text-white sm:text-4xl">
          TripMate AI
        </h1>
        <p className="text-sm text-slate-400 sm:text-base">
          Multi-agent travel planning workspace for 8 Indian destinations in INR using
          deterministic Decimal budgeting and explicit provenance tracking.
        </p>
      </header>

      <HealthStatusCard />

      <TripPlannerForm
        destinations={destinationsQuery.data ?? []}
        isSubmitting={submitMutation.isPending}
        submitError={submitMutation.error ? submitMutation.error.message : null}
        onSubmit={handleSubmit}
      />

      {jobQuery.data ? <JobProgressPanel job={jobQuery.data} /> : null}

      {planQuery.data ? <TripPlanResult detail={planQuery.data} /> : null}
    </main>
  );
}

export default function App() {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            refetchOnWindowFocus: false,
          },
        },
      })
  );

  return (
    <QueryClientProvider client={queryClient}>
      <AppShell />
    </QueryClientProvider>
  );
}
