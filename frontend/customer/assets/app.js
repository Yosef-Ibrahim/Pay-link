// Customer app shell: the sign-in gate, the session, and the hash router.

import * as api from "./api.js";
import * as ui from "./ui.js";
import * as walletView from "./views/wallet.js";
import * as topUpView from "./views/top-up.js";
import * as payView from "./views/pay.js";
import * as paymentsView from "./views/payments.js";

const VIEWS = {
  wallet: walletView,
  "top-up": topUpView,
  pay: payView,
  payments: paymentsView,
};

const els = {
  app: document.getElementById("app"),
  view: document.getElementById("view"),
  banner: document.getElementById("banner"),
  title: document.getElementById("page-title"),
  subtitle: document.getElementById("page-subtitle"),
  gate: document.getElementById("gate"),
  gateForm: document.getElementById("gate-form"),
  gateError: document.getElementById("gate-error"),
  tabSignin: document.getElementById("tab-signin"),
  tabRegister: document.getElementById("tab-register"),
  panelSignin: document.getElementById("panel-signin"),
  panelRegister: document.getElementById("panel-register"),
  accountReady: document.getElementById("account-ready"),
  newAccountId: document.getElementById("new-account-id"),
  accountContinue: document.getElementById("account-continue"),
  signinName: document.getElementById("signin-name"),
  signinPassword: document.getElementById("signin-password"),
  signinSubmit: document.getElementById("signin-submit"),
  registerName: document.getElementById("register-name"),
  registerMobile: document.getElementById("register-mobile"),
  registerPassword: document.getElementById("register-password"),
  registerConfirm: document.getElementById("register-confirm"),
  registerSubmit: document.getElementById("register-submit"),
  accountChip: document.getElementById("account-chip"),
  accountLabel: document.getElementById("account-label"),
  signOut: document.getElementById("sign-out"),
  refresh: document.getElementById("refresh"),
  apiDot: document.getElementById("api-dot"),
  apiText: document.getElementById("api-state-text"),
};

let renderTicket = 0;
let authMode = "signin";
let accountReady = false;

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

/* ---------- gate ---------- */

function setAuthMode(mode) {
  authMode = mode;
  els.tabSignin.setAttribute("aria-selected", String(mode === "signin"));
  els.tabRegister.setAttribute("aria-selected", String(mode === "register"));
  els.panelSignin.hidden = mode !== "signin";
  els.panelRegister.hidden = mode !== "register";
  els.accountReady.hidden = true;
  els.gateError.hidden = true;
  accountReady = false;
}

function openGate(message) {
  els.gate.hidden = false;
  els.app.hidden = true;
  els.accountChip.hidden = true;
  els.signOut.hidden = true;
  els.signinPassword.value = "";
  els.registerPassword.value = "";
  els.registerConfirm.value = "";
  setAuthMode("signin");
  if (message) {
    els.gateError.textContent = message;
    els.gateError.hidden = false;
  }
  window.setTimeout(() => els.signinName.focus(), 30);
}

function gateError(message) {
  els.gateError.textContent = message;
  els.gateError.hidden = false;
}

function enterApp() {
  const user = api.getUser();
  els.gate.hidden = true;
  els.app.hidden = false;
  els.accountChip.hidden = false;
  els.signOut.hidden = false;
  els.accountLabel.textContent = user ? user.name : "Signed in";
  if (!location.hash) history.replaceState(null, "", "#/wallet");
  hideBanner();
  render();
}

/* A token on its own is not enough: the wallet id comes from the API, so a
   fresh sign-in resolves it before the screens load. */
async function afterSignIn() {
  try {
    await api.resolveWallet();
  } catch (error) {
    showBanner(
      `Signed in, but your wallet could not be opened: ${error.message}`,
      { kind: "bad" },
    );
  }
}

async function signIn(event) {
  event.preventDefault();
  if (accountReady) return;
  const name = els.signinName.value.trim();
  const password = els.signinPassword.value;
  if (!name || !password) {
    gateError("Enter your name and password.");
    return;
  }
  els.gateError.hidden = true;
  els.signinSubmit.disabled = true;
  els.signinSubmit.textContent = "Signing in…";
  try {
    const token = await api.login(name, password);
    api.startSession(token.access_token, token.user);
    els.signinPassword.value = "";
    await afterSignIn();
    enterApp();
  } catch (error) {
    gateError(
      error.status === 401
        ? "That name and password do not match. Check both and try again."
        : error.status === 429
          ? "Too many failed attempts. Wait a minute and try again."
          : error.message,
    );
  } finally {
    els.signinSubmit.disabled = false;
    els.signinSubmit.textContent = "Sign in";
  }
}

async function register(event) {
  event.preventDefault();
  if (accountReady) return;
  const name = els.registerName.value.trim();
  const mobile = els.registerMobile.value.trim();
  const password = els.registerPassword.value;
  const confirm = els.registerConfirm.value;
  if (!name) {
    gateError("Enter the name you want to sign in with.");
    return;
  }
  if (!mobile) {
    gateError("Enter your mobile number.");
    return;
  }
  if (password.length < 8) {
    gateError("The password needs at least 8 characters.");
    return;
  }
  if (password !== confirm) {
    gateError("The two passwords do not match.");
    return;
  }
  els.gateError.hidden = true;
  els.registerSubmit.disabled = true;
  els.registerSubmit.textContent = "Creating…";
  try {
    // Registration opens the wallet and answers with its id.
    const created = await api.register(name, mobile, password);
    // Then sign in with the same name and password to get a token.
    const token = await api.login(name, password);
    api.startSession(token.access_token, token.user);
    api.setWalletId(created.wallet_id);
    els.registerPassword.value = "";
    els.registerConfirm.value = "";
    els.newAccountId.textContent = `${created.name} · wallet ${created.wallet_id}`;
    els.panelRegister.hidden = true;
    els.accountReady.hidden = false;
    accountReady = true;
  } catch (error) {
    gateError(error.message);
  } finally {
    els.registerSubmit.disabled = false;
    els.registerSubmit.textContent = "Create my account";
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

function parseRoute() {
  const raw = location.hash.replace(/^#\/?/, "");
  const [name, query = ""] = raw.split("?");
  const key = Object.prototype.hasOwnProperty.call(VIEWS, name) ? name : "wallet";
  return { key, params: new URLSearchParams(query) };
}

export function navigate(hash, { replace = false } = {}) {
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

async function render() {
  const { key, params } = parseRoute();
  const view = VIEWS[key];
  const ticket = ++renderTicket;

  document.title = `${view.meta.title} · PayLink`;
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
    navigate,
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

window.addEventListener("paylink:signed-out", () => {
  api.endSession();
  openGate("Your session ended. Sign in again to continue.");
});

els.gateForm.addEventListener("submit", (event) => {
  if (authMode === "register") register(event);
  else signIn(event);
});
els.tabSignin.addEventListener("click", () => setAuthMode("signin"));
els.tabRegister.addEventListener("click", () => setAuthMode("register"));
els.accountContinue.addEventListener("click", enterApp);
els.signOut.addEventListener("click", () => {
  api.endSession();
  history.replaceState(null, "", "#/wallet");
  openGate();
});
els.refresh.addEventListener("click", () => {
  hideBanner();
  render();
  checkHealth();
});

checkHealth();
window.setInterval(checkHealth, 60000);

/* The API has no /auth/me, so the customer record is the token check. */
if (api.hasSession()) {
  const user = api.getUser();
  api
    .customer(user.id)
    .then(async () => {
      if (!api.getWalletId()) await afterSignIn();
      enterApp();
    })
    .catch((error) => {
      if (error.status === 401) {
        api.endSession();
        openGate("Your session ended. Sign in again to continue.");
      } else {
        enterApp();
        showBanner(error.message, { kind: "bad" });
      }
    });
} else {
  openGate();
}
