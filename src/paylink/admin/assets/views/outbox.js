// Outbox and workers: the transactional outbox is how the notifications,
// reconciliation and re-query workers learn that something happened.

import { api } from "../api.js";
import {
  card,
  dataTable,
  dateTime,
  el,
  emptyState,
  icon,
  loadingCard,
  modal,
  num,
  pill,
  select,
  toast,
} from "../ui.js";

export async function render(container, params, ctx) {
  container.append(loadingCard(5));
  const filter = params.query?.get("type") || "";
  const data = await api.outbox({ limit: 40, event_type: filter });
  container.replaceChildren();

  const pendingTotal = Object.values(data.stats.pending_by_consumer || {}).reduce((a, b) => a + b, 0);

  const consumerCards = el(
    "div",
    { class: "grid grid-3" },
    ...Object.entries(data.stats.pending_by_consumer || {}).map(([consumer, pending]) =>
      el(
        "div",
        { class: "card kpi" },
        el("div", { class: "kpi-label", text: consumer }),
        el("div", { class: "kpi-value", style: "font-size:20px" }, num(pending), el("small", { text: "pending" })),
        el("div", { class: "kpi-sub" }, el("span", {}, "delivered ", el("b", { text: num(data.stats.delivered_by_consumer[consumer] || 0) }))),
      ),
    ),
  );

  const typeFilter = select({
    options: [...new Set(data.events.map((event) => event.event_type))],
    placeholder: "Every event type",
    value: filter,
  });
  typeFilter.addEventListener("change", () => {
    ctx.navigate(typeFilter.value ? `#/outbox?type=${encodeURIComponent(typeFilter.value)}` : "#/outbox");
  });

  const table = dataTable({
    columns: [
      { label: "Id", render: (row) => el("span", { class: "ref", text: `#${row.id}` }) },
      { label: "Event", render: (row) => el("strong", { text: row.event_type }) },
      { label: "Occurred", render: (row) => dateTime(row.occurred_at) },
      {
        label: "Delivered to",
        render: (row) =>
          row.delivered_to.length
            ? el("div", { class: "row-wrap" }, ...row.delivered_to.map((consumer) => el("span", { class: "chip ok", text: consumer })))
            : el("span", { class: "muted", text: "nobody yet" }),
      },
      {
        label: "Pending for",
        render: (row) =>
          row.pending_for.length
            ? el("div", { class: "row-wrap" }, ...row.pending_for.map((consumer) => el("span", { class: "chip warn", text: consumer })))
            : pill("all consumed", "ok"),
      },
      {
        label: "",
        align: "right",
        render: (row) =>
          el(
            "button",
            {
              class: "btn btn-sm",
              type: "button",
              onclick: (event) => {
                event.stopPropagation();
                showPayload(row);
              },
            },
            "Payload",
          ),
      },
    ],
    rows: data.events,
    empty: emptyState({
      title: "The outbox is empty",
      message: "Events are written in the same transaction as the payment change, so a payment or a refund would create one here.",
      iconName: "inbox",
    }),
  });

  container.append(
    consumerCards,
    el(
      "div",
      { class: "spread", style: "margin:14px 0" },
      el(
        "p",
        { class: "small muted" },
        `${num(data.stats.events)} events · ${num(pendingTotal)} not yet consumed · last event ${data.stats.last_event_at ? dateTime(data.stats.last_event_at) : "—"}`,
      ),
      typeFilter,
    ),
    card({ title: "Latest events", subtitle: "Newest first", tight: true, body: table }),
  );
}

function showPayload(row) {
  let pretty = row.payload;
  try {
    pretty = JSON.stringify(JSON.parse(row.payload), null, 2);
  } catch {
    /* keep the raw text */
  }
  modal({
    title: `Event #${row.id} · ${row.event_type}`,
    description: dateTime(row.occurred_at),
    body: el("pre", { class: "code", text: pretty }),
    confirmLabel: "Close",
    cancelLabel: "Done",
    onConfirm: () => true,
  });
}
