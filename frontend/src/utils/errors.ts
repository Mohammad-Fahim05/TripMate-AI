import { ApiClientError } from "../services/api";

export interface FriendlyErrorBanner {
  title: string;
  message: string;
  retryable: boolean;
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
    return {
      title: "Invalid Trip Request (422)",
      message: err.message || "Please review your trip dates, travelers, and cities.",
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
