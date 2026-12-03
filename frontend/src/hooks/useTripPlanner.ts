import { useMutation, useQuery } from "@tanstack/react-query";
import {
  fetchDestinations,
  fetchJobStatus,
  fetchTripPlan,
  submitTripPlan,
} from "../services/api";
import type {
  DestinationSummary,
  PlanningJobResponse,
  TripPlanCreateRequest,
  TripPlanCreateResponse,
  TripPlanDetailResponse,
} from "../types/trip";

export function useDestinations() {
  return useQuery<DestinationSummary[], Error>({
    queryKey: ["destinations"],
    queryFn: fetchDestinations,
    retry: false,
  });
}

export function useSubmitTripPlan() {
  return useMutation<TripPlanCreateResponse, Error, TripPlanCreateRequest>({
    mutationFn: submitTripPlan,
  });
}

export function useJobPolling(jobId: string | null) {
  return useQuery<PlanningJobResponse, Error>({
    queryKey: ["planning-job", jobId],
    queryFn: () => fetchJobStatus(jobId ?? ""),
    enabled: Boolean(jobId),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      if (status === "completed" || status === "failed") {
        return false;
      }
      return 350;
    },
    retry: false,
  });
}

export function useTripPlan(planId: string | null) {
  return useQuery<TripPlanDetailResponse, Error>({
    queryKey: ["trip-plan", planId],
    queryFn: () => fetchTripPlan(planId ?? ""),
    enabled: Boolean(planId),
    retry: false,
  });
}
