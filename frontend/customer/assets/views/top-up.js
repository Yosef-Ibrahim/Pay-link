// Top up: one form, one call. POST /wallets/{wallet_id}/top-ups credits the
// wallet with a ledger entry and answers with the new balance.

import * as api from "../api.js";
import * as ui from "../ui.js";

export const meta = { title: "Top up", subtitle: "Add money to your wallet" };

const QUICK_AMOUNTS = ["100.00", "250.00", "500.00", "1000.00"];

export async function render(root, ctx) {
  root.innerHTML = ui.toHtml(ui.html`<section class="card">
    <div class="card-body"><p class="muted">Loading your wallet…</p></div>
  </section>`);

  let wallet = null;
  try {
    wallet = await api.findWallet();
    if (!wallet) wallet = await api.resolveWallet();
  } catch (error) {
    if (!ctx.isCurrent()) return;
    root.innerHTML = ui.toHtml(
      ui.errorBlock({ title: "Top-up could not load", body: error.message }),
    );
    root.querySelector('[data-action="retry"]').addEventListener("click", ctx.refresh);
    return;
  }
  if (!ctx.isCurrent()) return;

  root.innerHTML = ui.toHtml(shell(wallet));
  bind(root, ctx, wallet);
}

function shell(wallet) {
  return ui.html`
    <div class="grid-two">
      <section class="card">
        <div class="card-head">
          <div>
            <h2>Add money</h2>
            <p>The amount is credited to your wallet straight away.</p>
          </div>
          <span class="pill brand"><span class="dot"></span><span id="available-pill">${ui.money(wallet.available)}</span> EGP available</span>
        </div>
        <div class="card-body">
          <form id="topup-form" class="stack" autocomplete="off">
            <div class="form-grid">
              <label class="field">
                <span class="field-label">Amount (EGP)</span>
                <input class="input" id="amount" inputmode="decimal" placeholder="250.00">
                <span class="field-hint">A positive amount with at most 2 decimal places.</span>
              </label>
              <label class="field">
                <span class="field-label">Quick amounts</span>
                <select class="select" id="quick">
                  <option value="">Choose an amount</option>
                  ${QUICK_AMOUNTS.map((value) => ui.html`<option value="${value}">${ui.money(value)} EGP</option>`)}
                </select>
                <span class="field-hint">Fills the field above.</span>
              </label>
            </div>
            <p class="form-error" id="topup-error" role="alert" hidden></p>
            <div class="inline-actions">
              <button class="btn" id="topup-submit" type="submit">Top up</button>
              <span class="small muted">Mock money: nothing is charged.</span>
            </div>
          </form>

          <div id="topup-result" hidden></div>
        </div>
      </section>

      <section class="card">
        <div class="card-head">
          <div>
            <h2>This wallet</h2>
            <p>Where the money lands.</p>
          </div>
        </div>
        <div class="card-body">
          <div class="detail-grid">
            <div class="detail-item full">
              <div class="k">Wallet id</div>
              <div class="v mono">${wallet.id}</div>
            </div>
            <div class="detail-item"><div class="k">Total</div><div class="v" id="wallet-total">${ui.money(wallet.total)} EGP</div></div>
            <div class="detail-item"><div class="k">Held</div><div class="v" id="wallet-held">${ui.money(wallet.held)} EGP</div></div>
            <div class="detail-item full"><div class="k">Available</div><div class="v" id="wallet-available">${ui.money(wallet.available)} EGP</div></div>
          </div>
          <div class="inline-actions actions-row">
            <button class="btn btn-ghost" id="go-pay" type="button">Pay a bill</button>
            <button class="btn btn-ghost" id="go-wallet" type="button">See the ledger</button>
          </div>
        </div>
      </section>
    </div>`;
}

function bind(root, ctx, wallet) {
  const form = root.querySelector("#topup-form");
  const error = root.querySelector("#topup-error");
  const submit = root.querySelector("#topup-submit");
  const amountInput = root.querySelector("#amount");
  const quick = root.querySelector("#quick");
  const result = root.querySelector("#topup-result");

  root.querySelector("#go-pay").addEventListener("click", () => ctx.navigate("#/pay"));
  root.querySelector("#go-wallet").addEventListener("click", () => ctx.navigate("#/wallet"));

  quick.addEventListener("change", () => {
    if (quick.value) amountInput.value = quick.value;
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    error.hidden = true;
    const raw = amountInput.value.trim();
    const amount = Number(raw);
    if (!raw || !Number.isFinite(amount) || amount <= 0) {
      error.textContent = "Enter the amount you want to add.";
      error.hidden = false;
      return;
    }
    if (!/^\d+(\.\d{1,2})?$/.test(raw)) {
      error.textContent = "Use digits only, with at most two decimal places.";
      error.hidden = false;
      return;
    }
    submit.disabled = true;
    submit.textContent = "Topping up…";
    try {
      const outcome = await api.topUp(wallet.id, amount.toFixed(2));
      result.hidden = false;
      result.innerHTML = ui.toHtml(topUpResult(outcome));
      amountInput.value = "";
      quick.value = "";
      // Fresh balances from the wallet itself, not from the reply alone.
      const fresh = await api.wallet(wallet.id);
      root.querySelector("#wallet-total").textContent = `${ui.money(fresh.total)} EGP`;
      root.querySelector("#wallet-held").textContent = `${ui.money(fresh.held)} EGP`;
      root.querySelector("#wallet-available").textContent = `${ui.money(fresh.available)} EGP`;
      root.querySelector("#available-pill").textContent = ui.money(fresh.available);
      ui.toast(`Top-up of ${ui.money(outcome.amount)} EGP added`, "ok");
    } catch (err) {
      error.textContent = err.message;
      error.hidden = false;
      result.hidden = true;
    } finally {
      submit.disabled = false;
      submit.textContent = "Top up";
    }
  });
}

function topUpResult(outcome) {
  return ui.html`
    <div class="card spaced">
      <div class="card-head">
        <div class="row">
          <span class="pill ok"><span class="dot"></span>Added</span>
          <span class="mono">${ui.shortId(outcome.entry_id, 8)}</span>
        </div>
        <span class="small muted">Ledger entry</span>
      </div>
      <div class="result-grid">
        <div><div class="k">Added</div><div class="v">${ui.money(outcome.amount)} EGP</div></div>
        <div><div class="k">Wallet total</div><div class="v">${ui.money(outcome.total)} EGP</div></div>
        <div><div class="k">Held</div><div class="v">${ui.money(outcome.held)} EGP</div></div>
        <div><div class="k">Available now</div><div class="v">${ui.money(outcome.available)} EGP</div></div>
      </div>
    </div>`;
}
