// Wallet: the balance, the money held, and every ledger entry behind them.

import * as api from "../api.js";
import * as ui from "../ui.js";

export const meta = { title: "Wallet", subtitle: "Your balance and every movement" };

const ENTRY_TYPES = {
  top_up: { label: "Top-up", tone: "ok", sign: "+", className: "credit" },
  refund: { label: "Refund", tone: "info", sign: "+", className: "credit" },
  commission: { label: "Commission", tone: "brand", sign: "+", className: "credit" },
  capture: { label: "Payment", tone: "danger", sign: "−", className: "debit" },
  hold: { label: "Hold", tone: "warn", sign: "", className: "neutral" },
  release: { label: "Released", tone: "muted", sign: "", className: "neutral" },
};

function entryMeta(type) {
  return ENTRY_TYPES[type] || { label: type, tone: "muted", sign: "", className: "neutral" };
}

export async function render(root, ctx) {
  root.innerHTML = ui.toHtml(ui.html`<section class="card">
    <div class="card-body"><p class="muted">Loading your wallet…</p></div>
  </section>`);

  let wallet = null;
  let account = null;
  try {
    wallet = await api.findWallet();
    if (!wallet) wallet = await api.resolveWallet();
    const user = api.getUser();
    if (user) {
      try {
        account = await api.customer(user.id);
      } catch {
        account = null;
      }
    }
  } catch (error) {
    if (!ctx.isCurrent()) return;
    root.innerHTML = ui.toHtml(
      ui.errorBlock({ title: "The wallet could not load", body: error.message }),
    );
    root.querySelector('[data-action="retry"]').addEventListener("click", ctx.refresh);
    return;
  }
  if (!ctx.isCurrent()) return;

  let ledger = [];
  try {
    ledger = await api.ledger(wallet.id);
  } catch (error) {
    if (!ctx.isCurrent()) return;
    ui.toast(`The ledger could not load: ${error.message}`, "bad");
  }
  if (!ctx.isCurrent()) return;

  root.innerHTML = ui.toHtml(shell(wallet, ledger, account));

  root.querySelector("#go-top-up").addEventListener("click", () => ctx.navigate("#/top-up"));
  root.querySelector("#go-pay").addEventListener("click", () => ctx.navigate("#/pay"));
}

function shell(wallet, ledger, account) {
  const rows = ledger
    .slice()
    .reverse()
    .map((entry) => {
      const meta = entryMeta(entry.entry_type);
      return ui.html`<tr>
        <td class="cell-nowrap" data-label="When">${ui.fmtDateTime(entry.created_at)}</td>
        <td data-label="Type"><span class="pill ${meta.tone}"><span class="dot"></span>${meta.label}</span></td>
        <td data-label="Description">${entry.description}</td>
        <td class="num" data-label="Amount">
          <span class="ledger-amount ${meta.className}">${meta.sign}${ui.money(entry.amount)} EGP</span>
        </td>
      </tr>`;
    });

  const user = api.getUser();

  return ui.html`
    <div class="grid-kpi">
      <div class="card kpi">
        <div class="kpi-label">Total balance</div>
        <div class="kpi-value">${ui.money(wallet.total)}<small>EGP</small></div>
        <div class="kpi-foot">Everything in the wallet</div>
      </div>
      <div class="card kpi">
        <div class="kpi-label">Available to spend</div>
        <div class="kpi-value">${ui.money(wallet.available)}<small>EGP</small></div>
        <div class="kpi-foot">After the money on hold</div>
      </div>
      <div class="card kpi">
        <div class="kpi-label">Money held</div>
        <div class="kpi-value">${ui.money(wallet.held)}<small>EGP</small></div>
        <div class="kpi-foot">Reserved while a bill is being paid</div>
      </div>
    </div>

    <div class="grid-two">
      <section class="card">
        <div class="card-head">
          <div>
            <h2>Ledger</h2>
            <p>Every movement on this wallet, newest first.</p>
          </div>
          <span class="pill muted"><span class="dot"></span>${ledger.length} entries</span>
        </div>
        <div class="card-body flush">
          ${
            ledger.length
              ? ui.html`<div class="table-wrap">
                  <table>
                    <thead><tr>
                      <th>When</th><th>Type</th><th>Description</th><th class="num">Amount</th>
                    </tr></thead>
                    <tbody>${ui.raw(rows.join(""))}</tbody>
                  </table>
                </div>`
              : ui.emptyBlock({
                  title: "No movements yet",
                  body: "Top up and the first entry lands here.",
                })
          }
        </div>
      </section>

      <section class="card">
        <div class="card-head">
          <div>
            <h2>Account</h2>
            <p>The wallet this account pays from.</p>
          </div>
        </div>
        <div class="card-body">
          <div class="detail-grid">
            <div class="detail-item full">
              <div class="k">Name</div>
              <div class="v">${user ? user.name : "—"}</div>
            </div>
            <div class="detail-item full">
              <div class="k">Mobile</div>
              <div class="v mono">${user && user.mobile ? user.mobile : "—"}</div>
            </div>
            <div class="detail-item full">
              <div class="k">Wallet id</div>
              <div class="v mono">${wallet.id}</div>
            </div>
            <div class="detail-item"><div class="k">Currency</div><div class="v">EGP</div></div>
            <div class="detail-item">
              <div class="k">Verification</div>
              <div class="v">${account ? account.verification_level : "—"}</div>
            </div>
            <div class="detail-item full">
              <div class="k">Status</div>
              <div class="v">${account ? account.status : "active"}</div>
            </div>
          </div>
          <div class="inline-actions actions-row">
            <button class="btn" id="go-top-up" type="button">Top up</button>
            <button class="btn btn-ghost" id="go-pay" type="button">Pay a bill</button>
          </div>
        </div>
      </section>
    </div>`;
}
