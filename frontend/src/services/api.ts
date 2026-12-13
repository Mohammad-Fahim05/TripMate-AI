import type { ApiErrorPayload } from "../types/health";
import type {
  AttractionSummary,
  DayActivityEditItem,
  LoginPayload,
  PlanningJobResponse,
  SessionInfoResponse,
  SignupPayload,
  TripPlanCreateRequest,
  TripPlanCreateResponse,
  TripPlanDetailResponse,
  TripPlanSummaryItem,
  UserPublic,
} from "../types/trip";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "";

type ApiErrorDetails = Record<string, unknown> | unknown[];

interface ExtendedApiErrorPayload extends ApiErrorPayload {
  error: ApiErrorPayload["error"] & {
    details?: ApiErrorDetails;
  };
  detail?: ApiErrorDetails | string;
}

export class ApiClientError extends Error {
  public readonly statusCode: number;
  public readonly code: string;
  public readonly requestId: string | null;
  public readonly details?: ApiErrorDetails;

  constructor(
    message: string,
    statusCode: number,
    code: string,
    requestId: string | null,
    details?: ApiErrorDetails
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
  let details: ApiErrorDetails | undefined;

  try {
    const parsed = (await response.json()) as Partial<ExtendedApiErrorPayload>;
    if (parsed.error) {
      message = parsed.error.message || message;
      code = parsed.error.code || code;
      requestId = parsed.error.request_id ?? requestId;
      details = parsed.error.details;
    } else if (parsed.detail !== undefined) {
      if (typeof parsed.detail === "string") {
        message = parsed.detail || message;
      } else if (Array.isArray(parsed.detail) || typeof parsed.detail === "object") {
        details = parsed.detail;
      }
    }
  } catch {
    // Keep fallback message when body is not JSON
  }

  throw new ApiClientError(message, response.status, code, requestId, details);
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

async function ensureSession(): Promise<SessionInfoResponse> {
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

function normalizeTripPlanPayload(payload: TripPlanCreateRequest): Record<string, unknown> {
  const normalizedPrefs = Array.isArray(payload.preferences)
    ? payload.preferences.map((item) => item.trim()).filter(Boolean)
    : typeof payload.preferences === "string"
      ? payload.preferences
          .split(",")
          .map((item) => item.trim())
          .filter(Boolean)
      : [];

  const resolvedTier = (payload.hotel_tier || payload.stay_tier || "budget").trim().toLowerCase();
  const resolvedContinue = Boolean(payload.continue_anyway || payload.allow_over_budget);
  const trimmedPrompt = payload.prompt?.trim() ?? "";

  if (trimmedPrompt) {
    return {
      prompt: trimmedPrompt,
      stay_tier: resolvedTier,
      transport_preference: payload.transport_preference,
      pace: payload.pace,
      continue_anyway: resolvedContinue,
      notes: payload.notes.trim(),
    };
  }

  const originVal = (payload.origin || payload.origin_city || "").trim();
  const destVal = (payload.destination || payload.destination_city || "").trim();
  const travelersVal = payload.passengers ?? payload.travelers ?? payload.num_travelers;
  const budgetVal = payload.budget_inr ?? payload.total_budget_inr;

  return {
    origin: originVal,
    origin_city: originVal,
    destination: destVal,
    destination_city: destVal,
    start_date: payload.start_date.trim(),
    end_date: payload.end_date.trim(),
    passengers: travelersVal,
    num_travelers: travelersVal,
    budget_inr: typeof budgetVal === "string" ? budgetVal.trim() : budgetVal,
    total_budget_inr: typeof budgetVal === "string" ? budgetVal.trim() : budgetVal,
    preferences: normalizedPrefs,
    stay_tier: resolvedTier,
    transport_preference: payload.transport_preference,
    allowed_modes: payload.allowed_modes,
    pace: payload.pace,
    continue_anyway: resolvedContinue,
    notes: payload.notes.trim(),
  };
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
    body: JSON.stringify(normalizeTripPlanPayload(payload)),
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

async function ensureCsrfToken(): Promise<string> {
  const csrfRes = await fetch(`${API_BASE_URL}/api/v1/csrf`, {
    method: "GET",
    headers: { Accept: "application/json" },
    credentials: "include",
  });
  if (!csrfRes.ok) {
    return parseErrorResponse(csrfRes, "Failed to obtain CSRF token.");
  }
  const data = (await csrfRes.json()) as { csrf_token: string };
  return data.csrf_token;
}

export async function fetchCurrentUser(): Promise<UserPublic | null> {
  try {
    const response = await fetch(`${API_BASE_URL}/api/v1/auth/me`, {
      method: "GET",
      headers: { Accept: "application/json" },
      credentials: "include",
    });
    if (!response.ok) {
      return null;
    }
    const raw = (await response.json()) as Partial<UserPublic> & { user?: null };
    if ("user" in raw && raw.user === null) {
      return null;
    }
    if (typeof raw.id === "string" && typeof raw.email === "string" && typeof raw.full_name === "string") {
      return raw as UserPublic;
    }
    return null;
  } catch {
    return null;
  }
}

export async function signupUser(payload: SignupPayload): Promise<UserPublic> {
  const csrfToken = await ensureCsrfToken();
  const response = await fetch(`${API_BASE_URL}/api/v1/auth/signup`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
      "X-CSRF-Token": csrfToken,
    },
    credentials: "include",
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    return parseErrorResponse(response, "Failed to create account.");
  }
  return (await response.json()) as UserPublic;
}

export async function loginUser(payload: LoginPayload): Promise<UserPublic> {
  const csrfToken = await ensureCsrfToken();
  const response = await fetch(`${API_BASE_URL}/api/v1/auth/login`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
      "X-CSRF-Token": csrfToken,
    },
    credentials: "include",
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    return parseErrorResponse(response, "Failed to log in.");
  }
  return (await response.json()) as UserPublic;
}

export async function logoutUser(): Promise<void> {
  const csrfToken = await ensureCsrfToken();
  const response = await fetch(`${API_BASE_URL}/api/v1/auth/logout`, {
    method: "POST",
    headers: {
      Accept: "application/json",
      "X-CSRF-Token": csrfToken,
    },
    credentials: "include",
  });
  if (!response.ok && response.status !== 204) {
    return parseErrorResponse(response, "Failed to log out.");
  }
}
