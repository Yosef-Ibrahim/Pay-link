// The read-only database explorer: what is stored, where, and which rows an
// action just wrote. Nothing here can change a row.

import { api } from "../api.js";
import {
  backLink,
  card,
  dataTable,
  dateTime,
  egp,
  el,
  emptyState,
  field,
  icon,
  input,
  loadingCard,
  num,
  pager,
  pill,
  toast,
} from "../ui.js";

const PAGE = 25;

const ID_LINKS = {
  payment_id: (value) => ({ href: `#/database/payments?filter=id=${value}`, label: "payment" }),
  wallet_id: (value) => ({ href: `#/database/ledger_entries?filter=wallet_id=${value}`, label: "ledger" }),
  customer_id: (value) => ({ href: `#/database/customers?filter=id=${value}`, label: "customer" }),
  owner_id: (value) => ({ href: `#/database/customers?filter=id=${value}`, label: "owner" }),
  service_id: (value) => ({ href: `#/database/biller_services?filter=id=${value}`, label: "service" }),
  biller_id: (value) => ({ href: `#/database/billers?filter=id=${value}`, label: "biller" }),
  agent_id: (value) => ({ href: `#/database/agents?filter=id=${value}`, label: "agent" }),
  run_id: (value) => ({ href: `#/database/reconciliation_items?filter=run_id=${value}`, label: "items" }),
  settlement_run_id: (value) => ({ href: `#/database/settlement_runs?filter=id=${value}`, label: "run" }),
  event_id: (value) => ({ href: `#/database/event_outbox?filter=id=${value}`, label: "event" }),
  requested_by_customer_id: (value) => ({ href: `#/database/customers?filter=id=${value}`, label: "customer" }),
  requested_by_agent_id: (value) => ({ href: `#/database/agents?filter=id=${value}`, label: "agent" }),
};

const MODULE_ORDER = [
  "accounts & wallet",
  "payment processing",
  "biller catalog",
  "notifications",
  "reconciliation",
  "outbox / event bus",
  "audit",
  "auth",
  "other",
];

function moduleRank(module) {
  const index = MODULE_ORDER.indexOf(module);
  return index === -1 ? MODULE_ORDER.length : index;
}

function isUuid(value) {
  return typeof value === "string" && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value);
}

function cellFor(column, value) {
  if (value === null || value === undefined) return el("span", { class: "muted", text: "null" });
  const link = ID_LINKS[column] && isUuid(value) ? ID_LINKS[column](value) : null;
  if (link) {
    return el("a", { class: "mono", href: link.href, title: `${link.label}: ${value}` }, value.slice(0, 8), el("span", { class: "tiny muted", text: ` ${link.label}` }));
  }
  const text = String(value);
  if (text.length > 60) {
    return el("span", { class: "mono-cell", title: text, text });
  }
  if (column.endsWith("_at") || column === "run_date") return el("span", { class: "nowrap", text: dateTime(text) });
  if (column === "state" || column === "status" || column === "entry_type" || column === "result") return pill(text);
  return el("span", { text });
}

export async function renderTables(container, _params, ctx) {
  container.append(loadingCard(5));
  const [tables, recent] = await Promise.all([api.tables(), api.recentWrites({ limit: 8 })]);
  container.replaceChildren();

  const totalRows = tables.reduce((total, table) => total + table.rows, 0);
  const refresh = el("button", { class: "btn", type: "button" }, icon("refresh", 14), "Refresh counts");
  refresh.addEventListener("click", () => ctx.refresh());

  const groups = new Map();
  for (const table of tables) {
    if (!groups.has(table.module)) groups.set(table.module, []);
    groups.get(table.module).push(table);
  }

  const grid = el(
    "div",
    { class: "stack", style: "gap:18px" },
    ...[...groups.entries()]
      .sort((a, b) => moduleRank(a[0]) - moduleRank(b[0]))
      .map(([module, items]) =>
      el(
        "div",
        {},
        el(
          "div",
          { class: "row", style: "margin-bottom:8px" },
          el("h2", { text: module }),
          el("span", { class: "tiny muted", text: `${items.length} tables` }),
        ),
        el(
          "div",
          { class: "grid grid-4", style: "align-items:start" },
          ...items.map((table) =>
            el(
              "a",
              { class: "card", href: `#/database/${table.name}`, style: "text-decoration:none;color:inherit" },
              el(
                "div",
                { class: "card-body", style: "display:flex;flex-direction:column;gap:6px" },
                el("div", { class: "table-name", text: table.name }),
                el("div", { class: "tiny muted", text: `${table.columns} columns` }),
                el(
                  "div",
                  { class: "row", style: "align-items:flex-end;margin-top:6px" },
                  el("div", { class: "kpi-value", style: "font-size:18px", text: num(table.rows) }),
                  el("span", { class: "tiny muted", style: "margin-bottom:4px", text: "rows" }),
                ),
              ),
            ),
          ),
        ),
      ),
    ),
  );

  const recentTable = dataTable({
    columns: [
      { label: "Table", render: (row) => el("a", { class: "table-name", href: `#/database/${row.table}` }, row.table) },
      { label: "What was written", render: (row) => el("span", { text: row.label || "—" }) },
      { label: "Detail", render: (row) => el("span", { class: "small muted", text: row.detail || "—" }) },
      { label: "When", align: "right", render: (row) => dateTime(row.at) },
      {
        label: "",
        align: "right",
        render: (row) =>
          el("a", { class: "btn btn-sm", href: `#/database/${row.table}?filter=id=${encodeURIComponent(row.row_id || "")}` }, "Open row"),
      },
    ],
    rows: recent,
    empty: el("span", { class: "muted", text: "Nothing written yet." }),
  });

  container.append(
    el(
      "div",
      { class: "banner info", style: "margin-bottom:14px" },
      el("span", { class: "grow", text: "Read-only. The console lists the tables this schema actually has and pages their rows; it cannot edit or delete anything." }),
      refresh,
    ),
    el(
      "p",
      { class: "small muted", style: "margin-bottom:10px" },
      `${num(tables.length)} tables · ${num(totalRows)} rows in total. Row counts come straight from the database, so they update on refresh.`,
    ),
    grid,
    el(
      "div",
      { style: "margin-top:16px" },
      card({
        title: "Recent writes",
        subtitle: "The newest rows across every table that records a write time",
        actions: el("a", { class: "btn btn-sm", href: "#/recent" }, "All recent writes"),
        tight: true,
        body: recentTable,
      }),
    ),
  );
}

export async function renderRecent(container, params, ctx) {
  const tableFilter = params.query?.get("table") || "";
  container.append(loadingCard(5));
  const rows = await api.recentWrites({ limit: 80, table: tableFilter });
  container.replaceChildren();

  const table = dataTable({
    columns: [
      { label: "When", align: "right", render: (row) => dateTime(row.at) },
      { label: "Table", render: (row) => el("a", { class: "table-name", href: `#/database/${row.table}` }, row.table) },
      { label: "Row", render: (row) => el("span", { class: "mono", text: row.label || row.row_id || "—" }) },
      { label: "Detail", render: (row) => el("span", { class: "small muted", text: row.detail || "—" }) },
      {
        label: "",
        align: "right",
        render: (row) =>
          el(
            "div",
            { class: "row", style: "justify-content:flex-end;gap:6px" },
            el("a", { class: "btn btn-sm", href: `#/database/${row.table}?filter=id=${encodeURIComponent(row.row_id || "")}` }, "Row"),
            row.table === "payments"
              ? null
              : el("a", { class: "btn btn-sm", href: `#/database/${row.table}` }, "Table"),
          ),
      },
    ],
    rows,
    empty: emptyState({
      title: "Nothing written yet",
      message: "Create a customer, top up a wallet or pay a bill, then refresh: the rows appear here newest first.",
      iconName: "database",
    }),
  });

  const filters = el(
    "div",
    { class: "filters" },
    el("span", { class: "small muted", text: "Newest first across users, customers, wallets, ledger, payments, attempts, refunds, outbox, deliveries, audit and settlement runs." }),
    el("span", { class: "grow" }),
    tableFilter
      ? el("a", { class: "btn btn-sm", href: "#/recent" }, `Filtered: ${tableFilter} ✕`)
      : null,
    el("button", { class: "btn btn-sm", type: "button", onclick: () => ctx.refresh() }, icon("refresh", 13), "Refresh"),
  );

  container.append(card({ title: "Recent writes", subtitle: `${num(rows.length)} newest rows`, tight: true, body: el("div", {}, filters, table) }));
}

export async function renderTable(container, params, ctx) {
  const name = params.table;
  const filters = params.query?.getAll("filter") || [];
  const offset = Number(params.query?.get("offset") || 0);

  container.append(loadingCard(6));
  const data = await api.table(name, { limit: PAGE, offset, filter: filters });
  container.replaceChildren();

  ctx.setTitle(`Table · ${data.name}`, `${num(data.total)} rows · ${data.columns.length} columns · read-only`);

  const filterInput = input({ placeholder: "column=value, then Enter" });
  filterInput.style.width = "260px";
  filterInput.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || !filterInput.value.trim()) return;
    const next = new URLSearchParams();
    for (const item of filters) next.append("filter", item);
    next.append("filter", filterInput.value.trim());
    ctx.navigate(`#/database/${data.name}?${next.toString()}`);
  });

  const chips = el(
    "div",
    { class: "row-wrap" },
    ...filters.map((item) =>
      el(
        "button",
        {
          class: "chip",
          type: "button",
          title: "Remove this filter",
          onclick: () => {
            const next = new URLSearchParams();
            for (const other of filters.filter((value) => value !== item)) next.append("filter", other);
            const suffix = next.toString();
            ctx.navigate(`#/database/${data.name}${suffix ? `?${suffix}` : ""}`);
          },
        },
        `${item} ✕`,
      ),
    ),
  );

  const columns = data.columns.map((column) => ({
    label: column.name + (column.primary_key ? " ·PK" : ""),
    render: (row) => cellFor(column.name, row[column.name]),
    className: column.name,
    align: /numeric|integer|double|real|bigint/i.test(column.type) ? "right" : undefined,
  }));

  const table = dataTable({
    columns,
    rows: data.rows,
    empty: el("span", { class: "muted", text: "This table has no rows yet." }),
    footer: pager({
      total: data.total,
      limit: data.limit,
      offset: data.offset,
      onPage: (nextOffset) => {
        const next = new URLSearchParams();
        for (const item of filters) next.append("filter", item);
        next.set("offset", String(nextOffset));
        ctx.navigate(`#/database/${data.name}?${next.toString()}`);
      },
    }),
  });

  const schema = el(
    "div",
    { class: "row-wrap", style: "padding:12px 16px;border-bottom:1px solid var(--line)" },
    ...data.columns.map((column) =>
      el(
        "span",
        { class: "chip", title: `${column.type}${column.nullable ? " · nullable" : " · not null"}` },
        `${column.name}: ${column.type.split("(")[0].toLowerCase()}`,
      ),
    ),
  );

  container.append(
    backLink("#/database", "All tables"),
    el(
      "div",
      { class: "spread", style: "margin:12px 0" },
      chips,
      el("div", { class: "row", style: "gap:6px" }, filterInput, el("a", { class: "btn btn-sm", href: `#/recent?table=${data.name}` }, "Recent writes")),
    ),
    card({ title: data.name, subtitle: "Columns and rows exactly as stored", tight: true, body: el("div", {}, schema, table) }),
  );
}
