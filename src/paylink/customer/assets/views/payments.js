// Payment status: look a payment up by its reference and follow its state,
// with the biller attempts and the audit trail from /history.

import * as api from "../api.js";
import * as ui from "../ui.js";

export const meta = { title: "Payment status", subtitle: "Look a payment up by its reference" };

export async function render(root, ctx) {
  const recent = await api.refreshRecent();
  root.innerHTML = ui.toHtml(shell(recent));

  const form = root.querySelector("#lookup-form");
  const input = root.querySelector("#reference");
  const error = root.querySelector("#lookup-error");
  const panel = root.querySelector("#lookup-result");

  const load = async (reference) => {
    const ref = String(reference || "").trim();
    error.hidden = true;
    if (!ref) {
      error.textContent = "Enter the payment reference, like PL-7DDA082D1093.";
      error.hidden = false;
      return;
    }
    panel.innerHTML = ui.toHtml(ui.html`<p class="muted small">Looking the payment up…</p>`);
    try {
      const payment = await api.payment(ref);
      let history = null;
      try {
        history = await api.paymentHistory(ref);
      } catch {
        history = null;
      }
      if (!ctx.isCurrent()) return;
      input.value = payment.reference;
      panel.innerHTML = ui.toHtml(detailBlock(payment, history));
      bindRefund(root, ctx, payment);
    } catch (err) {
      if (!ctx.isCurrent()) return;
      panel.innerHTML = ui.toHtml(
        err.status === 404
          ? ui.emptyBlock({
              title: "No payment with that reference",
              body: "Check the reference: it starts with PL- and has twelve more characters. A payment the API rejected before it reached the ledger has no record to look up.",
            })
          : ui.errorBlock({ title: "That lookup failed", body: err.message }),
      );
    }
  };

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    load(input.value);
  });

  root.querySelector("#recent").addEventListener("click", (event) => {
    const item = event.target.closest("[data-ref]");
    if (!item) return;
    load(item.dataset.ref);
  });

  const fromQuery = ctx.params.get("ref");
  if (fromQuery) {
    input.value = fromQuery;
    await load(fromQuery);
  } else if (recent.length) {
    await load(recent[0].reference);
  }
}

function shell(recent) {
  return ui.html`
    <div class="grid-two">
      <section class="card">
        <div class="card-head">
          <div>
            <h2>Look up a payment</h2>
            <p>The reference is on the receipt the payment screen showed.</p>
          </div>
        </div>
        <div class="card-body">
          <form id="lookup-form" class="row" autocomplete="off">
            <label class="field grow">
              <span class="field-label">Payment reference</span>
              <input class="input mono" id="reference" placeholder="PL-7DDA082D1093" spellcheck="false">
            </label>
            <button class="btn" id="lookup-submit" type="submit">Check status</button>
          </form>
          <p class="form-error mt-12" id="lookup-error" role="alert" hidden></p>
          <div id="lookup-result" class="mt-18">
            <p class="muted small">Enter a reference to see its state.</p>
          </div>
        </div>
      </section>

      <section class="card">
        <div class="card-head">
          <div>
            <h2>Payments this visit</h2>
            <p>Every payment this tab started, newest first.</p>
          </div>
        </div>
        <div class="card-body flush" id="recent">
          ${
            recent.length
              ? ui.html`<div class="recent-list">${recent.map(
                  (item) => ui.html`<button class="recent-item" type="button" data-ref="${item.reference}">
                    <span>
                      <span class="recent-ref">${item.reference}</span>
                      <span class="cell-sub">${ui.fmtDateTime(item.at)}</span>
                    </span>
                    <span class="row">
                      <span class="small">${ui.money(item.amount)} EGP</span>
                      ${ui.statePill(item.state)}
                    </span>
                  </button>`,
                )}</div>`
              : ui.emptyBlock({
                  title: "Nothing paid yet",
                  body: "Pay a bill and it shows up here, ready to track.",
                })
          }
        </div>
      </section>
    </div>`;
}

function detailBlock(payment, history) {
  const attempts = history?.attempts || [];
  const audit = history?.audit || [];
  const timeline = [
    ...attempts.map((item) => ({
      title: `Biller attempt: ${item.result}`,
      meta: item.biller_reference
        ? `Biller reference ${item.biller_reference}`
        : "No biller reference returned",
      time: item.attempted_at,
    })),
    ...audit.map((item) => ({
      title: item.reason,
      meta: `by ${item.actor}`,
      time: item.occurred_at,
    })),
  ].sort((a, b) => String(a.time).localeCompare(String(b.time)));

  return ui.html`
    <div class="result-head">
      <div>
        <h2 class="mono">${payment.reference}</h2>
        <p class="small muted">Payment id ${ui.shortId(payment.id, 12)}</p>
      </div>
      ${ui.statePill(payment.state)}
    </div>
    <div class="result-grid">
      <div><div class="k">Amount</div><div class="v">${ui.money(payment.amount)} EGP</div></div>
      <div><div class="k">Service fee</div><div class="v">${ui.money(payment.fee)} EGP</div></div>
      <div class="full"><div class="k">Biller reference</div><div class="v mono">${payment.biller_reference || "—"}</div></div>
    </div>
    ${
      payment.state === "completed"
        ? ui.html`<div class="card-body tight-top">
            <div class="section-title">Refund</div>
            <form id="refund-form" class="inline-actions mt-10" autocomplete="off">
              <input class="input input-narrow" id="refund-reason" placeholder="Why should this payment be refunded?">
              <button class="btn btn-ghost" id="refund-submit" type="submit">Request a refund</button>
            </form>
            <p class="form-error mt-10" id="refund-error" role="alert" hidden></p>
            <p class="small muted mt-10" id="refund-note" hidden></p>
          </div>`
        : ""
    }
    ${
      timeline.length
        ? ui.html`<div class="card-body tight-top">
            <div class="section-title">History</div>
            <div class="timeline mt-10">
              ${timeline.map(
                (item) => ui.html`<div class="tl-item">
                  <span class="tl-dot"></span>
                  <div>
                    <div class="tl-title">${item.title}</div>
                    <div class="tl-meta">${item.meta}</div>
                    <div class="tl-time">${ui.fmtDateTime(item.time)}</div>
                  </div>
                </div>`,
              )}
            </div>
          </div>`
        : ""
    }`;
}

function bindRefund(root, ctx, payment) {
  const form = root.querySelector("#refund-form");
  if (!form) return;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const reason = root.querySelector("#refund-reason").value.trim();
    const error = root.querySelector("#refund-error");
    const note = root.querySelector("#refund-note");
    const submit = root.querySelector("#refund-submit");
    error.hidden = true;
    if (!reason) {
      error.textContent = "Say why the payment should be refunded.";
      error.hidden = false;
      return;
    }
    submit.disabled = true;
    submit.textContent = "Sending…";
    try {
      const request = await api.requestRefund(payment.reference, reason);
      form.hidden = true;
      note.hidden = false;
      note.textContent = `Refund requested (${request.status}). Support reviews it before any money moves.`;
      ui.toast("Refund requested", "ok");
    } catch (err) {
      error.textContent = err.message;
      error.hidden = false;
      submit.disabled = false;
      submit.textContent = "Request a refund";
    }
  });
}
