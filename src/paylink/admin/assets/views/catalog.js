// Billers and services: the catalog the payment flow reads. Everything here can
// be created or switched off through the routes the catalog module publishes.

import { api } from "../api.js";
import {
  card,
  dataTable,
  egp,
  el,
  emptyState,
  field,
  icon,
  input,
  loadingCard,
  modal,
  num,
  pill,
  toast,
} from "../ui.js";

export async function render(container, _params, ctx) {
  container.append(loadingCard(6));
  const billers = await api.billers();
  container.replaceChildren();

  const newBiller = el("button", { class: "btn btn-primary", type: "button" }, icon("plus", 14), "New biller");
  newBiller.addEventListener("click", () => createBillerDialog(ctx));

  container.append(
    el(
      "div",
      { class: "spread", style: "margin-bottom:14px" },
      el(
        "p",
        { class: "small muted" },
        `${num(billers.length)} billers · ${num(billers.reduce((total, biller) => total + biller.services.length, 0))} services. Disabling a biller hides it from the customer app.`,
      ),
      newBiller,
    ),
  );

  if (!billers.length) {
    container.append(
      card({
        title: "Catalog",
        body: emptyState({
          title: "No billers",
          message: "The seed migration creates ElectroCo, AquaCo and TopUpNet. Add one to start again.",
          iconName: "grid",
        }),
      }),
    );
    return;
  }

  for (const biller of billers) {
    const toggle = el(
      "button",
      { class: `btn btn-sm ${biller.active ? "" : "btn-primary"}`, type: "button", text: biller.active ? "Disable" : "Enable" },
    );
    toggle.addEventListener("click", async () => {
      const confirmed = await modal({
        title: biller.active ? `Disable ${biller.name}?` : `Enable ${biller.name}?`,
        description: biller.active
          ? "Customers can no longer pick this biller. Existing payments are untouched."
          : "The biller shows up in the customer app again.",
        body: el("p", { class: "small muted", text: `adapter_key: ${biller.adapter_key}` }),
        confirmLabel: biller.active ? "Disable" : "Enable",
        danger: biller.active,
        onConfirm: () => api.updateBiller(biller.adapter_key, { active: !biller.active }),
      });
      if (confirmed) {
        toast(`${biller.name} ${biller.active ? "disabled" : "enabled"}`, "ok");
        ctx.refresh();
      }
    });

    const addService = el("button", { class: "btn btn-sm", type: "button" }, icon("plus", 13), "Add service");
    addService.addEventListener("click", () => createServiceDialog(biller, ctx));

    const servicesTable = dataTable({
      columns: [
        { label: "Service", render: (row) => el("strong", { text: row.name }) },
        { label: "Range", align: "right", render: (row) => `${egp(row.minimum_amount)} – ${egp(row.maximum_amount)}` },
        { label: "Status", render: (row) => pill(row.active ? "active" : "disabled", row.active ? "ok" : "mute") },
        {
          label: "Required inputs",
          render: (row) =>
            row.required_inputs.length
              ? el(
                  "div",
                  { class: "row-wrap" },
                  ...row.required_inputs.map((item) => el("span", { class: "chip", text: `${item.field_name}: ${item.data_type}` })),
                )
              : el("span", { class: "muted", text: "none" }),
        },
        { label: "Payments", align: "right", render: (row) => num(row.payments) },
        {
          label: "",
          align: "right",
          render: (row) =>
            el(
              "button",
              {
                class: "btn btn-sm",
                type: "button",
                onclick: async () => {
                  const confirmed = await modal({
                    title: row.active ? `Disable ${row.name}?` : `Enable ${row.name}?`,
                    description: "PATCH /admin/services/{id} changes the active flag only.",
                    body: el("p", { class: "small muted", text: `${biller.name} · ${row.name}` }),
                    confirmLabel: row.active ? "Disable" : "Enable",
                    danger: row.active,
                    onConfirm: () => api.updateService(row.id, { active: !row.active }),
                  });
                  if (confirmed) {
                    toast(`Service ${row.active ? "disabled" : "enabled"}`, "ok");
                    ctx.refresh();
                  }
                },
              },
              row.active ? "Disable" : "Enable",
            ),
        },
      ],
      rows: biller.services,
      empty: el("span", { class: "muted", text: "No services on this biller yet." }),
    });

    container.append(
      el(
        "div",
        { style: "margin-bottom:14px" },
        card({
          title: biller.name,
          subtitle: `adapter_key: ${biller.adapter_key}${biller.active ? "" : " · disabled"}`,
          actions: el("div", { class: "row", style: "gap:6px" }, addService, toggle),
          tight: true,
          body: servicesTable,
        }),
      ),
    );
  }
}

function createBillerDialog(ctx) {
  const name = input({ placeholder: "Cairo Gas" });
  const key = input({ placeholder: "cairogas" });
  return modal({
    title: "New biller",
    description: "POST /admin/billers. The adapter key is the value the payment flow stores on every payment.",
    body: el(
      "div",
      { class: "stack", style: "gap:10px" },
      field({ label: "Display name", control: name }),
      field({ label: "Adapter key", hint: "Lowercase letters, digits, - or _.", control: key }),
    ),
    confirmLabel: "Create biller",
    onConfirm: async () => {
      if (!name.value.trim() || !key.value.trim()) throw new Error("Both fields are required.");
      await api.createBiller(name.value.trim(), key.value.trim());
      toast("Biller created", "ok");
      ctx.refresh();
      return true;
    },
  });
}

function createServiceDialog(biller, ctx) {
  const name = input({ placeholder: "Cairo Gas · prepaid" });
  const minimum = input({ value: "5.00" });
  const maximum = input({ value: "10000.00" });
  const inputs = input({ placeholder: "meter_number:string" });
  return modal({
    title: `New service on ${biller.name}`,
    description: "POST /admin/billers/{adapter_key}/services",
    body: el(
      "div",
      { class: "stack", style: "gap:10px" },
      field({ label: "Service name", control: name }),
      el(
        "div",
        { class: "grid grid-2", style: "gap:10px" },
        field({ label: "Minimum amount", control: minimum }),
        field({ label: "Maximum amount", control: maximum }),
      ),
      field({
        label: "Required inputs",
        hint: "Comma separated name:type pairs, for example meter_number:string",
        control: inputs,
      }),
    ),
    confirmLabel: "Create service",
    onConfirm: async () => {
      if (!name.value.trim()) throw new Error("A service name is required.");
      const required = inputs.value
        .split(",")
        .map((item) => item.trim())
        .filter(Boolean)
        .map((item) => {
          const [fieldName, dataType] = item.split(":").map((part) => part.trim());
          return { field_name: fieldName, data_type: dataType || "string" };
        });
      await api.createService(biller.adapter_key, {
        name: name.value.trim(),
        minimum_amount: Number(minimum.value).toFixed(2),
        maximum_amount: Number(maximum.value).toFixed(2),
        required_inputs: required,
      });
      toast("Service created", "ok");
      ctx.refresh();
      return true;
    },
  });
}
