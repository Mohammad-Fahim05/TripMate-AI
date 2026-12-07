import { ApiClientError } from "../services/api";

export interface FriendlyErrorBanner {
  title: string;
  message: string;
  retryable: boolean;
}

function formatValidationIssue(issue: unknown): string | null {
  if (!issue || typeof issue !== "object") {
    return null;
  }
  const rec = issue as { loc?: unknown; msg?: unknown };
  const msg = typeof rec.msg === "string" ? rec.msg.trim() : "";
  if (!msg) {
    return null;
  }
  if (Array.isArray(rec.loc)) {
    const fieldParts = rec.loc
      .map((part) => String(part))
      .filter((part) => part !== "body" && part !== "query" && part !== "path");
    if (fieldParts.length > 0) {
      return `${fieldParts.join(".")}: ${msg}`;
    }
  }
  return msg;
}

function extract422DetailsMessage(err: ApiClientError): string | null {
  const { details } = err;
  if (!details) {
    return null;
  }

  const issueArray = Array.isArray(details)
    ? details
    : Array.isArray((details as { detail?: unknown }).detail)
      ? ((details as { detail: unknown[] }).detail)
      : null;

  if (issueArray && issueArray.length > 0) {
    const formatted = issueArray
      .map(formatValidationIssue)
      .filter((item): item is string => Boolean(item));
    if (formatted.length > 0) {
      return formatted.join("; ");
    }
  }

  if (!Array.isArray(details)) {
    const rec = details as {
      missing_fields?: unknown;
      invalid_fields?: unknown;
    };
    const parts: string[] = [];
    if (Array.isArray(rec.missing_fields) && rec.missing_fields.length > 0) {
      parts.push(`Missing: ${rec.missing_fields.map(String).join(", ")}`);
    }
    if (rec.invalid_fields && typeof rec.invalid_fields === "object") {
      for (const [k, v] of Object.entries(rec.invalid_fields as Record<string, unknown>)) {
        parts.push(`${k}: ${String(v)}`);
      }
    }
    if (parts.length > 0) {
      return parts.join("; ");
    }
  }

  return null;
}

/** Map API / network errors into actionable user-facing banners with Retry metadata. */
export function formatUserFriendlyError(err: Error): FriendlyErrorBanner {
  if (!(err instanceof ApiClientError)) {
    const raw = err.message || "";
    const isOffline =
      err.name === "TypeError" || /failed to fetch|network|load failed|fetch/i.test(raw);
    return {
      title: isOffline ? "Backend Offline or Unreachable" : "Connection Error",
      message: isOffline
        ? "Could not connect to the TripMate server. Confirm the backend is running and try again."
        : raw || "Unexpected network error. Please try again.",
      retryable: true,
    };
  }

  if (err.statusCode === 429 || err.code === "rate_limit_exceeded") {
    return {
      title: "Rate-Limit Cooldown",
      message: err.message || "Too many requests right now. Wait a few seconds and retry.",
      retryable: true,
    };
  }

  if (err.statusCode === 422) {
    const detailed = extract422DetailsMessage(err);
    const genericMsg = err.message && err.message !== "Request validation failed." ? err.message : "";
    const message =
      detailed || genericMsg || "Please review your trip dates, travelers, and cities.";
    return {
      title: "Invalid Trip Request (422)",
      message,
      retryable: false,
    };
  }

  if (err.statusCode >= 500) {
    return {
      title: "Server Error (500)",
      message: err.message || "Our planning service ran into a temporary issue. Please retry.",
      retryable: true,
    };
  }

  return {
    title: "Request Failed",
    message: err.message || "Unable to complete your request.",
    retryable: true,
  };
}
