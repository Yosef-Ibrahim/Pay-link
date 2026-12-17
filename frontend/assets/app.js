// Shell: hash router, token gate, navigation and the global 401 message.

import { api, clearToken, hasToken, setToken } from "./api.js";
import * as ui from "./ui.js";
import * as overview from "./views/overview.js";
import * as payments from "./views/payments.js";
import * as wallets from "./views/wallets.js";
import * as funding from "./views/funding.js";
import * as customers from "./views/customers.js";
import * as catalog from "./views/catalog.js";
import * as bulkImport from "./views/import.js";
import * as fees from "./views/fees.js";
import * as notifications from "./views/notifications.js";
import * as database from "./views/database.js";
import * as settings from "./views/settings.js";
import * as sandbox from "./views/test-payment.js";

const VIEWS = {
  overview,
  payments,
  wallets,
  funding,
  customers,
  catalog,
  import: bulkImport,
  fees,
  notifications,
  database,
  settings,
  "test-payment": sandbox,
};

const els = {
  view: document.getElementById("view"),
  banner: document.getElementById("banner"),
  title: document.getElementById("page-title"),
  subtitle: document.getElementById("page-subtitle"),
  gate: document.getElementById("gate"),
  gateForm: document.getElementById("gate-form"),
  gateError: document.getElementById("gate-error"),
  gateSubmit: document.getElementById("gate-submit"),
  tokenInput: document.getElementById("token-input"),
  chip: document.getElementById("token-chip"),
  changeToken: document.getElementById("change-token"),
  refresh: document.getElementById("refresh"),
  apiDot: document.getElementById("api-dot"),
  apiText: document.getElementById("api-state-text"),
};

let renderTicket = 0;

function parseRoute() {
  const raw = location.hash.replace(/^#\/?/, "");
  const [name, query = ""] = raw.split("?");
  const key = Object.prototype.hasOwnProperty.call(VIEWS, name) ? name : "overview";
  return { key, params: new URLSearchParams(query) };
}

function setHash(hash, { replace = false } = {}) {
  const url = hash.startsWith("#") ? hash : `#/${hash}`;
  if (location.hash === url) {
    render();
    return;
  }
  if (replace) {
    history.replaceState(null, "", url);
    render();
    return;
  }
  location.hash = url;
}

export function navigate(hash, options) {
  setHash(hash, options);
}

/* ---------- banner ---------- */

function hideBanner() {
  els.banner.hidden = true;
  els.banner.className = "banner";
  els.banner.innerHTML = "";
}

function showBanner(message, { kind = "", actionLabel, onAction } = {}) {
  els.banner.className = `banner ${kind}`.trim();
  els.banner.hidden = false;
  els.banner.innerHTML = "";
  const body = document.createElement("div");
  body.className = "banner-body";
  body.textContent = message;
  els.banner.appendChild(body);
  if (actionLabel) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn btn-ghost btn-sm";
    button.textContent = actionLabel;
    button.addEventListener("click", onAction);
    els.banner.appendChild(button);
  }
  const dismiss = document.createElement("button");
  dismiss.type = "button";
  dismiss.className = "btn btn-quiet btn-icon";
  dismiss.setAttribute("aria-label", "Dismiss message");
  dismiss.innerHTML =
    '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="m5.5 5.5 9 9M14.5 5.5l-9 9"/></svg>';
  dismiss.addEventListener("click", hideBanner);
  els.banner.appendChild(dismiss);
}

/* ---------- token chip ---------- */

function setTokenState(state) {
  if (state === "active") {
    els.chip.hidden = false;
    els.chip.className = "token-chip";
    els.chip.lastElementChild.textContent = "Admin token active";
    els.changeToken.hidden = false;
  } else if (state === "rejected") {
    els.chip.hidden = false;
    els.chip.className = "token-chip bad";
    els.chip.lastElementChild.textContent = "Token rejected";
    els.changeToken.hidden = false;
  } else {
    els.chip.hidden = true;
    els.changeToken.hidden = true;
  }
}

/* ---------- gate ---------- */

function openGate(message) {
  els.gate.hidden = false;
  els.tokenInput.value = "";
  if (message) {
    els.gateError.textContent = message;
    els.gateError.hidden = false;
  } else {
    els.gateError.hidden = true;
  }
  window.setTimeout(() => els.tokenInput.focus(), 30);
}

function closeGate() {
  els.gate.hidden = true;
  els.gateError.hidden = true;
  els.tokenInput.value = "";
}

async function submitGate(event) {
  event.preventDefault();
  const value = els.tokenInput.value.trim();
  if (!value) return;
  setToken(value);
  els.gateSubmit.disabled = true;
  els.gateSubmit.textContent = "Checking token…";
  try {
    await api.overview();
    closeGate();
    setTokenState("active");
    hideBanner();
    await render();
    setApiState(true);
  } catch (error) {
    clearToken();
    if (error.status === 401) {
      els.gateError.textContent =
        "The API rejected that token (401). Copy PAYLINK_ADMIN_TOKEN from .env and try again.";
    } else if (error.kind === "network") {
      els.gateError.textContent =
        "Cannot reach the PayLink API on this address. Start the app, then try again.";
      setApiState(false);
    } else {
      els.gateError.textContent = error.message;
    }
    els.gateError.hidden = false;
  } finally {
    els.gateSubmit.disabled = false;
    els.gateSubmit.textContent = "Open console";
  }
}

/* ---------- api state ---------- */

function setApiState(online) {
  els.apiDot.className = `dot ${online ? "ok" : "bad"}`;
  els.apiText.textContent = online ? "API online" : "API unreachable";
}

async function checkHealth() {
  try {
    const response = await fetch("/health", { cache: "no-store" });
    const payload = await response.json();
    setApiState(response.ok && payload.status === "ok");
  } catch {
    setApiState(false);
  }
}

/* ---------- router ---------- */

async function render() {
  const { key, params } = parseRoute();
  const view = VIEWS[key];
  const ticket = ++renderTicket;
  ui.closeDrawer();

  document.title = `${view.meta.title} · PayLink console`;
  els.title.textContent = view.meta.title;
  els.subtitle.textContent = view.meta.subtitle;
  for (const link of document.querySelectorAll(".nav-item")) {
    if (link.dataset.route === key) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  els.view.innerHTML = "";

  const ctx = {
    params,
    isCurrent: () => ticket === renderTicket,
    setSubtitle: (text) => {
      if (ticket === renderTicket) els.subtitle.textContent = text;
    },
    navigate: setHash,
    refresh: render,
  };

  try {
    await view.render(els.view, ctx);
  } catch (error) {
    if (ticket !== renderTicket) return;
    els.view.innerHTML = ui.toHtml(ui.errorBlock({ body: error.message }));
    els.view.querySelector('[data-action="retry"]')?.addEventListener("click", render);
  }
}

/* ---------- wiring ---------- */

window.addEventListener("hashchange", () => {
  hideBanner();
  render();
});

window.addEventListener("paylink:unauthorized", () => {
  setTokenState("rejected");
  showBanner("The admin token was rejected (401). Paste a valid token to continue.", {
    actionLabel: "Change token",
    onAction: () => openGate("Paste the admin token to reconnect."),
  });
});

els.gateForm.addEventListener("submit", submitGate);
els.changeToken.addEventListener("click", () => openGate("Paste a different admin token."));
els.refresh.addEventListener("click", () => {
  hideBanner();
  render();
  checkHealth();
});

if (!location.hash) history.replaceState(null, "", "#/overview");
checkHealth();
window.setInterval(checkHealth, 60000);

if (hasToken()) {
  setTokenState("active");
  render();
} else {
  openGate();
}
