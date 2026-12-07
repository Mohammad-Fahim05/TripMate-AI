import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import {
  applyBudgetLever,
  deleteCurrentSession,
  fetchCityAttractions,
  fetchJobStatus,
  fetchSessionPlans,
  fetchTripPlan,
  regenerateDay,
  submitTripPlan,
  switchPlanHotel,
  switchPlanTransport,
  updateDayActivities,
} from "../services/api";
import type {
  AttractionSummary,
  DayActivityEditItem,
  PlanningJobResponse,
  TripPlanCreateRequest,
  TripPlanCreateResponse,
  TripPlanDetailResponse,
  TripPlanSummaryItem,
} from "../types/trip";

export function useCityAttractions(cityId: string | null) {
  return useQuery<AttractionSummary[], Error>({
    queryKey: ["city-attractions", cityId],
    queryFn: () => fetchCityAttractions(cityId ?? ""),
    enabled: Boolean(cityId),
    retry: false,
  });
}

export function useSessionPlans() {
  return useQuery<TripPlanSummaryItem[], Error>({
    queryKey: ["session-plans"],
    queryFn: fetchSessionPlans,
    retry: false,
  });
}

export function useSubmitTripPlan() {
  return useMutation<TripPlanCreateResponse, Error, TripPlanCreateRequest>({
    mutationFn: submitTripPlan,
  });
}

const POLLING_BACKOFF_STEPS_MS = [500, 1000, 1500, 2000] as const;

/** Exponential job polling backoff: 500 -> 1000 -> 1500 -> 2000ms cap, stopping on terminal status. */
export function computeJobPollingDelay(pollAttempt: number, status?: string): number | false {
  if (status === "completed" || status === "failed") {
    return false;
  }
  const index = Math.min(Math.max(0, pollAttempt), POLLING_BACKOFF_STEPS_MS.length - 1);
  return POLLING_BACKOFF_STEPS_MS[index];
}

export function useJobPolling(jobId: string | null) {
  const pollAttemptRef = useRef(0);

  useEffect(() => {
    pollAttemptRef.current = 0;
  }, [jobId]);

  return useQuery<PlanningJobResponse, Error>({
    queryKey: ["planning-job", jobId],
    queryFn: () => fetchJobStatus(jobId ?? ""),
    enabled: Boolean(jobId),
    refetchInterval: (query) => {
      const delay = computeJobPollingDelay(pollAttemptRef.current, query.state.data?.status);
      if (delay !== false) {
        pollAttemptRef.current += 1;
      }
      return delay;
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

export function useUpdateDayActivities() {
  const queryClient = useQueryClient();
  return useMutation<
    TripPlanDetailResponse,
    Error,
    { planId: string; dayNumber: number; activities: DayActivityEditItem[] }
  >({
    mutationFn: ({ planId, dayNumber, activities }) =>
      updateDayActivities(planId, dayNumber, activities),
    onSuccess: (updated) => {
      queryClient.setQueryData(["trip-plan", updated.id], updated);
      void queryClient.invalidateQueries({ queryKey: ["session-plans"] });
    },
  });
}

export function useRegenerateDay() {
  const queryClient = useQueryClient();
  return useMutation<
    TripPlanDetailResponse,
    Error,
    { planId: string; dayNumber: number; notes?: string }
  >({
    mutationFn: ({ planId, dayNumber, notes }) => regenerateDay(planId, dayNumber, notes ?? ""),
    onSuccess: (updated) => {
      queryClient.setQueryData(["trip-plan", updated.id], updated);
      void queryClient.invalidateQueries({ queryKey: ["session-plans"] });
    },
  });
}

export function useSwitchTransport() {
  const queryClient = useQueryClient();
  return useMutation<TripPlanDetailResponse, Error, { planId: string; recordId: string }>({
    mutationFn: ({ planId, recordId }) => switchPlanTransport(planId, recordId),
    onSuccess: (updated) => {
      queryClient.setQueryData(["trip-plan", updated.id], updated);
      void queryClient.invalidateQueries({ queryKey: ["session-plans"] });
    },
  });
}

export function useSwitchHotel() {
  const queryClient = useQueryClient();
  return useMutation<TripPlanDetailResponse, Error, { planId: string; recordId: string }>({
    mutationFn: ({ planId, recordId }) => switchPlanHotel(planId, recordId),
    onSuccess: (updated) => {
      queryClient.setQueryData(["trip-plan", updated.id], updated);
      void queryClient.invalidateQueries({ queryKey: ["session-plans"] });
    },
  });
}

export function useApplyBudgetLever() {
  const queryClient = useQueryClient();
  return useMutation<TripPlanDetailResponse, Error, { planId: string; leverId: string }>({
    mutationFn: ({ planId, leverId }) => applyBudgetLever(planId, leverId),
    onSuccess: (updated) => {
      queryClient.setQueryData(["trip-plan", updated.id], updated);
      void queryClient.invalidateQueries({ queryKey: ["session-plans"] });
    },
  });
}

export function useDeleteCurrentSession() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, void>({
    mutationFn: () => deleteCurrentSession(),
    onSuccess: () => {
      queryClient.setQueryData(["session-plans"], []);
      queryClient.removeQueries({ queryKey: ["trip-plan"] });
      queryClient.removeQueries({ queryKey: ["planning-job"] });
    },
  });
}
