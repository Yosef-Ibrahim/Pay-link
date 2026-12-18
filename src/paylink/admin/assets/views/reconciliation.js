// Reconciliation: settlement runs against the billers, and the Unknown payments
// that wait for a settlement file to resolve them.

import { api } from "../api.js";
import {
  card,
  dataTable,
  dateTime,
  el,
  emptyState,
  field,
  icon,
  input,
  loadingCard,
  modal,
  num,
  pill,
  select,
  toast,
} from "../ui.js";

export async function render(container, _params, ctx) {
  container.append(loadingCard(5));
  const [data, billers] = await Promise.all([api.reconciliation(), api.billers()]);
  container.replaceChildren();

  const startButton = el("button", { class: "btn btn-primary", type: "button" }, icon("plus", 14), "Start a settlement run");
  startButton.addEventListener("click", () => startRunDialog(billers, ctx));

  const openWatches = data.watches.filter((watch) => !watch.resolved_at);

  const runsTable = dataTable({
    columns: [
      { label: "Run", render: (row) => el("span", { class: "ref", text: row.id.slice(0, 8) }) },
      { label: "Biller", render: (row) => row.biller_key },
      { label: "Status", render: (row) => pill(row.status.replace(/_/g, " ")) },
      { label: "Differences", align: "right", render: (row) => num(row.differences) },
      {
        label: "What differed",
        render: (row) =>
          row.samples.length
            ? el(
                "div",
                { class: "stack", style: "gap:2px" },
                ...row.samples.map((sample) => el("span", { class: "tiny muted", text: sample })),
                row.differences > row.samples.length
                  ? el("span", { class: "tiny muted", text: `+ ${row.differences - row.samples.length} more` })
                  : null,
              )
            : el("span", { class: "muted", text: "—" }),
      },
      { label: "Run at", align: "right", render: (row) => dateTime(row.run_date) },
    ],
    rows: data.runs,
    empty: emptyState({
      title: "No settlement runs yet",
      message: "A run compares a biller settlement CSV with the payments PayLink stored.",
      iconName: "scale",
    }),
  });

  const watchesTable = dataTable({
    columns: [
      { label: "Reference", render: (row) => el("a", { class: "ref", href: `#/payments/${encodeURIComponent(row.reference)}` }, row.reference) },
      { label: "Status", render: (row) => pill(row.status) },
      { label: "Opened", align: "right", render: (row) => dateTime(row.created_at) },
      { label: "Resolved", align: "right", render: (row) => (row.resolved_at ? dateTime(row.resolved_at) : "—") },
    ],
    rows: data.watches,
    empty: el("span", { class: "muted", text: "No Unknown payment is waiting on a settlement file." }),
  });

  container.append(
    el(
      "div",
      { class: "spread", style: "margin-bottom:14px" },
      el(
        "p",
        { class: "small muted" },
        `${num(data.runs.length)} runs · ${num(openWatches.length)} unknown payments open`,
      ),
      startButton,
    ),
    card({ title: "Settlement runs", subtitle: "Newest first", tight: true, body: runsTable }),
    el(
      "div",
      { style: "margin-top:14px" },
      card({
        title: "Unknown payments waiting on settlement",
        subtitle: "A run resolves these when the file is conclusive",
        tight: true,
        body: watchesTable,
      }),
    ),
  );
}

function startRunDialog(billers, ctx) {
  const biller = select({
    options: billers.map((item) => ({ value: item.adapter_key, label: `${item.name} (${item.adapter_key})` })),
  });
  const file = el("textarea", {
    placeholder: "reference,status\nPL-ABC123DEF456,paid\n",
  });
  const preview = el("div", { class: "tiny muted" });
  const openPayments = el("div", { class: "tiny muted" });

  async function loadPending() {
    try {
      const page = await api.payments({ state: "completed", limit: 8 });
      if (!page.items.length) {
        openPayments.textContent = "No completed payments yet.";
        return;
      }
      openPayments.replaceChildren(
        el("div", { text: "Recent completed payments you can put in the file:" }),
        el(
          "div",
          { class: "row-wrap", style: "margin-top:4px" },
          ...page.items.map((item) =>
            el(
              "button",
              {
                class: "chip",
                type: "button",
                onclick: () => {
                  const line = `${item.reference},paid`;
                  file.value = file.value.trim() ? `${file.value.trim()}\n${line}` : `reference,status\n${line}`;
                  preview.textContent = `${file.value.split("\n").length - 1} data rows`;
                },
              },
              item.reference,
            ),
          ),
        ),
      );
    } catch {
      openPayments.textContent = "";
    }
  }
  file.addEventListener("input", () => {
    preview.textContent = file.value.trim() ? `${Math.max(0, file.value.trim().split("\n").length - 1)} data rows` : "";
  });
  loadPending();

  return modal({
    title: "Start a settlement run",
    description: "POST /admin/reconciliation/runs. A run writes a settlement_runs row, its differences and resolves matching Unknown payments.",
    body: el(
      "div",
      { class: "stack", style: "gap:10px" },
      field({ label: "Biller", control: biller }),
      field({ label: "Settlement file (CSV)", hint: "Columns: reference,status. Status words come from config/reconciliation.yaml.", control: file }),
      preview,
      openPayments,
    ),
    confirmLabel: "Run reconciliation",
    onConfirm: async () => {
      if (!file.value.trim()) throw new Error("Paste the settlement file first.");
      const run = await api.startRun(biller.value, file.value);
      toast(`Run finished: ${run.status.replace(/_/g, " ")}${run.differences.length ? ` (${run.differences.length} differences)` : ""}`, "ok");
      ctx.refresh();
      return true;
    },
  });
}
