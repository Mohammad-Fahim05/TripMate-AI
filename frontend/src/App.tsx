import { QueryClient, QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { AuthPage } from "./components/AuthPage";
import { Footer } from "./components/Footer";
import { JobProgressPanel } from "./components/JobProgressPanel";
import { Navbar } from "./components/Navbar";
import { SessionHistoryDrawer } from "./components/SessionHistoryDrawer";
import { TripPlanResult } from "./components/TripPlanResult";
import { TripPlannerForm } from "./components/TripPlannerForm";
import { useAuth } from "./hooks/useAuth";
import {
  useDeleteCurrentSession,
  useJobPolling,
  useSessionPlans,
  useSubmitTripPlan,
  useTripPlan,
} from "./hooks/useTripPlanner";
import type { TripPlanCreateRequest } from "./types/trip";

function AppShell() {
  const queryClient = useQueryClient();
  const [destinationCity, setDestinationCity] = useState("Jaipur");
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [selectedPlanId, setSelectedPlanId] = useState<string | null>(() => {
    const params = new URLSearchParams(window.location.search);
    return params.get("plan");
  });
  const [historyOpen, setHistoryOpen] = useState(false);
  const [authMode, setAuthMode] = useState<"login" | "signup" | null>(null);
  const [deleteSuccessMessage, setDeleteSuccessMessage] = useState<string | null>(null);
  const resultRef = useRef<HTMLDivElement | null>(null);

  const { user, signupMutation, loginMutation, logoutMutation } = useAuth();
  const sessionPlansQuery = useSessionPlans();
  const submitMutation = useSubmitTripPlan();
  const deleteSessionMutation = useDeleteCurrentSession();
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

  function openAuthMode(nextMode: "login" | "signup") {
    signupMutation.reset();
    loginMutation.reset();
    setAuthMode(nextMode);
  }

  function handleSubmit(payload: TripPlanCreateRequest) {
    setActiveJobId(null);
    setSelectedPlanId(null);
    setDeleteSuccessMessage(null);
    submitMutation.mutate(payload, {
      onSuccess: (res) => {
        setActiveJobId(res.job_id);
        requestAnimationFrame(() => {
          if (resultRef.current && typeof resultRef.current.scrollIntoView === "function") {
            resultRef.current.scrollIntoView({ behavior: "smooth" });
          }
        });
      },
    });
  }

  function handleDeleteSession() {
    setDeleteSuccessMessage(null);
    deleteSessionMutation.mutate(undefined, {
      onSuccess: () => {
        setActiveJobId(null);
        setSelectedPlanId(null);
        setDeleteSuccessMessage("Your session data has been permanently deleted.");
        const url = new URL(window.location.href);
        url.searchParams.delete("plan");
        window.history.replaceState({}, "", url.toString());
      },
    });
  }

  function handleLogout() {
    logoutMutation.mutate(undefined, {
      onSuccess: () => {
        setActiveJobId(null);
        setSelectedPlanId(null);
        setAuthMode(null);
        const url = new URL(window.location.href);
        url.searchParams.delete("plan");
        window.history.replaceState({}, "", url.toString());
      },
    });
  }

  function handleRestorePlan(planId: string) {
    setActiveJobId(null);
    setSelectedPlanId(planId);
    setAuthMode(null);
    const url = new URL(window.location.href);
    url.searchParams.set("plan", planId);
    window.history.replaceState({}, "", url.toString());
  }

  return (
    <div className="min-h-screen overflow-x-hidden bg-white text-[#747E88]">
      <Navbar
        savedPlanCount={sessionPlansQuery.data?.length ?? 0}
        hasActivePlan={Boolean(planQuery.data)}
        user={user}
        onOpenLogin={() => openAuthMode("login")}
        onOpenSignup={() => openAuthMode("signup")}
        onLogout={handleLogout}
        isLoggingOut={logoutMutation.isPending}
        onOpenHistory={() => {
          setDeleteSuccessMessage(null);
          setHistoryOpen(true);
        }}
      />

      {authMode ? (
        <main className="min-h-[75vh] bg-[#38424D]">
          <AuthPage
            mode={authMode}
            onModeChange={(nextMode) => openAuthMode(nextMode)}
            onBackToPlanner={() => setAuthMode(null)}
            isSubmitting={signupMutation.isPending || loginMutation.isPending}
            submitError={
              authMode === "signup" ? signupMutation.error : loginMutation.error
            }
            onLogin={(payload) => {
              loginMutation.mutate(payload, {
                onSuccess: () => {
                  setAuthMode(null);
                },
              });
            }}
            onSignup={(payload) => {
              signupMutation.mutate(payload, {
                onSuccess: () => {
                  setAuthMode(null);
                },
              });
            }}
          />
        </main>
      ) : (
        <>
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
                  Smart India Trip Planner
                </span>
                <h1 className="mt-4 text-3xl font-bold leading-tight text-white sm:text-5xl">
                  Plan a Realistic,{" "}
                  <span className="text-[#EEC41E]">Budget-Checked</span> India Trip in Minutes
                </h1>
                <p className="mt-3 text-sm leading-relaxed text-slate-100 sm:text-base">
                  Real flight &amp; hotel quotes, Geoapify attractions, and Open-Meteo weather with
                  honest INR totals.
                </p>
              </div>

              <TripPlannerForm
                destinationCity={destinationCity}
                onDestinationCityChange={setDestinationCity}
                isSubmitting={submitMutation.isPending}
                submitError={submitMutation.error}
                onSubmit={handleSubmit}
              />
            </div>
          </section>

          {/* Active Job Progress & Validated Plan Output immediately below planner form */}
          <div ref={resultRef} id="trip-results" className="scroll-mt-20">
            {jobQuery.data || jobQuery.error || planQuery.data ? (
              <section className="mx-auto max-w-6xl space-y-6 px-4 py-12 sm:px-6">
                {jobQuery.data || jobQuery.error ? (
                  <JobProgressPanel
                    job={jobQuery.data}
                    error={jobQuery.error}
                    onRetry={() => {
                      if (jobQuery.error) {
                        void jobQuery.refetch();
                      } else {
                        submitMutation.reset();
                      }
                    }}
                  />
                ) : null}
                {planQuery.data ? <TripPlanResult detail={planQuery.data} /> : null}
              </section>
            ) : null}
          </div>
        </>
      )}

      <Footer />

      <SessionHistoryDrawer
        open={historyOpen}
        plans={sessionPlansQuery.data ?? []}
        activePlanId={resolvedPlanId}
        userEmail={user?.email ?? null}
        onClose={() => setHistoryOpen(false)}
        onSelectPlan={handleRestorePlan}
        onDeleteSession={handleDeleteSession}
        isDeleting={deleteSessionMutation.isPending}
        deleteSuccessMessage={deleteSuccessMessage}
        deleteError={deleteSessionMutation.error?.message ?? null}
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
