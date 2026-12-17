// Settings: the tunable numbers an operator changes without a redeploy.

import { api } from "../api.js";
import * as ui from "../ui.js";

export const meta = { title: "Settings", subtitle: "Limits, timeouts and fraud thresholds" };

export async function render(root, ctx) {
  root.innerHTML = ui.toHtml(ui.html`
    <div class="grid-two">
      <section class="card">
        <div class="card-head">
          <div>
            <h2>Payment limits</h2>
            <p>Per-payment range and the daily ceiling per verification level.</p>
          </div>
        </div>
        <div class="card-body">
          <form id="limits-form" class="stack" autocomplete="off">
            <div class="form-grid">
              <label class="field">
                <span class="field-label">Minimum per payment (EGP)</span>
                <input class="input" type="number" step="0.01" min="0" id="limit-min">
              </label>
              <label class="field">
                <span class="field-label">Maximum per payment (EGP)</span>
                <input class="input" type="number" step="0.01" min="0" id="limit-max">
              </label>
              <label class="field">
                <span class="field-label">Daily limit, basic (EGP)</span>
                <input class="input" type="number" step="0.01" min="0" id="limit-basic">
              </label>
              <label class="field">
                <span class="field-label">Daily limit, verified (EGP)</span>
                <input class="input" type="number" step="0.01" min="0" id="limit-verified">
              </label>
            </div>
            <p class="form-error" id="limits-error" hidden></p>
            <div class="row">
              <button class="btn" type="submit">Save limits</button>
              <span class="field-hint" id="limits-hint"></span>
            </div>
          </form>
        </div>
      </section>

      <section class="card">
        <div class="card-head">
          <div>
            <h2>Biller timeouts</h2>
            <p>How long the platform waits before a payment becomes Unknown, and when it re-queries.</p>
          </div>
        </div>
        <div class="card-body">
          <form id="timeout-form" class="stack" autocomplete="off">
            <div class="form-grid">
              <label class="field">
                <span class="field-label">Live timeout (seconds)</span>
                <input class="input" type="number" step="1" min="1" max="300" id="timeout-seconds">
              </label>
              <label class="field">
                <span class="field-label">Re-query offsets (minutes)</span>
                <input class="input" id="requery" placeholder="1, 5, 15">
              </label>
            </div>
            <p class="form-error" id="timeout-error" hidden></p>
            <div class="row">
              <button class="btn" type="submit">Save timeouts</button>
              <span class="field-hint" id="timeout-hint"></span>
            </div>
          </form>
        </div>
      </section>

      <section class="card">
        <div class="card-head">
          <div>
            <h2>Fraud thresholds</h2>
            <p>The velocity rule that rejects a payment before any money moves.</p>
          </div>
        </div>
        <div class="card-body">
          <form id="fraud-form" class="stack" autocomplete="off">
            <div class="form-grid">
              <label class="field">
                <span class="field-label">Max payments per window</span>
                <input class="input" type="number" step="1" min="1" max="100" id="fraud-max">
              </label>
              <label class="field">
                <span class="field-label">Window (seconds)</span>
                <input class="input" type="number" step="1" min="1" id="fraud-window">
              </label>
              <label class="field">
                <span class="field-label">Block for (minutes)</span>
                <input class="input" type="number" step="1" min="0" id="fraud-block">
              </label>
            </div>
            <p class="form-error" id="fraud-error" hidden></p>
            <div class="row">
              <button class="btn" type="submit">Save fraud rules</button>
              <span class="field-hint" id="fraud-hint"></span>
            </div>
          </form>
        </div>
      </section>
    </div>`);

  let config;
  try {
    config = await api.config();
  } catch (error) {
    if (!ctx.isCurrent()) return;
    root.innerHTML = ui.toHtml(
      ui.errorBlock({ title: "Settings could not load", body: error.message }),
    );
    root.querySelector('[data-action="retry"]').addEventListener("click", () => ctx.refresh());
    return;
  }

  const limits = config.limits || {};
  root.querySelector("#limit-min").value = limits.single_payment?.minimum ?? "";
  root.querySelector("#limit-max").value = limits.single_payment?.maximum ?? "";
  root.querySelector("#limit-basic").value = limits.daily?.basic ?? "";
  root.querySelector("#limit-verified").value = limits.daily?.verified ?? "";

  const timeouts = config.biller || {};
  root.querySelector("#timeout-seconds").value = timeouts.live_timeout_seconds ?? "";
  root.querySelector("#requery").value = (timeouts.requery_minutes || []).join(", ");

  const velocity = (config.fraud || {}).velocity || {};
  root.querySelector("#fraud-max").value = velocity.max_payments ?? "";
  root.querySelector("#fraud-window").value = velocity.window_seconds ?? "";
  root.querySelector("#fraud-block").value = velocity.block_minutes ?? "";

  bind(root, ctx, "limits-form", "limits-error", "limits-hint", async () => {
    const body = {
      single_payment: {
        minimum: value(root, "#limit-min"),
        maximum: value(root, "#limit-max"),
      },
      daily: {
        basic: value(root, "#limit-basic"),
        verified: value(root, "#limit-verified"),
      },
    };
    await api.updateLimits(body);
  });

  bind(root, ctx, "timeout-form", "timeout-error", "timeout-hint", async () => {
    const offsets = root
      .querySelector("#requery")
      .value.split(",")
      .map((part) => part.trim())
      .filter(Boolean)
      .map(Number);
    if (offsets.some((minute) => !Number.isInteger(minute) || minute < 1)) {
      throw new Error("Re-query offsets must be whole minutes, for example 1, 5, 15.");
    }
    await api.updateRuntime({
      timeouts: {
        live_timeout_seconds: Number(value(root, "#timeout-seconds")),
        requery_minutes: offsets,
      },
    });
  });

  bind(root, ctx, "fraud-form", "fraud-error", "fraud-hint", async () => {
    await api.updateRuntime({
      fraud: {
        max_payments: Number(value(root, "#fraud-max")),
        window_seconds: Number(value(root, "#fraud-window")),
        block_minutes: Number(value(root, "#fraud-block")),
      },
    });
  });
}

function value(root, selector) {
  return root.querySelector(selector).value.trim();
}

function bind(root, ctx, formId, errorId, hintId, submit) {
  root.querySelector(`#${formId}`).addEventListener("submit", async (event) => {
    event.preventDefault();
    const error = root.querySelector(`#${errorId}`);
    const hint = root.querySelector(`#${hintId}`);
    const button = event.target.querySelector("button[type=submit]");
    error.hidden = true;
    hint.textContent = "Saving…";
    button.disabled = true;
    try {
      await submit();
      hint.textContent = "Saved.";
      ui.toast("Settings saved", "ok");
    } catch (failure) {
      hint.textContent = "";
      error.textContent = failure.message;
      error.hidden = false;
    } finally {
      button.disabled = false;
    }
  });
}
