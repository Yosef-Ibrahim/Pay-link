// Small rendering helpers for the customer app. Everything is escaped unless
// it is explicitly marked raw, so API text can never inject markup.

class Markup extends String {}

export function esc(value) {
  return String(value).replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[ch]);
}

export function raw(markup) {
  return new Markup(markup);
}

function renderValue(value) {
  if (value === null || value === undefined || value === false) return "";
  if (value instanceof Markup) return String(value);
  if (Array.isArray(value)) return value.map(renderValue).join("");
  return esc(value);
}

export function html(strings, ...values) {
  let out = strings[0];
  values.forEach((value, index) => {
    out += renderValue(value) + strings[index + 1];
  });
  return new Markup(out);
}

export function toHtml(value) {
  if (value === null || value === undefined) return "";
  if (value instanceof Markup) return String(value);
  if (Array.isArray(value)) return value.map(toHtml).join("");
  return esc(value);
}

/* ---------- numbers, ids and dates ---------- */

export function money(value) {
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return "—";
  return parsed.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function shortId(value, head = 8) {
  const text = String(value || "");
  return text.length > head ? `${text.slice(0, head)}…` : text || "—";
}

function toDate(value) {
  if (!value) return null;
  let text = String(value);
  // The API stores UTC; a timestamp without a zone is UTC.
  if (!/[zZ]|[+-]\d{2}:?\d{2}$/.test(text)) text += "Z";
  const date = new Date(text);
  return Number.isNaN(date.getTime()) ? null : date;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function fmtDateTime(value) {
  const date = toDate(value);
  if (!date) return "—";
  const hh = String(date.getUTCHours()).padStart(2, "0");
  const mm = String(date.getUTCMinutes()).padStart(2, "0");
  return `${date.getUTCDate()} ${MONTHS[date.getUTCMonth()]} ${date.getUTCFullYear()}, ${hh}:${mm}`;
}

/* ---------- payment states ---------- */

export const STATES = {
  initiated: { label: "Initiated", tone: "muted" },
  funds_held: { label: "Funds held", tone: "info" },
  sent_to_biller: { label: "Sent to biller", tone: "brand" },
  completed: { label: "Completed", tone: "ok" },
  failed: { label: "Failed", tone: "danger" },
  unknown: { label: "Unknown", tone: "warn" },
  rejected: { label: "Rejected", tone: "muted" },
  refunded: { label: "Refunded", tone: "info" },
};

export function stateMeta(state) {
  return STATES[state] || { label: state || "—", tone: "muted" };
}

export function statePill(state) {
  const meta = stateMeta(state);
  return html`<span class="pill ${meta.tone}"><span class="dot"></span>${meta.label}</span>`;
}

/* ---------- building blocks ---------- */

const ICONS = {
  inbox: html`<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3 11.5 5.2 5h9.6L17 11.5V15a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 3 15z"/><path d="M3 11.5h3.5l1 2h5l1-2H17"/></svg>`,
  alert: html`<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 3.5 17 16H3z"/><path d="M10 8v3.5M10 13.6v.1"/></svg>`,
  wallet: html`<svg viewBox="0 0 20 20" aria-hidden="true"><rect x="2.5" y="5" width="15" height="10" rx="2.5"/><path d="M13 10h2.5"/></svg>`,
};

export function emptyBlock({ title, body, icon = "inbox" }) {
  return html`<div class="empty">
    <span class="empty-icon">${ICONS[icon] || ICONS.inbox}</span>
    <h3>${title}</h3>
    <p>${body}</p>
  </div>`;
}

export function errorBlock({ title = "That request failed", body }) {
  return html`<div class="empty" data-error-block>
    <span class="empty-icon">${ICONS.alert}</span>
    <h3>${title}</h3>
    <p>${body}</p>
    <button class="btn btn-ghost btn-sm" type="button" data-action="retry">Try again</button>
  </div>`;
}

export function toast(message, kind = "") {
  const root = document.getElementById("toast-root");
  if (!root) return;
  const item = document.createElement("div");
  item.className = `toast ${kind}`.trim();
  item.textContent = message;
  root.appendChild(item);
  window.setTimeout(() => item.remove(), 4200);
}

/* A field name from the biller catalog, made readable: meter_number -> Meter number. */
export function fieldLabel(name) {
  const words = String(name).replace(/[_-]+/g, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}
