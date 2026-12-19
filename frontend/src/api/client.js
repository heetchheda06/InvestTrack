const BASE_URL = import.meta.env.VITE_API_BASE_URL || "/api";
const WAKE_RETRY_STATUSES = new Set([502, 503, 504]);
const DEFAULT_WAKE_BUDGET_MS = 90000;
let memoryCsrfToken = "";
let activeProfileId = localStorage.getItem("investtrack_active_profile_id") || "";
const swrCache = new Map();
const inFlightRequests = new Map();

export function clearApiCache() {
  swrCache.clear();
  inFlightRequests.clear();
}

export function getCachedSnapshot(path) {
  const key = `${activeProfileId}:${path}`;
  return swrCache.get(key)?.data ?? null;
}

export function setActiveProfileId(id) {
  const next = id ? String(id) : "";
  if (next !== activeProfileId) {
    clearApiCache();
  }
  activeProfileId = next;
  if (activeProfileId) {
    localStorage.setItem("investtrack_active_profile_id", activeProfileId);
  } else {
    localStorage.removeItem("investtrack_active_profile_id");
  }
}

export function getActiveProfileId() {
  return activeProfileId;
}

function getCookie(name) {
  const match = document.cookie
    .split("; ")
    .find((row) => row.startsWith(`${name}=`));
  return match ? decodeURIComponent(match.split("=")[1]) : "";
}

function getCsrfToken() {
  return memoryCsrfToken || getCookie("investtrack_csrf");
}

async function singleFetch(path, fetchOptions, headers, timeoutMs) {
  const controller = timeoutMs ? new AbortController() : null;
  const timer = timeoutMs
    ? setTimeout(() => controller.abort(), timeoutMs)
    : null;
  try {
    return await fetch(`${BASE_URL}${path}`, {
      ...fetchOptions,
      headers,
      credentials: "include",
      signal: controller ? controller.signal : undefined,
    });
  } finally {
    if (timer) clearTimeout(timer);
  }
}

async function request(path, options = {}) {
  const {
    timeoutMs,
    retryColdStart,
    maxWakeMs,
    ...fetchOptions
  } = options;
  const method = (fetchOptions.method || "GET").toUpperCase();
  const shouldRetry =
    retryColdStart !== undefined ? retryColdStart : method === "GET";
  const wakeBudget =
    maxWakeMs ??
    (typeof window !== "undefined" && window.__INVESTTRACK_WAKE_BUDGET_MS) ??
    (path === "/auth/me" ? DEFAULT_WAKE_BUDGET_MS : 30000);

  const headers = { ...(fetchOptions.headers || {}) };
  if (activeProfileId && !path.startsWith("/auth/") && !path.startsWith("/profiles")) {
    headers["X-Profile-Id"] = activeProfileId;
  }
  if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
    const csrf = getCsrfToken();
    if (csrf) headers["X-CSRF-Token"] = csrf;
  }

  const startedAt = Date.now();
  let wakingNotified = false;
  const slowTimer = shouldRetry
    ? setTimeout(() => {
        wakingNotified = true;
        window.dispatchEvent(
          new CustomEvent("investtrack:server-waking", { detail: { waking: true } })
        );
      }, 3000)
    : null;

  const backoffSchedule = [2000, 4000, 6000, 8000, 10000];
  let attempt = 0;
  let immediateNetFailures = 0;
  let res;

  try {
    while (true) {
      const attemptStart = Date.now();
      const attemptTimeout = timeoutMs || (shouldRetry ? 15000 : undefined);
      try {
        res = await singleFetch(path, fetchOptions, headers, attemptTimeout);
        if (shouldRetry && WAKE_RETRY_STATUSES.has(res.status)) {
          const elapsed = Date.now() - startedAt;
          if (elapsed < wakeBudget) {
            if (!wakingNotified && elapsed >= 3000) {
              wakingNotified = true;
              window.dispatchEvent(
                new CustomEvent("investtrack:server-waking", { detail: { waking: true } })
              );
            }
            const delay = Math.min(
              backoffSchedule[Math.min(attempt, backoffSchedule.length - 1)],
              Math.max(250, wakeBudget - elapsed)
            );
            attempt += 1;
            await new Promise((r) => setTimeout(r, delay));
            continue;
          }
          const timeoutErr = new Error("Server is taking too long");
          timeoutErr.status = res.status;
          timeoutErr.isColdStartTimeout = true;
          throw timeoutErr;
        }
        break;
      } catch (err) {
        if (err?.isColdStartTimeout) throw err;
        const isAbort = err?.name === "AbortError";
        const isNetwork = err instanceof TypeError;
        const elapsed = Date.now() - startedAt;
        const attemptDuration = Date.now() - attemptStart;

        if (!shouldRetry || (!isAbort && !isNetwork)) {
          if (isAbort || isNetwork) {
            const netErr = new Error(
              err?.message || "Unable to reach the server. Please check your connection."
            );
            netErr.isNetworkError = true;
            throw netErr;
          }
          throw err;
        }
        if (isNetwork && !isAbort && attemptDuration < 500) {
          immediateNetFailures += 1;
          if (immediateNetFailures >= 2 && !wakingNotified) {
            const netErr = new Error(
              err?.message || "Unable to reach the server. Please check your connection."
            );
            netErr.isNetworkError = true;
            throw netErr;
          }
        }
        if (!wakingNotified && elapsed >= 3000) {
          wakingNotified = true;
          window.dispatchEvent(
            new CustomEvent("investtrack:server-waking", { detail: { waking: true } })
          );
        }
        if (elapsed >= wakeBudget) {
          const timeoutErr = new Error("Server is taking too long");
          timeoutErr.isColdStartTimeout = true;
          throw timeoutErr;
        }
        const delay = Math.min(
          backoffSchedule[Math.min(attempt, backoffSchedule.length - 1)],
          Math.max(250, wakeBudget - elapsed)
        );
        attempt += 1;
        await new Promise((r) => setTimeout(r, delay));
      }
    }
  } finally {
    if (slowTimer) clearTimeout(slowTimer);
    if (wakingNotified) {
      window.dispatchEvent(
        new CustomEvent("investtrack:server-waking", { detail: { waking: false } })
      );
    }
  }

  if (!res.ok) {
    if (res.status === 401 && !path.startsWith("/auth/") && !options._retriedRefresh) {
      try {
        const refreshRes = await fetch(`${BASE_URL}/auth/refresh`, {
          method: "POST",
          credentials: "include",
        });
        if (refreshRes.ok) {
          const rData = await refreshRes.json();
          if (rData?.csrf_token) memoryCsrfToken = rData.csrf_token;
          return request(path, { ...options, _retriedRefresh: true });
        }
      } catch {
        // fall through to session expired
      }
    }
    if (res.status === 401 && !path.startsWith("/auth/")) {
      window.dispatchEvent(new Event("investtrack:session-expired"));
    }
    let message = `Request failed (${res.status})`;
    let errorCode = null;
    let attemptsLeft = null;
    try {
      const data = await res.json();
      if (typeof data.code === "string") errorCode = data.code;
      if (typeof data.attempts_left === "number") attemptsLeft = data.attempts_left;
      if (typeof data.detail === "string") {
        message = data.detail;
      } else if (data.detail && typeof data.detail === "object" && !Array.isArray(data.detail)) {
        if (typeof data.detail.message === "string") message = data.detail.message;
        if (typeof data.detail.code === "string") errorCode = data.detail.code;
        if (typeof data.detail.attempts_left === "number") attemptsLeft = data.detail.attempts_left;
      } else if (Array.isArray(data.detail)) {
        message = data.detail
          .map((item) => `${item.loc?.slice(1).join(".") || "field"}: ${item.msg}`)
          .join("; ");
      } else if (typeof data.message === "string") {
        message = data.message;
      }
    } catch {
      // ignore json parse error
    }
    const err = new Error(message);
    err.status = res.status;
    if (errorCode) err.code = errorCode;
    if (attemptsLeft !== null) err.attemptsLeft = attemptsLeft;
    const retryAfter = res.headers.get("Retry-After");
    if (retryAfter) err.retryAfter = Number(retryAfter);
    throw err;
  }
  if (res.status === 204) {
    clearApiCache();
    return null;
  }
  const data = await res.json();
  if (method === "GET") {
    swrCache.set(`${activeProfileId}:${path}`, { ts: Date.now(), data });
  } else {
    clearApiCache();
  }
  return data;
}

function cachedGetRequest(path, options = {}) {
  const key = `${activeProfileId}:${path}`;
  const existing = inFlightRequests.get(key);
  if (existing) return existing;
  const p = request(path, options).finally(() => {
    inFlightRequests.delete(key);
  });
  inFlightRequests.set(key, p);
  return p;
}

export const api = {
  // Auth
  getAuthConfig: () => request("/auth/config", { retryColdStart: false }),
  getAuthMe: async () => {
    const data = await request("/auth/me", {
      timeoutMs: 12000,
      retryColdStart: true,
    });
    if (data?.csrf_token) memoryCsrfToken = data.csrf_token;
    return data;
  },
  updateUserProfile: (payload) =>
    request("/auth/profile", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  checkUsernameAvailability: (username) =>
    request(`/auth/check-username?username=${encodeURIComponent(username)}`),
  revealProfileEmail: (payload) =>
    request("/auth/profile/reveal-email", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  verifyPendingEmail: (payload) =>
    request("/auth/profile/verify-email", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  resendPendingEmailCode: () =>
    request("/auth/profile/resend-email-code", { method: "POST" }),
  cancelPendingEmailChange: () =>
    request("/auth/profile/cancel-email-change", { method: "POST" }),
  setupAccount: (payload) =>
    request("/auth/setup", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  step1Login: (payload) =>
    request("/auth/step1", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  step2SetPin: (payload) =>
    request("/auth/step2/set-pin", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  step2VerifyPin: (payload) =>
    request("/auth/step2/verify-pin", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  step3VerifyPassword: async (payload) => {
    const data = await request("/auth/step3", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (data?.csrf_token) memoryCsrfToken = data.csrf_token;
    return data;
  },
  step3SetPassword: async (payload) => {
    const data = await request("/auth/step3/set-password", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (data?.csrf_token) memoryCsrfToken = data.csrf_token;
    return data;
  },
  verify2faStep: async (payload) => {
    const data = await request("/auth/2fa/verify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (data?.csrf_token) memoryCsrfToken = data.csrf_token;
    return data;
  },
  setup2fa: () => request("/auth/2fa/setup", { method: "POST" }),
  enable2fa: (payload) =>
    request("/auth/2fa/enable", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  disable2fa: (payload) =>
    request("/auth/2fa/disable", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  getSessions: () => request("/auth/sessions"),
  revokeSession: (sessionId) =>
    request(`/auth/sessions/${encodeURIComponent(sessionId)}`, { method: "DELETE" }),
  revokeAllSessions: (keepCurrent = false) =>
    request(`/auth/sessions/revoke-all?keep_current=${keepCurrent ? "true" : "false"}`, {
      method: "POST",
    }),
  getSecurityActivity: () => request("/auth/security-activity"),
  getPrivacySettings: () => request("/auth/privacy-settings"),
  updatePrivacySettings: (payload) =>
    request("/auth/privacy-settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  verifyPinToReveal: (pin) =>
    request("/auth/verify-pin-reveal", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pin }),
    }),
  sendTestEmail: () => request("/auth/test-email", { method: "POST" }),
  scheduleAccountDeletion: (payload) =>
    request("/auth/account/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  cancelAccountDeletion: () =>
    request("/auth/account/cancel-delete", { method: "POST" }),
  exportAllDataUrl: () => `${BASE_URL}/data/export-all`,
  getPrivacyInfo: () => request("/data/privacy"),
  googleLogin: (idToken) =>
    request("/auth/google", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id_token: idToken }),
    }),
  resetWithGoogle: (payload) =>
    request("/auth/reset/google", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  linkGoogle: (idToken) =>
    request("/auth/google/link", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id_token: idToken }),
    }),
  unlinkGoogle: () =>
    request("/auth/google/unlink", { method: "POST" }),
  lockApp: () => request("/auth/lock", { method: "POST" }),
  logout: () => request("/auth/logout", { method: "POST" }),
  requestOtp: (payload) =>
    request("/auth/forgot/request-otp", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  forgotVerifyIdentity: (payload) =>
    request("/auth/forgot/verify-identity", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  resetPassword: (payload) =>
    request("/auth/reset/password", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  resetPin: (payload) =>
    request("/auth/reset/pin", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  changePassword: (payload) =>
    request("/auth/change-password", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  changePin: (payload) =>
    request("/auth/change-pin", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  // Family Profiles
  listProfiles: () => request("/profiles"),
  createProfile: (payload) =>
    request("/profiles", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  updateProfile: (id, payload) =>
    request(`/profiles/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  deleteProfile: (id, confirmName) =>
    request(`/profiles/${id}`, {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ confirm_name: confirmName }),
    }),
  unlockProfile: (id, pin) =>
    request(`/profiles/${id}/unlock`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pin }),
    }),
  resetProfilePin: (id, payload) =>
    request(`/profiles/${id}/reset-pin`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  lockAllProfiles: () => request("/profiles/lock-all", { method: "POST" }),
  getFamilyOverview: () => request("/family/overview"),

  // Portfolio & Assets
  getDashboard: (premiumScope = "profile") =>
    cachedGetRequest(`/dashboard?premium_scope=${encodeURIComponent(premiumScope)}`),
  getPortfolioSummary: (params = {}) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") qs.set(k, v);
    });
    const query = qs.toString();
    return cachedGetRequest(`/portfolio/summary${query ? `?${query}` : ""}`);
  },
  getPremiumCalendar: (scope = "profile") =>
    cachedGetRequest(`/portfolio/premium-calendar?scope=${encodeURIComponent(scope)}`),
  markPremiumPaid: (id) =>
    request(`/investments/${id}/mark-premium-paid`, { method: "POST" }),
  adjustPremiumSchedule: (id, payload) =>
    request(`/investments/${id}/premium-adjustment`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  ackNotice: (id) =>
    request(`/portfolio/notices/${id}/ack`, { method: "POST" }),

  listInvestments: (params = {}) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") qs.set(k, v);
    });
    const query = qs.toString();
    return cachedGetRequest(`/investments${query ? `?${query}` : ""}`);
  },

  getInvestmentsOverview: (params = {}) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") qs.set(k, v);
    });
    const query = qs.toString();
    return cachedGetRequest(`/investments/overview${query ? `?${query}` : ""}`);
  },

  prefetchInvestments: () => {
    cachedGetRequest("/investments/overview?sort_by=current_value&sort_dir=desc").catch(() => {});
  },

  getInvestment: (id) => request(`/investments/${id}`),

  createInvestment: (payload) =>
    request("/investments", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  updateInvestment: (id, payload) =>
    request(`/investments/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  quickUpdateValue: (id, payload) =>
    request(`/investments/${id}/value`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  updateSipStatus: (id, payload) =>
    request(`/investments/${id}/sip-status`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  deleteInvestment: (id) =>
    request(`/investments/${id}`, { method: "DELETE" }),

  listTransactions: (params = {}) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") qs.set(k, v);
    });
    const query = qs.toString();
    return request(`/transactions${query ? `?${query}` : ""}`);
  },

  createTransaction: (payload) =>
    request("/transactions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  updateTransaction: (id, payload) =>
    request(`/transactions/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  deleteTransaction: (id) =>
    request(`/transactions/${id}`, { method: "DELETE" }),

  importTransactionsCsv: (file) => {
    const form = new FormData();
    form.append("file", file);
    return request("/data/transactions/csv", {
      method: "POST",
      body: form,
    });
  },

  // Smart Import
  uploadSmartImport: async (files, pdfPassword = "", targetProfileId = null) => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    if (pdfPassword) form.append("pdf_password", pdfPassword);
    if (targetProfileId) form.append("target_profile_id", String(targetProfileId));
    return request("/smart-import/upload", {
      method: "POST",
      body: form,
    });
  },
  getSmartImportJob: (jobId) => request(`/smart-import/jobs/${jobId}`),
  getSmartImportDocTypes: () => request("/smart-import/document-types"),
  remapSmartImportColumns: (jobId, fileName, layoutSignature, mapping) =>
    request(`/smart-import/jobs/${jobId}/remap-columns`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        file_name: fileName,
        layout_signature: layoutSignature || null,
        mapping,
      }),
    }),
  reclassifySmartImportFile: (jobId, fileName, documentType) =>
    request(`/smart-import/jobs/${jobId}/reclassify`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ file_name: fileName, document_type: documentType }),
    }),
  unlockSmartImportJob: (jobId, password) =>
    request(`/smart-import/jobs/${jobId}/unlock`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password }),
    }),
  updateSmartImportItem: (itemId, payload) =>
    request(`/smart-import/items/${itemId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  commitSmartImportJob: (jobId, itemIds) =>
    request(`/smart-import/jobs/${jobId}/commit`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ item_ids: itemIds }),
    }),
  undoSmartImportBatch: (batchId) =>
    request(`/smart-import/batches/${batchId}/undo`, { method: "POST" }),
  downloadSmartImportTemplate: async () => {
    const res = await fetch(`${BASE_URL}/smart-import/template`, {
      credentials: "include",
    });
    if (!res.ok) throw new Error(`Template download failed (${res.status})`);
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "investtrack_smart_import_template.xlsx";
    a.click();
    URL.revokeObjectURL(url);
  },

  downloadAllInvestments: async (payload) => {
    const csrf = getCsrfToken();
    const res = await fetch(`${BASE_URL}/data/export-all`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(csrf ? { "X-CSRF-Token": csrf } : {}),
        ...(activeProfileId ? { "X-Profile-Id": activeProfileId } : {}),
      },
      credentials: "include",
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      let msg = "We couldn't prepare your file. Please try again.";
      try {
        const d = await res.json();
        if (d.detail) msg = typeof d.detail === "string" ? d.detail : msg;
      } catch {
        // ignore
      }
      const err = new Error(msg);
      err.status = res.status;
      throw err;
    }
    const cd = res.headers.get("Content-Disposition") || "";
    const match = cd.match(/filename="([^"]+)"/);
    const ext =
      payload.format === "pdf"
        ? "pdf"
        : payload.format === "csv"
        ? "zip"
        : payload.file_password
        ? "xlsx.zip"
        : "xlsx";
    const filename =
      match?.[1] || `InvestTrack_Export_${new Date().toISOString().slice(0, 10)}.${ext}`;
    const skippedLocked = res.headers.get("X-Skipped-Locked") || "";
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    return { filename, skippedLocked };
  },

  downloadTransactionsCsv: async (profileIdOverride = null) => {
    const pid = profileIdOverride || activeProfileId;
    const res = await fetch(`${BASE_URL}/data/transactions/csv`, {
      credentials: "include",
      headers: pid ? { "X-Profile-Id": String(pid) } : {},
    });
    if (!res.ok) throw new Error(`Export failed (${res.status})`);
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `investtrack_transactions_${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  },

  downloadAllInvestments: async (payload) => {
    const csrf = getCsrfToken();
    const res = await fetch(`${BASE_URL}/data/export-all`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(csrf ? { "X-CSRF-Token": csrf } : {}),
        ...(activeProfileId ? { "X-Profile-Id": activeProfileId } : {}),
      },
      credentials: "include",
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      let msg = "We couldn't prepare your file. Please try again.";
      try {
        const d = await res.json();
        if (d.detail) msg = typeof d.detail === "string" ? d.detail : msg;
      } catch {
        // ignore
      }
      const err = new Error(msg);
      err.status = res.status;
      throw err;
    }
    const cd = res.headers.get("Content-Disposition") || "";
    const match = cd.match(/filename="([^"]+)"/);
    const ext =
      payload.format === "pdf"
        ? "pdf"
        : payload.format === "csv"
        ? "zip"
        : payload.file_password
        ? "xlsx.zip"
        : "xlsx";
    const filename =
      match?.[1] || `InvestTrack_Export_${new Date().toISOString().slice(0, 10)}.${ext}`;
    const skippedLocked = res.headers.get("X-Skipped-Locked") || "";
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    return { filename, skippedLocked };
  },

  downloadEncryptedBackup: async (password, scope = "profile") => {
    const csrf = getCsrfToken();
    const res = await fetch(`${BASE_URL}/data/backup`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(csrf ? { "X-CSRF-Token": csrf } : {}),
        ...(activeProfileId ? { "X-Profile-Id": activeProfileId } : {}),
      },
      credentials: "include",
      body: JSON.stringify({ password, scope }),
    });
    if (!res.ok) {
      let msg = `Backup failed (${res.status})`;
      try {
        const d = await res.json();
        if (d.detail) msg = typeof d.detail === "string" ? d.detail : msg;
      } catch {
        // ignore
      }
      throw new Error(msg);
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `investtrack_backup_${scope}_${new Date().toISOString().slice(0, 10)}.enc`;
    a.click();
    URL.revokeObjectURL(url);
  },

  downloadAllInvestments: async (payload) => {
    const csrf = getCsrfToken();
    const res = await fetch(`${BASE_URL}/data/export-all`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(csrf ? { "X-CSRF-Token": csrf } : {}),
        ...(activeProfileId ? { "X-Profile-Id": activeProfileId } : {}),
      },
      credentials: "include",
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      let msg = "We couldn't prepare your file. Please try again.";
      try {
        const d = await res.json();
        if (d.detail) msg = typeof d.detail === "string" ? d.detail : msg;
      } catch {
        // ignore
      }
      const err = new Error(msg);
      err.status = res.status;
      throw err;
    }
    const cd = res.headers.get("Content-Disposition") || "";
    const match = cd.match(/filename="([^"]+)"/);
    const ext =
      payload.format === "pdf"
        ? "pdf"
        : payload.format === "csv"
        ? "zip"
        : payload.file_password
        ? "xlsx.zip"
        : "xlsx";
    const filename =
      match?.[1] || `InvestTrack_Export_${new Date().toISOString().slice(0, 10)}.${ext}`;
    const skippedLocked = res.headers.get("X-Skipped-Locked") || "";
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    return { filename, skippedLocked };
  },

  restoreBackup: (file, backupPassword, accountPassword, targetProfileId = null) => {
    const form = new FormData();
    form.append("file", file);
    form.append("backup_password", backupPassword);
    form.append("account_password", accountPassword);
    if (targetProfileId) form.append("target_profile_id", String(targetProfileId));
    return request("/data/restore", {
      method: "POST",
      body: form,
    });
  },

  getAlerts: (includeOverdue = false) =>
    request(`/alerts${includeOverdue ? "?include_overdue=true" : ""}`),

  dismissAlert: (investmentId, alertType, { mode = "later", targetDate = null } = {}) =>
    request(`/alerts/${investmentId}/${alertType}/dismiss`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode, target_date: targetDate }),
    }),

  snoozeAlert: (investmentId, alertType, days = 2, targetDate = null) =>
    request(`/alerts/${investmentId}/${alertType}/snooze`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ days, target_date: targetDate }),
    }),

  enableAlert: (investmentId, alertType) =>
    request(`/alerts/${investmentId}/${alertType}/enable`, {
      method: "POST",
    }),

  getReminderSettings: () => request("/alerts/settings"),

  updateReminderSettings: (payload) =>
    request("/alerts/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
};
