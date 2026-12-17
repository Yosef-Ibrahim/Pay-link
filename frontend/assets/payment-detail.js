// Shared payment detail panel: summary, biller attempts and the event trail.

import { api } from "./api.js";
import * as ui from "./ui.js";

export async function openPaymentDetail(reference) {
  const drawer = ui.openDrawer({
    title: reference,
    subtitle: "Loading payment…",
    body: ui.skeletonTable(4, 3),
  });

  try {
    const history = await api.paymentHistory(reference);
    drawer.setSubtitle(
      `${ui.stateMeta(history.payment.state).label} · ${ui.money(history.payment.amount)} EGP bill · ${ui.money(
        history.payment.fee,
      )} EGP fee`,
    );
    drawer.setBody(renderDetail(history));
  } catch (error) {
    drawer.setSubtitle("Could not load this payment");
    drawer.setBody(
      ui.errorBlock({
        title: "This payment could not be read",
        body: error.message,
        action: "Close",
      }),
    );
    document
      .querySelector('#drawer-root [data-action="retry"]')
      ?.addEventListener("click", () => ui.closeDrawer());
  }
}

function renderDetail(history) {
  const payment = history.payment;
  const total = Number(payment.amount) + Number(payment.fee);
  const attempts = history.attempts || [];
  const events = history.audit || [];

  const attemptRows = attempts.length
    ? ui.dataTable({
        columns: [
          { label: "Result", cell: (row) => ui.html`<span class="mono">${row.result}</span>` },
          { label: "Biller reference", cell: (row) => row.biller_reference || "—" },
          { label: "Attempted (UTC)", align: "right", cell: (row) => ui.fmtTime(row.attempted_at) },
        ],
        rows: attempts,
      })
    : ui.emptyBlock({
        title: "No biller attempts",
        body: "This payment never reached the biller call.",
      });

  const timeline = events.length
    ? ui.html`<div class="timeline">
        ${events.map(
          (event) => ui.html`<div class="tl-item done">
            <span class="tl-dot"></span>
            <div>
              <div class="tl-title">${event.reason}</div>
              <div class="tl-meta">${event.actor} · <span class="tl-time">${ui.fmtDateTime(
                event.occurred_at,
              )}</span></div>
            </div>
          </div>`,
        )}
      </div>`
    : ui.emptyBlock({ title: "No events yet", body: "Nothing has been recorded for this payment." });

  return ui.html`<div class="detail-grid">
      <div class="detail-item"><div class="k">State</div><div class="v">${ui.statePill(payment.state)}</div></div>
      <div class="detail-item"><div class="k">Biller reference</div><div class="v mono">${payment.biller_reference || "—"}</div></div>
      <div class="detail-item"><div class="k">Amount</div><div class="v">${ui.money(payment.amount)} EGP</div></div>
      <div class="detail-item"><div class="k">Fee</div><div class="v">${ui.money(payment.fee)} EGP</div></div>
      <div class="detail-item"><div class="k">Charged to wallet</div><div class="v">${ui.money(total)} EGP</div></div>
      <div class="detail-item"><div class="k">Payment id</div><div class="v mono">${ui.shortId(payment.id, 13)}</div></div>
    </div>

    <section>
      <div class="section-title">Attempts</div>
      ${attemptRows}
    </section>

    <section>
      <div class="section-title">Events</div>
      ${timeline}
    </section>`;
}
