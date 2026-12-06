export interface HealthResponse {
  status: "ok";
  app_name: string;
  version: string;
  environment: "development" | "staging" | "production";
  data_mode: "live" | "catalog";
  default_currency: "INR";
  llm_provider: "fake" | "gemini";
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
