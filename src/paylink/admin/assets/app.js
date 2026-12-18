// Console shell: session, sidebar, hash router and the shared page frame.
//
// Every screen is a module under ./views that exports render(container, ctx).
// The shell owns the title bar, the refresh button, the API status dot and the
// sign-out, so a screen only has to draw its own content.

import { ApiError, api, endSession, getToken, getUser, hasSession, health, login, startSession } from "./api.js";
import { el, icon, toast } from "./ui.js";

import * as overview from "./views/overview.js";
import * as customers from "./views/customers.js";
import * as wallets from "./views/wallets.js";
import * as payments from "./views/payments.js";
import * as refunds from "./views/refunds.js";
import * as catalog from "./views/catalog.js";
import * as reconciliation from "./views/reconciliation.js";
import * as outbox from "./views/outbox.js";
import * as database from "./views/database.js";
import * as settings from "./views/settings.js";

const NAV = [
  {
    group: "Operations",
    items: [
      { route: "overview", label: "Overview", icon: "grid" },
      { route: "customers", label: "Customers", icon: "users" },
      { route: "wallets", label: "Wallets & funding", icon: "wallet" },
      { route: "payments", label: "Payments", icon: "receipt" },
      { route: "refunds", label: "Refunds", icon: "undo" },
      { route: "reconciliation", label: "Reconciliation", icon: "scale" },
      { route: "outbox", label: "Outbox & workers", icon: "inbox" },
    ],
  },
  {
    group: "Catalog",
    items: [{ route: "billers", label: "Billers & services", icon: "grid" }],
  },
  {
    group: "Data",
    items: [
      { route: "database", label: "Database", icon: "database" },
      { route: "recent", label: "Recent writes", icon: "sliders" },
    ],
  },
  {
    group: "System",
    items: [{ route: "settings", label: "Fees & limits", icon: "sliders" }],
  },
];

const ROUTES = [
  { pattern: "overview", view: overview.render, title: "Overview", subtitle: "Live state of customers, money, payments and workers" },
  { pattern: "customers", view: customers.renderList, title: "Customers", subtitle: "Accounts, verification and wallet balances" },
  { pattern: "customers/:id", view: customers.renderDetail, title: "Customer", subtitle: "Profile, wallet, payments and audit trail" },
  { pattern: "wallets", view: wallets.renderList, title: "Wallets & funding", subtitle: "Ledger balances, holds and top-ups" },
  { pattern: "wallets/:id", view: wallets.renderDetail, title: "Wallet", subtitle: "Every ledger entry behind this balance" },
  { pattern: "payments", view: payments.renderList, title: "Payments", subtitle: "Every payment, its state and what it cost" },
  { pattern: "payments/:reference", view: payments.renderDetail, title: "Payment", subtitle: "Biller attempts, ledger movements and audit trail" },
  { pattern: "refunds", view: refunds.render, title: "Refunds", subtitle: "Requests waiting for a decision" },
  { pattern: "billers", view: catalog.render, title: "Billers & services", subtitle: "The catalog the payment flow reads" },
  { pattern: "reconciliation", view: reconciliation.render, title: "Reconciliation", subtitle: "Settlement runs and Unknown payments" },
  { pattern: "outbox", view: outbox.render, title: "Outbox & workers", subtitle: "Domain events and what each worker has consumed" },
  { pattern: "database", view: database.renderTables, title: "Database", subtitle: "Every table in the schema, read-only" },
  { pattern: "database/:table", view: database.renderTable, title: "Table", subtitle: "Columns and rows, read-only" },
  { pattern: "recent", view: database.renderRecent, title: "Recent writes", subtitle: "The newest rows written across the schema" },
  { pattern: "settings", view: settings.render, title: "Fees & limits", subtitle: "Configuration the payment flow reads" },
];

const state = {
  container: null,
  title: null,
  subtitle: null,
  current: null,
};

function parseHash() {
  const raw = (location.hash || "#/overview").replace(/^#\/?/, "");
  const [pathPart, queryPart] = raw.split("?");
  return {
    segments: pathPart.split("/").filter(Boolean),
    query: new URLSearchParams(queryPart || ""),
  };
}

function matchRoute(segments) {
  for (const route of ROUTES) {
    const parts = route.pattern.split("/");
    if (parts.length !== segments.length) continue;
    const params = {};
    let ok = true;
    for (let index = 0; index < parts.length; index += 1) {
      if (parts[index].startsWith(":")) params[parts[index].slice(1)] = decodeURIComponent(segments[index]);
      else if (parts[index] !== segments[index]) {
        ok = false;
        break;
      }
    }
    if (ok) return { route, params };
  }
  return null;
}

function buildNav() {
  const nav = document.getElementById("nav");
  nav.replaceChildren();
  const { segments } = parseHash();
  const active = segments[0] || "overview";
  for (const group of NAV) {
    nav.append(el("div", { class: "nav-group", text: group.group }));
    for (const item of group.items) {
      const isActive =
        item.route === active ||
        (item.route === "database" && active === "database") ||
        (item.route === "recent" && active === "recent");
      nav.append(
        el(
          "a",
          { class: `nav-item${isActive ? " active" : ""}`, href: `#/${item.route}` },
          icon(item.icon),
          el("span", { text: item.label }),
        ),
      );
    }
  }
}

async function route() {
  const { segments, query } = parseHash();
  const matched = matchRoute(segments);
  if (!matched) {
    location.hash = "#/overview";
    return;
  }
  state.current = matched;
  state.title.textContent = matched.route.title;
  state.subtitle.textContent = matched.route.subtitle || "";
  buildNav();

  const ctx = {
    navigate: (hash) => {
      location.hash = hash;
    },
    refresh: () => route(),
    setTitle: (title, subtitle) => {
      state.title.textContent = title;
      if (subtitle !== undefined) state.subtitle.textContent = subtitle;
    },
  };

  state.container.replaceChildren();
  try {
    await matched.route.view(state.container, { ...matched.params, query }, ctx);
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      endSession();
      showLogin("Your session ended. Sign in again.");
      return;
    }
    state.container.replaceChildren(
      el(
        "div",
        { class: "banner" },
        el("span", { class: "grow", text: error.message || "This screen failed to load." }),
        el("button", {
          class: "btn btn-sm",
          type: "button",
          text: "Retry",
          onclick: () => route(),
        }),
      ),
    );
  }
}

/* ------------------------------------------------------------------ login --- */

function showLogin(message) {
  document.getElementById("app").hidden = true;
  const loginView = document.getElementById("login");
  loginView.hidden = false;
  const form = document.getElementById("login-form");
  const error = document.getElementById("login-error");
  const submit = document.getElementById("login-submit");
  error.hidden = !message;
  error.textContent = message || "";
  form.querySelector("[name=name]").focus();

  form.onsubmit = async (event) => {
    event.preventDefault();
    const name = form.querySelector("[name=name]").value.trim();
    const password = form.querySelector("[name=password]").value;
    if (!name || !password) {
      error.hidden = false;
      error.textContent = "Enter the admin account name and password.";
      return;
    }
    submit.disabled = true;
    submit.textContent = "Signing in…";
    error.hidden = true;
    try {
      const payload = await login(name, password);
      if (!payload.user || payload.user.role !== "admin") {
        error.hidden = false;
        error.textContent = `Signed in, but "${payload.user ? payload.user.name : name}" is a ${payload.user ? payload.user.role : "normal"} account. This console needs the admin account (ADMIN_NAME / ADMIN_PASSWORD in .env).`;
        return;
      }
      startSession(payload.access_token, payload.user);
      enterApp();
    } catch (failure) {
      error.hidden = false;
      error.textContent = failure.message || "Sign in failed.";
    } finally {
      submit.disabled = false;
      submit.textContent = "Sign in";
    }
  };
}

function enterApp() {
  document.getElementById("login").hidden = true;
  document.getElementById("app").hidden = false;
  const user = getUser();
  document.getElementById("who-name").textContent = user ? user.name : "admin";
  document.getElementById("who-role").textContent = user ? `${user.role} account` : "";
  document.getElementById("avatar").textContent = (user && user.name ? user.name[0] : "A").toUpperCase();
  if (!location.hash || location.hash === "#/") location.hash = "#/overview";
  route();
}

/* ------------------------------------------------------------------- boot --- */

async function checkApi() {
  const dot = document.getElementById("api-dot");
  const text = document.getElementById("api-state-text");
  try {
    await health();
    dot.className = "dot ok";
    text.textContent = "API reachable";
  } catch {
    dot.className = "dot bad";
    text.textContent = "API not reachable";
  }
}

function boot() {
  state.container = document.getElementById("view");
  state.title = document.getElementById("page-title");
  state.subtitle = document.getElementById("page-subtitle");

  document.getElementById("refresh").addEventListener("click", () => route());
  document.getElementById("sign-out").addEventListener("click", () => {
    endSession();
    showLogin("Signed out.");
  });
  window.addEventListener("hashchange", () => {
    if (hasSession()) route();
  });

  checkApi();
  setInterval(checkApi, 30000);

  if (hasSession()) enterApp();
  else showLogin("");
}

boot();

export { toast, api, getToken };
