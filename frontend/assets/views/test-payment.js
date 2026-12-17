// Test payment: one button that walks the whole flow with real API calls.

import { api } from "../api.js";
import * as ui from "../ui.js";
import { openPaymentDetail } from "../payment-detail.js";

export const meta = { title: "Test payment", subtitle: "Run one payment end to end and watch every step" };

const TOP_UP_BUFFER = 10;

const STEPS = [
  { key: "quote", label: "Read the bill from the biller" },
  { key: "customer", label: "Create the customer" },
  { key: "funding", label: "Add a funding source for the customer" },
  { key: "wallet", label: "Open the wallet" },
  { key: "topup", label: "Top up the wallet from that source" },
  { key: "pay", label: "Send the payment" },
  { key: "settle", label: "Wait for the biller to settle" },
];

let services = [];
let stepState = {};

export async function render(root, ctx) {
  stepState = {};
  root.innerHTML = ui.toHtml(ui.html`
    <div class="grid-two">
      <section class="card">
        <div class="card-head">
          <div>
            <h2>Run a payment</h2>
            <p>Every call below is the real API: inquiry, hold, biller call, state change.</p>
          </div>
        </div>
        <div class="card-body">
          <form id="pay-form" class="stack" autocomplete="off">
            <label class="field">
              <span class="field-label">Service</span>
              <select class="select" id="service">${ui.skeletonTable(1, 1)}</select>
            </label>
            <div id="inputs" class="form-grid"></div>
            <fieldset style="border:0;padding:0;margin:0" class="stack">
              <span class="field-label">Customer</span>
              <div class="row">
                <label class="row" style="gap:6px"><input type="radio" name="customer-mode" value="new" checked> New customer</label>
                <label class="row" style="gap:6px"><input type="radio" name="customer-mode" value="existing"> Existing customer id</label>
              </div>
              <input class="input mono" id="customer-id" placeholder="00000000-0000-0000-0000-000000000000" hidden>
            </fieldset>
            <label class="row" style="gap:8px">
              <input type="checkbox" id="topup" checked>
              <span class="small">Top up the wallet first from a mock card (bill + fee + ${TOP_UP_BUFFER}.00 EGP)</span>
            </label>
            <p class="form-error" id="pay-error" hidden></p>
            <div class="row">
              <button class="btn" type="submit" id="run">Run test payment</button>
              <span class="field-hint" id="run-hint"></span>
            </div>
          </form>
        </div>
      </section>

      <section class="card">
        <div class="card-head">
          <div>
            <h2>Steps</h2>
            <p>The same order the payment service follows.</p>
          </div>
        </div>
        <div class="card-body">
          <div class="steps" id="steps"></div>
          <div id="result" style="margin-top:16px"></div>
        </div>
      </section>
    </div>`);

  renderSteps(root);

  try {
    const billers = await api.billers();
    if (!ctx.isCurrent()) return;
    services = billers.flatMap((biller) =>
      biller.services
        .filter((service) => service.active)
        .map((service) => ({
          ...service,
          billerKey: biller.adapter_key,
          billerName: biller.name,
        })),
    );
    const select = root.querySelector("#service");
    if (!services.length) {
      select.innerHTML = '<option value="">No active services</option>';
      root.querySelector("#run").disabled = true;
      root.querySelector("#pay-error").textContent =
        "The catalog has no active service. Add one on the Billers & services screen.";
      root.querySelector("#pay-error").hidden = false;
      return;
    }
    select.innerHTML = services
      .map(
        (service) =>
          `<option value="${ui.esc(service.id)}">${ui.esc(service.billerName)} · ${ui.esc(
            service.name,
          )}</option>`,
      )
      .join("");
    renderInputs(root);
    select.addEventListener("change", () => renderInputs(root));
  } catch (error) {
    if (!ctx.isCurrent()) return;
    root.querySelector("#pay-error").textContent = error.message;
    root.querySelector("#pay-error").hidden = false;
  }

  root.querySelectorAll('input[name="customer-mode"]').forEach((radio) => {
    radio.addEventListener("change", () => {
      const existing = root.querySelector('input[name="customer-mode"]:checked').value === "existing";
      root.querySelector("#customer-id").hidden = !existing;
    });
  });

  root.querySelector("#pay-form").addEventListener("submit", (event) => {
    event.preventDefault();
    run(root, ctx);
  });
}

function newTopUpKey() {
  return typeof crypto !== "undefined" && crypto.randomUUID
    ? `console-topup-${crypto.randomUUID()}`
    : `console-topup-${Date.now()}`;
}

function currentService(root) {
  const id = root.querySelector("#service").value;
  return services.find((service) => service.id === id) || null;
}

function renderInputs(root) {
  const service = currentService(root);
  const holder = root.querySelector("#inputs");
  if (!service) {
    holder.innerHTML = "";
    return;
  }
  holder.innerHTML = ui.toHtml(
    ui.html`${service.required_inputs.map(
      (input) => ui.html`<label class="field">
        <span class="field-label">${input.field_name
          .replace(/_/g, " ")
          .replace(/^./, (ch) => ch.toUpperCase())}</span>
        <input class="input mono" data-input="${input.field_name}" placeholder="${input.field_name}" required>
      </label>`,
    )}`,
  );
}

function renderSteps(root) {
  const holder = root.querySelector("#steps");
  holder.innerHTML = ui.toHtml(ui.html`${STEPS.map((step) => {
    const state = stepState[step.key] || { status: "idle" };
    const label =
      state.status === "done"
        ? "done"
        : state.status === "running"
          ? "running"
          : state.status === "failed"
            ? "failed"
            : state.status === "skipped"
              ? "skipped"
              : "waiting";
    return ui.html`<div class="step ${state.status || ""}">
      <span class="step-icon"></span>
      <div>
        <div class="step-label">${step.label}</div>
        <div class="step-detail">${state.detail || ""}</div>
      </div>
      <span class="step-state">${label}</span>
    </div>`;
  })}`);
}

function setStep(root, key, status, detail) {
  stepState[key] = { status, detail };
  renderSteps(root);
}

async function run(root, ctx) {
  const service = currentService(root);
  const error = root.querySelector("#pay-error");
  const button = root.querySelector("#run");
  const hint = root.querySelector("#run-hint");
  const result = root.querySelector("#result");
  error.hidden = true;
  result.innerHTML = "";
  stepState = {};
  renderSteps(root);

  const inputs = {};
  root.querySelectorAll("[data-input]").forEach((input) => {
    inputs[input.dataset.input] = input.value.trim();
  });

  const mode = root.querySelector('input[name="customer-mode"]:checked').value;
  const existingId = root.querySelector("#customer-id").value.trim();
  const wantsTopUp = root.querySelector("#topup").checked;

  if (mode === "existing" && !existingId) {
    error.textContent = "Paste the customer id, or switch to a new customer.";
    error.hidden = false;
    return;
  }
  for (const input of service.required_inputs) {
    if (!inputs[input.field_name]) {
      error.textContent = `Fill in ${input.field_name} first.`;
      error.hidden = false;
      return;
    }
  }

  button.disabled = true;
  hint.textContent = "Running…";

  try {
    setStep(root, "quote", "running", "Calling the biller adapter…");
    const quote = await api.inquiry({ biller_key: service.billerKey, customer_inputs: inputs });
    setStep(
      root,
      "quote",
      "done",
      `Bill ${ui.money(quote.amount)} EGP · fee ${ui.money(quote.service_fee)} EGP · total ${ui.money(
        quote.total,
      )} EGP`,
    );

    let customerId = existingId;
    if (mode === "new") {
      setStep(root, "customer", "running", "Creating a verified customer…");
      const customer = await api.createCustomer({ verification_level: "verified" });
      customerId = customer.id;
      setStep(root, "customer", "done", `Customer ${ui.shortId(customer.id, 12)} · verified`);
    } else {
      setStep(root, "customer", "skipped", `Using customer ${ui.shortId(customerId, 12)}`);
    }

    let fundingSource = null;
    if (wantsTopUp) {
      setStep(root, "funding", "running", "Adding a mock card for this customer…");
      fundingSource = await api.addFundingSource({
        owner_type: "customer",
        owner_id: customerId,
        kind: "card",
        last4: "4242",
      });
      setStep(
        root,
        "funding",
        "done",
        `${fundingSource.reference} · ${ui.money(fundingSource.available)} EGP available on the source`,
      );
    } else {
      setStep(root, "funding", "skipped", "Skipped: no top-up, so no source is needed");
    }

    setStep(root, "wallet", "running", "Opening the wallet…");
    const wallet = await api.openWallet({ owner_type: "customer", owner_id: customerId });
    setStep(
      root,
      "wallet",
      "done",
      `Wallet ${ui.shortId(wallet.id, 12)} · available ${ui.money(wallet.available)} EGP`,
    );

    if (wantsTopUp && fundingSource) {
      const amount = (Number(quote.total) + TOP_UP_BUFFER).toFixed(2);
      setStep(root, "topup", "running", `Charging ${amount} EGP to the source…`);
      const topUp = await api.topUp(wallet.id, amount, fundingSource.id, newTopUpKey());
      setStep(
        root,
        "topup",
        "done",
        `Source debit ${ui.shortId(topUp.source_entry_id, 8)} · wallet credit ${ui.shortId(
          topUp.entry_id,
          8,
        )} · available ${ui.money(topUp.available)} EGP`,
      );
    } else {
      setStep(root, "topup", "skipped", "Skipped: the wallet pays from its own balance");
    }

    setStep(root, "pay", "running", "Holding the funds and calling the biller…");
    const key =
      typeof crypto !== "undefined" && crypto.randomUUID
        ? crypto.randomUUID()
        : `demo-${Date.now()}`;
    const payment = await api.pay(
      {
        customer_id: customerId,
        service_id: service.id,
        amount: String(quote.amount),
        customer_inputs: inputs,
      },
      key,
    );
    setStep(
      root,
      "pay",
      payment.state === "rejected" ? "failed" : "done",
      `Reference ${payment.reference} · state ${payment.state}${payment.reason ? ` · ${payment.reason}` : ""}`,
    );

    let final = payment;
    if (["sent_to_biller", "unknown", "funds_held"].includes(payment.state)) {
      setStep(root, "settle", "running", "The biller answers asynchronously; polling the payment…");
      for (let attempt = 0; attempt < 8; attempt += 1) {
        await new Promise((resolve) => window.setTimeout(resolve, 1200));
        final = await api.payment(payment.reference);
        if (!["sent_to_biller", "unknown", "funds_held"].includes(final.state)) break;
      }
      setStep(root, "settle", "done", `Final state: ${final.state}`);
    } else {
      setStep(root, "settle", "done", "Settled during the biller call.");
    }

    renderResult(root, final, quote, key);
    hint.textContent = "";
    ui.toast(`Payment ${final.reference} is ${final.state}`, "ok");
  } catch (failure) {
    const running = STEPS.find((step) => stepState[step.key]?.status === "running");
    if (running) setStep(root, running.key, "failed", failure.message);
    error.textContent = failure.message;
    error.hidden = false;
    hint.textContent = "";
  } finally {
    button.disabled = false;
  }
}

function renderResult(root, payment, quote, key) {
  const holder = root.querySelector("#result");
  holder.innerHTML = ui.toHtml(ui.html`<div class="result-card">
    <div class="row">
      ${ui.statePill(payment.state)}
      <span class="mono strong">${payment.reference}</span>
    </div>
    <div class="detail-grid">
      <div class="detail-item"><div class="k">Bill</div><div class="v">${ui.money(
        payment.amount,
      )} EGP</div></div>
      <div class="detail-item"><div class="k">Fee</div><div class="v">${ui.money(payment.fee)} EGP</div></div>
      <div class="detail-item"><div class="k">Biller reference</div><div class="v mono">${
        payment.biller_reference || quote.biller_reference || "—"
      }</div></div>
      <div class="detail-item"><div class="k">Idempotency key</div><div class="v mono small">${key}</div></div>
    </div>
    ${payment.reason ? ui.html`<div class="field-hint">${payment.reason}</div>` : ui.raw("")}
    <div class="row">
      <button class="btn btn-ghost btn-sm" type="button" id="open-payment">Open the payment</button>
      <a class="btn btn-ghost btn-sm" href="#/payments">See it in Payments</a>
    </div>
  </div>`);
  holder.querySelector("#open-payment").addEventListener("click", () => {
    openPaymentDetail(payment.reference);
  });
}
