// Billers and services: the catalog as a table, with add, edit, delete and import.
//
// A company is a row in the database and an entry in config/billers.yaml. The
// console writes both, so a company added here routes a payment exactly like
// one written in the configuration by hand.

import { api } from "../api.js";
import * as ui from "../ui.js";

export const meta = {
  title: "Billers & services",
  subtitle: "The catalog every payment is routed through",
};

export async function render(root, ctx) {
  let catalog = { kinds: [], configured: [] };
  try {
    catalog = await api.adapterCatalog();
  } catch {
    catalog = { kinds: [], configured: [] };
  }

  root.innerHTML = ui.toHtml(shell(catalog));
  const addForm = root.querySelector("#add-form");

  root.querySelector("#show-add").addEventListener("click", () => {
    addForm.hidden = !addForm.hidden;
    if (!addForm.hidden) root.querySelector("#new-name").focus();
  });
  root.querySelector("#go-import").addEventListener("click", () => ctx.navigate("#/import"));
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

  root.querySelector("#biller-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const name = root.querySelector("#new-name").value.trim();
    const adapterKey = root.querySelector("#new-key").value.trim();
    const adapterKind = root.querySelector("#new-adapter").value;
    const error = root.querySelector("#add-error");
    const submit = root.querySelector("#add-submit");
    error.hidden = true;
    submit.disabled = true;
    try {
      await api.createBiller({
        name,
        adapter_key: adapterKey,
        adapter_kind: adapterKind || null,
      });
      ui.toast(`Company ${name} added`, "ok");
      ctx.refresh();
    } catch (failure) {
      error.textContent = failure.message;
      error.hidden = false;
      submit.disabled = false;
    }
  });

  try {
    const billers = await api.billers();
    if (!ctx.isCurrent()) return;
    renderTable(root, ctx, billers, catalog);
  } catch (failure) {
    if (!ctx.isCurrent()) return;
    root.querySelector("#catalog").innerHTML = ui.toHtml(
      ui.errorBlock({ title: "The catalog could not load", body: failure.message }),
    );
    root.querySelector('[data-action="retry"]').addEventListener("click", () => ctx.refresh());
  }
}

function orderedKinds(kinds) {
  // The mock the project ships with first, so the common choice is the default.
  const preferred = ["electroco", "aquaco", "topupnet"];
  const known = preferred.filter((kind) => kinds.includes(kind));
  return [...known, ...kinds.filter((kind) => !preferred.includes(kind))];
}

function shell(catalog) {
  const options = orderedKinds(catalog.kinds)
    .map((kind) => `<option value="${ui.esc(kind)}">${ui.esc(kind)}</option>`)
    .join("");
  return ui.html`
    <section class="card">
      <div class="card-head">
        <div>
          <h2>Catalog</h2>
          <p>Every company the platform can call, with the services it sells.</p>
        </div>
        <div class="row" style="gap:8px">
          <button class="btn btn-ghost btn-sm" type="button" id="export">Export CSV</button>
          <button class="btn btn-ghost btn-sm" type="button" id="go-import">Import CSV</button>
          <button class="btn btn-sm" type="button" id="show-add">Add company</button>
        </div>
      </div>
      <div class="card-body" id="add-form" hidden>
        <form class="filters" id="biller-form" style="grid-template-columns:minmax(0,1.1fr) minmax(0,.9fr) minmax(0,.8fr) auto" autocomplete="off">
          <label class="field">
            <span class="field-label">Company name</span>
            <input class="input" id="new-name" placeholder="Cairo Gas" required maxlength="120">
          </label>
          <label class="field">
            <span class="field-label">Adapter key</span>
            <input class="input mono" id="new-key" placeholder="cairogas" required pattern="[a-z][a-z0-9_\-]*" maxlength="80">
          </label>
          <label class="field">
            <span class="field-label">Protocol adapter</span>
            <select class="select" id="new-adapter">${ui.raw(options)}</select>
          </label>
          <button class="btn" type="submit" id="add-submit">Add company</button>
        </form>
        <p class="field-hint" style="margin-top:8px">
          The company is saved in the database and in <code>config/billers.yaml</code>, so it can take a payment
          after a restart. The adapter key cannot change later: payments refer to it.
        </p>
        <p class="form-error" id="add-error" hidden></p>
      </div>
      <div class="card-body flush" id="catalog">${ui.skeletonTable(4, 5)}</div>
    </section>`;
}

function renderTable(root, ctx, billers, catalog) {
  const holder = root.querySelector("#catalog");
  const serviceCount = billers.reduce((sum, biller) => sum + biller.services.length, 0);

  if (!billers.length) {
    holder.innerHTML = ui.toHtml(
      ui.emptyBlock({
        title: "No companies configured",
        body: "Add one above, upload a CSV, or apply the migration that seeds ElectroCo, AquaCo and TopUpNet.",
      }),
    );
    return;
  }

  const rows = [];
  for (const biller of billers) {
    if (!biller.services.length) {
      rows.push({ biller, service: null, first: true });
      continue;
    }
    biller.services.forEach((service, index) => rows.push({ biller, service, first: index === 0 }));
  }

  const kindOf = (biller) => {
    const entry = catalog.configured.find((item) => item.key === biller.adapter_key);
    return entry ? entry.adapter : "";
  };

  holder.innerHTML = ui.toHtml(ui.html`
    <div class="row" style="gap:18px;padding:0 16px 12px;font-size:12.5px;color:var(--ink-3)">
      <span><strong style="color:var(--ink)">${ui.integer(billers.length)}</strong> companies</span>
      <span><strong style="color:var(--ink)">${ui.integer(serviceCount)}</strong> services</span>
      <span><strong style="color:var(--ink)">${ui.integer(
        billers.filter((biller) => biller.active).length,
      )}</strong> active</span>
    </div>
    ${ui.dataTable({
      columns: [
        {
          label: "Company",
          cell: (row) =>
            ui.html`${row.biller.name}<span class="cell-sub mono">${row.biller.adapter_key}${
              kindOf(row.biller) && kindOf(row.biller) !== row.biller.adapter_key
                ? ` · ${kindOf(row.biller)}`
                : ""
            }</span>`,
        },
        {
          label: "Service",
          cell: (row) =>
            row.service ? row.service.name : ui.html`<span class="muted">No services</span>`,
        },
        {
          label: "Range",
          align: "right",
          cell: (row) =>
            row.service
              ? `${ui.money(row.service.minimum_amount)} – ${ui.money(row.service.maximum_amount)} EGP`
              : "—",
        },
        {
          label: "Required inputs",
          cell: (row) =>
            row.service && row.service.required_inputs.length
              ? ui.html`${row.service.required_inputs.map(
                  (input) => ui.html`<span class="tag">${input.field_name}</span>`,
                )}`
              : ui.html`<span class="muted">—</span>`,
        },
        {
          label: "Status",
          cell: (row) =>
            row.biller.active
              ? ui.html`<span class="pill ok"><span class="dot"></span>Active</span>`
              : ui.html`<span class="pill muted"><span class="dot"></span>Off</span>`,
        },
        {
          label: "",
          align: "right",
          cell: (row) =>
            row.first
              ? ui.html`<span class="row" style="gap:6px;justify-content:flex-end">
                  <button class="btn btn-ghost btn-sm" type="button" data-edit="${row.biller.adapter_key}">Edit</button>
                  <button class="btn btn-ghost btn-sm" type="button" data-delete="${row.biller.adapter_key}">Delete</button>
                </span>`
              : ui.raw(""),
        },
      ],
      rows,
    })}`);

  holder.querySelectorAll("[data-delete]").forEach((button) => {
    bindDelete(button, ctx);
  });
  holder.querySelectorAll("[data-edit]").forEach((button) => {
    const biller = billers.find((item) => item.adapter_key === button.dataset.edit);
    if (biller) {
      button.addEventListener("click", () => openEdit(biller, catalog, ctx));
    }
  });
}

function bindDelete(button, ctx) {
  let armed = false;
  let timer = null;
  const reset = () => {
    armed = false;
    button.textContent = "Delete";
    button.classList.remove("btn-danger");
  };

  button.addEventListener("click", async () => {
    if (!armed) {
      armed = true;
      button.textContent = "Confirm delete";
      button.classList.add("btn-danger");
      timer = window.setTimeout(reset, 4000);
      return;
    }
    window.clearTimeout(timer);
    button.disabled = true;
    try {
      await api.deleteBiller(button.dataset.delete);
      ui.toast(`Company ${button.dataset.delete} deleted`, "ok");
      ctx.refresh();
    } catch (failure) {
      reset();
      button.disabled = false;
      ui.toast(failure.message, "bad");
    }
  });
}

/* ---------- edit one company ---------- */

function openEdit(biller, catalog, ctx) {
  const entry = catalog.configured.find((item) => item.key === biller.adapter_key);
  const drawer = ui.openDrawer({
    title: biller.name,
    subtitle: entry
      ? `${biller.adapter_key} · ${entry.adapter} · ${entry.base_url_env || "no endpoint variable"}`
      : `${biller.adapter_key} · not in config/billers.yaml`,
    body: ui.html`
      <form class="stack" id="edit-form" autocomplete="off">
        <label class="field">
          <span class="field-label">Company name</span>
          <input class="input" id="edit-name" maxlength="120" value="${biller.name}" required>
        </label>
        <label class="field">
          <span class="field-label">Status</span>
          <select class="select" id="edit-active">
            <option value="true">Active — takes payments</option>
            <option value="false">Off — no new payments</option>
          </select>
        </label>
        <p class="field-hint">
          Renaming also rewrites <code>config/billers.yaml</code>. The adapter key
          <code>${biller.adapter_key}</code> stays fixed: payments refer to it.
        </p>
        <p class="form-error" id="edit-error" hidden></p>
        <div class="row"><button class="btn" type="submit" id="edit-save">Save changes</button></div>
      </form>

      <section>
        <div class="section-title">Services</div>
        ${
          biller.services.length
            ? ui.dataTable({
                columns: [
                  {
                    label: "Service",
                    cellClass: () => "strong",
                    cell: (row) =>
                      ui.html`${row.name}<span class="cell-sub">${ui.money(
                        row.minimum_amount,
                      )} – ${ui.money(row.maximum_amount)} EGP</span>`,
                  },
                  {
                    label: "Inputs",
                    cell: (row) =>
                      row.required_inputs.length
                        ? ui.html`${row.required_inputs.map(
                            (input) => ui.html`<span class="tag">${input.field_name}</span>`,
                          )}`
                        : ui.html`<span class="muted">—</span>`,
                  },
                  {
                    label: "Status",
                    cell: (row) =>
                      row.active
                        ? ui.html`<span class="pill ok"><span class="dot"></span>On</span>`
                        : ui.html`<span class="pill muted"><span class="dot"></span>Off</span>`,
                  },
                  {
                    label: "",
                    align: "right",
                    cell: (row) =>
                      ui.html`<button class="btn btn-ghost btn-sm" type="button" data-service="${row.id}" data-active="${row.active}">${
                        row.active ? "Turn off" : "Turn on"
                      }</button>`,
                  },
                ],
                rows: biller.services,
              })
            : ui.emptyBlock({
                title: "No services",
                body: "A company without a service cannot take a payment. Add the first one below.",
              })
        }
      </section>

      <section>
        <div class="section-title">Add a service</div>
        <form class="form-grid" id="service-form" autocomplete="off">
          <label class="field full">
            <span class="field-label">Service name</span>
            <input class="input" id="service-name" placeholder="Gas bill" required maxlength="120">
          </label>
          <label class="field">
            <span class="field-label">Minimum (EGP)</span>
            <input class="input" id="service-min" value="5.00" required inputmode="decimal">
          </label>
          <label class="field">
            <span class="field-label">Maximum (EGP)</span>
            <input class="input" id="service-max" value="10000.00" required inputmode="decimal">
          </label>
          <label class="field full">
            <span class="field-label">Required inputs</span>
            <input class="input mono" id="service-inputs" placeholder="meter_number, contract_number">
          </label>
          <p class="form-error full" id="service-error" hidden></p>
          <div class="full"><button class="btn" type="submit" id="service-submit">Add service</button></div>
        </form>
      </section>`,
  });

  const root = document.getElementById("drawer-root");
  root.querySelector("#edit-active").value = String(biller.active);

  root.querySelector("#edit-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const name = root.querySelector("#edit-name").value.trim();
    const active = root.querySelector("#edit-active").value === "true";
    const error = root.querySelector("#edit-error");
    const save = root.querySelector("#edit-save");
    error.hidden = true;
    save.disabled = true;
    try {
      await api.updateBiller(biller.adapter_key, { name, active });
      ui.toast(`${name} saved`, "ok");
      drawer.close();
      ctx.refresh();
    } catch (failure) {
      error.textContent = failure.message;
      error.hidden = false;
      save.disabled = false;
    }
  });

  root.querySelectorAll("[data-service]").forEach((button) => {
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        await api.updateService(button.dataset.service, {
          active: button.dataset.active !== "true",
        });
        ui.toast("Service updated", "ok");
        drawer.close();
        ctx.refresh();
      } catch (failure) {
        button.disabled = false;
        ui.toast(failure.message, "bad");
      }
    });
  });

  root.querySelector("#service-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const error = root.querySelector("#service-error");
    const submit = root.querySelector("#service-submit");
    const inputs = root
      .querySelector("#service-inputs")
      .value.split(",")
      .map((item) => item.trim())
      .filter(Boolean)
      .map((fieldName) => ({ field_name: fieldName, data_type: "string" }));
    error.hidden = true;
    submit.disabled = true;
    try {
      await api.createService(biller.adapter_key, {
        name: root.querySelector("#service-name").value.trim(),
        minimum_amount: root.querySelector("#service-min").value.trim(),
        maximum_amount: root.querySelector("#service-max").value.trim(),
        required_inputs: inputs,
      });
      ui.toast("Service added", "ok");
      drawer.close();
      ctx.refresh();
    } catch (failure) {
      error.textContent = failure.message;
      error.hidden = false;
      submit.disabled = false;
    }
  });
}
