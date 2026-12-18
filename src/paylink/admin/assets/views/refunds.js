// Refunds: the queue of requests waiting for a decision, plus the one dialog
// that approves or rejects them (used from here and from a payment page).

import { api } from "../api.js";
import {
  card,
  dataTable,
  dateTime,
  egp,
  el,
  emptyState,
  field,
  input,
  loadingCard,
  modal,
  num,
  pager,
  pill,
  select,
  toast,
} from "../ui.js";

const PAGE = 25;

export function reviewRefundDialog(refund, reject, ctx) {
  const reviewer = input({ value: "admin" });
  const approve = !reject;
  return modal({
    title: approve ? "Approve this refund?" : "Reject this refund?",
    description: approve
      ? "Approving credits the customer wallet with a refund ledger entry and writes an audit row."
      : "Rejecting closes the request without moving any money.",
    body: el(
      "div",
      { class: "stack", style: "gap:10px" },
      el(
        "div",
        { class: "card", style: "box-shadow:none;background:var(--surface-2)" },
        el(
          "div",
          { class: "card-body", style: "display:grid;gap:6px" },
          el("div", { class: "row-wrap" }, pill(refund.status), el("strong", { text: refund.amount ? egp(refund.amount) : "full amount" })),
          el("div", { class: "small muted", text: refund.reason }),
          refund.payment_reference
            ? el("a", { class: "ref small", href: `#/payments/${encodeURIComponent(refund.payment_reference)}` }, refund.payment_reference)
            : null,
        ),
      ),
      field({ label: "Reviewer name", hint: "Stored on the request as reviewed_by.", control: reviewer }),
    ),
    confirmLabel: approve ? "Approve refund" : "Reject refund",
    danger: !approve,
    onConfirm: async () => {
      if (!reviewer.value.trim()) throw new Error("A reviewer name is required.");
      await api.reviewRefund(refund.id, approve, reviewer.value.trim());
      toast(approve ? "Refund approved" : "Refund rejected", "ok");
      if (ctx) ctx.refresh();
      return true;
    },
  });
}

export async function render(container, _params, ctx) {
  const filters = { status: "", q: "", offset: 0 };
  const body = el("div");
  const summary = el("div", { class: "grid grid-4", style: "margin-bottom:14px" });
  container.append(summary, card({ title: "Refund requests", subtitle: "Newest first", tight: true, body }));

  const statusFilter = select({
    options: [
      { value: "pending", label: "Pending" },
      { value: "approved", label: "Approved" },
      { value: "rejected", label: "Rejected" },
    ],
    placeholder: "Any status",
  });
  const search = input({ placeholder: "Payment reference" });
  search.style.width = "220px";
  let timer = null;
  statusFilter.addEventListener("change", () => {
    filters.status = statusFilter.value;
    filters.offset = 0;
    load();
  });
  search.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      filters.q = search.value.trim();
      filters.offset = 0;
      load();
    }, 220);
  });
  const filterBar = el("div", { class: "filters" }, statusFilter, el("div", { class: "search" }, search));

  function kpiCard(label, value) {
    return el(
      "div",
      { class: "card kpi" },
      el("div", { class: "kpi-label", text: label }),
      el("div", { class: "kpi-value", style: "font-size:19px", text: value }),
    );
  }

  async function load() {
    body.replaceChildren(filterBar, loadingCard(4));
    const page = await api.refunds({ ...filters, limit: PAGE });
    summary.replaceChildren(
      kpiCard("Pending", num(page.by_status.pending || 0)),
      kpiCard("Approved", num(page.by_status.approved || 0)),
      kpiCard("Rejected", num(page.by_status.rejected || 0)),
      kpiCard("All requests", num(page.total)),
    );
    body.replaceChildren(
      filterBar,
      dataTable({
        columns: [
          {
            label: "Payment",
            render: (row) =>
              row.payment_reference
                ? el("a", { class: "ref", href: `#/payments/${encodeURIComponent(row.payment_reference)}` }, row.payment_reference)
                : el("span", { class: "muted", text: "—" }),
          },
          { label: "Customer", render: (row) => row.customer_name || el("span", { class: "muted", text: "—" }) },
          { label: "Status", render: (row) => pill(row.status) },
          { label: "Amount", align: "right", render: (row) => (row.amount ? egp(row.amount) : "full") },
          { label: "Reason", render: (row) => el("span", { class: "small", text: row.reason }) },
          { label: "Requested", align: "right", render: (row) => dateTime(row.requested_at) },
          {
            label: "",
            align: "right",
            render: (row) =>
              row.status === "pending"
                ? el(
                    "div",
                    { class: "row", style: "justify-content:flex-end;gap:6px" },
                    el("button", { class: "btn btn-sm", type: "button", onclick: (event) => { event.stopPropagation(); reviewRefundDialog(row, true, ctx); } }, "Reject"),
                    el("button", { class: "btn btn-sm btn-primary", type: "button", onclick: (event) => { event.stopPropagation(); reviewRefundDialog(row, false, ctx); } }, "Approve"),
                  )
                : row.reviewed_by
                  ? el("span", { class: "tiny muted", text: `by ${row.reviewed_by}` })
                  : "",
          },
        ],
        rows: page.items,
        empty: emptyState({
          title: "No refund requests",
          message: "A customer (or an admin, from a payment page) can request a refund on a completed payment.",
          iconName: "undo",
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
