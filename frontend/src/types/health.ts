interface ProviderHealthStatus {
  status: "ok" | "degraded" | "idle";
  last_success_at: string;
  last_error?: string | null;
}

export interface HealthResponse {
  status: "ok";
  app_name: string;
  version: string;
  environment: "development" | "staging" | "production";
  data_mode: "live" | "fixture";
  default_currency: "INR";
  llm_provider: "fake" | "gemini";
  providers?: Record<string, ProviderHealthStatus>;
  remaining_serpapi_quota?: number;
  serpapi_monthly_used?: number;
  serpapi_monthly_limit?: number;
  request_id: string | null;
  timestamp_utc: string;
}

export interface ApiErrorPayload {
  error: {
    code: string;
    message: string;
    request_id: string | null;
  };
}
