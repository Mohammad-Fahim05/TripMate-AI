import type { ApiErrorPayload, HealthResponse } from "../types/health";
import type {
  AttractionSummary,
  CatalogEstimateResponse,
  DayActivityEditItem,
  DestinationSummary,
  PlanningJobResponse,
  SessionInfoResponse,
  TripPlanCreateRequest,
  TripPlanCreateResponse,
  TripPlanDetailResponse,
  TripPlanSummaryItem,
} from "../types/trip";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "";

interface ExtendedApiErrorPayload extends ApiErrorPayload {
  error: ApiErrorPayload["error"] & {
    details?: Record<string, unknown>;
  };
}

export class ApiClientError extends Error {
  public readonly statusCode: number;
  public readonly code: string;
  public readonly requestId: string | null;
  public readonly details?: Record<string, unknown>;

  constructor(
    message: string,
    statusCode: number,
    code: string,
    requestId: string | null,
    details?: Record<string, unknown>
  ) {
    super(message);
    this.name = "ApiClientError";
    this.statusCode = statusCode;
    this.code = code;
    this.requestId = requestId;
    this.details = details;
  }
}

async function parseErrorResponse(response: Response, fallbackMessage: string): Promise<never> {
  const headerRequestId = response.headers.get("X-Request-ID");
  let message = fallbackMessage;
  let code = `http_${response.status}`;
  let requestId = headerRequestId;
  let details: Record<string, unknown> | undefined;

  try {
    const parsed = (await response.json()) as Partial<ExtendedApiErrorPayload>;
    if (parsed.error) {
      message = parsed.error.message || message;
      code = parsed.error.code || code;
      requestId = parsed.error.request_id ?? requestId;
      details = parsed.error.details;
    }
  } catch {
    // Keep fallback message when body is not JSON
  }

  throw new ApiClientError(message, response.status, code, requestId, details);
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

export async function fetchCityAttractions(cityId: string): Promise<AttractionSummary[]> {
  const response = await fetch(
    `${API_BASE_URL}/api/v1/destinations/${encodeURIComponent(cityId)}/attractions`,
    {
      method: "GET",
      headers: { Accept: "application/json" },
      credentials: "include",
    }
  );
  if (!response.ok) {
    return parseErrorResponse(response, "Failed to load city attractions.");
  }
  return (await response.json()) as AttractionSummary[];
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

export async function fetchSessionPlans(): Promise<TripPlanSummaryItem[]> {
  const response = await fetch(`${API_BASE_URL}/api/v1/plans`, {
    method: "GET",
    headers: { Accept: "application/json" },
    credentials: "include",
  });
  if (response.status === 401) {
    return [];
  }
  if (!response.ok) {
    return parseErrorResponse(response, "Failed to load session history.");
  }
  return (await response.json()) as TripPlanSummaryItem[];
}

export async function updateDayActivities(
  planId: string,
  dayNumber: number,
  activities: DayActivityEditItem[]
): Promise<TripPlanDetailResponse> {
  const session = await ensureSession();
  const response = await fetch(
    `${API_BASE_URL}/api/v1/plans/${encodeURIComponent(planId)}/days/${dayNumber}/activities`,
    {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
        "X-CSRF-Token": session.csrf_token,
      },
      credentials: "include",
      body: JSON.stringify({ activities }),
    }
  );
  if (!response.ok) {
    return parseErrorResponse(response, "Failed to update day activities.");
  }
  return (await response.json()) as TripPlanDetailResponse;
}

export async function regenerateDay(
  planId: string,
  dayNumber: number,
  notes: string = ""
): Promise<TripPlanDetailResponse> {
  const session = await ensureSession();
  const response = await fetch(
    `${API_BASE_URL}/api/v1/plans/${encodeURIComponent(planId)}/days/${dayNumber}/regenerate`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
        "X-CSRF-Token": session.csrf_token,
      },
      credentials: "include",
      body: JSON.stringify({ notes }),
    }
  );
  if (!response.ok) {
    return parseErrorResponse(response, "Failed to regenerate day itinerary.");
  }
  return (await response.json()) as TripPlanDetailResponse;
}

export async function switchPlanTransport(
  planId: string,
  recordId: string
): Promise<TripPlanDetailResponse> {
  const session = await ensureSession();
  const response = await fetch(
    `${API_BASE_URL}/api/v1/plans/${encodeURIComponent(planId)}/transport`,
    {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
        "X-CSRF-Token": session.csrf_token,
      },
      credentials: "include",
      body: JSON.stringify({ record_id: recordId }),
    }
  );
  if (!response.ok) {
    return parseErrorResponse(response, "Failed to switch transport mode.");
  }
  return (await response.json()) as TripPlanDetailResponse;
}

export async function switchPlanHotel(
  planId: string,
  recordId: string
): Promise<TripPlanDetailResponse> {
  const session = await ensureSession();
  const response = await fetch(
    `${API_BASE_URL}/api/v1/plans/${encodeURIComponent(planId)}/hotel`,
    {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
        "X-CSRF-Token": session.csrf_token,
      },
      credentials: "include",
      body: JSON.stringify({ record_id: recordId }),
    }
  );
  if (!response.ok) {
    return parseErrorResponse(response, "Failed to switch hotel option.");
  }
  return (await response.json()) as TripPlanDetailResponse;
}

export async function fetchCatalogEstimate(params: {
  originCity: string;
  destinationCity: string;
  nights: number;
  travelers: number;
  budgetInr: number;
  transportPreference?: string;
}): Promise<CatalogEstimateResponse | null> {
  try {
    const query = new URLSearchParams({
      origin_city: params.originCity,
      destination_city: params.destinationCity,
      nights: String(params.nights),
      travelers: String(params.travelers),
      budget_inr: String(params.budgetInr),
      transport_preference: params.transportPreference ?? "any",
    });
    const response = await fetch(
      `${API_BASE_URL}/api/v1/catalog/estimate?${query.toString()}`,
      {
        method: "GET",
        headers: { Accept: "application/json" },
      }
    );
    if (!response.ok) {
      return null;
    }
    const payload = (await response.json()) as Partial<CatalogEstimateResponse>;
    if (
      typeof payload.recommended_tier !== "string" ||
      !Array.isArray(payload.tier_estimates)
    ) {
      return null;
    }
    return payload as CatalogEstimateResponse;
  } catch {
    return null;
  }
}

export async function applyBudgetLever(
  planId: string,
  leverId: string
): Promise<TripPlanDetailResponse> {
  const session = await ensureSession();
  const response = await fetch(
    `${API_BASE_URL}/api/v1/plans/${encodeURIComponent(planId)}/apply-lever`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
        "X-CSRF-Token": session.csrf_token,
      },
      credentials: "include",
      body: JSON.stringify({ lever_id: leverId }),
    }
  );
  if (!response.ok) {
    return parseErrorResponse(response, "Failed to apply budget lever.");
  }
  return (await response.json()) as TripPlanDetailResponse;
}

export async function deleteCurrentSession(): Promise<void> {
  const currentRes = await fetch(`${API_BASE_URL}/api/v1/sessions/current`, {
    method: "GET",
    headers: { Accept: "application/json" },
    credentials: "include",
  });
  if (currentRes.status === 401) {
    return;
  }
  if (!currentRes.ok) {
    return parseErrorResponse(currentRes, "Failed to inspect active session.");
  }
  const session = (await currentRes.json()) as SessionInfoResponse;
  const response = await fetch(`${API_BASE_URL}/api/v1/sessions/current`, {
    method: "DELETE",
    headers: {
      Accept: "application/json",
      "X-CSRF-Token": session.csrf_token,
    },
    credentials: "include",
  });
  if (!response.ok && response.status !== 204) {
    return parseErrorResponse(response, "Failed to delete session data.");
  }
}
