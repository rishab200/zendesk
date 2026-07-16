const form = document.querySelector("#filters");
const errorBox = document.querySelector("#error");
const themeToggle = document.querySelector("#themeToggle");
const exportButtons = document.querySelectorAll("[data-export]");
const syncButtons = document.querySelectorAll("[data-sync]");
const syncStatus = document.querySelector("#syncStatus");
const charts = {};
let currentDashboard = null;
let syncPollTimer = null;

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  themeToggle.textContent = theme === "dark" ? "Light" : "Dark";
  themeToggle.setAttribute(
    "aria-label",
    theme === "dark" ? "Switch to light mode" : "Switch to dark mode"
  );
  localStorage.setItem("dashboard-theme", theme);
}

function initialTheme() {
  const saved = localStorage.getItem("dashboard-theme");
  if (saved) {
    return saved;
  }
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function cssColor(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function number(value, digits = 0) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return "-";
  }
  return Number(value).toLocaleString(undefined, {
    maximumFractionDigits: digits,
    minimumFractionDigits: digits
  });
}

function durationHours(hours) {
    if (!hours || isNaN(hours)) return "0 mins";

    const totalMinutes = Math.round(hours * 60);

    if (totalMinutes < 60) {
        return `${totalMinutes} mins`;
    }

    const hrs = Math.floor(totalMinutes / 60);
    const mins = totalMinutes % 60;

    if (mins === 0) {
        return `${hrs} hr${hrs > 1 ? "s" : ""}`;
    }

    return `${hrs} hr${hrs > 1 ? "s" : ""} ${mins} mins`;
}

function setText(id, value) {
  const element = document.querySelector(`#${id}`);
  if (element) {
    element.textContent = value;
  }
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    "\"": "&quot;",
    "'": "&#39;"
  }[character]));
}

function displayLabel(value) {
  return String(value)
    .replace(/_/g, " ")
    .replace(/\b\w/g, (character) => character.toUpperCase());
}

function slaValue(data) {
  const sla = data.sla_breach_rate || {};
  return sla.breached ?? sla.true ?? sla.True ?? 0;
}

function localDateString(date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function localDateTimeString(date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  const hours = String(date.getHours()).padStart(2, "0");
  const minutes = String(date.getMinutes()).padStart(2, "0");
  const seconds = String(date.getSeconds()).padStart(2, "0");
  const offsetMinutes = -date.getTimezoneOffset();
  const sign = offsetMinutes >= 0 ? "+" : "-";
  const offsetHours = String(Math.floor(Math.abs(offsetMinutes) / 60)).padStart(2, "0");
  const offsetRemainder = String(Math.abs(offsetMinutes) % 60).padStart(2, "0");
  return `${year}-${month}-${day}T${hours}:${minutes}:${seconds}${sign}${offsetHours}:${offsetRemainder}`;
}

function utcDateTimeString(date) {
  return date.toISOString().replace(/\.\d{3}Z$/, "Z");
}

function queryString() {
  const params = new URLSearchParams();
  const now = new Date();
  const today = localDateString(now);
  const formData = new FormData(form);
  const startDate = formData.get("start_date");
  const endDate = formData.get("end_date");

  formData.forEach((value, key) => {
    if (value) {
      params.set(key, value);
    }
  });

  if (startDate === today && endDate === today) {
    const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0);
    params.set("start_date", localDateTimeString(startOfToday));
    params.set("end_date", utcDateTimeString(now));
  }

  return params.toString();
}

async function loadDashboard() {
  errorBox.hidden = true;
  const qs = queryString();
  const response = await fetch(`/dashboard${qs ? `?${qs}` : ""}`);

  if (!response.ok) {
    throw new Error(await response.text());
  }

  const data = await response.json();
  renderDashboard(data);
}

function renderDashboard(data) {
  currentDashboard = data;
  setText("totalTickets", number(data.total_tickets));
  setText("avgResolution", durationHours(data.avg_resolution_time));
  setText("csat", `${number(data.csat, 1)}%`);
  setText("slaBreach", `${number(slaValue(data), 1)}%`);

  renderBarChart("statusChart", data.tickets_by_status || {}, cssColor("--green"));
  renderPieChart("channelChart", "channelLegend", data.channel_distribution || {});
  renderHorizontalBarChart(
    "avgResolutionByChannelChart",
    data.avg_resolution_time_by_channel || {},
    cssColor("--amber"),
    "h",
    1,
    durationHours
  );
  renderLineChart("weeklyChart", data.weekly_trends || {}, cssColor("--green"));
  renderLineChart("monthlyChart", data.monthly_trends || {}, cssColor("--amber"));
  renderChannelStatus(data.status_wise_channel_distribution || {});
  renderGroupAssigneeStatus(data.status_wise_group_assignee_distribution || {});
}

function renderBars(id, values, color) {
  renderValueBars(id, values, color);
}

function chartPalette() {
  return [
    cssColor("--blue"),
    cssColor("--green"),
    cssColor("--amber"),
    cssColor("--violet"),
    cssColor("--pink"),
    cssColor("--cyan"),
    cssColor("--lime"),
    cssColor("--red")
  ];
}

function chartHeight(canvas, fallback) {
  return Number(canvas && canvas.dataset && canvas.dataset.chartHeight) || fallback;
}

function renderPieChart(canvasId, legendId, values) {
  const canvas = document.querySelector(`#${canvasId}`);
  const legend = document.querySelector(`#${legendId}`);
  const tooltip = document.querySelector("#channelTooltip");
  if (!canvas || !legend) {
    return;
  }

  const entries = Object.entries(values)
    .map(([label, value]) => [label, Number(value)])
    .filter((entry) => Number.isFinite(entry[1]) && entry[1] > 0)
    .sort((a, b) => b[1] - a[1]);
  const total = entries.reduce((sum, entry) => sum + entry[1], 0);
  const colors = chartPalette();
  const ctx = canvas.getContext("2d");
  const rect = canvas.getBoundingClientRect();
  const scale = window.devicePixelRatio || 1;
  const desiredHeight = chartHeight(canvas, 260);
  canvas.width = Math.max(320, rect.width) * scale;
  canvas.height = desiredHeight * scale;
  ctx.scale(scale, scale);

  const width = canvas.width / scale;
  const height = canvas.height / scale;
  const centerX = width / 2;
  const centerY = height / 2;
  const radius = Math.min(width, height) * 0.34;
  const innerRadius = radius * 0.56;

  ctx.clearRect(0, 0, width, height);

  if (!entries.length || total <= 0) {
    ctx.fillStyle = cssColor("--muted");
    ctx.font = "13px Segoe UI, Arial";
    ctx.fillText("No channel data", 18, height / 2);
    legend.innerHTML = "";
    return;
  }

  const state = charts[canvasId] || {};
  charts[canvasId] = {
    ...state,
    centerX,
    centerY,
    colors,
    entries,
    height,
    hoveredIndex: state.hoveredIndex ?? null,
    innerRadius,
    radius,
    total,
    width
  };

  drawPieChart(ctx, charts[canvasId]);
  bindPieEvents(canvas, canvasId, tooltip);

  legend.innerHTML = entries.map(([label, value], index) => {
    const percent = (value / total) * 100;
    const safeLabel = escapeHtml(displayLabel(label));
    return `
      <button class="legend-item" type="button" data-channel-index="${index}" title="${safeLabel}">
        <span class="legend-swatch" style="background: ${colors[index % colors.length]};"></span>
        <span class="legend-label">${safeLabel}</span>
        <span class="legend-value">${number(value)} (${number(percent, 1)}%)</span>
      </button>
    `;
  }).join("");

  legend.querySelectorAll("[data-channel-index]").forEach((item) => {
    item.addEventListener("mouseenter", () => {
      charts[canvasId].hoveredIndex = Number(item.dataset.channelIndex);
      drawPieChart(canvas.getContext("2d"), charts[canvasId]);
    });
    item.addEventListener("mouseleave", () => {
      charts[canvasId].hoveredIndex = null;
      drawPieChart(canvas.getContext("2d"), charts[canvasId]);
    });
  });
}

function drawPieChart(ctx, state) {
  const { centerX, centerY, colors, entries, height, hoveredIndex, innerRadius, radius, total, width } = state;
  ctx.clearRect(0, 0, width, height);

  ctx.save();
  ctx.shadowColor = cssColor("--shadow");
  ctx.shadowBlur = 20;
  ctx.shadowOffsetY = 10;
  ctx.beginPath();
  ctx.arc(centerX, centerY, radius + 3, 0, Math.PI * 2);
  ctx.fillStyle = cssColor("--surface");
  ctx.fill();
  ctx.restore();

  let startAngle = -Math.PI / 2;
  entries.forEach(([label, value], index) => {
    const sliceAngle = (value / total) * Math.PI * 2;
    const endAngle = startAngle + sliceAngle;
    const isHovered = index === hoveredIndex;
    const midAngle = startAngle + sliceAngle / 2;
    const offset = isHovered ? 8 : 0;
    const sliceCenterX = centerX + Math.cos(midAngle) * offset;
    const sliceCenterY = centerY + Math.sin(midAngle) * offset;
    const color = colors[index % colors.length];
    const gradient = ctx.createRadialGradient(sliceCenterX, sliceCenterY, innerRadius, sliceCenterX, sliceCenterY, radius);
    gradient.addColorStop(0, color);
    gradient.addColorStop(1, shadeColor(color, -18));

    ctx.beginPath();
    ctx.arc(sliceCenterX, sliceCenterY, radius, startAngle, endAngle);
    ctx.arc(sliceCenterX, sliceCenterY, innerRadius, endAngle, startAngle, true);
    ctx.closePath();
    ctx.fillStyle = gradient;
    ctx.fill();

    ctx.strokeStyle = cssColor("--surface");
    ctx.lineWidth = isHovered ? 5 : 3;
    ctx.stroke();

    if (value / total >= 0.08) {
      const labelX = sliceCenterX + Math.cos(midAngle) * radius * 0.75;
      const labelY = sliceCenterY + Math.sin(midAngle) * radius * 0.75;
      const labelText = `${Math.round((value / total) * 100)}%`;

      ctx.fillStyle = "#ffffff";
      ctx.font = "700 13px Segoe UI, Arial";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(labelText, labelX, labelY);
    }

    startAngle = endAngle;
  });

  ctx.beginPath();
  ctx.arc(centerX, centerY, innerRadius - 3, 0, Math.PI * 2);
  ctx.fillStyle = cssColor("--surface");
  ctx.fill();

  ctx.fillStyle = cssColor("--muted");
  ctx.font = "700 11px Segoe UI, Arial";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText("TOTAL", centerX, centerY - 13);

  ctx.fillStyle = cssColor("--ink");
  ctx.font = "800 25px Segoe UI, Arial";
  ctx.fillText(number(total), centerX, centerY + 12);
}

function bindPieEvents(canvas, canvasId, tooltip) {
  if (charts[canvasId].eventsBound) {
    return;
  }

  canvas.addEventListener("mousemove", (event) => {
    const state = charts[canvasId];
    if (!state) {
      return;
    }

    const rect = canvas.getBoundingClientRect();
    const x = event.clientX - rect.left;
    const y = event.clientY - rect.top;
    const index = pieSliceAtPoint(state, x, y);
    state.hoveredIndex = index;
    drawPieChart(canvas.getContext("2d"), state);

    if (tooltip && index !== null) {
      const [label, value] = state.entries[index];
      const percent = (value / state.total) * 100;
      tooltip.innerHTML = `<strong>${escapeHtml(displayLabel(label))}</strong><span>${number(value)} tickets - ${number(percent, 1)}%</span>`;
      tooltip.style.left = `${x}px`;
      tooltip.style.top = `${y}px`;
      tooltip.hidden = false;
    } else if (tooltip) {
      tooltip.hidden = true;
    }
  });

  canvas.addEventListener("mouseleave", () => {
    const state = charts[canvasId];
    if (!state) {
      return;
    }
    state.hoveredIndex = null;
    drawPieChart(canvas.getContext("2d"), state);
    if (tooltip) {
      tooltip.hidden = true;
    }
  });

  charts[canvasId].eventsBound = true;
}

function pieSliceAtPoint(state, x, y) {
  const dx = x - state.centerX;
  const dy = y - state.centerY;
  const distance = Math.sqrt(dx * dx + dy * dy);
  if (distance < state.innerRadius || distance > state.radius + 12) {
    return null;
  }

  let angle = Math.atan2(dy, dx) + Math.PI / 2;
  if (angle < 0) {
    angle += Math.PI * 2;
  }

  let start = 0;
  for (let index = 0; index < state.entries.length; index += 1) {
    const slice = (state.entries[index][1] / state.total) * Math.PI * 2;
    if (angle >= start && angle <= start + slice) {
      return index;
    }
    start += slice;
  }
  return null;
}

function shadeColor(hex, percent) {
  const value = hex.replace("#", "");
  if (value.length !== 6) {
    return hex;
  }

  const amount = Math.round(2.55 * percent);
  const red = Math.max(0, Math.min(255, parseInt(value.slice(0, 2), 16) + amount));
  const green = Math.max(0, Math.min(255, parseInt(value.slice(2, 4), 16) + amount));
  const blue = Math.max(0, Math.min(255, parseInt(value.slice(4, 6), 16) + amount));
  return `#${[red, green, blue].map((channel) => channel.toString(16).padStart(2, "0")).join("")}`;
}

function renderValueBars(id, values, color, suffix = "", digits = 0) {
  const root = document.querySelector(`#${id}`);
  if (!root) {
    return;
  }

  const entries = Object.entries(values).sort((a, b) => b[1] - a[1]);
  const max = Math.max(...entries.map((entry) => Number(entry[1])), 1);

  if (!entries.length) {
    root.innerHTML = `<div class="empty-state">No data</div>`;
    return;
  }

  root.innerHTML = entries.map(([label, value]) => `
    <div class="bar-row">
      <div class="bar-meta">
        <strong>${label}</strong>
        <span>${number(value, digits)}${suffix}</span>
      </div>
      <div class="track">
        <div class="fill" style="width: ${(value / max) * 100}%; background: ${color};"></div>
      </div>
    </div>
  `).join("");
}

function renderLineChart(id, trend, color) {
  const canvas = document.querySelector(`#${id}`);
  if (!canvas) {
    return;
  }

  const ctx = canvas.getContext("2d");
  const rect = canvas.getBoundingClientRect();
  const scale = window.devicePixelRatio || 1;
  const desiredHeight = chartHeight(canvas, 260);
  canvas.width = Math.max(320, rect.width) * scale;
  canvas.height = desiredHeight * scale;
  ctx.scale(scale, scale);

  const width = canvas.width / scale;
  const height = canvas.height / scale;
  const padding = { top: 16, right: 18, bottom: 42, left: 52 };
  const dates = trend.dates || [];
  const rawValues = trend.values || [];
  const points = rawValues
    .map((value, index) => ({ value, index }))
    .filter((point) => point.value !== null && point.value !== undefined);

  ctx.clearRect(0, 0, width, height);
  drawGrid(ctx, width, height, padding);

  if (!points.length) {
    ctx.fillStyle = cssColor("--muted");
    ctx.font = "13px Segoe UI, Arial";
    ctx.fillText("No trend data", padding.left, height / 2);
    return;
  }

  const values = points.map((point) => Number(point.value));
  const min = Math.min(...values);
  const max = Math.max(...values);
  const range = max - min || 1;
  const plotWidth = width - padding.left - padding.right;
  const plotHeight = height - padding.top - padding.bottom;

  const xFor = (index) => padding.left + (dates.length <= 1 ? 0 : (index / (dates.length - 1)) * plotWidth);
  const yFor = (value) => padding.top + (1 - ((value - min) / range)) * plotHeight;

  ctx.beginPath();
  points.forEach((point, i) => {
    const x = xFor(point.index);
    const y = yFor(Number(point.value));
    if (i === 0) {
      ctx.moveTo(x, y);
    } else {
      ctx.lineTo(x, y);
    }
  });
  ctx.strokeStyle = color;
  ctx.lineWidth = 3;
  ctx.stroke();

  points.forEach((point) => {
    ctx.beginPath();
    ctx.arc(xFor(point.index), yFor(Number(point.value)), 3.5, 0, Math.PI * 2);
    ctx.fillStyle = color;
    ctx.fill();
  });

  ctx.fillStyle = cssColor("--muted");
  ctx.font = "12px Segoe UI, Arial";
  ctx.fillText(number(max, 0), 8, padding.top + 4);
  ctx.fillText(number(min, 0), 8, height - padding.bottom + 4);

  const first = dates[0] || "";
  const last = dates[dates.length - 1] || "";
  ctx.fillText(first, padding.left, height - 14);
  const lastWidth = ctx.measureText(last).width;
  ctx.fillText(last, width - padding.right - lastWidth, height - 14);
}

function renderBarChart(id, values, color) {
  const canvas = document.querySelector(`#${id}`);
  if (!canvas) {
    return;
  }

  const ctx = canvas.getContext("2d");
  const rect = canvas.getBoundingClientRect();
  const scale = window.devicePixelRatio || 1;
  const desiredHeight = chartHeight(canvas, 260);
  canvas.width = Math.max(320, rect.width) * scale;
  canvas.height = desiredHeight * scale;
  ctx.scale(scale, scale);

  const width = canvas.width / scale;
  const height = canvas.height / scale;
  const padding = { top: 18, right: 18, bottom: 52, left: 46 };
  const entries = Object.entries(values).sort((a, b) => b[1] - a[1]);
  const max = Math.max(...entries.map((entry) => Number(entry[1])), 1);
  const plotWidth = width - padding.left - padding.right;
  const plotHeight = height - padding.top - padding.bottom;

  ctx.clearRect(0, 0, width, height);
  drawGrid(ctx, width, height, padding);

  if (!entries.length) {
    ctx.fillStyle = cssColor("--muted");
    ctx.font = "13px Segoe UI, Arial";
    ctx.fillText("No status data", padding.left, height / 2);
    return;
  }

  const gap = Math.min(18, plotWidth / entries.length * 0.22);
  const barWidth = Math.max(28, (plotWidth - gap * (entries.length - 1)) / entries.length);

  ctx.fillStyle = cssColor("--muted");
  ctx.font = "12px Segoe UI, Arial";
  ctx.fillText(number(max), 8, padding.top + 4);
  ctx.fillText("0", 8, height - padding.bottom + 4);

  entries.forEach(([label, rawValue], index) => {
    const value = Number(rawValue);
    const barHeight = (value / max) * plotHeight;
    const x = padding.left + index * (barWidth + gap);
    const y = padding.top + plotHeight - barHeight;

    ctx.fillStyle = color;
    ctx.fillRect(x, y, barWidth, barHeight);

    ctx.fillStyle = cssColor("--ink");
    ctx.font = "700 12px Segoe UI, Arial";
    const valueText = number(value);
    ctx.fillText(valueText, x + (barWidth - ctx.measureText(valueText).width) / 2, y - 7);

    ctx.fillStyle = cssColor("--muted");
    ctx.font = "12px Segoe UI, Arial";
    const labelText = label.length > 11 ? `${label.slice(0, 10)}...` : label;
    ctx.fillText(labelText, x + (barWidth - ctx.measureText(labelText).width) / 2, height - 22);
  });
}

function renderHorizontalBarChart(id, values, color, suffix = "", digits = 0, valueFormatter = null) {
  const canvas = document.querySelector(`#${id}`);
  if (!canvas) {
    return;
  }

  const ctx = canvas.getContext("2d");
  const rect = canvas.getBoundingClientRect();
  const scale = window.devicePixelRatio || 1;
  const desiredHeight = chartHeight(canvas, 300);
  canvas.width = Math.max(320, rect.width) * scale;
  canvas.height = desiredHeight * scale;
  ctx.scale(scale, scale);

  const width = canvas.width / scale;
  const height = canvas.height / scale;
  const entries = Object.entries(values)
    .map(([label, value]) => [displayLabel(label), Number(value)])
    .filter((entry) => Number.isFinite(entry[1]))
    .sort((a, b) => b[1] - a[1]);
  const padding = { top: 18, right: 74, bottom: 28, left: Math.min(190, Math.max(118, width * 0.28)) };
  const plotWidth = width - padding.left - padding.right;
  const max = Math.max(...entries.map((entry) => entry[1]), 1);

  ctx.clearRect(0, 0, width, height);

  if (!entries.length) {
    ctx.fillStyle = cssColor("--muted");
    ctx.font = "13px Segoe UI, Arial";
    ctx.fillText("No resolution data", padding.left, height / 2);
    return;
  }

  drawGrid(ctx, width, height, padding);

  const rowHeight = (height - padding.top - padding.bottom) / entries.length;
  const barHeight = Math.min(24, rowHeight * 0.48);

  entries.forEach(([label, value], index) => {
    const y = padding.top + index * rowHeight + (rowHeight - barHeight) / 2;
    const barWidth = (value / max) * plotWidth;

    ctx.fillStyle = cssColor("--track");
    roundRect(ctx, padding.left, y, plotWidth, barHeight, 7);
    ctx.fill();

    ctx.fillStyle = color;
    roundRect(ctx, padding.left, y, Math.max(barWidth, value > 0 ? 4 : 0), barHeight, 7);
    ctx.fill();

    ctx.fillStyle = cssColor("--ink");
    ctx.font = "700 12px Segoe UI, Arial";
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    const clippedLabel = fitText(ctx, label, padding.left - 18);
    ctx.fillText(clippedLabel, padding.left - 12, y + barHeight / 2);

    ctx.fillStyle = cssColor("--muted");
    ctx.font = "700 12px Segoe UI, Arial";
    ctx.textAlign = "left";
    const displayValue = valueFormatter ? valueFormatter(value) : `${number(value, digits)}${suffix}`;
    ctx.fillText(displayValue, padding.left + barWidth + 10, y + barHeight / 2);
  });

  ctx.fillStyle = cssColor("--muted");
  ctx.font = "12px Segoe UI, Arial";
  ctx.textAlign = "left";
  ctx.textBaseline = "alphabetic";
  ctx.fillText("0", padding.left, height - 8);
  ctx.textAlign = "right";
  const maxLabel = valueFormatter ? valueFormatter(max) : `${number(max, digits)}${suffix}`;
  ctx.fillText(maxLabel, width - padding.right, height - 8);
}

function roundRect(ctx, x, y, width, height, radius) {
  const safeRadius = Math.min(radius, width / 2, height / 2);
  ctx.beginPath();
  ctx.moveTo(x + safeRadius, y);
  ctx.arcTo(x + width, y, x + width, y + height, safeRadius);
  ctx.arcTo(x + width, y + height, x, y + height, safeRadius);
  ctx.arcTo(x, y + height, x, y, safeRadius);
  ctx.arcTo(x, y, x + width, y, safeRadius);
  ctx.closePath();
}

function fitText(ctx, text, maxWidth) {
  if (ctx.measureText(text).width <= maxWidth) {
    return text;
  }

  let clipped = text;
  while (clipped.length > 3 && ctx.measureText(`${clipped}...`).width > maxWidth) {
    clipped = clipped.slice(0, -1);
  }
  return `${clipped}...`;
}

function drawGrid(ctx, width, height, padding) {
  ctx.strokeStyle = cssColor("--track");
  ctx.lineWidth = 1;
  for (let i = 0; i <= 4; i += 1) {
    const y = padding.top + ((height - padding.top - padding.bottom) / 4) * i;
    ctx.beginPath();
    ctx.moveTo(padding.left, y);
    ctx.lineTo(width - padding.right, y);
    ctx.stroke();
  }
}

function renderStatusTable(data, headSelector, bodySelector, firstColumnLabel, options = {}) {
  const head = document.querySelector(headSelector);
  const body = document.querySelector(bodySelector);
  if (!head || !body) {
    return;
  }

  const statuses = Array.from(new Set(
    Object.values(data).reduce((allStatuses, row) => allStatuses.concat(Object.keys(row)), [])
  ));

  const rows = Object.entries(data);
  const totalRow = statuses.reduce((totals, status) => {
    totals[status] = rows.reduce((sum, [, row]) => sum + Number(row[status] || 0), 0);
    return totals;
  }, {});

  head.innerHTML = `<tr><th>${firstColumnLabel}</th>${statuses.map((status) => `<th>${escapeHtml(status)}</th>`).join("")}</tr>`;
  body.innerHTML = rows.map(([label, row]) => `
    <tr>
      <td>${escapeHtml(label)}</td>
      ${statuses.map((status) => `<td>${number(row[status] || 0)}</td>`).join("")}
    </tr>
  `).join("") + (options.showTotals && rows.length ? `
    <tr class="total-row">
      <td>Total</td>
      ${statuses.map((status) => `<td>${number(totalRow[status] || 0)}</td>`).join("")}
    </tr>
  ` : "");
}

function renderChannelStatus(data) {
  renderStatusTable(data, "#channelStatusHead", "#channelStatusBody", "Channel", { showTotals: true });
}

function renderGroupAssigneeStatus(data) {
  renderStatusTable(data, "#groupAssigneeStatusHead", "#groupAssigneeStatusBody", "Group / Assignee");
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  loadDashboard().catch(showError);
});

themeToggle.addEventListener("click", () => {
  const nextTheme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  applyTheme(nextTheme);
  if (currentDashboard) {
    renderDashboard(currentDashboard);
  }
});

window.addEventListener("resize", () => {
  clearTimeout(charts.resizeTimer);
  charts.resizeTimer = setTimeout(() => loadDashboard().catch(showError), 150);
});

function showError(error) {
  errorBox.textContent = error.message;
  errorBox.hidden = false;
}

function setSyncButtonsDisabled(disabled) {
  syncButtons.forEach((button) => {
    button.disabled = disabled;
  });
}

function renderSyncStatus(status) {
  if (!syncStatus) {
    return;
  }

  const count = number(status.tickets_count || 0);
  syncStatus.textContent = status.is_syncing
    ? `Syncing... ${count} tickets saved locally`
    : `${count} tickets saved locally`;
  setSyncButtonsDisabled(Boolean(status.is_syncing));
}

async function loadSyncStatus() {
  const response = await fetch("/sync/status");
  if (!response.ok) {
    throw new Error(await response.text());
  }
  const status = await response.json();
  renderSyncStatus(status);

  // Also load comments status
  await loadCommentsStatus();

  if (status.is_syncing || (currentCommentsStatus && currentCommentsStatus.comments_syncing)) {
    clearTimeout(syncPollTimer);
    syncPollTimer = setTimeout(() => {
      loadSyncStatus()
        .then(loadDashboard)
        .catch(showError);
    }, 2500);
  } else {
    clearTimeout(syncPollTimer);
  }
}

let currentCommentsStatus = null;
async function loadCommentsStatus() {
  const response = await fetch("/sync/comments/status");
  if (!response.ok) return;
  const status = await response.json();
  currentCommentsStatus = status;
  renderCommentsStatus(status);
}

function renderCommentsStatus(status) {
  const el = document.querySelector("#commentsStatus");
  const btn = document.querySelector("#commentsSyncBtn");
  if (!el || !btn) return;

  const count = number(status.comments_count || 0);
  if (status.comments_syncing) {
    el.textContent = `| Fetching bodies... (${count} saved)`;
    el.style.color = "var(--blue)";
    btn.disabled = true;
    btn.textContent = "Syncing...";
  } else {
    el.textContent = `| ${count} bodies cached`;
    el.style.color = "var(--muted)";
    btn.disabled = false;
    btn.textContent = "Sync comments";
  }
}

async function startSync(type) {
  errorBox.hidden = true;
  const options = { method: type === "clear" ? "DELETE" : "POST" };
  const path = type === "clear" ? "/sync" : `/sync/${type}`;
  const response = await fetch(path, options);

  if (!response.ok) {
    throw new Error(await response.text());
  }

  await loadSyncStatus();
  await loadDashboard();
}

function exportUrl(type) {
  const qs = queryString();
  const path = type === "conversations" ? "/export/conversations" : `/export/${type}`;
  return `${path}${qs ? `?${qs}` : ""}`;
}

exportButtons.forEach((button) => {
  button.addEventListener("click", () => {
    window.location.href = exportUrl(button.dataset.export);
  });
});

syncButtons.forEach((button) => {
  button.addEventListener("click", () => {
    startSync(button.dataset.sync).catch(showError);
  });
});

applyTheme(initialTheme());
loadDashboard().catch(showError);
loadSyncStatus().catch(showError);
