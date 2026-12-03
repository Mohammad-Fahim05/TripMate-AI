import type { ApiErrorPayload, HealthResponse } from "../types/health";
import type {
  DestinationSummary,
  PlanningJobResponse,
  SessionInfoResponse,
  TripPlanCreateRequest,
  TripPlanCreateResponse,
  TripPlanDetailResponse,
} from "../types/trip";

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

async function parseErrorResponse(response: Response, fallbackMessage: string): Promise<never> {
  const headerRequestId = response.headers.get("X-Request-ID");
  let message = fallbackMessage;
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
    // Keep fallback message when body is not JSON
  }

  throw new ApiClientError(message, response.status, code, requestId);
}

export async function fetchHealth(): Promise<HealthResponse> {
  const response = await fetch(`${API_BASE_URL}/api/v1/health`, {
    method: "GET",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    return parseErrorResponse(response, `Health check failed with status ${response.status}`);
  }
  return (await response.json()) as HealthResponse;
}

export async function fetchDestinations(): Promise<DestinationSummary[]> {
  const response = await fetch(`${API_BASE_URL}/api/v1/destinations`, {
    method: "GET",
    headers: { Accept: "application/json" },
    credentials: "include",
  });
  if (!response.ok) {
    return parseErrorResponse(response, "Failed to load destinations.");
  }
  return (await response.json()) as DestinationSummary[];
}

export async function ensureSession(): Promise<SessionInfoResponse> {
  const current = await fetch(`${API_BASE_URL}/api/v1/sessions/current`, {
    method: "GET",
    headers: { Accept: "application/json" },
    credentials: "include",
  });
  if (current.ok) {
    return (await current.json()) as SessionInfoResponse;
  }

  const csrfRes = await fetch(`${API_BASE_URL}/api/v1/csrf`, {
    method: "GET",
    headers: { Accept: "application/json" },
    credentials: "include",
  });
  if (!csrfRes.ok) {
    return parseErrorResponse(csrfRes, "Failed to obtain CSRF token.");
  }
  const csrfData = (await csrfRes.json()) as { csrf_token: string };

  const created = await fetch(`${API_BASE_URL}/api/v1/sessions`, {
    method: "POST",
    headers: {
      Accept: "application/json",
      "X-CSRF-Token": csrfData.csrf_token,
    },
    credentials: "include",
  });
  if (!created.ok) {
    return parseErrorResponse(created, "Failed to initialize anonymous session.");
  }
  return (await created.json()) as SessionInfoResponse;
}

export async function submitTripPlan(
  payload: TripPlanCreateRequest
): Promise<TripPlanCreateResponse> {
  const session = await ensureSession();
  const response = await fetch(`${API_BASE_URL}/api/v1/plans`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
      "X-CSRF-Token": session.csrf_token,
    },
    credentials: "include",
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    return parseErrorResponse(response, "Failed to submit trip plan.");
  }
  return (await response.json()) as TripPlanCreateResponse;
}

export async function fetchJobStatus(jobId: string): Promise<PlanningJobResponse> {
  const response = await fetch(`${API_BASE_URL}/api/v1/jobs/${encodeURIComponent(jobId)}`, {
    method: "GET",
    headers: { Accept: "application/json" },
    credentials: "include",
  });
  if (!response.ok) {
    return parseErrorResponse(response, "Failed to fetch job status.");
  }
  return (await response.json()) as PlanningJobResponse;
}

export async function fetchTripPlan(planId: string): Promise<TripPlanDetailResponse> {
  const response = await fetch(`${API_BASE_URL}/api/v1/plans/${encodeURIComponent(planId)}`, {
    method: "GET",
    headers: { Accept: "application/json" },
    credentials: "include",
  });
  if (!response.ok) {
    return parseErrorResponse(response, "Failed to load trip plan.");
  }
  return (await response.json()) as TripPlanDetailResponse;
}
