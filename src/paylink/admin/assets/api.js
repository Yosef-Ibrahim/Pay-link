// The console's fetch wrapper around the PayLink API.
//
// The token and the admin account live in sessionStorage for this tab only:
// never in the URL, never in localStorage, never in a cookie. A reload keeps
// the session; closing the tab ends it.

export class ApiError extends Error {
  constructor(status, message, kind = "http") {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.kind = kind;
  }
}

const TOKEN_KEY = "paylink.console.token";
const USER_KEY = "paylink.console.user";

export function getToken() {
  return sessionStorage.getItem(TOKEN_KEY) || "";
}

export function getUser() {
  try {
    const user = JSON.parse(sessionStorage.getItem(USER_KEY) || "null");
    return user && user.id ? user : null;
  } catch {
    return null;
  }
}

export function hasSession() {
  return Boolean(getToken() && getUser());
}

export function startSession(token, user) {
  sessionStorage.setItem(TOKEN_KEY, token);
  sessionStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function endSession() {
  sessionStorage.removeItem(TOKEN_KEY);
  sessionStorage.removeItem(USER_KEY);
}

export function query(params) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params || {})) {
    if (value === undefined || value === null || value === "") continue;
    if (Array.isArray(value)) {
      for (const item of value) search.append(key, item);
    } else {
      search.set(key, value);
    }
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

async function parse(response) {
  const text = await response.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

function describe(status, payload) {
  if (payload && typeof payload === "object" && payload.detail) {
    if (typeof payload.detail === "string") return payload.detail;
    if (Array.isArray(payload.detail)) {
      return payload.detail
        .map((item) => (typeof item === "string" ? item : item.msg || JSON.stringify(item)))
        .join("; ");
    }
  }
  if (typeof payload === "string" && payload.trim()) return payload.trim().slice(0, 240);
  if (status === 401) return "Not signed in, or the session expired.";
  if (status === 403) return "This account is not an admin.";
  if (status === 404) return "Not found.";
  return `Request failed (HTTP ${status}).`;
}

export async function request(path, options = {}) {
  const { method = "GET", body, auth = true, timeout = 30000 } = options;
  const headers = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (auth) {
    const token = getToken();
    if (!token) throw new ApiError(401, "Not signed in.", "auth");
    headers.Authorization = `Bearer ${token}`;
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  let response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: controller.signal,
    });
  } catch (error) {
    clearTimeout(timer);
    if (error.name === "AbortError") throw new ApiError(0, "The API did not answer in time.", "timeout");
    throw new ApiError(0, "Cannot reach the API.", "network");
  }
  clearTimeout(timer);
  const payload = await parse(response);
  if (!response.ok) {
    throw new ApiError(response.status, describe(response.status, payload), "http");
  }
  return payload;
}

export async function login(name, password) {
  const payload = await request("/auth/login", {
    method: "POST",
    auth: false,
    body: { name, password },
  });
  return payload;
}

export async function health() {
  const response = await fetch("/health", { headers: { Accept: "application/json" } });
  if (!response.ok) throw new ApiError(response.status, "API health check failed.");
  return response.json();
}

export const api = {
  overview: () => request("/admin/console/overview"),
  customers: (params) => request(`/admin/console/customers${query(params)}`),
  customer: (id) => request(`/admin/console/customers/${id}`),
  wallets: (params) => request(`/admin/console/wallets${query(params)}`),
  wallet: (id) => request(`/admin/console/wallets/${id}`),
  payments: (params) => request(`/admin/console/payments${query(params)}`),
  payment: (reference) => request(`/admin/console/payments/${encodeURIComponent(reference)}`),
  refunds: (params) => request(`/admin/console/refunds${query(params)}`),
  reconciliation: () => request("/admin/console/reconciliation"),
  outbox: (params) => request(`/admin/console/outbox${query(params)}`),
  billers: () => request("/admin/console/billers"),
  tables: () => request("/admin/console/database/tables"),
  table: (name, params) => request(`/admin/console/database/tables/${encodeURIComponent(name)}${query(params)}`),
  recentWrites: (params) => request(`/admin/console/database/recent${query(params)}`),
  config: () => request("/admin/config"),

  // Actions: these go to the routes the owning modules publish.
  blockCustomer: (id, blocked) =>
    request(`/admin/customers/${id}/block`, { method: "POST", body: { blocked } }),
  verifyCustomer: (id) =>
    request(`/admin/customers/${id}/verification`, { method: "POST", body: { level: "verified" } }),
  topUp: (walletId, amount) =>
    request(`/wallets/${walletId}/top-ups`, { method: "POST", body: { amount } }),
  reviewRefund: (id, approve, reviewer) =>
    request(`/admin/refund-requests/${id}/review`, {
      method: "POST",
      body: { approve, reviewer },
    }),
  requestRefund: (reference, reason, amount) =>
    request(`/payments/${encodeURIComponent(reference)}/refund-requests`, {
      method: "POST",
      body: amount ? { reason, amount } : { reason },
    }),
  startRun: (billerKey, settlementFile) =>
    request("/admin/reconciliation/runs", {
      method: "POST",
      body: { biller_key: billerKey, settlement_file: settlementFile },
    }),
  createBiller: (name, adapterKey) =>
    request("/admin/billers", { method: "POST", body: { name, adapter_key: adapterKey } }),
  updateBiller: (adapterKey, patch) =>
    request(`/admin/billers/${encodeURIComponent(adapterKey)}`, { method: "PATCH", body: patch }),
  createService: (adapterKey, body) =>
    request(`/admin/billers/${encodeURIComponent(adapterKey)}/services`, { method: "POST", body }),
  updateService: (serviceId, patch) =>
    request(`/admin/services/${serviceId}`, { method: "PATCH", body: patch }),
  updateLimits: (body) => request("/admin/config/limits", { method: "PATCH", body }),
  updateFees: (body) => request("/admin/config/fees", { method: "PATCH", body }),
};
