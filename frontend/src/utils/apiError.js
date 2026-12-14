import { COPY } from "../copy/messages";

/**
 * Shared plain-English error formatting helper for all InvestTrack forms.
 * Never exposes HTTP status codes, stack traces, or technical jargon.
 */
export function formatApiError(err, fallback = "Something didn't work. Please try again.") {
  if (!err) return fallback;

  const status = err.status;
  const rawMsg = typeof err.message === "string" ? err.message : "";

  if (
    err.isColdStartTimeout ||
    err.isNetworkError ||
    status === 502 ||
    status === 503 ||
    status === 504 ||
    /failed to fetch|networkerror|load failed/i.test(rawMsg)
  ) {
    return err.isColdStartTimeout ? COPY.loader.timeout : COPY.loader.offline;
  }

  if (status >= 500) {
    return "Something went wrong on our side. Please try again in a moment.";
  }

  if (status === 429) {
    if (typeof err.retryAfter === "number" && err.retryAfter > 0) {
      const mins = Math.max(1, Math.ceil(err.retryAfter / 60));
      return `Too many attempts. Please try again in ${mins} minute${mins === 1 ? "" : "s"}.`;
    }
    return "Too many attempts. Please try again in 15 minutes.";
  }

  if (err.code === "INVALID_OTP") {
    const base = COPY.auth.wrongOtp;
    if (typeof err.attemptsLeft === "number" && err.attemptsLeft > 0) {
      return `${base} (${err.attemptsLeft} attempt${err.attemptsLeft === 1 ? "" : "s"} left)`;
    }
    return base;
  }

  if (/verification failed/i.test(rawMsg)) {
    return COPY.auth.turnstileFailed;
  }

  if (status === 401) {
    if (
      !rawMsg ||
      /invalid credentials|incorrect details|incorrect pin|invalid password/i.test(rawMsg)
    ) {
      return COPY.auth.wrongDetails;
    }
    if (/session|token|authentication required/i.test(rawMsg)) {
      return COPY.auth.sessionExpired;
    }
  }

  // Strip any accidental technical prefixes/codes from backend validation strings
  if (!rawMsg || /\b(traceback|exception|sql|mongo|jwt|csrf|cors|400|401|403|404|500)\b/i.test(rawMsg)) {
    return fallback;
  }

  return rawMsg;
}
