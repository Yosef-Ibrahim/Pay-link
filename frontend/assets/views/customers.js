// Customers: search and create them, open one record, block or unblock it.
//
// "Open" means the customer's record with everything stored about them. The
// password typed in the New customer form is what lets that customer sign in
// from a client with POST /auth/login; the console never keeps it.

import { api } from "../api.js";
import * as ui from "../ui.js";
import { openPaymentDetail } from "../payment-detail.js";

export const meta = {
  title: "Customers",
  subtitle: "Every customer, with the wallet and the payments behind them",
};

const PAGE_SIZE = 50;

const VERIFICATIONS = {
  basic: { label: "Basic", tone: "muted" },
  verified: { label: "Verified", tone: "ok" },
};

function verificationPill(level) {
  const meta = VERIFICATIONS[level] || { label: level || "—", tone: "muted" };
  return ui.html`<span class="pill ${meta.tone}"><span class="dot"></span>${meta.label}</span>`;
}

function statusPill(status) {
  return status === "blocked"
    ? ui.html`<span class="pill danger"><span class="dot"></span>Blocked</span>`
    : ui.html`<span class="pill ok"><span class="dot"></span>Active</span>`;
}

export async function render(root, ctx) {
  const filters = {
    query: ctx.params.get("query") || "",
    status: ctx.params.get("status") || "",
    verification: ctx.params.get("verification") || "",
    offset: Math.max(0, Number(ctx.params.get("offset") || 0) || 0),
  };

  root.innerHTML = ui.toHtml(shell());
  const form = root.querySelector("#filters");
  const tableHolder = root.querySelector("#customers-table");
  const summary = root.querySelector("#summary");
  const addForm = root.querySelector("#add-form");

  const syncHash = () => {
    const query = new URLSearchParams();
    if (filters.query) query.set("query", filters.query);
    if (filters.status) query.set("status", filters.status);
    if (filters.verification) query.set("verification", filters.verification);
    if (filters.offset) query.set("offset", String(filters.offset));
    const suffix = query.toString();
    history.replaceState(null, "", `#/customers${suffix ? `?${suffix}` : ""}`);
  };

  const load = async () => {
    tableHolder.innerHTML = ui.toHtml(ui.skeletonTable(8, 5));
    const query = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(filters.offset) });
    if (filters.query) query.set("query", filters.query);
    if (filters.status) query.set("status", filters.status);
    if (filters.verification) query.set("verification", filters.verification);
    try {
      const page = await api.customers(query.toString());
      if (!ctx.isCurrent()) return;
      summary.innerHTML = ui.toHtml(kpis(page));
      tableHolder.innerHTML = ui.toHtml(table(page, filters));
      bindTable(tableHolder, page, filters, load);
    } catch (error) {
      if (!ctx.isCurrent()) return;
      summary.innerHTML = "";
      tableHolder.innerHTML = ui.toHtml(
        ui.errorBlock({ title: "Customers could not load", body: error.message }),
      );
      tableHolder
        .querySelector('[data-action="retry"]')
        ?.addEventListener("click", () => load());
    }
  };

  form.querySelector("#query").value = filters.query;
  form.querySelector("#status").value = filters.status;
  form.querySelector("#verification").value = filters.verification;

  let debounce;
  form.querySelector("#query").addEventListener("input", (event) => {
    window.clearTimeout(debounce);
    debounce = window.setTimeout(() => {
      filters.query = event.target.value.trim();
      filters.offset = 0;
      syncHash();
      load();
    }, 260);
  });
  form.querySelector("#status").addEventListener("change", (event) => {
    filters.status = event.target.value;
    filters.offset = 0;
    syncHash();
    load();
  });
  form.querySelector("#verification").addEventListener("change", (event) => {
    filters.verification = event.target.value;
    filters.offset = 0;
    syncHash();
    load();
  });
  form.querySelector("#reset").addEventListener("click", () => {
    filters.query = "";
    filters.status = "";
    filters.verification = "";
    filters.offset = 0;
    form.reset();
    syncHash();
    load();
  });

  root.querySelector("#show-add").addEventListener("click", () => {
    addForm.hidden = !addForm.hidden;
    if (!addForm.hidden) root.querySelector("#new-level").focus();
  });

  root.querySelector("#customer-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const level = root.querySelector("#new-level").value;
    const password = root.querySelector("#new-password").value;
    const error = root.querySelector("#add-error");
    const submit = root.querySelector("#add-submit");
    error.hidden = true;
    submit.disabled = true;
    try {
      const body = { verification_level: level };
      if (password) body.password = password;
      const created = await api.addCustomer(body);
      ui.toast(`Customer ${ui.shortId(created.id, 8)} created`, "ok");
      addForm.hidden = true;
      await load();
      openCustomer(created, load);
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
          <h2>Customers</h2>
          <p>Open a customer to see their wallets, their payments and their verification.</p>
        </div>
        <button class="btn btn-sm" type="button" id="show-add">New customer</button>
      </div>
      <div class="card-body" id="add-form" hidden>
        <form class="filters" id="customer-form" style="grid-template-columns:minmax(0,320px) minmax(0,260px) auto;justify-content:start" autocomplete="off">
          <label class="field">
            <span class="field-label">Verification level</span>
            <select class="select" id="new-level">
              <option value="basic">Basic — the default</option>
              <option value="verified">Verified — higher daily limits</option>
            </select>
          </label>
          <label class="field">
            <span class="field-label">Password (for customer login)</span>
            <input class="input" id="new-password" type="password" minlength="8" placeholder="at least 8 characters" autocomplete="new-password">
          </label>
          <button class="btn" type="submit" id="add-submit">Create customer</button>
        </form>
        <p class="field-hint" style="margin-top:8px">
          A customer is stored as an id, a verification level, a status and a password hash: the table has no name or phone yet.
          Leave the password empty to create a customer that cannot sign in yet.
        </p>
        <p class="form-error" id="add-error" hidden></p>
      </div>
      <div class="card-body" style="padding-top:0">
        <form class="filters" id="filters" style="grid-template-columns:minmax(200px,1.6fr) repeat(2, minmax(140px,1fr)) auto" autocomplete="off">
          <label class="field">
            <span class="field-label">Customer id</span>
            <input class="input mono" id="query" type="search" placeholder="first characters of the id" spellcheck="false">
          </label>
          <label class="field">
            <span class="field-label">Status</span>
            <select class="select" id="status">
              <option value="">All customers</option>
              <option value="active">Active</option>
              <option value="blocked">Blocked</option>
            </select>
          </label>
          <label class="field">
            <span class="field-label">Verification</span>
            <select class="select" id="verification">
              <option value="">Any level</option>
              <option value="basic">Basic</option>
              <option value="verified">Verified</option>
            </select>
          </label>
          <button class="btn btn-ghost" type="button" id="reset">Reset</button>
        </form>
      </div>
      <div class="card-body flush" id="customers-table">${ui.skeletonTable(8, 5)}</div>
    </section>`;
}

function kpis(page) {
  const verified = Number(page.by_verification?.verified || 0);
  const basic = Number(page.by_verification?.basic || 0);
  const blocked = Number(page.by_status?.blocked || 0);
  return ui.html`
    <div class="card kpi">
      <div class="kpi-label">Customers</div>
      <div class="kpi-value">${ui.integer(page.total)}</div>
      <div class="kpi-foot">${ui.integer(basic)} basic · ${ui.integer(verified)} verified</div>
    </div>
    <div class="card kpi">
      <div class="kpi-label">Verified</div>
      <div class="kpi-value">${ui.integer(verified)}</div>
      <div class="kpi-foot">Higher daily limits on every payment</div>
    </div>
    <div class="card kpi">
      <div class="kpi-label">Blocked</div>
      <div class="kpi-value">${ui.integer(blocked)}</div>
      <div class="kpi-foot">A blocked customer cannot pay</div>
    </div>`;
}

function table(page, filters) {
  if (!page.items.length) {
    const filtered = Boolean(filters.query || filters.status || filters.verification);
    return ui.html`<div class="card-body">${
      filtered
        ? ui.emptyBlock({
            title: "No customers match these filters",
            body: "Try another status or level, or clear the filters to see everyone.",
          })
        : ui.emptyBlock({
            title: "No customers yet",
            body: "Create one with the New customer button, or run a test payment from the Test payment screen.",
          })
    }</div>`;
  }

  const from = page.offset + 1;
  const to = page.offset + page.items.length;
  const rows = ui.dataTable({
    columns: [
      {
        label: "Customer",
        cell: (row) =>
          ui.html`<span class="mono strong">${ui.shortId(row.id, 12)}</span><span class="cell-sub">joined ${ui.fmtDateTime(
            row.created_at,
          )}</span>`,
      },
      { label: "Verification", cell: (row) => verificationPill(row.verification_level) },
      { label: "Status", cell: (row) => statusPill(row.status) },
      {
        label: "Wallet available",
        align: "right",
        cellClass: () => "strong",
        cell: (row) =>
          row.wallet_id
            ? ui.html`${ui.money(row.wallet_available)} EGP<span class="cell-sub">of ${ui.money(
                row.wallet_total,
              )} EGP</span>`
            : ui.html`<span class="muted">No wallet</span>`,
      },
      {
        label: "Payments",
        align: "right",
        cell: (row) =>
          row.payments_count
            ? ui.html`${ui.integer(row.payments_count)}<span class="cell-sub">${ui.money(
                row.payments_total,
              )} EGP</span>`
            : ui.html`<span class="muted">None</span>`,
      },
    ],
    rows: page.items,
    clickable: true,
    rowAttrs: (row) => `data-customer="${ui.esc(row.id)}"`,
  });

  return ui.html`${rows}
    <div class="table-foot">
      <span>Showing ${ui.integer(from)}–${ui.integer(to)} of ${ui.integer(page.total)}</span>
      <span class="pager">
        <button class="btn btn-ghost btn-sm" type="button" data-page="-1" ${
          page.offset === 0 ? "disabled" : ""
        }>Previous</button>
        <button class="btn btn-ghost btn-sm" type="button" data-page="1" ${
          to >= page.total ? "disabled" : ""
        }>Next</button>
      </span>
    </div>`;
}

function bindTable(holder, page, filters, load) {
  holder.querySelector("tbody")?.addEventListener("click", (event) => {
    const row = event.target.closest("tr[data-customer]");
    if (!row) return;
    const customer = page.items.find((item) => item.id === row.dataset.customer);
    if (customer) openCustomer(customer, load);
  });
  holder.querySelectorAll("[data-page]").forEach((button) => {
    button.addEventListener("click", () => {
      filters.offset = Math.max(0, filters.offset + Number(button.dataset.page) * PAGE_SIZE);
      load();
    });
  });
}

/* ---------- the customer record ---------- */

async function openCustomer(customer, refreshList) {
  const drawer = ui.openDrawer({
    title: `Customer ${ui.shortId(customer.id, 12)}`,
    subtitle: "Loading customer…",
    body: ui.skeletonTable(5, 3),
  });

  const load = async () => {
    let detail;
    try {
      detail = await api.customer(customer.id);
    } catch (error) {
      drawer.setSubtitle("Could not load this customer");
      drawer.setBody(
        ui.errorBlock({ title: "This customer could not be read", body: error.message }),
      );
      return;
    }
    drawer.setSubtitle(
      `${(VERIFICATIONS[detail.verification_level] || {}).label || detail.verification_level} · ${detail.status}`,
    );
    drawer.setBody(record(detail));
    bindActions(detail, load, refreshList);
  };

  await load();
}

function record(detail) {
  const blocked = detail.status === "blocked";
  return ui.html`
    <div class="row" style="gap:8px">
      ${
        blocked
          ? ui.html`<button class="btn btn-ghost btn-sm" type="button" id="act-block">Unblock customer</button>`
          : ui.html`<button class="btn btn-ghost btn-sm" type="button" id="act-block">Block customer</button>`
      }
      ${
        detail.verification_level === "verified"
          ? ui.raw("")
          : ui.html`<button class="btn btn-ghost btn-sm" type="button" id="act-verify">Mark as verified</button>`
      }
      ${
        detail.wallets.length
          ? ui.raw("")
          : ui.html`<button class="btn btn-ghost btn-sm" type="button" id="act-wallet">Open wallet</button>`
      }
    </div>

    <div class="detail-grid">
      <div class="detail-item"><div class="k">Verification</div><div class="v">${verificationPill(
        detail.verification_level,
      )}</div></div>
      <div class="detail-item"><div class="k">Status</div><div class="v">${statusPill(detail.status)}</div></div>
      <div class="detail-item full"><div class="k">Customer id</div><div class="v mono">${detail.id}</div></div>
      <div class="detail-item"><div class="k">Joined (UTC)</div><div class="v">${ui.fmtDateTime(
        detail.created_at,
      )}</div></div>
      <div class="detail-item"><div class="k">Blocked until</div><div class="v">${
        detail.blocked_until ? ui.fmtDateTime(detail.blocked_until) : "—"
      }</div></div>
      <div class="detail-item"><div class="k">Customer login</div><div class="v">${
        detail.can_log_in
          ? ui.html`<span class="pill ok"><span class="dot"></span>Password set</span>`
          : ui.html`<span class="pill muted"><span class="dot"></span>No password yet</span>`
      }</div></div>
      <div class="detail-item"><div class="k">Payments</div><div class="v">${ui.integer(
        detail.payments_total,
      )}</div></div>
      <div class="detail-item"><div class="k">Billed</div><div class="v">${ui.money(
        detail.billed_total,
      )} EGP<span class="cell-sub">${ui.money(detail.fee_total)} EGP in fees</span></div></div>
    </div>

    <section>
      <div class="section-title">Wallets</div>
      ${
        detail.wallets.length
          ? ui.dataTable({
              columns: [
                {
                  label: "Wallet",
                  cell: (row) =>
                    ui.html`<span class="mono">${ui.shortId(row.id, 8)}</span>${
                      row.open_holds
                        ? ui.html`<span class="cell-sub">${ui.integer(row.open_holds)} held</span>`
                        : ui.raw("")
                    }`,
                },
                { label: "Total", align: "right", cell: (row) => `${ui.money(row.total)} EGP` },
                { label: "Held", align: "right", cell: (row) => `${ui.money(row.held)} EGP` },
                {
                  label: "Available",
                  align: "right",
                  cellClass: () => "strong",
                  cell: (row) => `${ui.money(row.available)} EGP`,
                },
              ],
              rows: detail.wallets,
            })
          : ui.emptyBlock({
              title: "No wallet yet",
              body: "Open one with the button above, then top it up from the Test payment screen.",
            })
      }
    </section>

    <section>
      <div class="section-title">Payments</div>
      ${
        detail.payments.length
          ? ui.html`${ui.dataTable({
              columns: [
                {
                  label: "Reference",
                  cellClass: () => "mono",
                  cell: (row) =>
                    ui.html`${row.reference}<span class="cell-sub">${ui.fmtDateTime(
                      row.created_at,
                    )}</span>`,
                },
                {
                  label: "Biller",
                  cell: (row) =>
                    ui.html`${row.biller_name || row.biller_key}<span class="cell-sub">${
                      row.service_name || "—"
                    }</span>`,
                },
                { label: "Amount", align: "right", cell: (row) => `${ui.money(row.amount)} EGP` },
                { label: "State", cell: (row) => ui.statePill(row.state) },
              ],
              rows: detail.payments,
              clickable: true,
              rowAttrs: (row) => `data-reference="${ui.esc(row.reference)}"`,
            })}
            <p class="field-hint" style="padding:8px 16px 0">
              Showing ${ui.integer(detail.payments.length)} of ${ui.integer(
                detail.payments_total,
              )} payments. Open one to see its attempts.
            </p>`
          : ui.emptyBlock({
              title: "No payments yet",
              body: "Nothing has been paid from this customer.",
            })
      }
    </section>

    <section>
      <div class="section-title">Activity</div>
      ${
        detail.events.length
          ? ui.html`<div class="timeline">
              ${detail.events.slice(0, 8).map(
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
          : ui.emptyBlock({ title: "Nothing recorded yet", body: "Actions on this customer appear here." })
      }
    </section>`;
}

function bindActions(detail, reload, refreshList) {
  const root = document.getElementById("drawer-root");
  const blocked = detail.status === "blocked";

  const block = root.querySelector("#act-block");
  if (block) {
    const run = async () => {
      block.disabled = true;
      try {
        await api.blockCustomer(detail.id, !blocked);
        ui.toast(blocked ? "Customer unblocked" : "Customer blocked", "ok");
        await reload();
        await refreshList();
      } catch (error) {
        block.disabled = false;
        ui.toast(error.message, "bad");
      }
    };
    if (blocked) block.addEventListener("click", run);
    else ui.twoStep(block, { confirmLabel: "Confirm block", onConfirm: run });
  }

  const verify = root.querySelector("#act-verify");
  if (verify) {
    verify.addEventListener("click", async () => {
      verify.disabled = true;
      try {
        await api.verifyCustomer(detail.id);
        ui.toast("Customer marked as verified", "ok");
        await reload();
        await refreshList();
      } catch (error) {
        verify.disabled = false;
        ui.toast(error.message, "bad");
      }
    });
  }

  const wallet = root.querySelector("#act-wallet");
  if (wallet) {
    wallet.addEventListener("click", async () => {
      wallet.disabled = true;
      try {
        await api.openCustomerWallet(detail.id);
        ui.toast("Wallet opened", "ok");
        await reload();
        await refreshList();
      } catch (error) {
        wallet.disabled = false;
        ui.toast(error.message, "bad");
      }
    });
  }

  root.querySelectorAll("tbody tr[data-reference]").forEach((row) => {
    row.addEventListener("click", () => openPaymentDetail(row.dataset.reference));
  });
}
