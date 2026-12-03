export interface HealthResponse {
  status: "ok";
  app_name: string;
  version: string;
  environment: "development" | "staging" | "production";
  data_mode: "offline_json";
  default_currency: "INR";
  llm_provider: "fake" | "gemini" | "groq" | "ollama";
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
