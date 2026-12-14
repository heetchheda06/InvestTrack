/**
 * Shared API error formatting helper for all InvestTrack forms.
 * Maps HTTP 4xx errors cleanly without triggering "reconnecting" states.
 */
export function formatApiError(err, fallback = "Something went wrong. Please try again.") {
  if (!err) return fallback;

  const status = err.status;

  if (err.isColdStartTimeout || err.isNetworkError || status === 502 || status === 503 || status === 504) {
    return err.message && err.isColdStartTimeout
      ? err.message
      : "Unable to reach the server. Please check your connection and try again.";
  }

  if (status === 429) {
    if (typeof err.retryAfter === "number" && err.retryAfter > 0) {
      const mins = Math.floor(err.retryAfter / 60);
      const secs = err.retryAfter % 60;
      const base = err.message || "Too many failed attempts.";
      return base.includes("Locked") ? base : `${base} Try again in ${mins}m ${secs}s.`;
    }
    return err.message || "Too many attempts. Please wait and try again.";
  }

  if (err.code === "INVALID_OTP") {
    const base = "That code is incorrect or has expired. Check the code or request a new one.";
    if (typeof err.attemptsLeft === "number" && err.attemptsLeft > 0) {
      return `${base} (${err.attemptsLeft} attempt${err.attemptsLeft === 1 ? "" : "s"} left)`;
    }
    return base;
  }

  if (status === 401 && (!err.message || err.message === "Invalid credentials." || err.message === "Incorrect details")) {
    return "Incorrect details";
  }

  return err.message || fallback;
}
