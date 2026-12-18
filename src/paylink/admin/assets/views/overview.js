// Overview: one screen that answers "is anything wrong right now?".

import { api } from "../api.js";
import {
  bars,
  card,
  dataTable,
  dateTime,
  egp,
  el,
  kpi,
  loadingCard,
  money,
  num,
  pill,
  stateClass,
} from "../ui.js";

const STATE_ORDER = [
  "completed",
  "funds_held",
  "sent_to_biller",
  "unknown",
  "failed",
  "refunded",
  "rejected",
  "initiated",
];

export async function render(container, _params, ctx) {
  container.append(loadingCard(6));
  const data = await api.overview();
  container.replaceChildren();

  const { customers, wallets, payments, refunds, outbox, reconciliation, catalog } = data;
  const unknown = (payments.by_state.find((item) => item.state === "unknown") || {}).count || 0;
  const outboxPending = Object.values(outbox.pending_by_consumer || {}).reduce((a, b) => a + b, 0);
  const attention = refunds.pending + unknown + outboxPending;

  const kpis = el(
    "div",
    { class: "grid grid-4" },
    kpi({
      label: "Customers",
      value: num(customers.total),
      sub: [
        el("span", {}, el("b", { text: num(customers.active) }), " active"),
        el("span", {}, el("b", { text: num(customers.verified) }), " verified"),
        el("span", {}, el("b", { text: num(customers.new_last_7_days) }), " new this week"),
      ],
    }),
    kpi({
      label: "Wallet money available",
      value: num(wallets.available),
      unit: "EGP",
      sub: [
        el("span", {}, "total ", el("b", { text: num(wallets.total) })),
        el("span", {}, "held ", el("b", { text: num(wallets.held) })),
      ],
    }),
    kpi({
      label: "Payments today",
      value: num(payments.today),
      sub: [
        el("span", {}, "volume ", el("b", { text: egp(payments.volume_today) })),
        el("span", {}, "fees ", el("b", { text: egp(payments.fees_today) })),
      ],
    }),
    kpi({
      label: "Needs attention",
      value: num(attention),
      sub: [
        el("span", {}, "refunds ", el("b", { text: num(refunds.pending) })),
        el("span", {}, "unknown ", el("b", { text: num(unknown) })),
        el("span", {}, "outbox ", el("b", { text: num(outboxPending) })),
      ],
    }),
  );

  const stateItems = STATE_ORDER.filter((state) =>
    payments.by_state.some((item) => item.state === state),
  ).map((state) => {
    const found = payments.by_state.find((item) => item.state === state);
    return { label: state.replace(/_/g, " "), count: found.count, state };
  });

  const paymentsCard = card({
    title: "Payments by state",
    subtitle: `${num(payments.total)} payments · ${egp(payments.volume_total)} billed · ${egp(payments.fees_total)} fees`,
    body: stateItems.length
      ? bars(stateItems, { tone: (item) => stateClass(item.state) })
      : el("p", { class: "muted small", text: "No payments have been created yet." }),
  });

  const workerRows = [
    ...Object.entries(outbox.pending_by_consumer || {}).map(([consumer, pending]) =>
      el(
        "div",
        { class: "spread", style: "padding:7px 0;border-bottom:1px solid var(--line)" },
        el("div", {}, el("strong", { text: consumer }), el("div", { class: "tiny muted", text: `${num(outbox.delivered_by_consumer[consumer] || 0)} delivered` })),
        pending > 0 ? pill(`${num(pending)} pending`, "warn") : pill("caught up", "ok"),
      ),
    ),
    el(
      "div",
      { class: "spread", style: "padding:7px 0" },
      el(
        "div",
        {},
        el("strong", { text: "settlement runs" }),
        el("div", {
          class: "tiny muted",
          text: reconciliation.last_run_at
            ? `last run ${dateTime(reconciliation.last_run_at)} · ${reconciliation.last_run_biller}`
            : "no settlement run yet",
        }),
      ),
      reconciliation.open_watches > 0
        ? pill(`${num(reconciliation.open_watches)} unknown`, "warn")
        : pill("clean", "ok"),
    ),
  ];

  const workersCard = card({
    title: "Workers and reconciliation",
    subtitle: `${num(outbox.events)} events in the outbox`,
    body: el("div", {}, ...workerRows),
  });

  const recentTable = dataTable({
    columns: [
      {
        label: "Reference",
        render: (row) =>
          el(
            "a",
            { class: "ref", href: `#/payments/${encodeURIComponent(row.reference)}` },
            row.reference,
          ),
      },
      { label: "Customer", render: (row) => row.customer_name || el("span", { class: "muted", text: "—" }) },
      { label: "Biller", render: (row) => row.biller_key },
      { label: "State", render: (row) => pill(row.state) },
      { label: "Amount", align: "right", render: (row) => egp(row.amount) },
      { label: "Fee", align: "right", render: (row) => money(row.fee) },
      { label: "Created", align: "right", render: (row) => dateTime(row.created_at) },
    ],
    rows: data.recent_payments,
    empty: el("span", { class: "muted", text: "No payments yet. Pay a bill from the customer app to see one here." }),
  });

  container.append(
    kpis,
    el("div", { class: "grid grid-2", style: "margin-top:14px" }, paymentsCard, workersCard),
    el(
      "div",
      { style: "margin-top:14px" },
      card({
        title: "Latest payments",
        subtitle: "Newest first",
        actions: el("a", { class: "btn btn-sm", href: "#/payments" }, "All payments"),
        tight: true,
        body: recentTable,
      }),
    ),
    el(
      "p",
      { class: "tiny muted", style: "margin-top:14px" },
      `Snapshot taken ${dateTime(data.generated_at)} UTC · ${num(catalog.billers)} billers, ${num(catalog.services)} services · ${num(wallets.count)} wallets`,
    ),
  );
  ctx.setTitle("Overview");
}
