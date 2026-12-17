// Fees: read the rules that are live, then edit them without a redeploy.

import { api } from "../api.js";
import * as ui from "../ui.js";

export const meta = { title: "Fees", subtitle: "Fee rules, the promotion and the agent commission" };

let draft = null;
let billers = [];

export async function render(root, ctx) {
  root.innerHTML = ui.toHtml(ui.html`
    <div class="grid-fees">
      <section class="card">
        <div class="card-head">
          <div>
            <h2>Current rules</h2>
            <p>What the engine charges right now, as loaded from <code>config/fees.yaml</code>.</p>
          </div>
        </div>
        <div class="card-body" id="current">${ui.skeletonTable(4, 2)}</div>
      </section>
      <section class="card">
        <div class="card-head">
          <div>
            <h2>Edit rules</h2>
            <p>Saved with PATCH /admin/config/fees and validated before it is written.</p>
          </div>
        </div>
        <div class="card-body">
          <div class="stack" id="editor">${ui.skeletonTable(4, 2)}</div>
          <div style="height:16px"></div>
          <p class="form-error" id="fee-error" hidden></p>
          <div class="inline-actions" style="margin-top:14px">
            <button class="btn" type="button" id="save">Save changes</button>
            <button class="btn btn-ghost" type="button" id="reload">Discard</button>
            <span class="field-hint" id="save-hint"></span>
          </div>
        </div>
      </section>
    </div>`);

  root.querySelector("#reload").addEventListener("click", () => ctx.refresh());
  root.querySelector("#save").addEventListener("click", () => save(root, ctx));

  try {
    const [config, catalog] = await Promise.all([api.config(), api.billers().catch(() => [])]);
    if (!ctx.isCurrent()) return;
    billers = catalog;
    draft = buildDraft(config.fees);
    root.querySelector("#current").innerHTML = ui.toHtml(renderCurrent(config.fees));
    renderEditor(root);
  } catch (error) {
    if (!ctx.isCurrent()) return;
    root.querySelector("#current").innerHTML = ui.toHtml(
      ui.errorBlock({ title: "Fees could not load", body: error.message }),
    );
    root.querySelector("#editor").innerHTML = "";
    root.querySelector('[data-action="retry"]')?.addEventListener("click", () => ctx.refresh());
  }
}

/* ---------- config <-> draft ---------- */

function percentText(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "";
  return String(Number((number * 100).toFixed(4)));
}

function ruleToDraft(spec) {
  const type = (spec && spec.type) || "fixed";
  const rule = { type, amount: "", percent: "", minimum: "", tiers: [] };
  if (type === "fixed") rule.amount = String(spec.amount ?? "");
  if (type === "percentage") {
    rule.percent = percentText(spec.rate ?? 0);
    rule.minimum = spec.minimum ? String(spec.minimum) : "";
  }
  if (type === "tiered") {
    rule.tiers = (spec.tiers || []).map((tier) => ({
      up_to: tier.up_to === null || tier.up_to === undefined ? "" : String(tier.up_to),
      amount: String(tier.amount ?? ""),
    }));
  }
  return rule;
}

function buildDraft(fees) {
  const rules = {};
  for (const [key, spec] of Object.entries(fees.rules || {})) rules[key] = ruleToDraft(spec);
  return {
    rules,
    defaultRule: ruleToDraft(fees.default || { type: "fixed", amount: "0.00" }),
    promotion: fees.promotion
      ? {
          biller_key: fees.promotion.biller_key || "",
          starts_at: toLocalInput(fees.promotion.starts_at),
          ends_at: toLocalInput(fees.promotion.ends_at),
          fee: String(fees.promotion.fee ?? "0.00"),
        }
      : null,
    commission: fees.commission ? percentText(fees.commission.rate ?? 0) : "0",
  };
}

function toLocalInput(value) {
  if (!value) return "";
  const text = String(value);
  return text.slice(0, 16);
}

function fromLocalInput(value) {
  if (!value) return "";
  return value.length === 16 ? `${value}:00+00:00` : value;
}

function serializeRule(rule) {
  if (rule.type === "percentage") {
    const spec = { type: "percentage", rate: (Number(rule.percent) / 100).toFixed(4) };
    if (rule.minimum !== "") spec.minimum = Number(rule.minimum).toFixed(2);
    return spec;
  }
  if (rule.type === "tiered") {
    return {
      type: "tiered",
      tiers: rule.tiers.map((tier) => ({
        up_to: tier.up_to === "" ? null : Number(tier.up_to).toFixed(2),
        amount: Number(tier.amount).toFixed(2),
      })),
    };
  }
  return { type: "fixed", amount: Number(rule.amount || 0).toFixed(2) };
}

/* ---------- readable side ---------- */

function billerName(key) {
  const match = billers.find((biller) => biller.adapter_key === key);
  return match ? match.name : key;
}

function describeRule(spec) {
  if (!spec) return "No rule: the default rule applies.";
  if (spec.type === "fixed") return `Fixed ${ui.money(spec.amount)} EGP per payment.`;
  if (spec.type === "percentage") {
    const rate = Number(spec.rate) * 100;
    const minimum = spec.minimum ? `, minimum ${ui.money(spec.minimum)} EGP` : "";
    return `${rate.toFixed(2).replace(/\.?0+$/, "")}% of the amount${minimum}.`;
  }
  if (spec.type === "tiered") {
    return (spec.tiers || [])
      .map((tier) =>
        tier.up_to === null || tier.up_to === undefined
          ? `above the last step: ${ui.money(tier.amount)} EGP`
          : `up to ${ui.money(tier.up_to)} EGP: ${ui.money(tier.amount)} EGP`,
      )
      .join(" · ");
  }
  return String(spec.type);
}

function renderCurrent(fees) {
  const cards = Object.entries(fees.rules || {}).map(
    ([key, spec]) => ui.html`<div class="rule-card">
      <div class="rule-head">
        <span class="rule-name">${billerName(key)}</span>
        <span class="pill brand">${spec.type}</span>
      </div>
      <div class="rule-body">${describeRule(spec)}</div>
      <div class="rule-body muted mono small">${key}</div>
    </div>`,
  );

  const missing = billers
    .filter((biller) => !(fees.rules || {})[biller.adapter_key])
    .map(
      (biller) => ui.html`<div class="rule-card">
        <div class="rule-head">
          <span class="rule-name">${biller.name}</span>
          <span class="pill muted">default</span>
        </div>
        <div class="rule-body muted">No rule of its own: ${describeRule(fees.default)}</div>
      </div>`,
    );

  const promotion = fees.promotion
    ? ui.html`<div class="rule-card">
        <div class="rule-head">
          <span class="rule-name">Promotion</span>
          <span class="pill ok">active window</span>
        </div>
        <div class="rule-body">
          ${billerName(fees.promotion.biller_key)} pays <strong>${ui.money(
            fees.promotion.fee,
          )} EGP</strong> from ${ui.fmtDateTime(fees.promotion.starts_at)} to ${ui.fmtDateTime(
            fees.promotion.ends_at,
          )} UTC.
        </div>
      </div>`
    : "";

  const commission = ui.html`<div class="rule-card">
    <div class="rule-head">
      <span class="rule-name">Agent commission</span>
      <span class="pill info">${percentText(fees.commission?.rate ?? 0)}%</span>
    </div>
    <div class="rule-body">Share of the fee credited to the agent wallet on every completed payment.</div>
  </div>`;

  return ui.html`<div class="rules-list">
    ${cards}
    ${missing}
    ${promotion}
    ${commission}
    <div class="rule-card">
      <div class="rule-head">
        <span class="rule-name">Default rule</span>
        <span class="pill muted">${fees.default?.type || "fixed"}</span>
      </div>
      <div class="rule-body">${describeRule(fees.default)}</div>
    </div>
  </div>`;
}

/* ---------- editor ---------- */

function renderEditor(root) {
  const holder = root.querySelector("#editor");
  const used = new Set(Object.keys(draft.rules));
  const addable = billers.filter((biller) => !used.has(biller.adapter_key));

  holder.innerHTML = ui.toHtml(ui.html`
    ${Object.entries(draft.rules).map(([key, rule]) =>
      ruleBlock(key, rule, { removable: true }),
    )}

    <div class="editor-block">
      <div class="editor-head">
        <h3>Default rule</h3>
        <span class="pill muted">fallback</span>
      </div>
      ${ruleFields(draft.defaultRule, "default")}
    </div>

    ${
      addable.length
        ? ui.html`<div class="editor-block">
            <div class="editor-head"><h3>Add a rule</h3></div>
            <div class="row">
              <select class="select" id="add-rule-key" style="max-width:260px">
                ${addable.map(
                  (biller) =>
                    ui.html`<option value="${biller.adapter_key}">${biller.name}</option>`,
                )}
              </select>
              <button class="btn btn-ghost btn-sm" type="button" id="add-rule">Add rule</button>
            </div>
          </div>`
        : ui.raw("")
    }

    ${
      draft.promotion
        ? ui.html`<div class="editor-block">
            <div class="editor-head"><h3>Promotion</h3><span class="pill ok">fee override</span></div>
            <div class="form-grid">
              <label class="field">
                <span class="field-label">Biller</span>
                <select class="select" data-promo="biller_key">
                  ${[...new Set([...used, ...billers.map((b) => b.adapter_key)])].map(
                    (key) =>
                      ui.html`<option value="${key}" ${
                        key === draft.promotion.biller_key ? "selected" : ""
                      }>${billerName(key)}</option>`,
                  )}
                </select>
              </label>
              <label class="field">
                <span class="field-label">Fee during the window (EGP)</span>
                <input class="input" type="number" step="0.01" min="0" data-promo="fee" value="${
                  draft.promotion.fee
                }">
              </label>
              <label class="field">
                <span class="field-label">Starts (UTC)</span>
                <input class="input" type="datetime-local" data-promo="starts_at" value="${
                  draft.promotion.starts_at
                }">
              </label>
              <label class="field">
                <span class="field-label">Ends (UTC)</span>
                <input class="input" type="datetime-local" data-promo="ends_at" value="${
                  draft.promotion.ends_at
                }">
              </label>
            </div>
          </div>`
        : ui.raw("")
    }

    <div class="editor-block">
      <div class="editor-head"><h3>Agent commission</h3></div>
      <label class="field" style="max-width:220px">
        <span class="field-label">Share of the fee (%)</span>
        <input class="input" type="number" step="0.1" min="0" max="100" id="commission" value="${
          draft.commission
        }">
      </label>
    </div>`);

  bindEditor(root);
}

function ruleBlock(key, rule, { removable }) {
  return ui.html`<div class="editor-block" data-rule="${key}">
    <div class="editor-head">
      <h3>${billerName(key)} <span class="tag">${key}</span></h3>
      ${removable ? ui.html`<button class="btn-link" type="button" data-remove-rule="${key}">Remove rule</button>` : ui.raw("")}
    </div>
    ${ruleFields(rule, `rule:${key}`)}
  </div>`;
}

function ruleFields(rule, scope) {
  const field = (name) => `data-scope="${scope}" data-field="${name}"`;
  return ui.html`<div class="form-grid">
    <label class="field">
      <span class="field-label">Rule type</span>
      <select class="select" ${ui.raw(field("type"))}>
        <option value="fixed" ${rule.type === "fixed" ? "selected" : ""}>Fixed amount</option>
        <option value="percentage" ${rule.type === "percentage" ? "selected" : ""}>Percentage</option>
        <option value="tiered" ${rule.type === "tiered" ? "selected" : ""}>Tiered</option>
      </select>
    </label>

    ${
      rule.type === "fixed"
        ? ui.html`<label class="field">
            <span class="field-label">Fee (EGP)</span>
            <input class="input" type="number" step="0.01" min="0" ${ui.raw(field("amount"))} value="${
              rule.amount
            }">
          </label>`
        : ui.raw("")
    }

    ${
      rule.type === "percentage"
        ? ui.html`<label class="field">
            <span class="field-label">Rate (%)</span>
            <input class="input" type="number" step="0.001" min="0" max="100" ${ui.raw(
              field("percent"),
            )} value="${rule.percent}">
          </label>
          <label class="field">
            <span class="field-label">Minimum fee (EGP)</span>
            <input class="input" type="number" step="0.01" min="0" ${ui.raw(field("minimum"))} value="${
              rule.minimum
            }" placeholder="optional">
          </label>`
        : ui.raw("")
    }

    ${
      rule.type === "tiered"
        ? ui.html`<div class="full">
            <div class="field-label" style="margin-bottom:6px">Steps, in order</div>
            <div class="tiers">
              ${rule.tiers.map(
                (tier, index) => ui.html`<div class="tier-row">
                  <input class="input" type="number" step="0.01" min="0" placeholder="up to (EGP)"
                    ${ui.raw(field(`tier:${index}:up_to`))} value="${tier.up_to}">
                  <input class="input" type="number" step="0.01" min="0" placeholder="fee (EGP)"
                    ${ui.raw(field(`tier:${index}:amount`))} value="${tier.amount}">
                  <button class="btn btn-quiet btn-icon" type="button" data-remove-tier="${
                    index
                  }" aria-label="Remove step">
                    <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M5.5 10h9"/></svg>
                  </button>
                </div>`,
              )}
            </div>
            <div style="margin-top:8px">
              <button class="btn btn-ghost btn-sm" type="button" data-add-tier="1">Add step</button>
              <span class="field-hint" style="margin-left:8px">Leave the last "up to" empty for "and above".</span>
            </div>
          </div>`
        : ui.raw("")
    }
  </div>`;
}

function scopeRule(root, scope) {
  if (scope === "default") return draft.defaultRule;
  if (scope.startsWith("rule:")) return draft.rules[scope.slice(5)];
  return null;
}

function bindEditor(root) {
  const holder = root.querySelector("#editor");

  holder.querySelectorAll("[data-field]").forEach((input) => {
    const handler = () => {
      const scope = input.dataset.scope;
      const field = input.dataset.field;
      const target = scopeRule(root, scope);
      if (!target) return;
      if (field.startsWith("tier:")) {
        const [, index, key] = field.split(":");
        target.tiers[Number(index)][key] = input.value;
      } else {
        target[field] = input.value;
      }
      if (field === "type") renderEditor(root);
    };
    input.addEventListener("input", handler);
    input.addEventListener("change", handler);
  });

  holder.querySelectorAll("[data-remove-rule]").forEach((button) => {
    button.addEventListener("click", () => {
      delete draft.rules[button.dataset.removeRule];
      renderEditor(root);
    });
  });

  holder.querySelectorAll("[data-add-tier]").forEach((button) => {
    button.addEventListener("click", () => {
      const block = button.closest("[data-rule]");
      const key = block ? block.dataset.rule : null;
      const target = key ? draft.rules[key] : draft.defaultRule;
      target.tiers.push({ up_to: "", amount: "" });
      renderEditor(root);
    });
  });

  holder.querySelectorAll("[data-remove-tier]").forEach((button) => {
    button.addEventListener("click", () => {
      const block = button.closest("[data-rule]");
      const key = block ? block.dataset.rule : null;
      const target = key ? draft.rules[key] : draft.defaultRule;
      target.tiers.splice(Number(button.dataset.removeTier), 1);
      renderEditor(root);
    });
  });

  const addButton = holder.querySelector("#add-rule");
  if (addButton) {
    addButton.addEventListener("click", () => {
      const key = holder.querySelector("#add-rule-key").value;
      if (!key) return;
      draft.rules[key] = { type: "fixed", amount: "2.50", percent: "", minimum: "", tiers: [] };
      renderEditor(root);
    });
  }

  holder.querySelectorAll("[data-promo]").forEach((input) => {
    input.addEventListener("input", () => {
      draft.promotion[input.dataset.promo] = input.value;
    });
    input.addEventListener("change", () => {
      draft.promotion[input.dataset.promo] = input.value;
    });
  });

  const commission = holder.querySelector("#commission");
  if (commission) {
    commission.addEventListener("input", () => {
      draft.commission = commission.value;
    });
  }
}

/* ---------- save ---------- */

function validate() {
  const problems = [];
  const check = (rule, label) => {
    if (rule.type === "fixed" && !(Number(rule.amount) >= 0)) {
      problems.push(`${label}: the fixed fee must be a number of at least 0.`);
    }
    if (rule.type === "percentage") {
      const rate = Number(rule.percent);
      if (!(rate >= 0 && rate <= 100)) problems.push(`${label}: the rate must be between 0 and 100%.`);
      if (rule.minimum !== "" && !(Number(rule.minimum) >= 0)) {
        problems.push(`${label}: the minimum fee must be 0 or more.`);
      }
    }
    if (rule.type === "tiered") {
      if (!rule.tiers.length) problems.push(`${label}: a tiered rule needs at least one step.`);
      let last = 0;
      rule.tiers.forEach((tier, index) => {
        if (!(Number(tier.amount) >= 0)) problems.push(`${label}: step ${index + 1} needs a fee.`);
        if (tier.up_to !== "") {
          const upTo = Number(tier.up_to);
          if (!(upTo > last)) problems.push(`${label}: steps must be in ascending order.`);
          last = upTo;
        }
      });
    }
  };

  for (const [key, rule] of Object.entries(draft.rules)) check(rule, billerName(key));
  check(draft.defaultRule, "Default rule");

  const commission = Number(draft.commission);
  if (!(commission >= 0 && commission <= 100)) problems.push("Commission must be between 0 and 100%.");

  if (draft.promotion) {
    if (!draft.promotion.biller_key) problems.push("Pick the biller for the promotion.");
    if (!draft.promotion.starts_at || !draft.promotion.ends_at) {
      problems.push("The promotion needs a start and an end.");
    } else if (draft.promotion.ends_at < draft.promotion.starts_at) {
      problems.push("The promotion must end after it starts.");
    }
    if (!(Number(draft.promotion.fee) >= 0)) problems.push("The promotion fee must be 0 or more.");
  }
  return problems;
}

async function save(root, ctx) {
  const error = root.querySelector("#fee-error");
  const hint = root.querySelector("#save-hint");
  const button = root.querySelector("#save");
  error.hidden = true;

  const problems = validate();
  if (problems.length) {
    error.innerHTML = "";
    const list = document.createElement("ul");
    problems.forEach((problem) => {
      const item = document.createElement("li");
      item.textContent = problem;
      list.appendChild(item);
    });
    error.appendChild(list);
    error.hidden = false;
    return;
  }

  const rules = {};
  for (const [key, rule] of Object.entries(draft.rules)) rules[key] = serializeRule(rule);

  const payload = {
    rules,
    default: serializeRule(draft.defaultRule),
    commission_rate: (Number(draft.commission) / 100).toFixed(4),
  };
  if (draft.promotion) {
    payload.promotion = {
      biller_key: draft.promotion.biller_key,
      starts_at: fromLocalInput(draft.promotion.starts_at),
      ends_at: fromLocalInput(draft.promotion.ends_at),
      fee: Number(draft.promotion.fee).toFixed(2),
    };
  }

  button.disabled = true;
  hint.textContent = "Saving…";
  try {
    await api.updateFees(payload);
    hint.textContent = "Saved. The runtime reloads without a restart.";
    ui.toast("Fee rules saved", "ok");
    ctx.refresh();
  } catch (failure) {
    error.textContent = failure.message;
    error.hidden = false;
    hint.textContent = "";
    button.disabled = false;
  }
}
