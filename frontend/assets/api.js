// Thin fetch wrapper around the PayLink API.
// The admin token lives in this module's memory only: never in storage,
// never in the URL.

export class ApiError extends Error {
  constructor(status, message, kind = "http") {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.kind = kind;
  }
}

let token = "";

export function setToken(value) {
  token = String(value || "").trim();
}

export function getToken() {
  return token;
}

export function clearToken() {
  token = "";
}

export function hasToken() {
  return token.length > 0;
}

function describe(detail, status) {
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        const where = Array.isArray(item.loc) ? item.loc.filter((p) => p !== "body").join(".") : "";
        return where ? `${where}: ${item.msg}` : item.msg || JSON.stringify(item);
      })
      .join("; ");
  }
  if (detail && typeof detail === "object") return JSON.stringify(detail);
  return `The API answered with status ${status}.`;
}

export async function request(path, options = {}) {
  const { method = "GET", body, headers = {} } = options;
  const init = { method, headers: { ...headers }, cache: "no-store" };
  if (token) init.headers["X-Admin-Token"] = token;
  if (body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }

  let response;
  try {
    response = await fetch(path, init);
  } catch (error) {
    throw new ApiError(0, "Cannot reach the PayLink API. Is the app running on this address?", "network");
  }

  const text = await response.text();
  let payload = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
  }

  if (response.status === 401) {
    window.dispatchEvent(new CustomEvent("paylink:unauthorized"));
  }
  if (!response.ok) {
    throw new ApiError(response.status, describe(payload && payload.detail, response.status));
  }
  return payload;
}

/* A file download: the token still travels in the header, never in the URL. */
export async function download(path) {
  const init = { headers: {}, cache: "no-store" };
  if (token) init.headers["X-Admin-Token"] = token;

  let response;
  try {
    response = await fetch(path, init);
  } catch (error) {
    throw new ApiError(0, "Cannot reach the PayLink API. Is the app running on this address?", "network");
  }
  if (response.status === 401) {
    window.dispatchEvent(new CustomEvent("paylink:unauthorized"));
  }
  if (!response.ok) {
    const text = await response.text();
    let payload = null;
    if (text) {
      try {
        payload = JSON.parse(text);
      } catch {
        payload = null;
      }
    }
    throw new ApiError(response.status, describe(payload && payload.detail, response.status));
  }
  const disposition = response.headers.get("content-disposition") || "";
  const match = /filename="?([^";]+)"?/.exec(disposition);
  return { blob: await response.blob(), filename: match ? match[1] : "download" };
}

export const api = {
  request,
  download,
  overview: (day) => request(`/admin/reports/daily${day ? `?date=${encodeURIComponent(day)}` : ""}`),
  payments: (query) => request(`/admin/payments${query ? `?${query}` : ""}`),
  payment: (reference) => request(`/payments/${encodeURIComponent(reference)}`),
  paymentHistory: (reference) => request(`/payments/${encodeURIComponent(reference)}/history`),
  wallets: () => request("/admin/wallets"),
  billers: () => request("/admin/billers"),
  config: () => request("/admin/config"),
  updateFees: (body) => request("/admin/config/fees", { method: "PATCH", body }),
  inquiry: (body) => request("/inquiries", { method: "POST", body }),
  // The console creates a customer through the admin route: the public
  // registration route needs a password the console does not set.
  createCustomer: (body) => request("/admin/customers", { method: "POST", body }),
  openWallet: (body) => request("/wallets", { method: "POST", body }),
  // A top-up always names a funding source; the key makes a retry harmless.
  topUp: (walletId, amount, fundingSourceId, idempotencyKey) =>
    request(`/wallets/${encodeURIComponent(walletId)}/top-ups`, {
      method: "POST",
      body: { amount: String(amount), funding_source_id: fundingSourceId },
      headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : {},
    }),
  fundingSources: (query) => request(`/admin/funding-sources${query ? `?${query}` : ""}`),
  fundingReconciliation: () => request("/admin/funding/reconciliation"),
  fundingSource: (id) => request(`/funding-sources/${encodeURIComponent(id)}`),
  fundingLedger: (id) => request(`/funding-sources/${encodeURIComponent(id)}/ledger`),
  walletFundingSources: (walletId) =>
    request(`/wallets/${encodeURIComponent(walletId)}/funding-sources`),
  addFundingSource: (body) => request("/funding-sources", { method: "POST", body }),
  removeFundingSource: (id) =>
    request(`/funding-sources/${encodeURIComponent(id)}`, { method: "DELETE" }),
  createBiller: (body) => request("/admin/billers", { method: "POST", body }),
  updateBiller: (adapterKey, body) =>
    request(`/admin/billers/${encodeURIComponent(adapterKey)}`, { method: "PATCH", body }),
  createService: (adapterKey, body) =>
    request(`/admin/billers/${encodeURIComponent(adapterKey)}/services`, { method: "POST", body }),
  updateService: (serviceId, body) =>
    request(`/admin/services/${encodeURIComponent(serviceId)}`, { method: "PATCH", body }),
  adapterCatalog: () => request("/admin/billers/adapters"),
  previewImport: (body) => request("/admin/billers/import/preview", { method: "POST", body }),
  runImport: (body) => request("/admin/billers/import", { method: "POST", body }),
  exportBillers: () => download("/admin/billers/export.csv"),
  customers: (query) => request(`/admin/customers${query ? `?${query}` : ""}`),
  customer: (id) => request(`/admin/customers/${encodeURIComponent(id)}`),
  addCustomer: (body) => request("/admin/customers", { method: "POST", body }),
  blockCustomer: (id, blocked) =>
    request(`/admin/customers/${encodeURIComponent(id)}/block`, {
      method: "POST",
      body: { blocked },
    }),
  verifyCustomer: (id) =>
    request(`/admin/customers/${encodeURIComponent(id)}/verification`, { method: "POST" }),
  openCustomerWallet: (id) =>
    request(`/admin/customers/${encodeURIComponent(id)}/wallets`, { method: "POST" }),
  deleteBiller: (adapterKey) =>
    request(`/admin/billers/${encodeURIComponent(adapterKey)}`, { method: "DELETE" }),
  notifications: (query) => request(`/admin/notifications${query ? `?${query}` : ""}`),
  deleteNotification: (id) =>
    request(`/admin/notifications/${encodeURIComponent(id)}`, { method: "DELETE" }),
  saveTemplate: (body) =>
    request("/admin/notifications/templates", { method: "POST", body }),
  deleteTemplate: (key) =>
    request(`/admin/notifications/templates/${encodeURIComponent(key)}`, { method: "DELETE" }),
  databaseTables: () => request("/admin/database/tables"),
  databaseTable: (name, query) =>
    request(`/admin/database/tables/${encodeURIComponent(name)}${query ? `?${query}` : ""}`),
  updateLimits: (body) => request("/admin/config/limits", { method: "PATCH", body }),
  updateRuntime: (body) => request("/admin/config/runtime", { method: "PATCH", body }),
  pay: (body, idempotencyKey) =>
    request("/payments", {
      method: "POST",
      body,
      headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : {},
    }),
};
