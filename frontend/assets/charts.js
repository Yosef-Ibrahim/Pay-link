// Charts drawn by hand: a donut ring in SVG and horizontal bars in CSS.
// No chart library, no canvas.

import { html, raw, num, percent, integer } from "./ui.js";

export function donutChart(segments, { total, centerLabel = "payments", size = 148, thickness = 16 }) {
  const visible = segments.filter((segment) => num(segment.value) > 0);
  const sum = num(total) || visible.reduce((acc, segment) => acc + (num(segment.value) || 0), 0);
  const radius = (size - thickness) / 2;
  const circumference = 2 * Math.PI * radius;
  const center = size / 2;

  let offset = 0;
  const rings = visible.map((segment) => {
    const value = num(segment.value) || 0;
    const length = sum ? (value / sum) * circumference : 0;
    const ring = `<circle cx="${center}" cy="${center}" r="${radius}" fill="none" stroke="${
      segment.color
    }" stroke-width="${thickness}" stroke-dasharray="${length.toFixed(2)} ${(
      circumference - length
    ).toFixed(2)}" stroke-dashoffset="${(-offset).toFixed(2)}"></circle>`;
    offset += length;
    return ring;
  });

  const track = `<circle cx="${center}" cy="${center}" r="${radius}" fill="none" stroke="#f1f3f7" stroke-width="${thickness}"></circle>`;
  const ringMarkup = sum
    ? `<g transform="rotate(-90 ${center} ${center})">${rings.join("")}</g>`
    : "";

  const legend = segments.map(
    (segment) => html`<div class="legend-row">
      <span class="swatch" style="background:${segment.color}"></span>
      <span class="legend-label">${segment.label}</span>
      <span class="legend-value">${integer(segment.value)}</span>
      <span class="legend-pct">${percent(segment.value, sum)}</span>
    </div>`,
  );

  return html`<div class="donut">
    <svg viewBox="0 0 ${size} ${size}" role="img" aria-label="Payments by state">
      ${raw(track)}${raw(ringMarkup)}
      <text x="${center}" y="${center - 2}" text-anchor="middle" font-size="22" font-weight="650" fill="#0e1726">${integer(sum)}</text>
      <text x="${center}" y="${center + 16}" text-anchor="middle" font-size="10.5" fill="#6b7688" letter-spacing="0.06em">${String(
        centerLabel,
      ).toUpperCase()}</text>
    </svg>
    <div class="legend">${legend}</div>
  </div>`;
}

export function hbars(items, { color = "#dc2626" } = {}) {
  const max = items.reduce((acc, item) => Math.max(acc, num(item.value) || 0), 0) || 1;
  const rows = items.map(
    (item) => html`<div class="hbar-row">
      <span class="hbar-label" title="${item.label}">${item.label}</span>
      <span class="hbar-track"><span class="hbar-fill" style="width:${Math.max(
        4,
        ((num(item.value) || 0) / max) * 100,
      ).toFixed(1)}%;background:${color}"></span></span>
      <span class="hbar-value">${integer(item.value)}</span>
    </div>`,
  );
  return html`<div class="hbars">${rows}</div>`;
}
