import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { HealthStatusCard } from "./components/HealthStatusCard";

export function AppShell() {
  return (
    <main className="mx-auto min-h-screen max-w-4xl px-6 py-12">
      <header className="mb-8 space-y-2">
        <span className="inline-flex items-center rounded-full border border-emerald-500/30 bg-emerald-500/10 px-3 py-1 text-xs font-medium text-emerald-300">
          Phase 1 Skeleton · Offline-First Architecture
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
