// Funding: the cards and bank accounts a wallet's money comes from.
//
// A wallet is never credited from nowhere: every top-up names one of these
// sources, the provider approves or refuses it, and only an approval writes the
// two ledger rows (a debit here, a credit on the wallet).

import { api } from "../api.js";
import * as ui from "../ui.js";

export const meta = {
  title: "Funding",
  subtitle: "The cards and bank accounts behind every top-up",
};

const KINDS = { card: "Card", bank_account: "Bank account" };

const STATUS = {
  active: { label: "Active", tone: "ok" },
  removed: { label: "Removed", tone: "muted" },
};

function statusPill(status) {
  const meta = STATUS[status] || { label: status || "—", tone: "muted" };
  return ui.html`<span class="pill ${meta.tone}"><span class="dot"></span>${meta.label}</span>`;
}

function kindLabel(kind) {
  return KINDS[kind] || kind || "—";
}

function newKey(prefix = "console") {
  const random =
    typeof crypto !== "undefined" && crypto.randomUUID
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return `${prefix}-${random}`;
}

export async function render(root, ctx) {
  root.innerHTML = ui.toHtml(shell());
  const summary = root.querySelector("#summary");
  const holder = root.querySelector("#sources");
  const addForm = root.querySelector("#add-form");

  const load = async () => {
    holder.innerHTML = ui.toHtml(ui.skeletonTable(6, 6));
    try {
      const page = await api.fundingSources();
      if (!ctx.isCurrent()) return;
      summary.innerHTML = ui.toHtml(kpis(page));
      holder.innerHTML = ui.toHtml(table(page));
      bindTable(holder, page, load);
    } catch (error) {
      if (!ctx.isCurrent()) return;
      summary.innerHTML = "";
      holder.innerHTML = ui.toHtml(
        ui.errorBlock({ title: "Funding sources could not load", body: error.message }),
      );
      holder
        .querySelector('[data-action="retry"]')
        ?.addEventListener("click", () => load());
    }
  };

  root.querySelector("#show-add").addEventListener("click", () => {
    addForm.hidden = !addForm.hidden;
    if (!addForm.hidden) root.querySelector("#owner-id").focus();
  });

  root.querySelector("#source-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const error = root.querySelector("#add-error");
    const submit = root.querySelector("#add-submit");
    error.hidden = true;
    submit.disabled = true;
    try {
      const body = {
        owner_type: root.querySelector("#owner-type").value,
        owner_id: root.querySelector("#owner-id").value.trim(),
        kind: root.querySelector("#kind").value,
      };
      const last4 = root.querySelector("#last4").value.trim();
      if (last4) body.last4 = last4;
      const label = root.querySelector("#label").value.trim();
      if (label) body.label = label;
      const created = await api.addFundingSource(body);
      ui.toast(`${kindLabel(created.kind)} ${created.reference} added`, "ok");
      addForm.hidden = true;
      root.querySelector("#source-form").reset();
      await load();
    } catch (failure) {
      error.textContent = failure.message;
      error.hidden = false;
    } finally {
      submit.disabled = false;
    }
  });

  await load();
}

function shell() {
  return ui.html`
    <div class="grid-kpi grid-kpi-3" id="summary">${ui.skeletonCards(3)}</div>

    <section class="card">
      <div class="card-head">
        <div>
          <h2>Funding sources</h2>
          <p>A top-up is only credited when one of these approves the charge.</p>
        </div>
        <button class="btn btn-sm" type="button" id="show-add">Add funding source</button>
      </div>
      <div class="card-body" id="add-form" hidden>
        <form class="filters" id="source-form" style="grid-template-columns:repeat(5, minmax(0,1fr)) auto;justify-content:start" autocomplete="off">
          <label class="field">
            <span class="field-label">Owner type</span>
            <select class="select" id="owner-type">
              <option value="customer">Customer</option>
              <option value="agent">Agent</option>
            </select>
          </label>
          <label class="field">
            <span class="field-label">Owner id</span>
            <input class="input mono" id="owner-id" placeholder="customer or agent id" required spellcheck="false">
          </label>
          <label class="field">
            <span class="field-label">Kind</span>
            <select class="select" id="kind">
              <option value="card">Card</option>
              <option value="bank_account">Bank account</option>
            </select>
          </label>
          <label class="field">
            <span class="field-label">Last 4 (sandbox)</span>
            <input class="input mono" id="last4" placeholder="4242" maxlength="4" inputmode="numeric">
          </label>
          <label class="field">
            <span class="field-label">Label</span>
            <input class="input" id="label" placeholder="optional" maxlength="120">
          </label>
          <button class="btn" type="submit" id="add-submit">Add</button>
        </form>
        <p class="field-hint" style="margin-top:8px">
          The provider is a mock, so the last four digits are the sandbox:
          <code>0002</code> always declines and <code>0003</code> always fails. Anything else charges
          normally, up to the opening balance in <code>config/funding.yaml</code>.
        </p>
        <p class="form-error" id="add-error" hidden></p>
      </div>
      <div class="card-body flush" id="sources">${ui.skeletonTable(6, 6)}</div>
    </section>`;
}

function kpis(page) {
  const active = page.items.filter((item) => item.status === "active").length;
  const reconciliation = page.reconciliation || {};
  return ui.html`
    <div class="card kpi">
      <div class="kpi-label">Funding sources</div>
      <div class="kpi-value">${ui.integer(page.total)}</div>
      <div class="kpi-foot">${ui.integer(active)} active · ${ui.integer(
        page.total - active,
      )} removed</div>
    </div>
    <div class="card kpi">
      <div class="kpi-label">Still available</div>
      <div class="kpi-value">${ui.money(page.available_total)}<small>EGP</small></div>
      <div class="kpi-foot">What these sources can still fund</div>
    </div>
    <div class="card kpi">
      <div class="kpi-label">Paid into wallets</div>
      <div class="kpi-value">${ui.money(page.funded_total)}<small>EGP</small></div>
      <div class="kpi-foot">${
        reconciliation.ok
          ? ui.html`Both ledger sides match · ${ui.money(reconciliation.credits)} EGP`
          : ui.html`<span class="muted">Ledger sides do not match: ${ui.money(
              reconciliation.difference,
            )} EGP, ${ui.integer(reconciliation.unmatched)} unmatched</span>`
      }</div>
    </div>`;
}

function table(page) {
  if (!page.items.length) {
    return ui.html`<div class="card-body">${ui.emptyBlock({
      title: "No funding sources yet",
      body: "Add a mock card here, or from the Test payment screen, before topping up a wallet.",
    })}</div>`;
  }

  return ui.dataTable({
    columns: [
      {
        label: "Source",
        cell: (row) =>
          ui.html`<span class="mono strong">${row.reference}</span><span class="cell-sub">${kindLabel(
            row.kind,
          )}${row.label ? ` · ${row.label}` : ""}</span>`,
      },
      {
        label: "Owner",
        cell: (row) =>
          ui.html`<span class="mono">${ui.shortId(row.owner_id, 10)}</span><span class="cell-sub">${
            row.owner_type
          }</span>`,
      },
      {
        label: "Available",
        align: "right",
        cellClass: () => "strong",
        cell: (row) => `${ui.money(row.available)} EGP`,
      },
      {
        label: "Paid in",
        align: "right",
        cell: (row) =>
          ui.html`${ui.money(row.funded_total)} EGP<span class="cell-sub">of ${ui.money(
            row.opening_balance,
          )} EGP</span>`,
      },
      { label: "Status", cell: (row) => statusPill(row.status) },
      {
        label: "Added (UTC)",
        align: "right",
        cell: (row) => ui.fmtDateTime(row.created_at),
      },
    ],
    rows: page.items,
    clickable: true,
    rowAttrs: (row) => `data-source="${ui.esc(row.id)}"`,
  });
}

function bindTable(holder, page, refresh) {
  holder.querySelector("tbody")?.addEventListener("click", (event) => {
    const row = event.target.closest("tr[data-source]");
    if (!row) return;
    const source = page.items.find((item) => item.id === row.dataset.source);
    if (source) openSource(source, refresh);
  });
}

async function openSource(source, refresh) {
  const drawer = ui.openDrawer({
    title: `${kindLabel(source.kind)} ${source.reference}`,
    subtitle: `${source.owner_type} ${ui.shortId(source.owner_id, 12)}`,
    body: ui.skeletonTable(4, 3),
  });

  const state = { topUp: null };

  const paint = async () => {
    let charges = [];
    let credits = [];
    try {
      // Refresh the source itself: a charge just changed its available balance.
      Object.assign(source, await api.fundingSource(source.id));
      charges = await api.fundingLedger(source.id);
      if (source.wallet_id) {
        const entries = await api.request(
          `/wallets/${encodeURIComponent(source.wallet_id)}/ledger`,
        );
        credits = entries.filter(
          (entry) => entry.entry_type === "top_up" && entry.funding_source_id === source.id,
        );
      }
    } catch (error) {
      drawer.setBody(ui.errorBlock({ title: "This source could not be read", body: error.message }));
      return;
    }
    drawer.setBody(detail(source, charges, credits, state));
    bindDetail(drawer, source, refresh, paint, state);
  };

  await paint();
}

function detail(source, charges, credits, state) {
  const canTopUp = source.status === "active" && Boolean(source.wallet_id);
  return ui.html`
    <div class="detail-grid">
      <div class="detail-item"><div class="k">Status</div><div class="v">${statusPill(
        source.status,
      )}</div></div>
      <div class="detail-item"><div class="k">Kind</div><div class="v">${kindLabel(
        source.kind,
      )}</div></div>
      <div class="detail-item"><div class="k">Opening balance</div><div class="v">${ui.money(
        source.opening_balance,
      )} EGP</div></div>
      <div class="detail-item"><div class="k">Available</div><div class="v strong">${ui.money(
        source.available,
      )} EGP</div></div>
      <div class="detail-item"><div class="k">Paid in</div><div class="v">${ui.money(
        source.funded_total,
      )} EGP</div></div>
      <div class="detail-item"><div class="k">Added (UTC)</div><div class="v">${ui.fmtDateTime(
        source.created_at,
      )}</div></div>
      <div class="detail-item full"><div class="k">Owner</div><div class="v mono">${
        source.owner_type
      } · ${source.owner_id}</div></div>
      <div class="detail-item full"><div class="k">Wallet</div><div class="v mono">${
        source.wallet_id || "no wallet yet"
      }</div></div>
    </div>

    <div class="row">
      ${
        canTopUp
          ? ui.html`<button class="btn btn-sm" type="button" id="act-topup">Top up the wallet</button>`
          : ui.html`<span class="field-hint">${
              source.status === "active"
                ? "Open the owner's wallet first."
                : "A removed source cannot fund anything."
            }</span>`
      }
      ${
        source.status === "active"
          ? ui.html`<button class="btn btn-ghost btn-sm" type="button" id="act-remove">Remove source</button>`
          : ui.raw("")
      }
    </div>

    <section id="topup-panel"></section>
    ${state.topUp ? resultBlock(state.topUp) : ui.raw("")}

    <section>
      <div class="section-title">Charges on this source</div>
      ${
        charges.length
          ? ui.dataTable({
              columns: [
                { label: "Entry", cell: (row) => ui.html`<span class="mono">${row.entry_type}</span>` },
                { label: "Amount", align: "right", cell: (row) => `${ui.money(row.amount)} EGP` },
                { label: "When (UTC)", align: "right", cell: (row) => ui.fmtDateTime(row.created_at) },
              ],
              rows: charges.slice().reverse(),
            })
          : ui.emptyBlock({
              title: "No charges yet",
              body: "Nothing has been taken from this source.",
            })
      }
    </section>

    <section>
      <div class="section-title">Credits on the wallet</div>
      ${
        credits.length
          ? ui.dataTable({
              columns: [
                { label: "Entry", cell: (row) => ui.html`<span class="mono">${row.entry_type}</span>` },
                { label: "Amount", align: "right", cell: (row) => `${ui.money(row.amount)} EGP` },
                { label: "When (UTC)", align: "right", cell: (row) => ui.fmtDateTime(row.created_at) },
              ],
              rows: credits.slice().reverse(),
            })
          : ui.emptyBlock({ title: "No credits", body: "This wallet has not been topped up yet." })
      }
    </section>`;
}

function resultBlock(result) {
  const ok = result.kind === "ok";
  return ui.html`<div class="result-card">
    <div class="row">
      ${
        ok
          ? ui.html`<span class="pill ok"><span class="dot"></span>Charged</span>`
          : ui.html`<span class="pill danger"><span class="dot"></span>Refused</span>`
      }
      <span class="strong">${ui.money(result.amount)} EGP</span>
      ${result.reference ? ui.html`<span class="mono small">${result.reference}</span>` : ui.raw("")}
    </div>
    <div class="small">${result.message}</div>
    ${
      ok
        ? ui.html`<div class="field-hint">Debit ${result.sourceEntry} · credit ${result.walletEntry} · wallet available ${ui.money(
            result.available,
          )} EGP</div>`
        : ui.raw("")
    }
  </div>`;
}

function bindDetail(drawer, source, refresh, paint, state) {
  const body = document.querySelector("[data-drawer-body]");
  if (!body) return;

  body.querySelector("#act-topup")?.addEventListener("click", () => {
    const panel = body.querySelector("#topup-panel");
    panel.innerHTML = ui.toHtml(ui.html`
      <form class="filters" id="topup-form" style="grid-template-columns:minmax(0,160px) minmax(0,1fr) auto;justify-content:start" autocomplete="off">
        <label class="field">
          <span class="field-label">Amount (EGP)</span>
          <input class="input" id="topup-amount" inputmode="decimal" value="100.00" required>
        </label>
        <label class="field">
          <span class="field-label">Idempotency key</span>
          <input class="input mono" id="topup-key" value="${newKey("console-topup")}" spellcheck="false">
        </label>
        <button class="btn" type="submit" id="topup-submit">Charge the source</button>
      </form>
      <p class="form-error" id="topup-error" hidden></p>`);

    panel.querySelector("#topup-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const error = panel.querySelector("#topup-error");
      const submit = panel.querySelector("#topup-submit");
      error.hidden = true;
      submit.disabled = true;
      const amount = panel.querySelector("#topup-amount").value.trim();
      const key = panel.querySelector("#topup-key").value.trim();
      try {
        const answer = await api.topUp(source.wallet_id, amount, source.id, key || undefined);
        state.topUp = {
          kind: "ok",
          amount: answer.amount,
          reference: answer.provider_reference,
          message: `Wallet ${ui.shortId(answer.wallet_id, 12)} credited. Available ${ui.money(
            answer.available,
          )} EGP.${answer.replayed ? " This was a retry: the first transaction came back." : ""}`,
          sourceEntry: ui.shortId(answer.source_entry_id, 10),
          walletEntry: ui.shortId(answer.entry_id, 10),
          available: answer.available,
        };
        ui.toast(`Charged ${ui.money(answer.amount)} EGP from ${source.reference}`, "ok");
        await paint();
        refresh();
      } catch (failure) {
        state.topUp = {
          kind: "refused",
          amount,
          reference: "",
          message: failure.message,
        };
        error.textContent = failure.message;
        error.hidden = false;
        await paint();
        refresh();
      } finally {
        submit.disabled = false;
      }
    });
  });

  body.querySelector("#act-remove")?.addEventListener("click", (event) => {
    ui.twoStep(event.currentTarget, {
      confirmLabel: "Confirm remove",
      onConfirm: async () => {
        await api.removeFundingSource(source.id);
        ui.toast(`${source.reference} removed`, "ok");
        ui.closeDrawer();
        refresh();
      },
    });
  });
}
