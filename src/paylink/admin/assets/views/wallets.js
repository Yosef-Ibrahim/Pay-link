// Wallets and funding: the ledger side of the system. Every balance here is a
// sum of ledger entries, so the detail page shows the entries themselves.

import { api } from "../api.js";
import {
  backLink,
  card,
  copyable,
  dataTable,
  dateTime,
  defs,
  egp,
  el,
  emptyState,
  icon,
  input,
  loadingCard,
  modal,
  money,
  num,
  pager,
  pill,
  select,
  toast,
} from "../ui.js";
import { openTopUp } from "./customers.js";

const PAGE = 25;

export async function renderList(container, _params, ctx) {
  const filters = { q: "", owner_type: "", offset: 0 };
  const body = el("div");
  container.append(
    card({ title: "All wallets", subtitle: "Balances are computed from ledger_entries", tight: true, body }),
  );

  const search = input({ placeholder: "Owner name or wallet id" });
  search.style.width = "240px";
  const owner = select({
    options: [
      { value: "customer", label: "Customer wallets" },
      { value: "agent", label: "Agent wallets" },
    ],
    placeholder: "All owners",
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
  owner.addEventListener("change", () => {
    filters.owner_type = owner.value;
    filters.offset = 0;
    load();
  });
  const filterBar = el("div", { class: "filters" }, el("div", { class: "search" }, icon("search"), search), owner);

  async function load() {
    body.replaceChildren(filterBar, loadingCard(5));
    const page = await api.wallets({ ...filters, limit: PAGE });
    body.replaceChildren(
      filterBar,
      dataTable({
        columns: [
          {
            label: "Owner",
            render: (row) =>
              el(
                "div",
                {},
                el("div", { text: row.owner_name || (row.owner_type === "agent" ? "Agent" : "Unnamed customer") }),
                el("div", { class: "sub mono", text: row.id }),
              ),
          },
          { label: "Type", render: (row) => pill(row.owner_type, row.owner_type === "agent" ? "brand" : "mute") },
          { label: "Status", render: (row) => (row.owner_status ? pill(row.owner_status) : "—") },
          { label: "Available", align: "right", render: (row) => egp(row.available) },
          { label: "Held", align: "right", render: (row) => money(row.held) },
          { label: "Total", align: "right", render: (row) => money(row.total) },
          { label: "Entries", align: "right", render: (row) => num(row.entries) },
          { label: "Last movement", align: "right", render: (row) => (row.last_entry_at ? dateTime(row.last_entry_at) : "—") },
        ],
        rows: page.items,
        onRowClick: (row) => ctx.navigate(`#/wallets/${row.id}`),
        empty: emptyState({
          title: "No wallets",
          message: "A wallet is opened automatically when an account is created.",
          iconName: "wallet",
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
  container.append(loadingCard(5));
  const data = await api.wallet(params.id);
  container.replaceChildren();
  const wallet = data.wallet;

  ctx.setTitle(
    wallet.owner_name || (wallet.owner_type === "agent" ? "Agent wallet" : "Customer wallet"),
    `${wallet.owner_type} wallet · ${num(wallet.entries)} ledger entries`,
  );

  const topUp = el("button", { class: "btn btn-primary", type: "button" }, icon("plus", 14), "Top up");
  topUp.addEventListener("click", () => openTopUp(wallet, ctx));

  const header = el(
    "section",
    { class: "card" },
    el(
      "div",
      { class: "detail-head" },
      el(
        "div",
        { class: "detail-title" },
        el("div", { class: "row-wrap" }, el("h2", { text: wallet.owner_name || "Wallet" }), pill(wallet.owner_type, "brand"), wallet.owner_status ? pill(wallet.owner_status) : null),
        el("div", { class: "ref", text: `wallet ${wallet.id}` }),
      ),
      el(
        "div",
        { class: "detail-actions" },
        topUp,
        wallet.owner_type === "customer" ? el("a", { class: "btn", href: `#/customers/${wallet.owner_id}` }, "Customer") : null,
      ),
    ),
    el(
      "div",
      { class: "card-body", style: "border-top:1px solid var(--line)" },
      defs([
        ["Available", egp(wallet.available)],
        ["Held", egp(wallet.held)],
        ["Total", egp(wallet.total)],
        ["Currency", wallet.currency],
        ["Owner id", copyable(wallet.owner_id)],
        ["Last movement", wallet.last_entry_at ? dateTime(wallet.last_entry_at) : "—"],
      ]),
    ),
  );

  const ledgerTable = dataTable({
    columns: [
      { label: "Entry", render: (row) => pill(row.entry_type, entryTone(row.entry_type)) },
      { label: "Amount", align: "right", render: (row) => egp(row.amount) },
      {
        label: "Payment",
        render: (row) =>
          row.payment_reference
            ? el("a", { class: "ref", href: `#/payments/${encodeURIComponent(row.payment_reference)}` }, row.payment_reference)
            : el("span", { class: "muted", text: "—" }),
      },
      { label: "When", align: "right", render: (row) => dateTime(row.created_at) },
    ],
    rows: data.ledger,
    empty: el("span", { class: "muted", text: "No ledger entries yet." }),
  });

  const paymentsTable = dataTable({
    columns: [
      { label: "Reference", render: (row) => el("a", { class: "ref", href: `#/payments/${encodeURIComponent(row.reference)}` }, row.reference) },
      { label: "State", render: (row) => pill(row.state) },
      { label: "Biller", render: (row) => row.biller_key },
      { label: "Amount", align: "right", render: (row) => egp(row.amount) },
      { label: "Fee", align: "right", render: (row) => money(row.fee) },
      { label: "Created", align: "right", render: (row) => dateTime(row.created_at) },
    ],
    rows: data.payments,
    empty: el("span", { class: "muted", text: "This wallet owner has no payments." }),
  });

  container.append(
    backLink("#/wallets", "All wallets"),
    header,
    el("div", { style: "margin-top:14px" }, card({ title: "Ledger", subtitle: "Newest entry first", tight: true, body: ledgerTable })),
    el("div", { style: "margin-top:14px" }, card({ title: "Payments by this owner", tight: true, body: paymentsTable })),
  );
}

function entryTone(entry) {
  if (entry === "top_up" || entry === "refund" || entry === "commission") return "ok";
  if (entry === "capture") return "danger";
  if (entry === "hold") return "warn";
  if (entry === "release") return "info";
  return "mute";
}
