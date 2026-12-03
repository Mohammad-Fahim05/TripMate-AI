import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  applyBudgetLever,
  deleteCurrentSession,
  fetchCityAttractions,
  fetchDestinations,
  fetchJobStatus,
  fetchSessionPlans,
  fetchTripPlan,
  regenerateDay,
  submitTripPlan,
  switchPlanTransport,
  updateDayActivities,
} from "../services/api";
import type {
  AttractionSummary,
  DayActivityEditItem,
  DestinationSummary,
  PlanningJobResponse,
  TripPlanCreateRequest,
  TripPlanCreateResponse,
  TripPlanDetailResponse,
  TripPlanSummaryItem,
} from "../types/trip";

export function useDestinations() {
  return useQuery<DestinationSummary[], Error>({
    queryKey: ["destinations"],
    queryFn: fetchDestinations,
    retry: false,
  });
}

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
