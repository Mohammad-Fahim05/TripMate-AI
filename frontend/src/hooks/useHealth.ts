import { useQuery } from "@tanstack/react-query";
import { fetchHealth } from "../services/api";
import type { HealthResponse } from "../types/health";

export function useHealth() {
  return useQuery<HealthResponse, Error>({
    queryKey: ["health"],
    queryFn: fetchHealth,
    retry: false,
  });
}
