// Overview: the day's totals, the state mix, failures per biller, latest ten.

import { api } from "../api.js";
import * as ui from "../ui.js";
import { donutChart, hbars } from "../charts.js";
import { openPaymentDetail } from "../payment-detail.js";

export const meta = { title: "Overview", subtitle: "Today at a glance" };

export async function render(root, ctx) {
  const day = ctx.params.get("day") || ui.todayIso();
  ctx.setSubtitle(`Totals for ${ui.fmtDay(day)}, UTC day`);
  root.innerHTML = ui.toHtml(shell(day));
  bind(root, ctx, day);
  await load(root, ctx, day);
}

function shell(day) {
  return ui.html`
    <section class="card">
      <div class="card-head">
        <div>
          <h2>Reporting day</h2>
          <p>Every number below counts payments created on this day, in UTC.</p>
        </div>
        <div class="row">
          <input class="input" id="day" type="date" value="${day}" aria-label="Reporting day" style="width:170px">
          <button class="btn btn-ghost btn-sm" type="button" id="today">Today</button>
        </div>
      </div>
    </section>

    <div class="grid-kpi" id="kpis">${ui.skeletonCards(4)}</div>

    <div class="grid-two">
      <section class="card">
        <div class="card-head">
          <div>
            <h2>Payments by state</h2>
            <p>Where every payment of the day ended up.</p>
          </div>
        </div>
        <div class="card-body" id="chart-states">${ui.skeletonTable(3, 2)}</div>
      </section>
      <section class="card">
        <div class="card-head">
          <div>
            <h2>Failures per biller</h2>
            <p>Failed and refunded payments, grouped by biller.</p>
          </div>
        </div>
        <div class="card-body" id="chart-failures">${ui.skeletonTable(3, 2)}</div>
      </section>
    </div>

    <section class="card">
      <div class="card-head">
        <div>
          <h2>Latest payments</h2>
          <p>The ten most recent payments of the day.</p>
        </div>
        <a class="btn btn-ghost btn-sm" href="#/payments">All payments</a>
      </div>
      <div class="card-body flush" id="latest">${ui.skeletonTable(6, 5)}</div>
    </section>`;
}

function bind(root, ctx, day) {
  const dayInput = root.querySelector("#day");
  dayInput.addEventListener("change", () => {
    if (!dayInput.value) return;
    ctx.navigate(`#/overview?day=${dayInput.value}`, { replace: true });
  });
  root.querySelector("#today").addEventListener("click", () => {
    ctx.navigate("#/overview", { replace: true });
  });
}

async function load(root, ctx, day) {
  try {
    const [daily, latest, billers] = await Promise.all([
      api.overview(day),
      api.payments(`day=${encodeURIComponent(day)}&limit=10`),
      api.billers(),
    ]);
    if (!ctx.isCurrent()) return;

    root.querySelector("#kpis").innerHTML = ui.toHtml(kpis(daily));
    root.querySelector("#chart-states").innerHTML = ui.toHtml(stateChart(latest.by_state, daily));
    root.querySelector("#chart-failures").innerHTML = ui.toHtml(
      failuresChart(daily.failures_by_biller, billers),
    );
    renderLatest(root, latest);
  } catch (error) {
    if (!ctx.isCurrent()) return;
    root.innerHTML = ui.toHtml(
      ui.errorBlock({
        title: "The overview could not load",
        body: error.message,
        action: "Try again",
      }),
    );
    root.querySelector('[data-action="retry"]').addEventListener("click", () => ctx.refresh());
  }
}

function kpis(daily) {
  const total = Number(daily.total_payments) || 0;
  const completed = Number(daily.completed_payments) || 0;
  const failed = Number(daily.failed_payments) || 0;
  const rejected = Number(daily.rejected_payments) || 0;

  return [
    ui.html`<div class="card kpi">
      <div class="kpi-label">Payments</div>
      <div class="kpi-value">${ui.integer(total)}</div>
      <div class="kpi-foot">${ui.integer(completed)} completed · ${ui.integer(rejected)} rejected</div>
    </div>`,
    ui.html`<div class="card kpi">
      <div class="kpi-label">Fees earned</div>
      <div class="kpi-value">${ui.money(daily.fees_earned)}<small>EGP</small></div>
      <div class="kpi-foot">Charged on completed payments</div>
    </div>`,
    ui.html`<div class="card kpi">
      <div class="kpi-label">Commissions paid</div>
      <div class="kpi-value">${ui.money(daily.commissions_paid)}<small>EGP</small></div>
      <div class="kpi-foot">Credited to agent wallets</div>
    </div>`,
    ui.html`<div class="card kpi">
      <div class="kpi-label">Success rate</div>
      <div class="kpi-value">${ui.percent(completed, total)}</div>
      <div class="kpi-foot">${ui.integer(failed)} failed or refunded · ${ui.integer(
        daily.unknown_payments,
      )} unknown</div>
    </div>`,
  ];
}

function stateChart(byState, daily) {
  const segments = ui.STATE_ORDER.map((state) => ({
    label: ui.stateMeta(state).label,
    value: Number(byState?.[state] || 0),
    color: ui.stateMeta(state).color,
  }));
  if (!segments.some((segment) => segment.value > 0)) {
    return ui.emptyBlock({
      title: "No payments on this day",
      body: "Pick another day, or run a test payment to create one.",
      icon: "inbox",
    });
  }
  return donutChart(segments, {
    total: Number(daily.total_payments) || 0,
    centerLabel: "payments",
  });
}

function failuresChart(failures, billers) {
  const names = new Map((billers || []).map((biller) => [biller.adapter_key, biller.name]));
  const items = Object.entries(failures || {}).map(([key, value]) => ({
    label: names.get(key) || key,
    value: Number(value) || 0,
  }));
  if (!items.length) {
    return ui.emptyBlock({
      title: "No failures today",
      body: "Every payment either completed or is still in flight.",
    });
  }
  items.sort((a, b) => b.value - a.value);
  return hbars(items);
}

function renderLatest(root, page) {
  const holder = root.querySelector("#latest");
  if (!page.items.length) {
    holder.innerHTML = ui.toHtml(
      ui.emptyBlock({
        title: "No payments yet today",
        body: "Payments appear here as soon as a customer pays a bill.",
      }),
    );
    return;
  }
  const table = ui.dataTable({
    columns: [
      {
        label: "Reference",
        cellClass: () => "mono strong",
        cell: (row) => row.reference,
      },
      {
        label: "Biller",
        cell: (row) => ui.html`${row.biller_name || row.biller_key}<span class="cell-sub">${
          row.service_name || "—"
        }</span>`,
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
  holder.innerHTML = ui.toHtml(table);
  holder.addEventListener("click", (event) => {
    const row = event.target.closest("tr[data-reference]");
    if (row) openPaymentDetail(row.dataset.reference);
  });
}
