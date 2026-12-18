// Customers: the list an operator scans, and the detail page that explains one
// customer from profile to ledger.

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
  shortId,
  stateClass,
  toast,
} from "../ui.js";

const PAGE = 20;

export async function renderList(container, _params, ctx) {
  const filters = { q: "", status: "", verification: "", offset: 0 };
  const body = el("div");
  container.append(
    card({
      title: "All customers",
      subtitle: "Newest accounts first",
      tight: true,
      body,
    }),
  );

  const search = input({ placeholder: "Name, mobile or customer id" });
  search.style.width = "260px";
  const status = select({
    options: [
      { value: "active", label: "Active" },
      { value: "blocked", label: "Blocked" },
    ],
    placeholder: "Any status",
  });
  const verification = select({
    options: [
      { value: "basic", label: "Basic" },
      { value: "verified", label: "Verified" },
    ],
    placeholder: "Any level",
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
  status.addEventListener("change", () => {
    filters.status = status.value;
    filters.offset = 0;
    load();
  });
  verification.addEventListener("change", () => {
    filters.verification = verification.value;
    filters.offset = 0;
    load();
  });

  const filterBar = el(
    "div",
    { class: "filters" },
    el("div", { class: "search" }, icon("search"), search),
    status,
    verification,
    el("span", { class: "grow" }),
    el("span", { class: "tiny muted", id: "customer-count" }),
  );

  async function load() {
    body.replaceChildren(filterBar, loadingCard(5));
    const page = await api.customers({ ...filters, limit: PAGE });
    document.getElementById("customer-count").textContent = `${num(page.total)} customers`;
    body.replaceChildren(
      filterBar,
      dataTable({
        columns: [
          {
            label: "Customer",
            render: (row) =>
              el(
                "div",
                {},
                el("div", { text: row.name || "Unnamed customer" }),
                el("div", { class: "sub", text: row.mobile || shortId(row.id, 13) }),
              ),
          },
          { label: "Status", render: (row) => pill(row.status) },
          { label: "Level", render: (row) => pill(row.verification_level) },
          { label: "Available", align: "right", render: (row) => egp(row.wallet_available) },
          { label: "Held", align: "right", render: (row) => money(row.wallet_held) },
          { label: "Payments", align: "right", render: (row) => num(row.payments) },
          { label: "Billed", align: "right", render: (row) => money(row.billed) },
          { label: "Created", align: "right", render: (row) => dateTime(row.created_at) },
        ],
        rows: page.items,
        onRowClick: (row) => ctx.navigate(`#/customers/${row.id}`),
        empty: emptyState({
          title: "No customers match",
          message: "Clear the filters, or create an account in the customer app (/customer/).",
          iconName: "users",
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
  const data = await api.customer(params.id);
  container.replaceChildren();

  const customer = data.customer;
  ctx.setTitle(customer.name || "Customer", `${customer.status} · ${customer.verification_level} · joined ${dateTime(customer.created_at)}`);

  const blockButton = el(
    "button",
    { class: `btn ${customer.status === "blocked" ? "" : "btn-danger"}`, type: "button" },
    customer.status === "blocked" ? "Unblock customer" : "Block customer",
  );
  blockButton.addEventListener("click", async () => {
    const blocked = customer.status !== "blocked";
    const confirmed = await modal({
      title: blocked ? "Block this customer?" : "Unblock this customer?",
      description: blocked
        ? "A blocked customer cannot pay. The wallet and its ledger stay untouched."
        : "The customer can pay again straight away.",
      body: el("p", { class: "small muted", text: customer.name || customer.id }),
      confirmLabel: blocked ? "Block" : "Unblock",
      danger: blocked,
      onConfirm: () => api.blockCustomer(customer.id, blocked),
    });
    if (confirmed) {
      toast(blocked ? "Customer blocked" : "Customer unblocked", "ok");
      ctx.refresh();
    }
  });

  const verifyButton =
    customer.verification_level === "verified"
      ? null
      : el("button", { class: "btn", type: "button", text: "Upgrade to verified" });
  if (verifyButton) {
    verifyButton.addEventListener("click", async () => {
      const confirmed = await modal({
        title: "Upgrade to verified?",
        description: "Verified accounts get the higher daily payment limit from config/limits.yaml.",
        body: el("p", { class: "small muted", text: customer.name || customer.id }),
        confirmLabel: "Upgrade",
        onConfirm: () => api.verifyCustomer(customer.id),
      });
      if (confirmed) {
        toast("Customer upgraded to verified", "ok");
        ctx.refresh();
      }
    });
  }

  const topUpButton = customer.wallet_id
    ? el("button", { class: "btn btn-primary", type: "button" }, icon("plus", 14), "Top up wallet")
    : null;
  if (topUpButton) {
    topUpButton.addEventListener("click", () => openTopUp(customer, ctx));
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
        el("div", { class: "row-wrap" }, el("h2", { text: customer.name || "Unnamed customer" }), pill(customer.status), pill(customer.verification_level)),
        el("div", { class: "ref", text: `customer ${customer.id}` }),
      ),
      el("div", { class: "detail-actions" }, topUpButton, verifyButton, blockButton),
    ),
    el(
      "div",
      { class: "card-body", style: "border-top:1px solid var(--line)" },
      defs([
        ["Mobile", customer.mobile],
        ["Role", customer.role],
        ["Wallet id", customer.wallet_id ? copyable(customer.wallet_id) : "no wallet"],
        ["Created", dateTime(customer.created_at)],
        ["Blocked until", customer.blocked_until ? dateTime(customer.blocked_until) : "—"],
        ["Payments", num(customer.payments)],
        ["Billed", egp(customer.billed)],
      ]),
    ),
  );

  const walletCard = card({
    title: "Wallet",
    subtitle: "Balance is the sum of the ledger, never a stored number",
    actions: customer.wallet_id
      ? el("a", { class: "btn btn-sm", href: `#/wallets/${customer.wallet_id}` }, "Open wallet")
      : null,
    body: customer.wallet_id
      ? el(
          "div",
          { class: "grid grid-3" },
          miniStat("Available", egp(customer.wallet_available)),
          miniStat("Held", egp(customer.wallet_held)),
          miniStat("Total", egp(customer.wallet_total)),
        )
      : emptyState({ title: "No wallet", message: "This customer row has no wallet yet.", iconName: "wallet" }),
  });

  const stateCard = card({
    title: "Payments by state",
    subtitle: `${num(customer.payments)} payments`,
    body: data.by_state.length
      ? bars(
          data.by_state.map((item) => ({ label: item.state.replace(/_/g, " "), count: item.count, state: item.state })),
          { tone: (item) => stateClass(item.state) },
        )
      : el("p", { class: "muted small", text: "This customer has not paid anything yet." }),
  });

  const paymentsTable = dataTable({
    columns: [
      { label: "Reference", render: (row) => el("a", { class: "ref", href: `#/payments/${encodeURIComponent(row.reference)}` }, row.reference) },
      { label: "Biller", render: (row) => row.biller_key },
      { label: "Service", render: (row) => row.service_name || "—" },
      { label: "State", render: (row) => pill(row.state) },
      { label: "Amount", align: "right", render: (row) => egp(row.amount) },
      { label: "Fee", align: "right", render: (row) => money(row.fee) },
      { label: "Created", align: "right", render: (row) => dateTime(row.created_at) },
    ],
    rows: data.payments,
    onRowClick: (row) => ctx.navigate(`#/payments/${encodeURIComponent(row.reference)}`),
    empty: el("span", { class: "muted", text: "No payments yet." }),
  });

  const ledgerTable = dataTable({
    columns: [
      { label: "Entry", render: (row) => pill(row.entry_type, entryTone(row.entry_type)) },
      { label: "Amount", align: "right", render: (row) => egp(row.amount) },
      { label: "Payment", render: (row) => row.payment_reference ? el("a", { class: "ref", href: `#/payments/${encodeURIComponent(row.payment_reference)}` }, row.payment_reference) : el("span", { class: "muted", text: "—" }) },
      { label: "When", align: "right", render: (row) => dateTime(row.created_at) },
    ],
    rows: data.ledger,
    empty: el("span", { class: "muted", text: "No ledger entries: this wallet has no money movement yet." }),
  });

  const refundsTable = dataTable({
    columns: [
      { label: "Payment", render: (row) => row.payment_reference ? el("a", { class: "ref", href: `#/payments/${encodeURIComponent(row.payment_reference)}` }, row.payment_reference) : "—" },
      { label: "Status", render: (row) => pill(row.status) },
      { label: "Amount", align: "right", render: (row) => row.amount ? egp(row.amount) : "—" },
      { label: "Reason", render: (row) => el("span", { class: "small", text: row.reason }) },
      { label: "Requested", align: "right", render: (row) => dateTime(row.requested_at) },
    ],
    rows: data.refunds,
    empty: el("span", { class: "muted", text: "No refund requests." }),
  });

  const auditTable = dataTable({
    columns: [
      { label: "Actor", render: (row) => row.actor },
      { label: "Reason", render: (row) => el("span", { class: "small", text: row.reason }) },
      { label: "When", align: "right", render: (row) => dateTime(row.occurred_at) },
    ],
    rows: data.audit,
    empty: el("span", { class: "muted", text: "No audit rows for this customer." }),
  });

  container.append(
    backLink("#/customers", "All customers"),
    header,
    el("div", { class: "grid grid-2", style: "margin-top:14px" }, walletCard, stateCard),
    section("Payments", paymentsTable, "#/payments"),
    section("Wallet ledger", ledgerTable),
    section("Refund requests", refundsTable, "#/refunds"),
    section("Audit trail", auditTable),
  );
}

function section(title, body, link) {
  return el(
    "div",
    { style: "margin-top:14px" },
    card({
      title,
      tight: true,
      actions: link ? el("a", { class: "btn btn-sm", href: link }, "Open") : null,
      body,
    }),
  );
}

function miniStat(label, value) {
  return el(
    "div",
    {},
    el("div", { class: "kpi-label", text: label }),
    el("div", { class: "kpi-value", style: "font-size:18px", text: value }),
  );
}

function entryTone(entry) {
  if (entry === "top_up" || entry === "refund" || entry === "commission") return "ok";
  if (entry === "capture") return "danger";
  if (entry === "hold") return "warn";
  if (entry === "release") return "info";
  return "mute";
}

export function openTopUp(wallet, ctx) {
  const amount = input({ placeholder: "250.00" });
  amount.inputMode = "decimal";
  return modal({
    title: "Top up wallet",
    description: `Wallet ${wallet.wallet_id || wallet.id} · the entry is written to the ledger straight away.`,
    body: el(
      "div",
      { class: "stack", style: "gap:10px" },
      field({ label: "Amount in EGP", hint: "Positive, at most two decimals.", control: amount }),
      el("p", { class: "tiny muted", text: "This calls POST /wallets/{id}/top-ups, the same route the customer app uses." }),
    ),
    confirmLabel: "Top up",
    onConfirm: async () => {
      const value = Number(amount.value.replace(",", "."));
      if (!Number.isFinite(value) || value <= 0) throw new Error("Enter a positive amount.");
      await api.topUp(wallet.wallet_id || wallet.id, value.toFixed(2));
      toast(`Topped up ${egp(value.toFixed(2))}`, "ok");
      ctx.refresh();
      return true;
    },
  });
}
