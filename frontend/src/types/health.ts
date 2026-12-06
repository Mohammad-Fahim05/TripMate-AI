export interface ProviderHealthStatus {
  status: "ok" | "degraded" | "idle";
  last_success_at: string;
  last_error?: string | null;
}

export interface HealthResponse {
  status: "ok";
  app_name: string;
  version: string;
  environment: "development" | "staging" | "production";
  data_mode: "live" | "catalog";
  default_currency: "INR";
  llm_provider: "fake" | "gemini";
  providers?: Record<string, ProviderHealthStatus>;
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
