// Wallets: ledger-derived balances and the holds that are still open.

import { api } from "../api.js";
import * as ui from "../ui.js";

export const meta = { title: "Wallets", subtitle: "Balances and open holds, straight from the ledger" };

export async function render(root, ctx) {
  root.innerHTML = ui.toHtml(ui.html`
    <div class="grid-kpi grid-kpi-3" id="summary">
      ${ui.skeletonCards(3)}
    </div>
    <section class="card">
      <div class="card-head">
        <div>
          <h2>Wallets</h2>
          <p>Balances are never stored: they are the sum of the ledger entries.</p>
        </div>
      </div>
      <div class="card-body flush" id="wallets">${ui.skeletonTable(6, 5)}</div>
    </section>`);

  try {
    const page = await api.wallets();
    if (!ctx.isCurrent()) return;
    const held = page.items.reduce((sum, wallet) => sum + Number(wallet.held), 0);
    const available = page.items.reduce((sum, wallet) => sum + Number(wallet.available), 0);
    const total = page.items.reduce((sum, wallet) => sum + Number(wallet.total), 0);

    root.querySelector("#summary").innerHTML = ui.toHtml(ui.html`
      <div class="card kpi">
        <div class="kpi-label">Wallets</div>
        <div class="kpi-value">${ui.integer(page.items.length)}</div>
        <div class="kpi-foot">${ui.integer(
          page.items.filter((wallet) => wallet.owner_type === "customer").length,
        )} customer · ${ui.integer(
          page.items.filter((wallet) => wallet.owner_type === "agent").length,
        )} agent</div>
      </div>
      <div class="card kpi">
        <div class="kpi-label">Money held</div>
        <div class="kpi-value">${ui.money(held)}<small>EGP</small></div>
        <div class="kpi-foot">Reserved before the biller call</div>
      </div>
      <div class="card kpi">
        <div class="kpi-label">Available balance</div>
        <div class="kpi-value">${ui.money(available)}<small>EGP</small></div>
        <div class="kpi-foot">of ${ui.money(total)} EGP in total</div>
      </div>`);

    const holder = root.querySelector("#wallets");
    if (!page.items.length) {
      holder.innerHTML = ui.toHtml(
        ui.emptyBlock({
          title: "No wallets yet",
          body: "A wallet is opened the first time a customer or agent needs one.",
        }),
      );
      return;
    }

    holder.innerHTML = ui.toHtml(
      ui.dataTable({
        columns: [
          {
            label: "Owner",
            cell: (row) =>
              ui.html`<span class="mono">${ui.shortId(row.owner_id, 10)}</span><span class="cell-sub">${
                row.owner_type
              }${row.verification_level ? ` · ${row.verification_level}` : ""}${
                row.owner_status && row.owner_status !== "active" ? ` · ${row.owner_status}` : ""
              }</span>`,
          },
          { label: "Total", align: "right", cell: (row) => `${ui.money(row.total)} EGP` },
          { label: "Held", align: "right", cell: (row) => `${ui.money(row.held)} EGP` },
          { label: "Available", align: "right", cellClass: () => "strong", cell: (row) => `${ui.money(row.available)} EGP` },
          {
            label: "Open holds",
            align: "right",
            cell: (row) =>
              row.holds.length
                ? ui.html`<span class="pill warn"><span class="dot"></span>${ui.integer(
                    row.holds.length,
                  )}</span>`
                : ui.html`<span class="muted">None</span>`,
          },
        ],
        rows: page.items,
        clickable: true,
        rowAttrs: (row) => `data-wallet="${ui.esc(row.id)}"`,
      }),
    );

    holder.querySelector("tbody").addEventListener("click", (event) => {
      const row = event.target.closest("tr[data-wallet]");
      if (!row) return;
      const wallet = page.items.find((item) => item.id === row.dataset.wallet);
      if (wallet) openWalletDetail(wallet);
    });
  } catch (error) {
    if (!ctx.isCurrent()) return;
    root.querySelector("#wallets").innerHTML = ui.toHtml(
      ui.errorBlock({ title: "Wallets could not load", body: error.message }),
    );
    root
      .querySelector('[data-action="retry"]')
      .addEventListener("click", () => ctx.refresh());
  }
}

async function openWalletDetail(wallet) {
  const drawer = ui.openDrawer({
    title: `Wallet ${ui.shortId(wallet.id, 12)}`,
    subtitle: `${wallet.owner_type} · ${ui.shortId(wallet.owner_id, 12)}`,
    body: ui.html`
      <div class="detail-grid">
        <div class="detail-item"><div class="k">Total</div><div class="v">${ui.money(wallet.total)} EGP</div></div>
        <div class="detail-item"><div class="k">Held</div><div class="v">${ui.money(wallet.held)} EGP</div></div>
        <div class="detail-item"><div class="k">Available</div><div class="v">${ui.money(wallet.available)} EGP</div></div>
        <div class="detail-item"><div class="k">Currency</div><div class="v">${wallet.currency}</div></div>
      </div>
      <section>
        <div class="section-title">Open holds</div>
        ${
          wallet.holds.length
            ? ui.dataTable({
                columns: [
                  { label: "Payment", cellClass: () => "mono", cell: (row) => row.reference || ui.shortId(row.payment_id, 12) },
                  { label: "Amount", align: "right", cell: (row) => `${ui.money(row.amount)} EGP` },
                  { label: "Opened (UTC)", align: "right", cell: (row) => ui.fmtDateTime(row.opened_at) },
                ],
                rows: wallet.holds,
              })
            : ui.emptyBlock({
                title: "No open holds",
                body: "Every hold on this wallet has been captured or released.",
              })
        }
      </section>
      <section>
        <div class="section-title">Ledger, newest last</div>
        <div id="ledger">${ui.skeletonTable(4, 3)}</div>
      </section>`,
  });

  try {
    const entries = await api.request(`/wallets/${encodeURIComponent(wallet.id)}/ledger`);
    const recent = entries.slice(-12).reverse();
    const holder = document.querySelector("#ledger");
    if (!holder) return;
    holder.innerHTML = ui.toHtml(
      recent.length
        ? ui.dataTable({
            columns: [
              { label: "Entry", cell: (row) => ui.html`<span class="mono">${row.entry_type}</span>` },
              {
                label: "Source",
                cell: (row) =>
                  row.funding_source_reference
                    ? ui.html`<span class="mono">${row.funding_source_reference}</span>`
                    : ui.html`<span class="muted">—</span>`,
              },
              { label: "Amount", align: "right", cell: (row) => `${ui.money(row.amount)} EGP` },
              { label: "When (UTC)", align: "right", cell: (row) => ui.fmtDateTime(row.created_at) },
            ],
            rows: recent,
          })
        : ui.emptyBlock({ title: "Empty ledger", body: "Nothing has moved in this wallet yet." }),
    );
  } catch (error) {
    const holder = document.querySelector("#ledger");
    if (holder) {
      holder.innerHTML = ui.toHtml(ui.errorBlock({ title: "Ledger unavailable", body: error.message }));
    }
  }
  return drawer;
}
