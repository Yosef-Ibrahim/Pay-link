// Payments: filterable table, state chips, paging and the detail panel.

import { api } from "../api.js";
import * as ui from "../ui.js";
import { openPaymentDetail } from "../payment-detail.js";

export const meta = { title: "Payments", subtitle: "Every payment the platform has taken" };

const PAGE_SIZE = 50;

export async function render(root, ctx) {
  const filters = {
    reference: ctx.params.get("reference") || "",
    state: ctx.params.get("state") || "",
    biller: ctx.params.get("biller") || "",
    day: ctx.params.get("day") || "",
    offset: Math.max(0, Number(ctx.params.get("offset") || 0) || 0),
  };

  root.innerHTML = ui.toHtml(shell(filters));
  const form = root.querySelector("#filters");
  const billerSelect = root.querySelector("#biller");
  const tableHolder = root.querySelector("#payments-table");
  const chipsHolder = root.querySelector("#chips");

  let billers = [];
  try {
    billers = await api.billers();
  } catch {
    billers = [];
  }
  billerSelect.innerHTML =
    '<option value="">All billers</option>' +
    billers
      .map(
        (biller) =>
          `<option value="${ui.esc(biller.adapter_key)}">${ui.esc(biller.name)}</option>`,
      )
      .join("");
  billerSelect.value = filters.biller;

  const syncHash = () => {
    const query = new URLSearchParams();
    if (filters.reference) query.set("reference", filters.reference);
    if (filters.state) query.set("state", filters.state);
    if (filters.biller) query.set("biller", filters.biller);
    if (filters.day) query.set("day", filters.day);
    if (filters.offset) query.set("offset", String(filters.offset));
    const suffix = query.toString();
    history.replaceState(null, "", `#/payments${suffix ? `?${suffix}` : ""}`);
  };

  const load = async () => {
    tableHolder.innerHTML = ui.toHtml(ui.skeletonTable(8, 6));
    const query = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(filters.offset) });
    if (filters.state) query.set("state", filters.state);
    if (filters.biller) query.set("biller_key", filters.biller);
    if (filters.reference) query.set("reference", filters.reference);
    if (filters.day) query.set("day", filters.day);
    try {
      const page = await api.payments(query.toString());
      if (!ctx.isCurrent()) return;
      chipsHolder.innerHTML = ui.toHtml(chips(page.by_state, filters.state));
      bindChips(chipsHolder, filters, () => {
        filters.offset = 0;
        form.querySelector("#state").value = filters.state;
        syncHash();
        load();
      });
      tableHolder.innerHTML = ui.toHtml(table(page, filters));
      tableHolder.querySelector("tbody")?.addEventListener("click", (event) => {
        const row = event.target.closest("tr[data-reference]");
        if (row) openPaymentDetail(row.dataset.reference);
      });
      tableHolder.querySelectorAll("[data-page]").forEach((button) => {
        button.addEventListener("click", () => {
          filters.offset = Math.max(0, filters.offset + Number(button.dataset.page) * PAGE_SIZE);
          syncHash();
          load();
        });
      });
      tableHolder.querySelector('[data-action="clear"]')?.addEventListener("click", () => {
        filters.reference = "";
        filters.state = "";
        filters.biller = "";
        filters.day = "";
        filters.offset = 0;
        form.reset();
        form.querySelector("#biller").value = "";
        syncHash();
        load();
      });
    } catch (error) {
      if (!ctx.isCurrent()) return;
      chipsHolder.innerHTML = "";
      tableHolder.innerHTML = ui.toHtml(
        ui.errorBlock({ title: "Payments could not load", body: error.message }),
      );
      tableHolder
        .querySelector('[data-action="retry"]')
        ?.addEventListener("click", () => load());
    }
  };

  form.querySelector("#state").value = filters.state;
  form.querySelector("#reference").value = filters.reference;
  form.querySelector("#day").value = filters.day;

  let debounce;
  form.querySelector("#reference").addEventListener("input", (event) => {
    window.clearTimeout(debounce);
    debounce = window.setTimeout(() => {
      filters.reference = event.target.value.trim();
      filters.offset = 0;
      syncHash();
      load();
    }, 260);
  });
  form.querySelector("#state").addEventListener("change", (event) => {
    filters.state = event.target.value;
    filters.offset = 0;
    syncHash();
    load();
  });
  form.querySelector("#biller").addEventListener("change", (event) => {
    filters.biller = event.target.value;
    filters.offset = 0;
    syncHash();
    load();
  });
  form.querySelector("#day").addEventListener("change", (event) => {
    filters.day = event.target.value;
    filters.offset = 0;
    syncHash();
    load();
  });
  form.querySelector("#reset").addEventListener("click", () => {
    filters.reference = "";
    filters.state = "";
    filters.biller = "";
    filters.day = "";
    filters.offset = 0;
    form.reset();
    syncHash();
    load();
  });

  await load();
}

function shell() {
  const stateOptions = ui.STATE_ORDER.map(
    (state) => `<option value="${state}">${ui.esc(ui.stateMeta(state).label)}</option>`,
  ).join("");
  return ui.html`
    <section class="card">
      <div class="card-body" style="padding-top:16px">
        <form class="filters" id="filters" autocomplete="off">
          <label class="field">
            <span class="field-label">Reference</span>
            <input class="input mono" id="reference" type="search" placeholder="PL-…" spellcheck="false">
          </label>
          <label class="field">
            <span class="field-label">State</span>
            <select class="select" id="state">
              <option value="">All states</option>
              ${ui.raw(stateOptions)}
            </select>
          </label>
          <label class="field">
            <span class="field-label">Biller</span>
            <select class="select" id="biller"><option value="">All billers</option></select>
          </label>
          <label class="field">
            <span class="field-label">Day (UTC)</span>
            <input class="input" id="day" type="date">
          </label>
          <button class="btn btn-ghost" type="button" id="reset">Reset</button>
        </form>
      </div>
    </section>

    <div class="row" id="chips" style="gap:8px"></div>

    <section class="card">
      <div class="card-body flush" id="payments-table">${ui.skeletonTable(8, 6)}</div>
    </section>`;
}

function chips(byState, active) {
  const entries = ui.STATE_ORDER.filter((state) => Number(byState?.[state] || 0) > 0);
  if (!entries.length) return ui.html``;
  return ui.html`${entries.map((state) => {
    const meta = ui.stateMeta(state);
    const isActive = active === state;
    return ui.html`<button class="pill ${meta.tone}" type="button" data-state="${state}"
      style="border:1px solid ${isActive ? "currentColor" : "transparent"};cursor:pointer"
      aria-pressed="${isActive}">
      <span class="dot"></span>${meta.label} · ${ui.integer(byState[state])}
    </button>`;
  })}`;
}

function bindChips(holder, filters, reload) {
  holder.querySelectorAll("[data-state]").forEach((button) => {
    button.addEventListener("click", () => {
      filters.state = filters.state === button.dataset.state ? "" : button.dataset.state;
      reload();
    });
  });
}

function table(page, filters) {
  if (!page.items.length) {
    const filtered = Boolean(filters.state || filters.biller || filters.reference || filters.day);
    return ui.html`<div class="card-body">${filtered
      ? ui.emptyBlock({
          title: "No payments match these filters",
          body: "Try another state, biller or day, or clear the filters to see everything.",
        })
      : ui.emptyBlock({
          title: "No payments yet",
          body: "Run a test payment from the Test payment screen to create the first one.",
        })}${filtered
      ? ui.html`<div class="row" style="justify-content:center;padding-bottom:24px">
            <button class="btn btn-ghost btn-sm" type="button" data-action="clear">Clear filters</button>
          </div>`
      : ui.raw("")}</div>`;
  }

  const from = page.offset + 1;
  const to = page.offset + page.items.length;
  const rows = ui.dataTable({
    columns: [
      { label: "Reference", cellClass: () => "mono strong", cell: (row) => row.reference },
      {
        label: "Biller",
        cell: (row) =>
          ui.html`${row.biller_name || row.biller_key}<span class="cell-sub">${row.service_name || "—"}</span>`,
      },
      { label: "Amount", align: "right", cell: (row) => ui.money(row.amount) },
      { label: "Fee", align: "right", cell: (row) => ui.money(row.fee) },
      { label: "State", cell: (row) => ui.statePill(row.state) },
      {
        label: "Created (UTC)",
        align: "right",
        cellClass: () => "cell-nowrap",
        cell: (row) => ui.fmtDateTime(row.created_at),
      },
    ],
    rows: page.items,
    clickable: true,
    rowAttrs: (row) => `data-reference="${ui.esc(row.reference)}"`,
  });

  return ui.html`${rows}
    <div class="table-foot">
      <span>
        Showing ${ui.integer(from)}–${ui.integer(to)} of ${ui.integer(page.total)} ·
        ${ui.money(page.total_amount)} EGP billed · ${ui.money(page.total_fee)} EGP in fees
      </span>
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
