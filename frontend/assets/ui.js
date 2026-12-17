// Small rendering helpers. Everything is escaped unless it is explicitly
// marked raw with the html`` template, so API text can never inject markup.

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

/* ---------- numbers and dates ---------- */

export function num(value) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

export function money(value) {
  const parsed = num(value);
  if (parsed === null) return "—";
  return parsed.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function integer(value) {
  const parsed = num(value);
  if (parsed === null) return "—";
  return parsed.toLocaleString("en-US", { maximumFractionDigits: 0 });
}

export function percent(part, total) {
  const p = num(part);
  const t = num(total);
  if (p === null || !t) return "0%";
  return `${Math.round((p / t) * 100)}%`;
}

function toDate(value) {
  if (!value) return null;
  let text = String(value);
  // The API stores UTC; SQLite hands back naive timestamps.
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

export function fmtTime(value) {
  const date = toDate(value);
  if (!date) return "—";
  const hh = String(date.getUTCHours()).padStart(2, "0");
  const mm = String(date.getUTCMinutes()).padStart(2, "0");
  const ss = String(date.getUTCSeconds()).padStart(2, "0");
  return `${hh}:${mm}:${ss}`;
}

export function fmtDay(value) {
  const date = toDate(value);
  if (!date) return "—";
  return `${date.getUTCDate()} ${MONTHS[date.getUTCMonth()]} ${date.getUTCFullYear()}`;
}

export function todayIso() {
  const now = new Date();
  return `${now.getUTCFullYear()}-${String(now.getUTCMonth() + 1).padStart(2, "0")}-${String(
    now.getUTCDate(),
  ).padStart(2, "0")}`;
}

export function shortId(value, head = 8) {
  const text = String(value || "");
  return text.length > head ? `${text.slice(0, head)}…` : text || "—";
}

/* ---------- domain vocabulary ---------- */

export const STATES = {
  initiated: { label: "Initiated", tone: "muted", color: "#94a3b8" },
  funds_held: { label: "Funds held", tone: "info", color: "#3b82f6" },
  sent_to_biller: { label: "Sent to biller", tone: "brand", color: "#8b5cf6" },
  completed: { label: "Completed", tone: "ok", color: "#0d7a4f" },
  failed: { label: "Failed", tone: "danger", color: "#dc2626" },
  unknown: { label: "Unknown", tone: "warn", color: "#d97706" },
  rejected: { label: "Rejected", tone: "muted", color: "#78716c" },
  refunded: { label: "Refunded", tone: "info", color: "#0891b2" },
};

export const STATE_ORDER = [
  "completed",
  "funds_held",
  "sent_to_biller",
  "initiated",
  "unknown",
  "failed",
  "rejected",
  "refunded",
];

export function stateMeta(state) {
  return STATES[state] || { label: state || "—", tone: "muted", color: "#94a3b8" };
}

export function statePill(state) {
  const meta = stateMeta(state);
  return html`<span class="pill ${meta.tone}"><span class="dot"></span>${meta.label}</span>`;
}

/* ---------- building blocks ---------- */

export function dataTable({ columns, rows, rowAttrs, clickable = false }) {
  const head = columns
    .map((column) =>
      html`<th class="${column.align === "right" ? "num" : ""}">${column.label}</th>`,
    )
    .join("");
  const body = rows
    .map((row, index) => {
      const attrs = rowAttrs ? rowAttrs(row, index) : "";
      const cells = columns
        .map((column) => {
          const classes = [
            column.align === "right" ? "num" : "",
            column.cellClass ? column.cellClass(row) : "",
          ]
            .filter(Boolean)
            .join(" ");
          return html`<td data-label="${column.label}" class="${classes}">${column.cell(
            row,
            index,
          )}</td>`;
        })
        .join("");
      return raw(`<tr class="${clickable ? "clickable" : ""}" ${attrs}>${cells}</tr>`);
    })
    .join("");
  return html`<div class="table-wrap">
    <table class="responsive">
      <thead><tr>${raw(head)}</tr></thead>
      <tbody>${raw(body)}</tbody>
    </table>
  </div>`;
}

const ICONS = {
  inbox: html`<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3 11.5 5.2 5h9.6L17 11.5V15a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 3 15z"/><path d="M3 11.5h3.5l1 2h5l1-2H17"/></svg>`,
  alert: html`<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 3.5 17 16H3z"/><path d="M10 8v3.5M10 13.6v.1"/></svg>`,
  search: html`<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="9" cy="9" r="5.2"/><path d="m13 13 3.5 3.5"/></svg>`,
};

export function emptyBlock({ title, body, icon = "inbox" }) {
  return html`<div class="empty">
    <span class="empty-icon">${ICONS[icon] || ICONS.inbox}</span>
    <h3>${title}</h3>
    <p>${body}</p>
  </div>`;
}

export function errorBlock({ title = "That request failed", body, action = "Try again" }) {
  return html`<div class="empty" data-error-block>
    <span class="empty-icon">${ICONS.alert}</span>
    <h3>${title}</h3>
    <p>${body}</p>
    <button class="btn btn-ghost btn-sm" type="button" data-action="retry">${action}</button>
  </div>`;
}

export function skeletonTable(rows = 6, columns = 4) {
  const widths = ["62%", "40%", "48%", "30%", "38%"];
  const line = [];
  for (let i = 0; i < rows; i += 1) {
    const cells = [];
    for (let c = 0; c < columns; c += 1) {
      cells.push(
        html`<span class="sk sk-line" style="width:${widths[(i + c) % widths.length]}"></span>`,
      );
    }
    line.push(
      html`<div class="sk-row" style="grid-template-columns:repeat(${columns}, minmax(0, 1fr))">${cells}</div>`,
    );
  }
  return html`<div class="sk-table">${line}</div>`;
}

export function skeletonCards(count = 4) {
  const cards = [];
  for (let i = 0; i < count; i += 1) {
    cards.push(html`<div class="card kpi">
      <span class="sk sk-line" style="width:46%;height:10px"></span>
      <div style="height:12px"></div>
      <span class="sk sk-line" style="width:64%;height:24px"></span>
      <div style="height:10px"></div>
      <span class="sk sk-line" style="width:38%;height:10px"></span>
    </div>`);
  }
  return cards;
}

/* ---------- drawer ---------- */

let activeDrawer = null;

export function openDrawer({ title, subtitle, body }) {
  closeDrawer();
  const root = document.getElementById("drawer-root");
  root.innerHTML = toHtml(html`<div class="drawer-backdrop" data-drawer-close></div>
    <aside class="drawer" role="dialog" aria-modal="true" aria-label="${title}">
      <header class="drawer-head">
        <div>
          <h2>${title}</h2>
          <p>${subtitle || ""}</p>
        </div>
        <button class="btn btn-quiet btn-icon" type="button" data-drawer-close aria-label="Close panel">
          <svg viewBox="0 0 20 20" aria-hidden="true"><path d="m5.5 5.5 9 9M14.5 5.5l-9 9"/></svg>
        </button>
      </header>
      <div class="drawer-body" data-drawer-body>${body}</div>
    </aside>`);

  const onKey = (event) => {
    if (event.key === "Escape") closeDrawer();
  };
  const onClick = (event) => {
    if (event.target.closest("[data-drawer-close]")) closeDrawer();
  };
  document.addEventListener("keydown", onKey);
  root.addEventListener("click", onClick);
  const drawer = root.querySelector(".drawer");
  if (drawer) drawer.querySelector("[data-drawer-close]").focus({ preventScroll: true });

  activeDrawer = {
    close() {
      document.removeEventListener("keydown", onKey);
      root.removeEventListener("click", onClick);
      root.innerHTML = "";
      activeDrawer = null;
    },
    setBody(markup) {
      const holder = root.querySelector("[data-drawer-body]");
      if (holder) holder.innerHTML = toHtml(markup);
    },
    setSubtitle(text) {
      const holder = root.querySelector(".drawer-head p");
      if (holder) holder.textContent = text;
    },
  };
  return activeDrawer;
}

export function closeDrawer() {
  if (activeDrawer) activeDrawer.close();
}

/* ---------- file download ---------- */

export function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 2000);
}

/* ---------- toast ---------- */

export function toast(message, kind = "") {
  const root = document.getElementById("toast-root");
  if (!root) return;
  const node = document.createElement("div");
  node.className = `toast ${kind}`;
  node.textContent = message;
  root.appendChild(node);
  window.setTimeout(() => {
    node.remove();
  }, 4200);
}

/* ---------- two-step destructive buttons ---------- */

export function twoStep(button, { confirmLabel = "Confirm delete", onConfirm }) {
  let armed = false;
  let timer = null;
  const original = button.textContent;
  const disarm = () => {
    armed = false;
    button.textContent = original;
    button.classList.remove("btn-danger");
  };

  button.addEventListener("click", async () => {
    if (!armed) {
      armed = true;
      button.textContent = confirmLabel;
      button.classList.add("btn-danger");
      timer = window.setTimeout(disarm, 4000);
      return;
    }
    window.clearTimeout(timer);
    button.disabled = true;
    try {
      await onConfirm();
    } catch (error) {
      button.disabled = false;
      disarm();
      toast(error.message, "bad");
    }
  });
}
