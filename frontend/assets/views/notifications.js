// Notifications: the log the workers write, plus the message templates.

import { api } from "../api.js";
import * as ui from "../ui.js";

export const meta = { title: "Notifications", subtitle: "What was sent, and the templates behind it" };

export async function render(root, ctx) {
  root.innerHTML = ui.toHtml(ui.html`
    <section class="card">
      <div class="card-head">
        <div>
          <h2>Notification log</h2>
          <p>One row per message the event workers rendered for a payment.</p>
        </div>
        <span class="pill muted" id="log-count">…</span>
      </div>
      <div class="card-body flush" id="log">${ui.skeletonTable(6, 5)}</div>
    </section>

    <div class="grid-two">
      <section class="card">
        <div class="card-head">
          <div>
            <h2>Templates</h2>
            <p>Stored in <code>config/notifications.yaml</code> and read by the worker.</p>
          </div>
        </div>
        <div class="card-body">
          <div class="stack" id="templates">${ui.skeletonTable(3, 2)}</div>
        </div>
      </section>

      <section class="card">
        <div class="card-head">
          <div>
            <h2>Add a template</h2>
            <p>The worker looks a template up by the payment state.</p>
          </div>
        </div>
        <div class="card-body">
          <form id="template-form" class="stack" autocomplete="off">
            <div class="form-grid">
              <label class="field">
                <span class="field-label">Template key</span>
                <input class="input mono" id="template-key" placeholder="refunded" pattern="[a-z0-9_]+" maxlength="64" required>
              </label>
              <label class="field">
                <span class="field-label">Channels</span>
                <input class="input" id="channels" disabled>
              </label>
              <label class="field full">
                <span class="field-label">Message</span>
                <input class="input" id="template-body" placeholder="Payment {reference} was refunded." maxlength="500" required>
              </label>
            </div>
            <p class="form-error" id="template-error" hidden></p>
            <div class="row">
              <button class="btn" type="submit" id="template-submit">Save template</button>
              <span class="field-hint">Placeholders: {reference}, {amount}, {fee}, {reason}</span>
            </div>
          </form>
        </div>
      </section>
    </div>`);

  root.querySelector("#template-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const key = root.querySelector("#template-key").value.trim();
    const body = root.querySelector("#template-body").value.trim();
    const error = root.querySelector("#template-error");
    const submit = root.querySelector("#template-submit");
    error.hidden = true;
    submit.disabled = true;
    try {
      await api.saveTemplate({ key, body });
      ui.toast(`Template ${key} saved`, "ok");
      ctx.refresh();
    } catch (failure) {
      error.textContent = failure.message;
      error.hidden = false;
      submit.disabled = false;
    }
  });

  try {
    const page = await api.notifications("limit=50");
    if (!ctx.isCurrent()) return;

    root.querySelector("#log-count").textContent = `${page.total} rows`;
    root.querySelector("#channels").value = page.channels.join(", ");

    const logHolder = root.querySelector("#log");
    if (!page.items.length) {
      logHolder.innerHTML = ui.toHtml(
        ui.emptyBlock({
          title: "Nothing has been sent yet",
          body: "A completed, failed or unknown payment makes the worker write one row per channel.",
        }),
      );
    } else {
      logHolder.innerHTML = ui.toHtml(ui.html`${ui.dataTable({
        columns: [
          {
            label: "Payment",
            cellClass: () => "mono",
            cell: (row) => row.payment_reference || ui.shortId(row.payment_id, 12),
          },
          { label: "Channel", cell: (row) => ui.html`<span class="tag">${row.channel}</span>` },
          {
            label: "Status",
            cell: (row) => {
              const tone =
                row.status === "delivered" ? "ok" : row.status === "undelivered" ? "danger" : "warn";
              return ui.html`<span class="pill ${tone}"><span class="dot"></span>${row.status}</span>`;
            },
          },
          { label: "Retries", align: "right", cell: (row) => ui.integer(row.retry_count) },
          {
            label: "Body",
            cell: (row) =>
              ui.html`<span class="clip" title="${row.body || ""}">${row.body || "—"}</span>`,
          },
          {
            label: "",
            align: "right",
            cell: (row) =>
              ui.html`<button class="btn btn-ghost btn-sm" type="button" data-delete-notification="${row.id}">Delete</button>`,
          },
        ],
        rows: page.items,
      })}`);
      logHolder.querySelectorAll("[data-delete-notification]").forEach((button) => {
        ui.twoStep(button, {
          confirmLabel: "Confirm delete",
          onConfirm: async () => {
            await api.deleteNotification(button.dataset.deleteNotification);
            ui.toast("Notification row deleted", "ok");
            ctx.refresh();
          },
        });
      });
    }

    const templateHolder = root.querySelector("#templates");
    const entries = Object.entries(page.templates);
    templateHolder.innerHTML = ui.toHtml(
      entries.length
        ? ui.html`${entries.map(
            ([key, body]) => ui.html`<div class="rule-card">
              <div class="rule-head">
                <span class="rule-name mono">${key}</span>
                <button class="btn-link" type="button" data-delete-template="${key}">Delete</button>
              </div>
              <div class="rule-body">${body}</div>
            </div>`,
          )}
          <p class="field-hint">A payment whose state has no template gets no message.</p>`
        : ui.emptyBlock({
            title: "No templates",
            body: "Add one so the worker has something to render.",
          }),
    );
    templateHolder.querySelectorAll("[data-delete-template]").forEach((button) => {
      ui.twoStep(button, {
        confirmLabel: "Confirm",
        onConfirm: async () => {
          await api.deleteTemplate(button.dataset.deleteTemplate);
          ui.toast("Template deleted", "ok");
          ctx.refresh();
        },
      });
    });
  } catch (error) {
    if (!ctx.isCurrent()) return;
    root.querySelector("#log").innerHTML = ui.toHtml(
      ui.errorBlock({ title: "Notifications could not load", body: error.message }),
    );
    root.querySelector("#templates").innerHTML = "";
    root.querySelector('[data-action="retry"]')?.addEventListener("click", () => ctx.refresh());
  }
}
