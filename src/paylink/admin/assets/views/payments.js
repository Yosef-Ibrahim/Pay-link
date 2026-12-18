// Payments: the list with the filters an operator actually uses, and the detail
// page that reconstructs what happened to one payment.

import { api } from "../api.js";
import {
  backLink,
  bars,
  card,
  copyable,
  dataTable,
  dateTime,
  defs,
  egp,
  el,
  emptyState,
  field,
  icon,
  input,
  loadingCard,
  modal,
  money,
  num,
  pager,
  pill,
  select,
  stateClass,
  toast,
} from "../ui.js";
import { reviewRefundDialog } from "./refunds.js";

const PAGE = 25;
const STATES = [
  "initiated",
  "funds_held",
  "sent_to_biller",
  "completed",
  "failed",
  "unknown",
  "rejected",
  "refunded",
];

export async function renderList(container, _params, ctx) {
  const filters = { q: "", state: "", biller: "", offset: 0 };
  const body = el("div");
  const summary = el("div", { class: "grid grid-4", style: "margin-bottom:14px" });
  container.append(summary, card({ title: "All payments", subtitle: "Newest first", tight: true, body }));

  const search = input({ placeholder: "Payment reference" });
  search.style.width = "230px";
  const stateFilter = select({ options: STATES, placeholder: "Any state" });
  const billerFilter = select({
    options: [
      { value: "electroco", label: "electroco" },
      { value: "aquaco", label: "aquaco" },
      { value: "topupnet", label: "topupnet" },
    ],
    placeholder: "Any biller",
  });
  let timer = null;
  search.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      filters.q = search.value.trim();
      filters.offset = 0;
      load();
    }, 220);
  });
  stateFilter.addEventListener("change", () => {
    filters.state = stateFilter.value;
    filters.offset = 0;
    load();
  });
  billerFilter.addEventListener("change", () => {
    filters.biller = billerFilter.value;
    filters.offset = 0;
    load();
  });
  const filterBar = el(
    "div",
    { class: "filters" },
    el("div", { class: "search" }, icon("search"), search),
    stateFilter,
    billerFilter,
  );

  function kpiCard(label, value, unit) {
    return el(
      "div",
      { class: "card kpi" },
      el("div", { class: "kpi-label", text: label }),
      el("div", { class: "kpi-value", style: "font-size:19px" }, value, unit ? el("small", { text: unit }) : null),
    );
  }

  async function load() {
    body.replaceChildren(filterBar, loadingCard(5));
    const page = await api.payments({ ...filters, limit: PAGE });
    summary.replaceChildren(
      kpiCard("Payments", num(page.total)),
      kpiCard("Billed", num(page.volume), "EGP"),
      kpiCard("Fees", num(page.fees), "EGP"),
      kpiCard(
        "Unknown",
        num((page.by_state.find((item) => item.state === "unknown") || {}).count || 0),
      ),
    );
    body.replaceChildren(
      filterBar,
      page.by_state.length
        ? el(
            "div",
            { style: "padding:14px 16px;border-bottom:1px solid var(--line)" },
            bars(
              page.by_state.map((item) => ({ label: item.state.replace(/_/g, " "), count: item.count, state: item.state })),
              { tone: (item) => stateClass(item.state) },
            ),
          )
        : null,
      dataTable({
        columns: [
          { label: "Reference", render: (row) => el("a", { class: "ref", href: `#/payments/${encodeURIComponent(row.reference)}` }, row.reference) },
          { label: "Customer", render: (row) => row.customer_name || el("span", { class: "muted", text: "—" }) },
          { label: "Biller", render: (row) => row.biller_key },
          { label: "Service", render: (row) => row.service_name || "—" },
          { label: "State", render: (row) => pill(row.state) },
          { label: "Amount", align: "right", render: (row) => egp(row.amount) },
          { label: "Fee", align: "right", render: (row) => money(row.fee) },
          { label: "Created", align: "right", render: (row) => dateTime(row.created_at) },
        ],
        rows: page.items,
        onRowClick: (row) => ctx.navigate(`#/payments/${encodeURIComponent(row.reference)}`),
        empty: emptyState({
          title: "No payments match",
          message: "Clear the filters, or start a payment from the customer app.",
          iconName: "receipt",
        }),
        footer: pager({
          total: page.total,
          limit: page.limit,
          offset: page.offset,
          onPage: (offset) => {
            filters.offset = offset;
            load();
          },
        }),
      }),
    );
  }

  await load();
}

export async function renderDetail(container, params, ctx) {
  container.append(loadingCard(6));
  const data = await api.payment(params.reference);
  container.replaceChildren();
  const payment = data.payment;
  const refundable = payment.state === "completed" && data.refunds.length === 0;

  ctx.setTitle(payment.reference, `${payment.state} · ${payment.biller_key}`);

  const requestRefund = refundable
    ? el("button", { class: "btn", type: "button" }, icon("undo", 14), "Request refund")
    : null;
  if (requestRefund) {
    requestRefund.addEventListener("click", () => requestRefundDialog(payment, ctx));
  }

  const header = el(
    "section",
    { class: "card" },
    el(
      "div",
      { class: "detail-head" },
      el(
        "div",
        { class: "detail-title" },
        el("div", { class: "row-wrap" }, el("h2", { text: payment.reference }), pill(payment.state)),
        el("div", { class: "ref", text: `${payment.biller_key} · ${payment.service_name || "service"}` }),
      ),
      el("div", { class: "detail-actions" }, requestRefund),
    ),
    el(
      "div",
      { class: "card-body", style: "border-top:1px solid var(--line)" },
      defs([
        ["Amount", egp(payment.amount)],
        ["Fee", egp(payment.fee)],
        ["Total charged", egp(Number(payment.amount) + Number(payment.fee))],
        ["Biller reference", data.biller_reference || "—"],
        ["Customer", el("a", { href: `#/customers/${payment.customer_id}` }, payment.customer_name || payment.customer_id)],
        ["Payment id", copyable(payment.id)],
        ["Created", dateTime(payment.created_at)],
      ]),
    ),
  );

  const attempts = dataTable({
    columns: [
      { label: "#", render: (row) => num(data.attempts.indexOf(row) + 1) },
      { label: "Result", render: (row) => pill(row.result, row.result === "completed" ? "ok" : row.result === "failed" ? "danger" : "warn") },
      { label: "Biller reference", render: (row) => row.biller_reference || "—" },
      { label: "Attempted", align: "right", render: (row) => dateTime(row.attempted_at) },
    ],
    rows: data.attempts,
    empty: el("span", { class: "muted", text: "No biller attempts recorded." }),
  });

  const ledger = dataTable({
    columns: [
      { label: "Entry", render: (row) => pill(row.entry_type) },
      { label: "Amount", align: "right", render: (row) => egp(row.amount) },
      { label: "Wallet", render: (row) => el("a", { class: "ref", href: `#/wallets/${row.wallet_id}` }, row.wallet_id) },
      { label: "When", align: "right", render: (row) => dateTime(row.created_at) },
    ],
    rows: data.ledger,
    empty: el("span", { class: "muted", text: "This payment did not move the ledger." }),
  });

  const refunds = dataTable({
    columns: [
      { label: "Status", render: (row) => pill(row.status) },
      { label: "Amount", align: "right", render: (row) => (row.amount ? egp(row.amount) : "—") },
      { label: "Reason", render: (row) => el("span", { class: "small", text: row.reason }) },
      { label: "Requested by", render: (row) => row.requested_by },
      { label: "Requested", align: "right", render: (row) => dateTime(row.requested_at) },
      {
        label: "",
        align: "right",
        render: (row) =>
          row.status === "pending"
            ? el(
                "div",
                { class: "row", style: "justify-content:flex-end;gap:6px" },
                el("button", { class: "btn btn-sm", type: "button", onclick: () => reviewRefundDialog(row, true, ctx) }, "Reject"),
                el("button", { class: "btn btn-sm btn-primary", type: "button", onclick: () => reviewRefundDialog(row, false, ctx) }, "Approve"),
              )
            : row.reviewed_by
              ? el("span", { class: "tiny muted", text: `by ${row.reviewed_by}` })
              : "",
      },
    ],
    rows: data.refunds,
    empty: el("span", { class: "muted", text: "No refund request for this payment." }),
  });

  const audit = dataTable({
    columns: [
      { label: "Actor", render: (row) => row.actor },
      { label: "Reason", render: (row) => el("span", { class: "small", text: row.reason }) },
      { label: "When", align: "right", render: (row) => dateTime(row.occurred_at) },
    ],
    rows: data.audit,
    empty: el("span", { class: "muted", text: "No audit rows." }),
  });

  const notifications = dataTable({
    columns: [
      { label: "Channel", render: (row) => row.channel },
      { label: "Status", render: (row) => pill(row.status, row.status === "sent" ? "ok" : row.status === "failed" ? "danger" : "warn") },
      { label: "Retries", align: "right", render: (row) => num(row.retry_count) },
      { label: "Body", render: (row) => el("span", { class: "small", text: row.body || "—" }) },
    ],
    rows: data.notifications,
    empty: el("span", { class: "muted", text: "No notification rows: the notifications worker has not handled this event yet." }),
  });

  container.append(
    backLink("#/payments", "All payments"),
    header,
    block("Biller attempts", attempts),
    block("Ledger movements", ledger),
    block("Refund requests", refunds),
    block("Audit trail", audit),
    block("Notifications", notifications),
  );
}

function block(title, body) {
  return el("div", { style: "margin-top:14px" }, card({ title, tight: true, body }));
}

function requestRefundDialog(payment, ctx) {
  const reason = input({ placeholder: "Customer says the bill was already paid" });
  const amount = input({ placeholder: `${(Number(payment.amount) + Number(payment.fee)).toFixed(2)}` });
  return modal({
    title: "Request a refund",
    description: `Payment ${payment.reference}. This creates a pending request; nothing is credited until it is reviewed.`,
    body: el(
      "div",
      { class: "stack", style: "gap:10px" },
      field({ label: "Reason", control: reason }),
      field({
        label: "Amount in EGP",
        hint: `Leave empty to refund the full ${egp(Number(payment.amount) + Number(payment.fee))}.`,
        control: amount,
      }),
    ),
    confirmLabel: "Create request",
    onConfirm: async () => {
      if (!reason.value.trim()) throw new Error("A reason is required.");
      const value = amount.value.trim();
      await api.requestRefund(payment.reference, reason.value.trim(), value ? Number(value).toFixed(2) : "");
      toast("Refund request created", "ok");
      ctx.refresh();
      return true;
    },
  });
}
