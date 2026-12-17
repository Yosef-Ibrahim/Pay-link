// Bulk import: one CSV of companies at the end of the day.
//
// Three steps on one page: choose the file, read the preview (what will be
// created and which rows need fixing), then import and read the summary.

import { api } from "../api.js";
import * as ui from "../ui.js";

export const meta = {
  title: "Bulk import",
  subtitle: "Add a whole list of companies from one CSV file",
};

const TEMPLATE = [
  "name,adapter_key,adapter_kind,service_name,minimum_amount,maximum_amount,required_inputs",
  "Cairo Gas,cairogas,electroco,Gas bill,10.00,5000.00,meter_number;contract_number",
  "Nile Water,nilewater,electroco,Water bill,5.00,2000.00,meter_number",
].join("\n");

const PREVIEW_STATUS = {
  create: { label: "Will be created", tone: "ok" },
  skip: { label: "Already there", tone: "muted" },
  invalid: { label: "Needs fixing", tone: "danger" },
  created: { label: "Created", tone: "ok" },
  skipped: { label: "Skipped", tone: "muted" },
  failed: { label: "Failed", tone: "danger" },
};

export async function render(root, ctx) {
  const state = { csv: "", fileName: "", preview: null, result: null, kinds: [] };

  root.innerHTML = ui.toHtml(shell());
  const fileInput = root.querySelector("#csv-file");
  const fileName = root.querySelector("#file-name");
  const kindSelect = root.querySelector("#adapter-kind");
  const parseButton = root.querySelector("#parse");
  const errorBox = root.querySelector("#import-error");
  const previewCard = root.querySelector("#preview-card");
  const previewHolder = root.querySelector("#preview");
  const resultCard = root.querySelector("#result-card");
  const resultHolder = root.querySelector("#result");

  try {
    const catalog = await api.adapterCatalog();
    state.kinds = catalog.kinds;
    const preferred = ["electroco", "aquaco", "topupnet"];
    const ordered = [
      ...preferred.filter((kind) => state.kinds.includes(kind)),
      ...state.kinds.filter((kind) => !preferred.includes(kind)),
    ];
    kindSelect.innerHTML = ordered
      .map((kind) => `<option value="${ui.esc(kind)}">${ui.esc(kind)}</option>`)
      .join("");
    root.querySelector("#adapter-hint").textContent = state.kinds.length
      ? `Protocols on this server: ${state.kinds.join(", ")}. A new company needs one of them, and its endpoint in <KEY>_BASE_URL.`
      : "No protocol adapter is registered on this server.";
  } catch {
    state.kinds = [];
  }

  const showError = (message) => {
    errorBox.textContent = message;
    errorBox.hidden = false;
  };
  const clearError = () => {
    errorBox.hidden = true;
  };

  fileInput.addEventListener("change", async () => {
    const file = fileInput.files && fileInput.files[0];
    if (!file) return;
    try {
      state.csv = await file.text();
      state.fileName = file.name;
      fileName.textContent = `${file.name} · ${ui.integer(file.size)} bytes`;
      state.preview = null;
      state.result = null;
      previewCard.hidden = true;
      resultCard.hidden = true;
      parseButton.disabled = false;
      clearError();
    } catch (error) {
      showError(`That file could not be read: ${error.message}`);
    }
  });

  parseButton.addEventListener("click", async () => {
    if (!state.csv) {
      showError("Choose a CSV file first.");
      return;
    }
    clearError();
    parseButton.disabled = true;
    parseButton.textContent = "Reading the file…";
    try {
      state.preview = await api.previewImport({
        csv_text: state.csv,
        adapter_kind: kindSelect.value || null,
      });
      state.result = null;
      resultCard.hidden = true;
      previewCard.hidden = false;
      renderPreview();
      previewCard.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (error) {
      showError(error.message);
      previewCard.hidden = true;
    } finally {
      parseButton.disabled = false;
      parseButton.textContent = "Parse and preview";
    }
  });

  function renderPreview() {
    const preview = state.preview;
    previewHolder.innerHTML = ui.toHtml(previewBody(preview));
    const confirm = previewHolder.querySelector("#confirm");
    if (confirm) {
      confirm.addEventListener("click", async () => {
        confirm.disabled = true;
        confirm.textContent = "Importing…";
        try {
          state.result = await api.runImport({
            csv_text: state.csv,
            adapter_kind: kindSelect.value || null,
          });
          previewCard.hidden = true;
          resultCard.hidden = false;
          resultHolder.innerHTML = ui.toHtml(resultBody(state.result));
          bindResult();
          resultCard.scrollIntoView({ behavior: "smooth", block: "start" });
        } catch (error) {
          confirm.disabled = false;
          confirm.textContent = `Import ${ui.integer(preview.will_create)} companies`;
          showError(error.message);
        }
      });
    }
  }

  function bindResult() {
    resultHolder.querySelectorAll("[data-go]").forEach((button) => {
      button.addEventListener("click", () => ctx.navigate(button.dataset.go));
    });
  }

  root.querySelector("#template").addEventListener("click", () => {
    ui.saveBlob(
      new Blob([`\ufeff${TEMPLATE}\n`], { type: "text/csv;charset=utf-8" }),
      "paylink-companies-template.csv",
    );
  });

  root.querySelector("#export").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const { blob, filename } = await api.exportBillers();
      ui.saveBlob(blob, filename || "paylink-billers.csv");
      ui.toast("Companies exported", "ok");
    } catch (error) {
      ui.toast(error.message, "bad");
    } finally {
      button.disabled = false;
    }
  });
}

function shell() {
  return ui.html`
    <section class="card">
      <div class="card-head">
        <div>
          <h2>1 · Choose the file</h2>
          <p>A CSV with one company per row. The header row names the columns.</p>
        </div>
        <div class="row" style="gap:8px">
          <button class="btn btn-ghost btn-sm" type="button" id="template">Download template</button>
          <button class="btn btn-ghost btn-sm" type="button" id="export">Export current companies</button>
        </div>
      </div>
      <div class="card-body">
        <div class="row" style="gap:12px">
          <label class="btn btn-ghost" for="csv-file">Choose CSV file</label>
          <input id="csv-file" type="file" accept=".csv,text/csv" hidden>
          <span class="mono small muted" id="file-name">No file chosen</span>
        </div>
        <div class="filters" style="grid-template-columns:minmax(0,1fr) auto;margin-top:14px">
          <label class="field">
            <span class="field-label">Protocol adapter for rows that do not name one</span>
            <select class="select" id="adapter-kind"></select>
          </label>
          <button class="btn" type="button" id="parse" disabled>Parse and preview</button>
        </div>
        <p class="field-hint" id="adapter-hint" style="margin-top:8px"></p>
        <p class="field-hint">
          Columns: <code>name</code> and <code>adapter_key</code> are required. Optional:
          <code>adapter_kind</code>, <code>active</code>, <code>service_name</code>,
          <code>minimum_amount</code>, <code>maximum_amount</code>, <code>required_inputs</code>
          (separated by <code>;</code>).
        </p>
        <p class="form-error" id="import-error" role="alert" hidden style="margin-top:10px"></p>
      </div>
    </section>

    <section class="card" id="preview-card" hidden>
      <div class="card-head">
        <div>
          <h2>2 · Preview</h2>
          <p>Nothing is saved yet. Check the rows marked “needs fixing”, then confirm.</p>
        </div>
      </div>
      <div class="card-body flush" id="preview"></div>
    </section>

    <section class="card" id="result-card" hidden>
      <div class="card-head">
        <div>
          <h2>3 · Result</h2>
          <p>What the import wrote to the catalog.</p>
        </div>
      </div>
      <div class="card-body flush" id="result"></div>
    </section>`;
}

function summaryPills(entries) {
  return ui.html`<div class="row" style="gap:8px;padding:0 16px 12px">
    ${entries
      .filter((entry) => entry.value > 0 || entry.always)
      .map(
        (entry) =>
          ui.html`<span class="pill ${entry.tone}"><span class="dot"></span>${ui.integer(
            entry.value,
          )} ${entry.label}</span>`,
      )}
  </div>`;
}

function rowsTable(rows) {
  return ui.dataTable({
    columns: [
      { label: "Line", align: "right", cellClass: () => "cell-nowrap", cell: (row) => ui.integer(row.line) },
      {
        label: "Company",
        cell: (row) =>
          ui.html`${row.name || ui.html`<span class="muted">no name</span>`}<span class="cell-sub mono">${
            row.adapter_key || "—"
          }</span>`,
      },
      {
        label: "Service",
        cell: (row) =>
          row.service_name
            ? ui.html`${row.service_name}<span class="cell-sub">${ui.money(
                row.minimum_amount,
              )} – ${ui.money(row.maximum_amount)} EGP</span>`
            : ui.html`<span class="muted">—</span>`,
      },
      {
        label: "Status",
        cell: (row) => {
          const meta = PREVIEW_STATUS[row.status] || { label: row.status, tone: "muted" };
          return ui.html`<span class="pill ${meta.tone}"><span class="dot"></span>${meta.label}</span>`;
        },
      },
      {
        label: "What to do",
        cell: (row) =>
          row.reason ? ui.html`<span class="small">${row.reason}</span>` : ui.html`<span class="muted">—</span>`,
      },
    ],
    rows,
  });
}

function ignoredNote(preview) {
  return preview.ignored_columns.length
    ? ui.html`<p class="field-hint" style="padding:10px 16px 0">
        Columns not used: <span class="mono">${preview.ignored_columns.join(", ")}</span>
      </p>`
    : ui.raw("");
}

function previewBody(preview) {
  return ui.html`
    ${summaryPills([
      { label: "will be created", value: preview.will_create, tone: "ok", always: true },
      { label: "already there", value: preview.will_skip, tone: "muted" },
      { label: "need fixing", value: preview.invalid, tone: "danger" },
    ])}
    ${rowsTable(preview.rows)}
    ${ignoredNote(preview)}
    <div class="table-foot">
      <span>${ui.integer(preview.total)} rows read from the file</span>
      <button class="btn btn-sm" type="button" id="confirm" ${
        preview.will_create ? "" : "disabled"
      }>Import ${ui.integer(preview.will_create)} companies</button>
    </div>`;
}

function resultBody(result) {
  return ui.html`
    ${summaryPills([
      { label: "created", value: result.created, tone: "ok", always: true },
      { label: "skipped", value: result.skipped, tone: "muted" },
      { label: "failed", value: result.failed, tone: "danger" },
    ])}
    ${rowsTable(result.rows)}
    ${ignoredNote(result)}
    <div class="table-foot">
      <span>The catalog now holds the rows marked “created”.</span>
      <button class="btn btn-ghost btn-sm" type="button" data-go="#/catalog">
        Go to Billers &amp; services
      </button>
    </div>`;
}
