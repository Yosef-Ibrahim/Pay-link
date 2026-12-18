// Fees and limits: the two config files the payment flow reads on every
// payment. Editing here writes the YAML through PATCH /admin/config/*.

import { api } from "../api.js";
import {
  card,
  dataTable,
  el,
  field,
  input,
  loadingCard,
  toast,
} from "../ui.js";

export async function render(container, _params, ctx) {
  container.append(loadingCard(5));
  const config = await api.config();
  container.replaceChildren();

  const limits = config.limits || {};
  const single = limits.single_payment || {};
  const daily = limits.daily || {};

  const singleMin = input({ value: single.minimum || "" });
  const singleMax = input({ value: single.maximum || "" });
  const dailyBasic = input({ value: daily.basic || "" });
  const dailyVerified = input({ value: daily.verified || "" });

  const saveLimits = el("button", { class: "btn btn-primary", type: "button", text: "Save limits" });
  saveLimits.addEventListener("click", async () => {
    saveLimits.disabled = true;
    try {
      await api.updateLimits({
        single_payment: { minimum: singleMin.value.trim(), maximum: singleMax.value.trim() },
        daily: { basic: dailyBasic.value.trim(), verified: dailyVerified.value.trim() },
      });
      toast("Limits saved to config/limits.yaml", "ok");
      ctx.refresh();
    } catch (error) {
      toast(error.message, "bad");
    } finally {
      saveLimits.disabled = false;
    }
  });

  const limitsCard = card({
    title: "Payment limits",
    subtitle: "config/limits.yaml · enforced on every payment",
    actions: saveLimits,
    body: el(
      "div",
      { class: "stack", style: "gap:14px" },
      el(
        "div",
        { class: "grid grid-2", style: "gap:12px" },
        field({ label: "Single payment minimum (EGP)", control: singleMin }),
        field({ label: "Single payment maximum (EGP)", control: singleMax }),
      ),
      el(
        "div",
        { class: "grid grid-2", style: "gap:12px" },
        field({ label: "Daily limit · basic account (EGP)", control: dailyBasic }),
        field({ label: "Daily limit · verified account (EGP)", control: dailyVerified }),
      ),
      el("p", { class: "tiny muted", text: "PATCH /admin/config/limits validates the numbers, writes the YAML atomically and audits the change." }),
    ),
  });

  const fees = config.fees || {};
  const rules = fees.rules || {};
  const ruleRows = Object.entries(rules).map(([biller, rule]) => ({ biller, rule: rule || {} }));
  const rulesTable = dataTable({
    columns: [
      { label: "Biller", render: (row) => el("span", { class: "mono", text: row.biller }) },
      { label: "Type", render: (row) => row.rule.type || "—" },
      {
        label: "Settings",
        render: (row) =>
          el(
            "div",
            { class: "row-wrap" },
            ...Object.entries(row.rule)
              .filter(([key]) => key !== "type")
              .map(([key, value]) => el("span", { class: "chip", text: `${key}: ${typeof value === "object" ? JSON.stringify(value) : value}` })),
          ),
      },
    ],
    rows: ruleRows,
    empty: el("span", { class: "muted", text: "No per-biller rules." }),
  });

  const commissionRate = input({ value: (fees.commission && fees.commission.rate) || "" });
  const advanced = el("textarea", {
    style: "min-height:200px",
  });
  advanced.value = JSON.stringify(
    { rules: fees.rules || {}, default: fees.default || {}, promotion: fees.promotion || null },
    null,
    2,
  );

  const saveFees = el("button", { class: "btn btn-primary", type: "button", text: "Save fees" });
  saveFees.addEventListener("click", async () => {
    saveFees.disabled = true;
    try {
      const parsed = JSON.parse(advanced.value);
      await api.updateFees({
        rules: parsed.rules,
        default: parsed.default,
        promotion: parsed.promotion,
        commission_rate: commissionRate.value.trim(),
      });
      toast("Fees saved to config/fees.yaml", "ok");
      ctx.refresh();
    } catch (error) {
      toast(error.message === "Unexpected end of JSON input" ? "The JSON is not valid." : error.message, "bad");
    } finally {
      saveFees.disabled = false;
    }
  });

  const feesCard = card({
    title: "Fee rules",
    subtitle: "config/fees.yaml · the fee engine reads this on every payment",
    actions: saveFees,
    body: el(
      "div",
      { class: "stack", style: "gap:14px" },
      rulesTable,
      el(
        "div",
        { class: "grid grid-2", style: "gap:12px" },
        field({ label: "Agent commission rate", hint: "0 to 1. The share of the fee an agent keeps.", control: commissionRate }),
        field({
          label: "Promotion",
          hint: "One biller, an inclusive UTC window, a fee override.",
          control: el("div", { class: "small muted", style: "padding-top:6px" }, fees.promotion ? `${fees.promotion.biller_key}: ${fees.promotion.starts_at} → ${fees.promotion.ends_at} (fee ${fees.promotion.fee})` : "no promotion active"),
        }),
      ),
      field({ label: "Rules, default and promotion as JSON", hint: "Edited values are validated by the API before the YAML is written.", control: advanced }),
    ),
  });

  container.append(
    el(
      "p",
      { class: "small muted", style: "margin-bottom:14px" },
      "These two files are the only place the numbers live. Nothing is hard-coded in Python.",
    ),
    el("div", { class: "grid grid-2", style: "align-items:start" }, limitsCard, feesCard),
  );
}
