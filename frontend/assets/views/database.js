// Read-only database browser: pick a known table, read its rows.

import { api } from "../api.js";
import * as ui from "../ui.js";

export const meta = { title: "Database", subtitle: "Read-only view of the application tables" };

const PAGE_SIZE = 50;

export async function render(root, ctx) {
  const selected = ctx.params.get("table") || "";
  const offset = Math.max(0, Number(ctx.params.get("offset") || 0) || 0);

  root.innerHTML = ui.toHtml(ui.html`
    <div class="grid-db">
      <section class="card">
        <div class="card-head">
          <div>
            <h2>Tables</h2>
            <p>Only tables this application declares.</p>
          </div>
        </div>
        <div class="card-body" id="tables">${ui.skeletonTable(8, 1)}</div>
      </section>
      <section class="card">
        <div class="card-head">
          <div>
            <h2 id="table-title">${selected || "Pick a table"}</h2>
            <p id="table-sub">Read-only. Writes happen through the API, never here.</p>
          </div>
          <span class="pill muted" id="row-count"></span>
        </div>
        <div class="card-body flush" id="rows">
          ${ui.emptyBlock({
            title: "No table selected",
            body: "Choose a table on the left to see its columns and rows.",
            icon: "search",
          })}
        </div>
      </section>
    </div>`);

  try {
    const tables = await api.databaseTables();
    if (!ctx.isCurrent()) return;

    const holder = root.querySelector("#tables");
    holder.innerHTML = ui.toHtml(ui.html`<div class="table-list">
      ${tables.map(
        (table) => ui.html`<button class="table-item ${
          table.name === selected ? "active" : ""
        }" type="button" data-table="${table.name}">
          <span>${table.name}</span>
          <span class="muted small">${table.columns.length} columns</span>
        </button>`,
      )}
    </div>`);
    holder.querySelectorAll("[data-table]").forEach((button) => {
      button.addEventListener("click", () => {
        ctx.navigate(`#/database?table=${button.dataset.table}`, { replace: true });
      });
    });

    if (selected) await loadRows(root, ctx, selected, offset);
  } catch (error) {
    if (!ctx.isCurrent()) return;
    root.querySelector("#tables").innerHTML = ui.toHtml(
      ui.errorBlock({ title: "Tables could not load", body: error.message }),
    );
    root.querySelector('[data-action="retry"]')?.addEventListener("click", () => ctx.refresh());
  }
}

async function loadRows(root, ctx, table, offset) {
  const holder = root.querySelector("#rows");
  holder.innerHTML = ui.toHtml(ui.skeletonTable(8, 4));
  try {
    const page = await api.databaseTable(
      table,
      `limit=${PAGE_SIZE}&offset=${offset}`,
    );
    if (!ctx.isCurrent()) return;

    root.querySelector("#table-title").textContent = page.table;
    root.querySelector("#table-sub").textContent = `${page.columns.length} columns · read-only`;
    root.querySelector("#row-count").textContent = `${ui.integer(page.total)} rows`;

    if (!page.rows.length) {
      holder.innerHTML = ui.toHtml(
        ui.emptyBlock({
          title: "This table is empty",
          body: "Nothing has been written to it yet.",
        }),
      );
      return;
    }

    const columns = page.columns.map((column) => ({
      label: column.name,
      cell: (row) => {
        const value = row[page.columns.indexOf(column)];
        if (value === null || value === undefined) {
          return ui.html`<span class="muted">NULL</span>`;
        }
        if (typeof value === "boolean") return value ? "true" : "false";
        const text = String(value);
        const short = text.length > 24 ? `${text.slice(0, 24)}…` : text;
        return ui.html`<span class="mono cell-nowrap" title="${text}">${short}</span>`;
      },
    }));

    const from = page.offset + 1;
    const to = page.offset + page.rows.length;
    holder.innerHTML = ui.toHtml(ui.html`
      ${ui.dataTable({ columns, rows: page.rows })}
      <div class="table-foot">
        <span>Showing ${ui.integer(from)}–${ui.integer(to)} of ${ui.integer(page.total)} rows</span>
        <span class="pager">
          <button class="btn btn-ghost btn-sm" type="button" data-page="-1" ${
            page.offset === 0 ? "disabled" : ""
          }>Previous</button>
          <button class="btn btn-ghost btn-sm" type="button" data-page="1" ${
            to >= page.total ? "disabled" : ""
          }>Next</button>
        </span>
      </div>`);

    holder.querySelectorAll("[data-page]").forEach((button) => {
      button.addEventListener("click", () => {
        const next = Math.max(0, page.offset + Number(button.dataset.page) * PAGE_SIZE);
        ctx.navigate(`#/database?table=${table}&offset=${next}`, { replace: true });
      });
    });
  } catch (error) {
    if (!ctx.isCurrent()) return;
    holder.innerHTML = ui.toHtml(
      ui.errorBlock({ title: "Rows could not load", body: error.message }),
    );
    holder.querySelector('[data-action="retry"]')?.addEventListener("click", () => {
      loadRows(root, ctx, table, offset);
    });
  }
}
