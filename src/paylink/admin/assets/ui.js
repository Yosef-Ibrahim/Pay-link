// Small DOM and formatting helpers shared by every console screen.
// No framework, no build step: plain elements, plain events.

const MONEY = new Intl.NumberFormat("en-US", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const INT = new Intl.NumberFormat("en-US");

export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key === "html") node.innerHTML = value;
    else if (key === "dataset") Object.assign(node.dataset, value);
    else if (key.startsWith("on") && typeof value === "function") {
      node.addEventListener(key.slice(2).toLowerCase(), value);
    } else if (key in node && key !== "list") node[key] = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat(Infinity)) {
    if (child === undefined || child === null || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

export const ICONS = {
  search: "M9 3.5a5.5 5.5 0 1 0 3.5 9.7L16.5 17",
  refresh: "M16 10a6 6 0 1 1-1.8-4.3M16 3.5V7h-3.5",
  grid: "M3.5 3.5h5v5h-5zM11.5 3.5h5v5h-5zM3.5 11.5h5v5h-5zM11.5 11.5h5v5h-5z",
  users: "M7 9a2.6 2.6 0 1 0 0-5.2A2.6 2.6 0 0 0 7 9zM2.5 16.5c0-2.5 2-4.2 4.5-4.2s4.5 1.7 4.5 4.2M13.5 9.2a2.3 2.3 0 1 0 0-4.6M13 12.4c2.3 0 4.5 1.4 4.5 4.1",
  wallet: "M3 6.5A1.5 1.5 0 0 1 4.5 5h11A1.5 1.5 0 0 1 17 6.5v7A1.5 1.5 0 0 1 15.5 15h-11A1.5 1.5 0 0 1 3 13.5zM13 10h2.5",
  receipt: "M5.5 2.5h9v15l-2.2-1.6-2.3 1.6-2.2-1.6-2.3 1.6zM8 6.8h4M8 9.8h4",
  undo: "M4 7.5h7.5a4 4 0 1 1 0 8H7M4 7.5l3-3M4 7.5l3 3",
  scale: "M10 3v13M4 16.5h12M5 6.5h10M5 6.5 2.5 12h5zM15 6.5 12.5 12h5z",
  inbox: "M3 11.5 5.5 4.5h9L17 11.5v4h-14zM3 11.5h4l1 2h4l1-2h4",
  database: "M10 3c3.6 0 6 1 6 2.2v9.6C16 16 13.6 17 10 17s-6-1-6-2.2V5.2C4 4 6.4 3 10 3zM4 5.2c0 1.2 2.4 2.2 6 2.2s6-1 6-2.2M4 10c0 1.2 2.4 2.2 6 2.2s6-1 6-2.2",
  sliders: "M4 6h6M14 6h2M4 14h2M10 14h6M12 3.5v5M6 11.5v5",
  alert: "M10 3.5 17 16H3zM10 8v3.5M10 13.6v.1",
  check: "M4 10.5 8 14.5 16 6",
  x: "M5 5l10 10M15 5 5 15",
  plus: "M10 4v12M4 10h12",
  chevronLeft: "M12 4.5 6.5 10l5.5 5.5",
  chevronRight: "M8 4.5 13.5 10 8 15.5",
  arrowLeft: "M16 10H4M8 5.5 3.5 10 8 14.5",
};

export function icon(name, size = 16) {
  const path = ICONS[name] || ICONS.grid;
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 20 20");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("width", size);
  svg.setAttribute("height", size);
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.6");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
  p.setAttribute("d", path);
  svg.append(p);
  return svg;
}

/* ----------------------------------------------------------- formatting --- */

export function num(value) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? INT.format(parsed) : "0";
}

export function money(value) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? MONEY.format(parsed) : "0.00";
}

export function egp(value) {
  return `${money(value)} EGP`;
}

export function pct(part, whole) {
  if (!whole) return "0%";
  return `${Math.round((part / whole) * 100)}%`;
}

export function dateTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString("en-GB", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function dateOnly(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" });
}

export function ago(value) {
  if (!value) return "—";
  const date = new Date(value);
  const seconds = Math.round((Date.now() - date.getTime()) / 1000);
  if (!Number.isFinite(seconds)) return "—";
  if (seconds < 60) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  return `${days} d ago`;
}

export function shortId(value, size = 8) {
  const text = String(value || "");
  return text.length > size ? text.slice(0, size) : text;
}

/* ---------------------------------------------------------------- pieces --- */

const STATE_CLASS = {
  completed: "ok",
  refunded: "teal",
  failed: "danger",
  rejected: "danger",
  unknown: "warn",
  funds_held: "info",
  sent_to_biller: "brand",
  initiated: "mute",
  active: "ok",
  blocked: "danger",
  verified: "ok",
  basic: "mute",
  pending: "warn",
  approved: "ok",
  matched: "ok",
  differences_found: "warn",
  resolved: "ok",
  open: "warn",
};

export function stateClass(value) {
  return STATE_CLASS[String(value || "").toLowerCase()] || "mute";
}

export function pill(value, tone) {
  return el("span", { class: `pill ${tone || stateClass(value)}`, text: String(value ?? "—") });
}

export function card({ title, subtitle, actions, body, tight = false, className = "" }) {
  return el(
    "section",
    { class: `card ${className}`.trim() },
    (title || actions) &&
      el(
        "div",
        { class: "card-head" },
        el("div", {}, el("h2", { text: title || "" }), subtitle && el("p", { text: subtitle })),
        actions || null,
      ),
    el("div", { class: `card-body${tight ? " tight" : ""}` }, body),
  );
}

export function kpi({ label, value, unit, sub }) {
  return el(
    "div",
    { class: "card kpi" },
    el("div", { class: "kpi-label", text: label }),
    el(
      "div",
      { class: "kpi-value" },
      String(value),
      unit ? el("small", { text: unit }) : null,
    ),
    sub ? el("div", { class: "kpi-sub" }, sub) : null,
  );
}

export function emptyState({ title, message, iconName = "inbox" }) {
  return el(
    "div",
    { class: "empty" },
    el("div", { class: "icon" }, icon(iconName)),
    el("h3", { text: title }),
    message ? el("p", { text: message }) : null,
  );
}

export function banner({ message, kind = "warn", action }) {
  return el(
    "div",
    { class: `banner ${kind}` },
    el("span", { class: "grow", text: message }),
    action || null,
  );
}

export function loadingCard(rows = 4) {
  return el(
    "div",
    { class: "card skeleton-card" },
    el("div", { class: "skeleton", style: "width:38%;margin-bottom:14px" }),
    ...Array.from({ length: rows }, (_, index) =>
      el("div", {
        class: "skeleton",
        style: `width:${92 - index * 9}%;margin-bottom:9px`,
      }),
    ),
  );
}

export function dataTable({ columns, rows, onRowClick, empty, footer }) {
  const table = el("table", { class: "data" });
  const head = el("tr");
  for (const column of columns) {
    head.append(
      el("th", {
        class: [column.align === "right" ? "num" : "", column.className || ""].join(" ").trim(),
        text: column.label,
        style: column.width ? `width:${column.width}` : null,
      }),
    );
  }
  table.append(el("thead", {}, head));

  const body = el("tbody");
  if (!rows.length) {
    body.append(
      el(
        "tr",
        { class: "empty-row" },
        el("td", { colSpan: columns.length }, empty || emptyState({ title: "Nothing here yet" })),
      ),
    );
  } else {
    for (const row of rows) {
      const tr = el("tr", { class: onRowClick ? "clickable" : "" });
      for (const column of columns) {
        const value = column.render ? column.render(row) : row[column.key];
        const cell = el("td", {
          class: [column.align === "right" ? "num" : "", column.className || ""].join(" ").trim(),
        });
        if (value instanceof Node) cell.append(value);
        else cell.textContent = value === undefined || value === null ? "—" : String(value);
        tr.append(cell);
      }
      if (onRowClick) tr.addEventListener("click", () => onRowClick(row));
      body.append(tr);
    }
  }
  table.append(body);
  return el("div", { class: "table-wrap" }, table, footer || null);
}

export function pager({ total, limit, offset, onPage }) {
  const from = total === 0 ? 0 : offset + 1;
  const to = Math.min(offset + limit, total);
  return el(
    "div",
    { class: "pager" },
    el("span", { text: `${num(from)}–${num(to)} of ${num(total)}` }),
    el(
      "div",
      { class: "btns" },
      el(
        "button",
        {
          class: "btn btn-sm",
          type: "button",
          disabled: offset <= 0,
          onclick: () => onPage(Math.max(0, offset - limit)),
        },
        icon("chevronLeft", 14),
        "Prev",
      ),
      el(
        "button",
        {
          class: "btn btn-sm",
          type: "button",
          disabled: to >= total,
          onclick: () => onPage(offset + limit),
        },
        "Next",
        icon("chevronRight", 14),
      ),
    ),
  );
}

export function bars(items, { total, tone = () => "" } = {}) {
  const sum = total ?? items.reduce((acc, item) => acc + item.count, 0);
  const max = Math.max(1, ...items.map((item) => item.count));
  return el(
    "div",
    { class: "bars" },
    ...items.map((item) =>
      el(
        "div",
        { class: "bar-row" },
        el("span", { class: "muted", text: item.label }),
        el(
          "div",
          { class: "bar-track" },
          el("div", {
            class: `bar-fill ${tone(item)}`.trim(),
            style: `width:${Math.round((item.count / max) * 100)}%`,
          }),
        ),
        el("span", { class: "num right", text: `${num(item.count)}${sum ? ` · ${pct(item.count, sum)}` : ""}` }),
      ),
    ),
  );
}

export function defs(pairs) {
  const dl = el("dl", { class: "defs" });
  for (const [label, value] of pairs) {
    if (value === undefined) continue;
    const dd = el("dd");
    if (value instanceof Node) dd.append(value);
    else dd.textContent = value === null || value === "" ? "—" : String(value);
    dl.append(el("div", {}, el("dt", { text: label }), dd));
  }
  return dl;
}

export function copyable(text, label) {
  const value = el("span", { class: "mono", text: label || text });
  value.title = "Click to copy";
  value.style.cursor = "pointer";
  value.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(text);
      toast("Copied", "ok");
    } catch {
      toast("Could not copy", "bad");
    }
  });
  return value;
}

/* ---------------------------------------------------------------- toasts --- */

export function toast(message, kind = "") {
  let host = document.getElementById("toasts");
  if (!host) {
    host = el("div", { class: "toasts", id: "toasts" });
    document.body.append(host);
  }
  const node = el("div", { class: `toast ${kind}`.trim(), text: message });
  host.append(node);
  setTimeout(() => {
    node.style.opacity = "0";
    node.style.transition = "opacity .2s ease";
    setTimeout(() => node.remove(), 220);
  }, kind === "bad" ? 5200 : 3200);
}

/* ----------------------------------------------------------------- modal --- */

export function modal({ title, description, body, confirmLabel = "Confirm", cancelLabel = "Cancel", danger = false, onConfirm }) {
  return new Promise((resolve) => {
    const close = (value) => {
      backdrop.remove();
      document.removeEventListener("keydown", onKey);
      resolve(value);
    };
    const onKey = (event) => {
      if (event.key === "Escape") close(null);
    };
    const confirm = el("button", {
      class: `btn ${danger ? "btn-danger" : "btn-primary"}`,
      type: "button",
      text: confirmLabel,
    });
    confirm.addEventListener("click", async () => {
      confirm.disabled = true;
      const original = confirm.textContent;
      confirm.textContent = "Working…";
      try {
        const result = onConfirm ? await onConfirm() : true;
        close(result);
      } catch (error) {
        confirm.disabled = false;
        confirm.textContent = original;
        toast(error.message || "That did not work.", "bad");
      }
    });
    const backdrop = el(
      "div",
      { class: "modal-backdrop", onclick: (event) => { if (event.target === backdrop) close(null); } },
      el(
        "div",
        { class: "modal" },
        el(
          "div",
          { class: "modal-head" },
          el("h2", { text: title }),
          description ? el("p", { text: description }) : null,
        ),
        el("div", { class: "modal-body" }, body),
        el(
          "div",
          { class: "modal-foot" },
          el("button", { class: "btn", type: "button", text: cancelLabel, onclick: () => close(null) }),
          confirm,
        ),
      ),
    );
    document.body.append(backdrop);
    document.addEventListener("keydown", onKey);
  });
}

export function field({ label, hint, control }) {
  return el(
    "label",
    { class: "field" },
    el("span", { text: label }),
    control,
    hint ? el("span", { class: "hint", text: hint }) : null,
  );
}

export function input({ value = "", placeholder = "", type = "text", name = "" } = {}) {
  return el("input", { type, value, placeholder, name, spellcheck: false });
}

export function select({ options, value = "", placeholder }) {
  const node = el("select");
  if (placeholder) node.append(el("option", { value: "", text: placeholder }));
  for (const option of options) {
    const item = typeof option === "string" ? { value: option, label: option } : option;
    node.append(el("option", { value: item.value, text: item.label }));
  }
  node.value = value;
  return node;
}

export function backLink(href, text) {
  return el("a", { class: "btn btn-quiet btn-sm", href }, icon("arrowLeft", 14), text);
}
