import type { ApiErrorPayload, HealthResponse } from "../types/health";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "";

export class ApiClientError extends Error {
  public readonly statusCode: number;
  public readonly code: string;
  public readonly requestId: string | null;

  constructor(message: string, statusCode: number, code: string, requestId: string | null) {
    super(message);
    this.name = "ApiClientError";
    this.statusCode = statusCode;
    this.code = code;
    this.requestId = requestId;
  }
}

export async function fetchHealth(): Promise<HealthResponse> {
  const response = await fetch(`${API_BASE_URL}/api/v1/health`, {
    method: "GET",
    headers: {
      Accept: "application/json",
    },
  });

  const headerRequestId = response.headers.get("X-Request-ID");

  if (!response.ok) {
    let message = `Health check failed with status ${response.status}`;
    let code = `http_${response.status}`;
    let requestId = headerRequestId;

    try {
      const parsed = (await response.json()) as Partial<ApiErrorPayload>;
      if (parsed.error) {
        message = parsed.error.message || message;
        code = parsed.error.code || code;
        requestId = parsed.error.request_id ?? requestId;
      }
    } catch {
      // Keep fallback message when response body is not JSON
    }

    throw new ApiClientError(message, response.status, code, requestId);
  }

  return (await response.json()) as HealthResponse;
}
