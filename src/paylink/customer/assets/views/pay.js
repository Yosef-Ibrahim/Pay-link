// Pay a bill: pick a biller, fill what that biller needs, and follow the
// payment through the API's own state.
//
// POST /payments takes service_id, amount and customer_inputs, with a unique
// Idempotency-Key header. The payment belongs to the token user, so no
// customer id is sent. The state shown comes from GET /payments/{reference}.

import * as api from "../api.js";
import * as ui from "../ui.js";

export const meta = { title: "Pay a bill", subtitle: "Electricity, water and mobile top-up" };

export async function render(root, ctx) {
  root.innerHTML = ui.toHtml(ui.html`<section class="card">
    <div class="card-body"><p class="muted">Loading the biller catalog…</p></div>
  </section>`);

  let billers = [];
  let wallet = null;
  try {
    billers = await api.billers();
    wallet = await api.findWallet();
    if (!wallet) wallet = await api.resolveWallet();
  } catch (error) {
    if (!ctx.isCurrent()) return;
    root.innerHTML = ui.toHtml(
      ui.errorBlock({ title: "The biller catalog could not load", body: error.message }),
    );
    root.querySelector('[data-action="retry"]').addEventListener("click", ctx.refresh);
    return;
  }
  if (!ctx.isCurrent()) return;

  if (!billers.length) {
    root.innerHTML = ui.toHtml(
      ui.emptyBlock({
        title: "No billers are available",
        body: "The catalog is empty, so there is nothing to pay yet.",
      }),
    );
    return;
  }

  const state = { biller: billers[0], service: billers[0].services[0] || null };
  root.innerHTML = ui.toHtml(shell(billers, wallet, state));
  bind(root, ctx, billers, wallet, state);
}

function shell(billers, wallet, state) {
  return ui.html`
    <div class="grid-two">
      <section class="card">
        <div class="card-head">
          <div>
            <h2>Pay a bill</h2>
            <p>Pick the company, then fill in what its bill needs.</p>
          </div>
          <span class="pill brand"><span class="dot"></span><span id="available">${ui.money(wallet.available)}</span> EGP available</span>
        </div>
        <div class="card-body">
          <div class="stack">
            <div class="bill-grid" id="billers">
              ${billers.map(
                (biller, index) => ui.html`<button class="bill-card" type="button" data-biller="${index}" aria-pressed="${index === 0}">
                  <span class="bill-card-name">${biller.name}</span>
                  <span class="bill-card-sub">${biller.services.map((service) => service.name).join(", ") || "No services"}</span>
                </button>`,
              )}
            </div>

            <form id="pay-form" class="stack" autocomplete="off">
              <div class="form-grid">
                <label class="field">
                  <span class="field-label">Service</span>
                  <select class="select" id="service"></select>
                </label>
                <label class="field">
                  <span class="field-label">Amount (EGP)</span>
                  <input class="input" id="amount" inputmode="decimal" placeholder="100.00">
                  <span class="field-hint" id="amount-hint"></span>
                </label>
              </div>
              <div class="form-grid" id="inputs"></div>
              <p class="form-error" id="pay-error" role="alert" hidden></p>
              <div class="inline-actions">
                <button class="btn" id="pay-submit" type="submit">Pay</button>
                <span class="small muted">The service fee is charged on top and shown on the result.</span>
              </div>
            </form>
          </div>
        </div>
      </section>

      <section class="card" id="result-card">
        <div class="card-head">
          <div>
            <h2>Payment</h2>
            <p>The state the API reports for this payment.</p>
          </div>
        </div>
        <div class="card-body" id="result-body">
          <p class="muted small">Nothing paid yet in this visit. The result appears here.</p>
        </div>
      </section>
    </div>`;
}

function bind(root, ctx, billers, wallet, state) {
  const serviceSelect = root.querySelector("#service");
  const inputs = root.querySelector("#inputs");
  const amount = root.querySelector("#amount");
  const amountHint = root.querySelector("#amount-hint");

  function paintServices() {
    const services = state.biller.services;
    serviceSelect.innerHTML = services
      .map((service) => `<option value="${ui.esc(service.id)}">${ui.esc(service.name)}</option>`)
      .join("");
    serviceSelect.disabled = services.length === 0;
    state.service = services[0] || null;
    paintInputs();
  }

  function paintInputs() {
    const service = state.service;
    if (!service) {
      inputs.innerHTML = "";
      amountHint.textContent = "";
      return;
    }
    const single = service.required_inputs.length === 1;
    inputs.innerHTML = service.required_inputs
      .map(
        (field) => `<label class="field${single ? " full" : ""}">
          <span class="field-label">${ui.esc(ui.fieldLabel(field.field_name))}</span>
          <input class="input" data-input="${ui.esc(field.field_name)}" autocomplete="off">
        </label>`,
      )
      .join("");
    amount.placeholder = Number(service.minimum_amount).toFixed(2);
    amountHint.textContent = `Between ${ui.money(service.minimum_amount)} and ${ui.money(service.maximum_amount)} EGP.`;
  }

  root.querySelector("#billers").addEventListener("click", (event) => {
    const button = event.target.closest("[data-biller]");
    if (!button) return;
    state.biller = billers[Number(button.dataset.biller)];
    for (const card of root.querySelectorAll("[data-biller]")) {
      card.setAttribute("aria-pressed", String(card === button));
    }
    paintServices();
  });

  serviceSelect.addEventListener("change", () => {
    state.service = state.biller.services.find((item) => item.id === serviceSelect.value) || null;
    paintInputs();
  });

  paintServices();

  root.querySelector("#pay-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const error = root.querySelector("#pay-error");
    const submit = root.querySelector("#pay-submit");
    const resultBody = root.querySelector("#result-body");
    error.hidden = true;

    const service = state.service;
    if (!service) {
      error.textContent = "This company has no active service to pay.";
      error.hidden = false;
      return;
    }
    const customerInputs = {};
    for (const field of service.required_inputs) {
      const input = root.querySelector(`[data-input="${field.field_name}"]`);
      const value = input ? input.value.trim() : "";
      if (!value) {
        error.textContent = `${ui.fieldLabel(field.field_name)} is required.`;
        error.hidden = false;
        input?.focus();
        return;
      }
      customerInputs[field.field_name] = value;
    }
    const amountValue = amount.value.trim();
    if (!amountValue || !/^\d+(\.\d{1,2})?$/.test(amountValue) || Number(amountValue) <= 0) {
      error.textContent = "Enter the amount you want to pay, with at most two decimals.";
      error.hidden = false;
      return;
    }
    const numeric = Number(amountValue);
    if (numeric < Number(service.minimum_amount) || numeric > Number(service.maximum_amount)) {
      error.textContent = `This service takes between ${ui.money(service.minimum_amount)} and ${ui.money(service.maximum_amount)} EGP.`;
      error.hidden = false;
      return;
    }

    submit.disabled = true;
    submit.textContent = "Paying…";
    try {
      const created = await api.pay(
        {
          service_id: service.id,
          amount: numeric.toFixed(2),
          customer_inputs: customerInputs,
        },
        api.newIdempotencyKey("pay"),
      );
      // A payment the API refused before it reached the ledger (an amount
      // outside the limits) has no stored record, so the create answer is the
      // fallback for those and there is nothing to track afterwards.
      let record = created;
      let stored = true;
      try {
        record = await api.payment(created.reference);
      } catch (lookupError) {
        if (lookupError.status !== 404) throw lookupError;
        stored = false;
      }
      if (stored) api.rememberPayment(record);
      resultBody.innerHTML = ui.toHtml(
        resultBlock(record, created.reason || record.reason, stored, state.biller, service),
      );
      const fresh = await api.wallet(wallet.id);
      root.querySelector("#available").textContent = ui.money(fresh.available);
      ui.toast(
        `Payment ${record.reference} is ${ui.stateMeta(record.state).label.toLowerCase()}`,
        record.state === "completed" ? "ok" : "bad",
      );
    } catch (err) {
      error.textContent = err.message;
      error.hidden = false;
    } finally {
      submit.disabled = false;
      submit.textContent = "Pay";
    }
  });
}

function resultBlock(payment, reason, stored, biller, service) {
  return ui.html`
    <div class="result-head">
      <div>
        <h2 class="mono">${payment.reference}</h2>
        <p class="small muted">${biller.name} · ${service.name}</p>
      </div>
      ${ui.statePill(payment.state)}
    </div>
    <div class="result-grid">
      <div><div class="k">Amount</div><div class="v">${ui.money(payment.amount)} EGP</div></div>
      <div><div class="k">Service fee</div><div class="v">${ui.money(payment.fee)} EGP</div></div>
      <div class="full"><div class="k">Biller reference</div><div class="v mono">${payment.biller_reference || "—"}</div></div>
      ${
        reason && payment.state !== "completed"
          ? ui.html`<div class="full"><div class="k">Reason</div><div class="v">${reason}</div></div>`
          : ""
      }
      ${
        stored
          ? ui.html`<div class="full">
              <a class="btn btn-ghost btn-sm" href="#/payments?ref=${encodeURIComponent(payment.reference)}">Track this payment</a>
            </div>`
          : ui.html`<div class="full"><p class="small muted">The API refused this payment before it was recorded, so there is nothing to track.</p></div>`
      }
    </div>`;
}
