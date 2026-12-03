import { QueryClient, QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { DataTrustSection } from "./components/DataTrustSection";
import { DestinationsSection } from "./components/DestinationsSection";
import { Footer } from "./components/Footer";
import { JobProgressPanel } from "./components/JobProgressPanel";
import { Navbar } from "./components/Navbar";
import { PipelineShowcaseSection } from "./components/PipelineShowcaseSection";
import { SessionHistoryDrawer } from "./components/SessionHistoryDrawer";
import { TripPlanResult } from "./components/TripPlanResult";
import { TripPlannerForm } from "./components/TripPlannerForm";
import {
  useDestinations,
  useJobPolling,
  useSessionPlans,
  useSubmitTripPlan,
  useTripPlan,
} from "./hooks/useTripPlanner";
import type { TripPlanCreateRequest } from "./types/trip";

export function AppShell() {
  const queryClient = useQueryClient();
  const [destinationCity, setDestinationCity] = useState("Jaipur");
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [selectedPlanId, setSelectedPlanId] = useState<string | null>(() => {
    const params = new URLSearchParams(window.location.search);
    return params.get("plan");
  });
  const [historyOpen, setHistoryOpen] = useState(false);

  const destinationsQuery = useDestinations();
  const sessionPlansQuery = useSessionPlans();
  const submitMutation = useSubmitTripPlan();
  const jobQuery = useJobPolling(activeJobId);

  const jobPlanId = jobQuery.data?.plan_id ?? null;
  const newestSessionPlanId = sessionPlansQuery.data?.[0]?.id ?? null;
  const resolvedPlanId = jobPlanId ?? selectedPlanId ?? newestSessionPlanId;
  const planQuery = useTripPlan(resolvedPlanId);

  useEffect(() => {
    if (jobQuery.data?.status === "completed" && jobPlanId) {
      setSelectedPlanId(jobPlanId);
      void queryClient.invalidateQueries({ queryKey: ["session-plans"] });
      const url = new URL(window.location.href);
      url.searchParams.set("plan", jobPlanId);
      window.history.replaceState({}, "", url.toString());
    }
  }, [jobQuery.data?.status, jobPlanId, queryClient]);

  function handleSubmit(payload: TripPlanCreateRequest) {
    setActiveJobId(null);
    setSelectedPlanId(null);
    submitMutation.mutate(payload, {
      onSuccess: (res) => {
        setActiveJobId(res.job_id);
      },
    });
  }

  function handleSelectDestination(cityName: string) {
    setDestinationCity(cityName);
    const plannerEl = document.getElementById("planner");
    if (plannerEl && typeof plannerEl.scrollIntoView === "function") {
      plannerEl.scrollIntoView({ behavior: "smooth" });
    }
  }

  function handleRestorePlan(planId: string) {
    setActiveJobId(null);
    setSelectedPlanId(planId);
    const url = new URL(window.location.href);
    url.searchParams.set("plan", planId);
    window.history.replaceState({}, "", url.toString());
  }

  return (
    <div className="min-h-screen bg-white text-[#747E88]">
      <Navbar
        savedPlanCount={sessionPlansQuery.data?.length ?? 0}
        hasActivePlan={Boolean(planQuery.data)}
        onOpenHistory={() => setHistoryOpen(true)}
      />

      {/* Signature TraveLand Hero with bottom-left sweeping curve */}
      <section
        id="planner"
        className="no-print relative overflow-hidden rounded-bl-[85px] bg-[#38424D] pt-24 pb-20 md:rounded-bl-[120px] lg:rounded-bl-[165px]"
      >
        <img
          src="/images/hero-area.jpg"
          alt="Explore India with TripMate AI"
          className="absolute inset-0 h-full w-full object-cover"
        />
        <div
          className="absolute inset-0"
          style={{ backgroundColor: "rgba(56, 66, 77, 0.32)" }}
        />

        <div className="relative z-10 mx-auto max-w-6xl px-4 sm:px-6">
          <div className="mb-8 max-w-2xl text-white">
            <span className="inline-block rounded-full bg-[#EEC41E] px-3.5 py-1 text-xs font-bold tracking-wide text-[#38424D] uppercase">
              Offline-First · Guardrail-Verified
            </span>
            <h1 className="mt-4 text-3xl font-bold leading-tight text-white sm:text-5xl">
              Explore India with Deterministic{" "}
              <span className="text-[#EEC41E]">Multi-Agent</span> Precision
            </h1>
            <p className="mt-3 text-sm leading-relaxed text-slate-100 sm:text-base">
              Four LangGraph agents grounded in curated Indian catalogs, strict INR Decimal
              budgeting, and transparent LIVE, ESTIMATE, and DEMO provenance.
            </p>
          </div>

          <TripPlannerForm
            destinations={destinationsQuery.data ?? []}
            destinationCity={destinationCity}
            onDestinationCityChange={setDestinationCity}
            isSubmitting={submitMutation.isPending}
            submitError={submitMutation.error}
            onSubmit={handleSubmit}
          />
        </div>
      </section>

      {/* Active Job Progress & Validated Plan Output */}
      {jobQuery.data || planQuery.data ? (
        <section className="mx-auto max-w-6xl space-y-6 px-4 py-12 sm:px-6">
          {jobQuery.data ? <JobProgressPanel job={jobQuery.data} /> : null}
          {planQuery.data ? <TripPlanResult detail={planQuery.data} /> : null}
        </section>
      ) : null}

      <DestinationsSection
        destinations={destinationsQuery.data ?? []}
        selectedDestination={destinationCity}
        onSelectDestination={handleSelectDestination}
      />

      <DataTrustSection />

      <PipelineShowcaseSection />

      <Footer />

      <SessionHistoryDrawer
        open={historyOpen}
        plans={sessionPlansQuery.data ?? []}
        activePlanId={resolvedPlanId}
        onClose={() => setHistoryOpen(false)}
        onSelectPlan={handleRestorePlan}
      />
    </div>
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
