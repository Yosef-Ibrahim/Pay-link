// The customer app's fetch wrapper around the PayLink API.
//
// The token, the account and the wallet id live in sessionStorage for this tab
// only: never in the URL, never in localStorage, never in a cookie.

export class ApiError extends Error {
  constructor(status, message, kind = "http") {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.kind = kind;
  }
}

const TOKEN_KEY = "paylink.customer.token";
const USER_KEY = "paylink.customer.user";
const WALLET_KEY = "paylink.customer.wallet";
const RECENT_KEY = "paylink.customer.recent";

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

export function getWalletId() {
  return sessionStorage.getItem(WALLET_KEY) || "";
}

export function hasSession() {
  return Boolean(getToken() && getUser());
}

export function startSession(token, user) {
  sessionStorage.setItem(TOKEN_KEY, token);
  sessionStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function setWalletId(walletId) {
  sessionStorage.setItem(WALLET_KEY, walletId);
}

export function endSession() {
  for (const key of [TOKEN_KEY, USER_KEY, WALLET_KEY, RECENT_KEY]) {
    sessionStorage.removeItem(key);
  }
}

/* The payments this tab started, so the status screen has something to show.
   The API has no "list my payments" route, so the references are kept here and
   every state is re-read from GET /payments/{reference}. */
export function recentPayments() {
  try {
    const list = JSON.parse(sessionStorage.getItem(RECENT_KEY) || "[]");
    return Array.isArray(list) ? list : [];
  } catch {
    return [];
  }
}

function storeRecent(list) {
  sessionStorage.setItem(RECENT_KEY, JSON.stringify(list.slice(0, 8)));
}

export async function refreshRecent() {
  const list = recentPayments();
  if (!list.length) return list;
  const fresh = await Promise.all(
    list.map(async (item) => {
      try {
        const record = await payment(item.reference);
        return { ...item, state: record.state, amount: record.amount };
      } catch (error) {
        // A rejected payment that never reached the ledger has no record to read.
        return error.status === 404 ? null : item;
      }
    }),
  );
  const kept = fresh.filter(Boolean);
  storeRecent(kept);
  return kept;
}

export function rememberPayment(paymentRecord) {
  const list = recentPayments().filter((item) => item.reference !== paymentRecord.reference);
  list.unshift({
    reference: paymentRecord.reference,
    amount: paymentRecord.amount,
    state: paymentRecord.state,
    at: new Date().toISOString(),
  });
  storeRecent(list);
}

function describe(detail, status) {
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        const where = Array.isArray(item.loc)
          ? item.loc.filter((part) => part !== "body").join(".")
          : "";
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
  const token = getToken();
  if (token) init.headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }

  let response;
  try {
    response = await fetch(path, init);
  } catch {
    throw new ApiError(
      0,
      "Cannot reach the PayLink API. Is the app running on this address?",
      "network",
    );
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

  if (response.status === 401 && token) {
    window.dispatchEvent(new CustomEvent("paylink:signed-out"));
  }
  if (!response.ok) {
    throw new ApiError(response.status, describe(payload && payload.detail, response.status));
  }
  return payload;
}

export function newIdempotencyKey(prefix) {
  const random =
    typeof crypto !== "undefined" && crypto.randomUUID
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return `${prefix}-${random}`;
}

/* ---------- the routes this app uses ---------- */

/* POST /auth/register opens the wallet too and answers with its id. */
export function register(name, mobile, password) {
  return request("/auth/register", {
    method: "POST",
    body: { name, mobile, password },
  });
}

/* POST /auth/login answers with a token and the public user; no wallet id. */
export function login(name, password) {
  return request("/auth/login", { method: "POST", body: { name, password } });
}

/* POST /wallets is idempotent: it returns the wallet the owner already has, so
   it is how a signed-in customer learns the wallet id after a fresh login. */
export function openWallet(ownerId) {
  return request("/wallets", {
    method: "POST",
    body: { owner_type: "customer", owner_id: ownerId },
  });
}

export function wallet(walletId) {
  return request(`/wallets/${encodeURIComponent(walletId)}`);
}

export function ledger(walletId) {
  return request(`/wallets/${encodeURIComponent(walletId)}/ledger`);
}

export function customer(customerId) {
  return request(`/customers/${encodeURIComponent(customerId)}`);
}

export function topUp(walletId, amount) {
  return request(`/wallets/${encodeURIComponent(walletId)}/top-ups`, {
    method: "POST",
    body: { amount: String(amount) },
  });
}

export function billers() {
  return request("/billers");
}

export function pay(body, idempotencyKey) {
  return request("/payments", {
    method: "POST",
    body,
    headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : {},
  });
}

export function payment(reference) {
  return request(`/payments/${encodeURIComponent(reference)}`);
}

export function paymentHistory(reference) {
  return request(`/payments/${encodeURIComponent(reference)}/history`);
}

export function requestRefund(reference, reason) {
  return request(`/payments/${encodeURIComponent(reference)}/refund-requests`, {
    method: "POST",
    body: { reason },
  });
}

/* The signed-in customer's wallet: the id is remembered for this tab, and a
   stale id (404) is forgotten so the screen can resolve it again. */
export async function findWallet() {
  const stored = getWalletId();
  if (!stored) return null;
  try {
    return await wallet(stored);
  } catch (error) {
    if (error.status === 404) {
      sessionStorage.removeItem(WALLET_KEY);
      return null;
    }
    throw error;
  }
}

/* Resolve the wallet for the signed-in customer through the idempotent
   POST /wallets route and remember its id for this tab. */
export async function resolveWallet() {
  const user = getUser();
  if (!user) throw new ApiError(401, "You are not signed in.");
  const opened = await openWallet(user.id);
  setWalletId(opened.id);
  return opened;
}
