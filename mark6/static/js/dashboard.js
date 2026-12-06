/* =====================================================================
   AIIPO - MARK6 dashboard
   Sidebar app with hash routing. Company-first views (overview, IPO
   directory, company cockpit drawer) and market-comparison views
   (accuracy lab, heatmap, variance, timeline, filings, reports).
   The same script runs the public viewer and the admin console:
   window.IPOWATCH_ADMIN decides whether edit / crawl / sync controls
   are rendered. All scraped text is HTML-escaped.
   ===================================================================== */
"use strict";

// ---------------------------------------------------------------------
// Utilities
// ---------------------------------------------------------------------
const $ = (id) => document.getElementById(id);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const safeUrl = (u, fallback = "#") => (typeof u === "string" && /^https?:\/\//i.test(u.trim()) ? esc(u.trim()) : fallback);
const isNum = (v) => v !== null && v !== undefined && v !== "" && !isNaN(Number(v));
const n = (v) => (isNum(v) ? Number(v) : null);

const fmtNum = (v, d = 2) => (isNum(v) ? Number(v).toLocaleString("en-IN", { maximumFractionDigits: d, minimumFractionDigits: 0 }) : "--");
const fmtInr = (v, d = 2) => (isNum(v) && Number(v) !== 0 ? "₹" + fmtNum(v, d) : "--");
const fmtCr = (v) => (isNum(v) && Number(v) !== 0 ? "₹" + fmtNum(v, 2) + " Cr" : "--");
const fmtX = (v) => (isNum(v) ? fmtNum(v, 2) + "x" : "--");
const fmtPct = (v, d = 2, signed = true) => {
  if (!isNum(v)) return "--";
  const x = Number(v);
  return (signed && x > 0 ? "+" : "") + x.toFixed(d) + "%";
};
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const parseISO = (s) => {
  if (!s || typeof s !== "string") return null;
  const m = s.match(/^(\d{4})-(\d{2})-(\d{2})/);
  return m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : null;
};
const fmtDate = (s) => {
  const d = parseISO(s);
  return d ? `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}` : (s || "--");
};
const fmtDateShort = (s) => {
  const d = parseISO(s);
  return d ? `${d.getDate()} ${MONTHS[d.getMonth()]}` : (s || "--");
};
const today = () => { const t = new Date(); t.setHours(0, 0, 0, 0); return t; };
const daysFromToday = (s) => { const d = parseISO(s); return d ? Math.round((d - today()) / 86400000) : null; };
const relLabel = (s) => {
  const k = daysFromToday(s);
  if (k === null) return "";
  if (k === 0) return "today";
  if (k === 1) return "tomorrow";
  if (k === -1) return "yesterday";
  return k > 0 ? `in ${k} days` : `${-k} days ago`;
};
const gainCls = (v) => (!isNum(v) ? "flat" : Number(v) > 0 ? "up" : Number(v) < 0 ? "down" : "flat");
const gainHtml = (v, d = 2) => `<span class="gain ${gainCls(v)}">${fmtPct(v, d)}</span>`;
const statusBadge = (s) => `badge ${s === "Upcoming" ? "badge-blue" : s === "Open" ? "badge-green" : "badge-purple"}`;
const segBadge = (seg) => (seg === "SME" ? `<span class="badge badge-sme">SME</span>` : `<span class="badge badge-mainboard">Mainboard</span>`);
const priceBand = (p) => (n(p.price_band_max) ? (n(p.price_band_min) && p.price_band_min !== p.price_band_max ? `₹${fmtNum(p.price_band_min)} – ₹${fmtNum(p.price_band_max)}` : `₹${fmtNum(p.price_band_max)}`) : "TBA");
const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const IS_ADMIN = window.IPOWATCH_ADMIN === true;
const adminOnly = (html) => (IS_ADMIN ? html : "");

const PLATFORM_VARS = { InvestorGain: "--series-1", IPOWatch: "--series-2", IPOPremium: "--series-3" };
const platformColor = (name) => cssVar(PLATFORM_VARS[name] || "--muted");
const platformDot = (name) => `<span class="platform-dot" style="background:${platformColor(name)}"></span>`;
const platformLink = (name) => `<span class="platform-clickable" data-platform="${esc(name)}" title="Open ${esc(name)} accuracy forensics">${platformDot(name)}${esc(name)}</span>`;
const cockpitLink = (sym, label) => `<span class="company-clickable" data-cockpit="${esc(sym)}">${label}</span>`;

async function getJSON(url, opts) {
  const r = await fetch(url, opts);
  const ct = r.headers.get("content-type") || "";
  if (!ct.includes("application/json")) throw new Error(`Server returned ${r.status}`);
  const data = await r.json();
  if (!r.ok && data && data.error) throw new Error(data.error);
  return data;
}

function toast(title, msg, kind = "info") {
  const stack = $("toast-stack");
  if (!stack) return;
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  const icon = kind === "ok" ? "fa-circle-check" : kind === "err" ? "fa-triangle-exclamation" : "fa-circle-info";
  el.innerHTML = `<i class="fa-solid ${icon}"></i><div><strong>${esc(title)}</strong><span>${esc(msg)}</span></div>`;
  stack.appendChild(el);
  setTimeout(() => { el.style.opacity = "0"; el.style.transition = "opacity .3s"; }, 5200);
  setTimeout(() => el.remove(), 5600);
}

function legendHtml(items) {
  return items.map((it) => {
    const shape = it.type === "line" ? "legend-line" : it.type === "dot" ? "legend-dot" : "legend-swatch";
    const style = it.dashed ? `background: repeating-linear-gradient(90deg, ${it.color} 0 4px, transparent 4px 7px)` : `background:${it.color}`;
    return `<span class="legend-item"><i class="${shape}" style="${style}"></i>${esc(it.label)}</span>`;
  }).join("");
}

// ---------------------------------------------------------------------
// Charts (Chart.js) - every chart is re-buildable so theme switches repaint
// ---------------------------------------------------------------------
const charts = {};
const chartFactories = {};
const hasChart = () => typeof window.Chart !== "undefined";

function applyChartTheme() {
  if (!hasChart()) return;
  const C = window.Chart;
  C.defaults.font.family = "Geist, system-ui, sans-serif";
  C.defaults.font.size = 11.5;
  C.defaults.color = cssVar("--muted");
  C.defaults.borderColor = cssVar("--grid");
  C.defaults.animation.duration = 450;
  const tt = C.defaults.plugins.tooltip;
  tt.backgroundColor = cssVar("--surface");
  tt.borderColor = cssVar("--border-strong");
  tt.borderWidth = 1;
  tt.titleColor = cssVar("--text");
  tt.bodyColor = cssVar("--text-2");
  tt.padding = 10;
  tt.cornerRadius = 8;
  tt.titleFont = { weight: "600" };
  tt.bodyFont = { family: "Geist Mono, monospace", size: 11.5 };
  tt.boxPadding = 4;
  tt.usePointStyle = true;
  C.defaults.plugins.legend.display = false;
}

function setChartEmpty(canvasId, message) {
  const canvas = $(canvasId);
  if (!canvas) return;
  const box = canvas.parentElement;
  let empty = box.querySelector(".chart-empty");
  if (message) {
    if (!empty) { empty = document.createElement("div"); empty.className = "chart-empty"; box.appendChild(empty); }
    empty.textContent = message;
    canvas.style.visibility = "hidden";
  } else {
    if (empty) empty.remove();
    canvas.style.visibility = "visible";
  }
}

function makeChart(canvasId, factory) {
  chartFactories[canvasId] = factory;
  if (charts[canvasId]) { charts[canvasId].destroy(); delete charts[canvasId]; }
  const canvas = $(canvasId);
  if (!canvas) return;
  if (!hasChart()) { setChartEmpty(canvasId, "Charts need an internet connection to load Chart.js."); return; }
  const cfg = factory();
  if (!cfg) return;
  if (cfg.empty) { setChartEmpty(canvasId, cfg.empty); return; }
  setChartEmpty(canvasId, null);
  charts[canvasId] = new window.Chart(canvas.getContext("2d"), cfg);
}

function rerenderCharts() {
  applyChartTheme();
  Object.keys(chartFactories).forEach((id) => { if (document.body.contains($(id))) makeChart(id, chartFactories[id]); });
}

const axisCommon = () => ({
  grid: { color: cssVar("--grid"), drawTicks: false },
  border: { color: cssVar("--axis") },
  ticks: { color: cssVar("--muted"), padding: 6 },
});
const axisTitle = (text) => ({ display: !!text, text, color: cssVar("--muted"), font: { size: 11, weight: "600" } });

function barOpts({ horizontal = false, valueFmt = (v) => v, title = "", stacked = false, suggestedMin, suggestedMax } = {}) {
  const valAxis = { ...axisCommon(), title: axisTitle(title), ticks: { ...axisCommon().ticks, callback: (v) => valueFmt(v) }, stacked, suggestedMin, suggestedMax };
  const catAxis = { ...axisCommon(), grid: { display: false }, stacked, ticks: { ...axisCommon().ticks, autoSkip: false, maxRotation: horizontal ? 0 : 50, minRotation: 0 } };
  return {
    responsive: true, maintainAspectRatio: false, indexAxis: horizontal ? "y" : "x",
    interaction: { mode: "index", intersect: false },
    scales: horizontal ? { x: valAxis, y: catAxis } : { x: catAxis, y: valAxis },
    plugins: { tooltip: { callbacks: { label: (c) => ` ${c.dataset.label ? c.dataset.label + ": " : ""}${valueFmt(c.parsed[horizontal ? "x" : "y"])}` } } },
  };
}

const barDataset = (label, data, color, extra = {}) => ({
  label, data, backgroundColor: color, borderRadius: 4, borderSkipped: "start", maxBarThickness: 30, categoryPercentage: 0.72, barPercentage: 0.9, ...extra,
});

// ---------------------------------------------------------------------
// Theme
// ---------------------------------------------------------------------
function currentTheme() { return document.documentElement.getAttribute("data-theme") || "light"; }
function paintThemeToggle(t) {
  const icon = $("theme-icon");
  if (icon) icon.className = t === "dark" ? "fa-solid fa-sun" : "fa-solid fa-moon";
  const lbl = $("theme-label");
  if (lbl) lbl.textContent = t === "dark" ? "Light mode" : "Dark mode";
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", t === "dark" ? "#121110" : "#f4f2f0");
}
function setTheme(t) {
  document.documentElement.setAttribute("data-theme", t);
  try { localStorage.setItem("ipowatch-theme", t); } catch (e) { /* storage unavailable */ }
  paintThemeToggle(t);
  rerenderCharts();
  if (lastMarketHeatmap) renderHeatmapMatrix(lastMarketHeatmap);
}

// ---------------------------------------------------------------------
// Global state
// ---------------------------------------------------------------------
let currentCompanySymbol = null;
let directoryRows = [];
let directorySegment = "all";
let directoryStatus = "all";
let lastMarketHeatmap = null;
let heatmapStatus = "all";
let overviewData = null;

// ---------------------------------------------------------------------
// Views & routing (hash based: #overview, #ipos, #accuracy ... #company/SYM)
// ---------------------------------------------------------------------
const VIEWS = {
  overview: { el: "view-overview", group: "company", title: "Overview" },
  ipos: { el: "view-ipos", group: "company", title: "IPO directory" },
  accuracy: { el: "mtab-scoreboard", group: "market", title: "Accuracy lab", mtab: "mtab-scoreboard" },
  heatmap: { el: "mtab-gmp", group: "market", title: "GMP heatmap", mtab: "mtab-gmp" },
  variance: { el: "mtab-diffs", group: "market", title: "Regulatory variance", mtab: "mtab-diffs" },
  timeline: { el: "mtab-timeline", group: "market", title: "Timeline & lock-in", mtab: "mtab-timeline" },
  filings: { el: "mtab-repository", group: "market", title: "Prospectus & media", mtab: "mtab-repository" },
  reports: { el: "mtab-reports", group: "market", title: "SQL reports", mtab: "mtab-reports" },
  data: { el: "view-data", group: "system", title: "Owner tools", adminOnly: true },
};
const GROUP_LABEL = { company: "Company-first", market: "Market comparison", system: "Owner" };
const MTAB_TO_VIEW = Object.fromEntries(Object.entries(VIEWS).filter(([, v]) => v.mtab).map(([k, v]) => [v.mtab, k]));
let currentView = "overview";
let lastMarketView = "accuracy";
let lastDataVersion = null;

function showView(name, { scroll = true } = {}) {
  if (!VIEWS[name] || (VIEWS[name].adminOnly && !IS_ADMIN)) name = "overview";
  const v = VIEWS[name];
  currentView = name;
  if (v.group === "market") lastMarketView = name;
  document.querySelectorAll(".view").forEach((el) => el.classList.toggle("active", el.id === v.el));
  document.querySelectorAll(".nav-item[data-view]").forEach((a) => {
    const on = a.dataset.view === name;
    a.classList.toggle("active", on);
    if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  $("btn-mode-company")?.classList.toggle("active", v.group === "company");
  $("btn-mode-market")?.classList.toggle("active", v.group === "market");
  if ($("crumb-group")) $("crumb-group").textContent = GROUP_LABEL[v.group];
  if ($("crumb-page")) $("crumb-page").textContent = v.title;
  document.title = `${v.title} · AIIPO${IS_ADMIN ? " · Admin" : ""}`;
  document.body.classList.remove("rail-open");
  if (v.mtab) activateMarketTab(v.mtab);
  if (name === "data") { loadDataView(); loadAdminAccounts(); }
  if (scroll) window.scrollTo({ top: 0, behavior: "auto" });
  // charts inside a view that was hidden have zero size; rebuild them now
  requestAnimationFrame(() => {
    document.querySelectorAll(`#${v.el} canvas`).forEach((cv) => { if (chartFactories[cv.id] && !charts[cv.id]?.width) makeChart(cv.id, chartFactories[cv.id]); });
  });
}

function routeFromHash() {
  const h = decodeURIComponent((location.hash || "").replace(/^#/, ""));
  if (h.startsWith("company/")) {
    const sym = h.slice(8);
    if (!document.querySelector(".view.active")) showView(currentView, { scroll: false });
    if (sym && sym !== currentCompanySymbol) openCompanyCockpit(sym, { fromHash: true });
    return;
  }
  if (document.body.classList.contains("cockpit-open")) closeCockpit({ silent: true });
  showView(h || "overview");
}

function go(view) {
  if (location.hash === `#${view}`) routeFromHash();
  else location.hash = view;
}

// ---------------------------------------------------------------------
// Boot
// ---------------------------------------------------------------------
document.addEventListener("DOMContentLoaded", () => {
  applyChartTheme();
  paintThemeToggle(currentTheme());
  $("btn-theme-toggle")?.addEventListener("click", () => setTheme(currentTheme() === "dark" ? "light" : "dark"));

  // Mode switching (kept from MARK5): company-first vs market comparison
  $("btn-mode-company")?.addEventListener("click", () => switchMode("company"));
  $("btn-mode-market")?.addEventListener("click", () => switchMode("market"));

  // Sidebar: collapse (desktop) and slide-in (mobile)
  $("btn-rail-collapse")?.addEventListener("click", () => {
    const c = document.documentElement.classList.toggle("rail-collapsed");
    try { localStorage.setItem("ipowatch-rail", c ? "collapsed" : "open"); } catch (e) { /* storage unavailable */ }
  });
  $("btn-menu")?.addEventListener("click", () => document.body.classList.add("rail-open"));
  $("rail-scrim")?.addEventListener("click", () => document.body.classList.remove("rail-open"));

  // Cockpit drawer
  $("btn-back-to-directory").addEventListener("click", () => closeCockpit());
  $("cockpit-scrim")?.addEventListener("click", () => closeCockpit());
  $("btn-cockpit-prev")?.addEventListener("click", () => stepCompany(-1));
  $("btn-cockpit-next")?.addEventListener("click", () => stepCompany(1));
  $("btn-cockpit-link")?.addEventListener("click", () => {
    const url = `${location.origin}${location.pathname}#company/${encodeURIComponent(currentCompanySymbol || "")}`;
    navigator.clipboard?.writeText(url).then(() => toast("Link copied", url, "ok")).catch(() => toast("Copy this link", url));
  });

  // Cockpit feature tabs
  document.querySelectorAll(".feature-tabs .feat-tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => activateFeature(btn.dataset.feat));
  });

  // Reports
  document.querySelectorAll(".rep-btn").forEach((btn) => btn.addEventListener("click", () => {
    document.querySelectorAll(".rep-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    loadMarketReport(parseInt(btn.dataset.rep, 10));
  }));

  // Directory filters
  $("company-search-input")?.addEventListener("input", applyDirectoryFilters);
  document.querySelectorAll("#directory-segment-filter .chip").forEach((c) => c.addEventListener("click", () => {
    document.querySelectorAll("#directory-segment-filter .chip").forEach((x) => x.classList.remove("active"));
    c.classList.add("active");
    directorySegment = c.dataset.seg;
    applyDirectoryFilters();
  }));
  document.querySelectorAll("#directory-status-filter .chip").forEach((c) => c.addEventListener("click", () => {
    document.querySelectorAll("#directory-status-filter .chip").forEach((x) => x.classList.remove("active"));
    c.classList.add("active");
    directoryStatus = c.dataset.status;
    applyDirectoryFilters();
  }));
  document.querySelectorAll("#heatmap-status-filter .chip").forEach((c) => c.addEventListener("click", () => {
    document.querySelectorAll("#heatmap-status-filter .chip").forEach((x) => x.classList.remove("active"));
    c.classList.add("active");
    heatmapStatus = c.dataset.status;
    if (lastMarketHeatmap) renderHeatmapMatrix(lastMarketHeatmap);
  }));

  // Delegated clicks for company and platform links (no inline JS strings)
  document.addEventListener("click", (e) => {
    const c = e.target.closest("[data-cockpit]");
    if (c) { e.preventDefault(); openCompanyCockpit(c.dataset.cockpit); return; }
    const pv = e.target.closest("[data-prospectus]");
    if (pv) { e.preventDefault(); openProspectusViewer(pv.dataset.prospectus, pv.dataset.doc); return; }
    const p = e.target.closest("[data-platform]");
    if (p) { e.preventDefault(); openPlatformModal(p.dataset.platform); }
  });

  // Modals: close on button, backdrop, Escape
  [["platform-modal", "platform-modal-close"], ["prospectus-modal", "prospectus-modal-close"], ["sheets-sync-modal", "sheets-modal-close"]].forEach(([m, b]) => {
    const modal = $(m);
    $(b)?.addEventListener("click", () => modal.classList.remove("open"));
    modal?.addEventListener("click", (e) => { if (e.target === modal) modal.classList.remove("open"); });
  });

  // Keyboard: Esc closes the top layer, Ctrl+K or / opens search, J/K step companies in the cockpit
  document.addEventListener("keydown", (e) => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || "");
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openPalette(); return; }
    if (e.key === "Escape") {
      if ($("palette").classList.contains("open")) { closePalette(); return; }
      const open = document.querySelectorAll(".modal-backdrop.open");
      if (open.length) { open.forEach((m) => m.classList.remove("open")); return; }
      if (document.body.classList.contains("cockpit-open")) { closeCockpit(); return; }
      document.body.classList.remove("rail-open");
      return;
    }
    if (typing || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === "/") { e.preventDefault(); openPalette(); return; }
    if (document.body.classList.contains("cockpit-open") && !document.querySelector(".modal-backdrop.open")) {
      if (e.key === "j") stepCompany(1);
      if (e.key === "k") stepCompany(-1);
    }
  });

  // Re-crawl (admin only - the button is not rendered for viewers)
  const btnRecrawl = $("btn-trigger-crawl");
  btnRecrawl?.addEventListener("click", async () => {
    btnRecrawl.disabled = true;
    btnRecrawl.innerHTML = `<i class="fa-solid fa-arrows-rotate fa-spin"></i><span>Crawling&hellip;</span>`;
    try {
      const res = await getJSON("/api/crawl/refresh", { method: "POST" });
      if (res.status === "error") throw new Error(res.message);
      updateFeedTime(res.last_crawled);
      const st = res.stats || {};
      toast("Live crawl complete", `${res.message} ${st.gmp_quotes ?? ""} GMP quotes, ${st.real_listings ?? ""} real listings, ${st.accuracy_evals ?? ""} accuracy checks.`, res.total_ipos ? "ok" : "err");
      refreshAll();
    } catch (err) {
      toast("Crawler notice", err.message, "err");
    } finally {
      btnRecrawl.disabled = false;
      btnRecrawl.innerHTML = `<i class="fa-solid fa-arrows-rotate"></i><span>Re-crawl</span>`;
    }
  });

  initSheetsSync();
  initPalette();
  initAccounts();

  getJSON("/api/status").then((s) => { updateFeedTime(s.last_crawled, s.last_run); lastDataVersion = s.data_version ?? null; }).catch(() => {});
  loadOverview();
  loadCompaniesDirectory();
  window.addEventListener("hashchange", routeFromHash);
  routeFromHash();
  startLivePolling();
});

function updateFeedTime(ts, run) {
  const el = $("live-last-crawled");
  if (!el) return;
  let txt = ts ? `Last crawled ${ts}` : "Sync: active";
  if (run && isNum(run.offerings)) txt += ` · ${run.offerings} offerings · ${run.gmp_quotes} GMP quotes`;
  el.textContent = txt;
}

function refreshAll() {
  loadOverview();
  loadCompaniesDirectory();
  if (currentCompanySymbol) openCompanyCockpit(currentCompanySymbol, { keepTab: true, fromHash: true });
  const v = VIEWS[currentView];
  if (v && v.mtab) activateMarketTab(v.mtab);
  if (currentView === "data") { loadDataView(); loadAdminAccounts(); }
}

// Live updates: every viewer polls the data version; when the owner re-crawls
// or syncs a sheet, open dashboards refresh themselves.
function startLivePolling() {
  const tick = () => {
    if (document.hidden) return;
    getJSON("/api/status").then((s) => {
      const ver = s.data_version ?? s.last_crawled;
      updateFeedTime(s.last_crawled, s.last_run);
      if (lastDataVersion !== null && ver !== lastDataVersion) {
        refreshAll();
        showUpdateBanner(s.last_crawled);
      }
      lastDataVersion = ver;
    }).catch(() => {});
  };
  setInterval(tick, 30000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) tick(); });
}

function showUpdateBanner(ts) {
  let b = $("update-banner");
  if (!b) {
    b = document.createElement("div");
    b.id = "update-banner";
    b.className = "update-banner";
    b.setAttribute("role", "status");
    document.body.appendChild(b);
  }
  b.innerHTML = `<span><i class="fa-solid fa-bolt"></i> Fresh data loaded${ts ? ` · ${esc(ts)}` : ""}</span><button type="button">OK</button>`;
  b.querySelector("button").onclick = () => b.classList.remove("show");
  requestAnimationFrame(() => b.classList.add("show"));
  clearTimeout(showUpdateBanner._t);
  showUpdateBanner._t = setTimeout(() => b.classList.remove("show"), 6000);
}

function switchMode(mode) {
  if (mode === "company") go(VIEWS[currentView]?.group === "company" ? currentView : "overview");
  else go(lastMarketView || "accuracy");
}

function activateFeature(featId) {
  document.querySelectorAll(".feature-tabs .feat-tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.feat === featId));
  document.querySelectorAll(".feat-pane").forEach((p) => p.classList.toggle("active", p.id === featId));
  // charts inside a hidden pane have zero size; rebuild them now that it is visible
  requestAnimationFrame(() => {
    document.querySelectorAll(`#${featId} canvas`).forEach((cv) => { if (chartFactories[cv.id]) makeChart(cv.id, chartFactories[cv.id]); });
  });
}

function activateMarketTab(target) {
  if (target === "mtab-gmp") loadMarketGmpHeatmap();
  if (target === "mtab-scoreboard") loadMarketScoreboard();
  if (target === "mtab-diffs") loadMarketDiffs();
  if (target === "mtab-timeline") loadMarketTimeline();
  if (target === "mtab-repository") loadMarketRepository();
  if (target === "mtab-reports") loadMarketReport(parseInt(document.querySelector(".rep-btn.active")?.dataset.rep || "1", 10));
}

window.toggleInlineScoreboard = function () {
  const wrapper = $("inline-scoreboard-wrapper");
  const btn = $("btn-toggle-inline-scoreboard");
  const text = $("toggle-scoreboard-btn-text");
  const chevron = $("toggle-scoreboard-chevron");
  if (!wrapper) return;
  const open = wrapper.style.display === "none" || !wrapper.style.display;
  wrapper.style.display = open ? "block" : "none";
  btn?.classList.toggle("active", open);
  if (text) text.textContent = open ? "Hide Platform Forecast Accuracy Benchmark" : "View Platform Forecast Accuracy Benchmark";
  if (chevron) chevron.className = open ? "fa-solid fa-chevron-up" : "fa-solid fa-chevron-down";
};

// =====================================================================
// DIRECTORY: overview KPIs + charts
// =====================================================================
async function loadOverview() {
  try {
    const d = await getJSON("/api/market/overview");
    overviewData = d;
    renderOverviewKpis(d);
    renderOverviewListingChart(d);
    renderLeaderboard(d.leaderboard || []);
    renderEvents(d.upcoming_events || []);
    const tip = $("completed-window-tip");
    if (tip) tip.textContent = `Listed in the last ${d.window_days} days · real NSE / BSE listing prices`;
    const eb = $("hero-eyebrow");
    if (eb) eb.textContent = `Indian primary market · mainboard & SME · ${d.window_days}-day window`;
  } catch (err) {
    $("overview-kpis").innerHTML = `<div class="empty-state" style="grid-column:1/-1">Overview unavailable: ${esc(err.message)}</div>`;
  }
}

function renderOverviewKpis(d) {
  const c = d.counts || {};
  const total = (c.Upcoming || 0) + (c.Open || 0) + (c.Completed || 0);
  const cap = d.capital_by_status || {};
  const best = (d.leaderboard || [])[0];
  const listings = d.listings || [];
  const top = listings.slice().sort((a, b) => (b.open_gain_pct ?? -1e9) - (a.open_gain_pct ?? -1e9))[0];
  const seg = (k, v) => `<span style="flex:${v || 0};background:${cssVar(k)}"></span>`;
  $("overview-kpis").innerHTML = `
    <div class="kpi">
      <div class="kpi-label"><i class="fa-solid fa-layer-group"></i> Offerings tracked</div>
      <div class="kpi-value">${total}</div>
      <div class="kpi-foot">${c.Upcoming || 0} upcoming · ${c.Open || 0} open · ${c.Completed || 0} listed</div>
      <div class="status-split">${seg("--series-1", c.Upcoming)}${seg("--series-3", c.Open)}${seg("--tone-purple", c.Completed)}</div>
    </div>
    <div class="kpi">
      <div class="kpi-label"><i class="fa-solid fa-indian-rupee-sign"></i> Capital in live books</div>
      <div class="kpi-value">${fmtNum(cap.Open || 0, 0)}<small>₹ Cr</small></div>
      <div class="kpi-foot">${fmtNum(cap.Upcoming || 0, 0)} ₹ Cr more opening soon</div>
    </div>
    <div class="kpi">
      <div class="kpi-label"><i class="fa-solid fa-bell"></i> Avg listing-day gain</div>
      <div class="kpi-value ${d.avg_listing_gain_pct >= 0 ? "" : ""}">${fmtPct(d.avg_listing_gain_pct, 1)}</div>
      <div class="kpi-foot">${isNum(d.positive_listing_share_pct) ? `<span class="up">${fmtNum(d.positive_listing_share_pct, 0)}%</span> listed above issue price` : "No listings in window"}</div>
    </div>
    <div class="kpi">
      <div class="kpi-label"><i class="fa-solid fa-trophy"></i> Best listing</div>
      <div class="kpi-value">${top ? fmtPct(top.open_gain_pct, 1) : "--"}</div>
      <div class="kpi-foot">${top ? `<span data-cockpit="${esc(top.symbol)}" style="cursor:pointer">${esc(top.company_name)}</span>` : "--"}</div>
    </div>
    <div class="kpi">
      <div class="kpi-label"><i class="fa-solid fa-bullseye"></i> Most accurate GMP source</div>
      <div class="kpi-value">${best ? fmtNum(best.mae_pct, 1) : "--"}<small>pp MAE</small></div>
      <div class="kpi-foot">${best ? `${platformDot(best.platform_name)} ${esc(best.platform_name)} · ${best.evaluated_ipos} IPOs` : "Needs listed IPOs"}</div>
    </div>`;
}

function renderOverviewListingChart(d) {
  const rows = (d.listings || []).slice(-18);
  $("legend-listing").innerHTML = legendHtml([
    { label: "Listed above issue", color: cssVar("--series-1") },
    { label: "Listed below issue", color: cssVar("--bad") },
    { label: "Avg GMP forecast", color: cssVar("--text"), type: "dot" },
  ]);
  makeChart("chart-overview-listings", () => {
    if (!rows.length) return { empty: "No IPOs have listed inside the directory window yet." };
    const pos = cssVar("--series-1"), neg = cssVar("--bad"), ink = cssVar("--text");
    return {
      type: "bar",
      data: {
        labels: rows.map((r) => r.symbol),
        datasets: [
          barDataset("Listing-day gain", rows.map((r) => r.open_gain_pct), rows.map((r) => ((r.open_gain_pct ?? 0) >= 0 ? pos : neg)), { order: 2 }),
          { type: "line", label: "GMP forecast", data: rows.map((r) => r.gmp_predicted_pct), showLine: false, pointRadius: 5, pointHoverRadius: 7,
            pointStyle: "rectRot", backgroundColor: ink, borderColor: cssVar("--surface"), borderWidth: 2, order: 1 },
        ],
      },
      options: {
        ...barOpts({ valueFmt: (v) => `${v}%`, title: "Gain over issue price" }),
        plugins: {
          tooltip: {
            callbacks: {
              title: (items) => { const r = rows[items[0].dataIndex]; return `${r.company_name} · listed ${fmtDate(r.listing_date)}`; },
              label: (c) => ` ${c.dataset.label}: ${fmtPct(c.parsed.y, 2)}`,
              afterBody: (items) => { const r = rows[items[0].dataIndex]; return r.subscription_x ? `Subscribed ${fmtX(r.subscription_x)}` : ""; },
            },
          },
        },
        onClick: (_, els) => { if (els.length) openCompanyCockpit(rows[els[0].index].symbol); },
      },
    };
  });
}

function renderLeaderboard(rows) {
  const box = $("overview-leaderboard");
  if (!rows.length) { box.innerHTML = `<div class="empty-state">Accuracy appears once tracked IPOs list on the exchange.</div>`; return; }
  const max = Math.max(...rows.map((r) => r.mae_pct || 0), 1);
  box.innerHTML = rows.map((r, i) => `
    <div class="lb-row" data-platform="${esc(r.platform_name)}" title="Open ${esc(r.platform_name)} forensics">
      <span class="lb-rank">${i + 1}</span>
      <div>
        <div class="lb-name">${platformDot(r.platform_name)}${esc(r.platform_name)}</div>
        <div class="lb-bar"><span style="width:${(100 * (r.mae_pct || 0)) / max}%;background:${platformColor(r.platform_name)}"></span></div>
        <div class="lb-meta">${r.evaluated_ipos} IPOs · bias ${fmtPct(r.signed_bias_pct, 1)} · direction right ${fmtNum(r.direction_hit_rate_pct, 0)}%</div>
      </div>
      <div class="lb-val">${fmtNum(r.mae_pct, 2)}<small>pp MAE</small></div>
    </div>`).join("");
}

function renderEvents(rows) {
  const ul = $("overview-events");
  if (!rows.length) { ul.innerHTML = `<li class="text-muted">No dated events ahead.</li>`; return; }
  ul.innerHTML = rows.slice(0, 7).map((e) => {
    const d = parseISO(e.event_date);
    return `<li>
      <div class="event-date"><b>${d ? d.getDate() : "--"}</b><span>${d ? MONTHS[d.getMonth()] : ""}</span></div>
      <div class="event-what"><strong data-cockpit="${esc(e.symbol)}">${esc(e.company_name)}</strong><span>${esc(e.event)} · ${esc(relLabel(e.event_date))}</span></div>
    </li>`;
  }).join("");
}

// =====================================================================
// DIRECTORY tables
// =====================================================================
function loadCompaniesDirectory() {
  return getJSON("/api/ipos").then((ipos) => {
    directoryRows = Array.isArray(ipos) ? ipos : [];
    renderDirectory();
  }).catch((err) => {
    ["tbody-upcoming", "tbody-open", "tbody-completed"].forEach((id) => { $(id).innerHTML = `<tr><td colspan="10" class="empty">Could not load offerings: ${esc(err.message)}</td></tr>`; });
  });
}
window.loadIpos = loadCompaniesDirectory;

function structureCell(ipo) {
  const fresh = n(ipo.fresh_issue_cr) || 0, ofs = n(ipo.ofs_val_cr) || 0, tot = fresh + ofs;
  const saleType = ipo.sale_type || (fresh > 0 && ofs > 0 ? "Fresh + OFS" : fresh > 0 ? "Fresh Issue Only" : "100% OFS");
  const cls = saleType.includes("OFS") ? "badge-amber" : "badge-teal";
  const bar = tot > 0 ? `<div class="split-bar" title="Fresh ${fmtNum(fresh)} Cr / OFS ${fmtNum(ofs)} Cr"><span style="flex:${fresh};background:${cssVar("--series-3")}"></span><span style="flex:${ofs};background:${cssVar("--series-2")}"></span></div>` : "";
  return `<div class="sale-structure-cell"><span class="badge ${cls}">${esc(saleType)}</span>${bar}<div class="sale-structure-breakdown">Fresh ₹${fmtNum(fresh)} Cr · OFS ₹${fmtNum(ofs)} Cr</div></div>`;
}

function gmpCell(ipo) {
  if (!ipo.gmp_platform_count) return `<span class="badge badge-muted">No quotes yet</span>`;
  if (!n(ipo.price_band_max)) return `<div class="cell-stack"><span class="gain ${gainCls(ipo.avg_gmp_inr)}">₹${fmtNum(ipo.avg_gmp_inr, 1)}</span><small>${ipo.gmp_platform_count} platforms · price TBA</small></div>`;
  const spread = n(ipo.gmp_spread_inr);
  return `<div class="cell-stack">${gainHtml(ipo.avg_gmp_gain_pct, 1)}<small>₹${fmtNum(ipo.avg_gmp_inr, 1)} · ${ipo.gmp_platform_count} src${spread ? ` · spread ₹${fmtNum(spread, 1)}` : ""}</small></div>`;
}

function companyCell(ipo, sub) {
  const star = isWatching(ipo.symbol) ? `<i class="fa-solid fa-star watch-star" title="On your watchlist"></i>` : "";
  return `<div class="company-clickable" data-cockpit="${esc(ipo.symbol)}"><span>${esc(ipo.company_name)}</span>${star}<span class="badge badge-outline mono">${esc(ipo.symbol)}</span></div>
          <div class="company-cell-sub" title="${esc(sub)}">${esc(sub)}</div>`;
}

function renderDirectory() {
  const up = [], open = [], done = [];
  directoryRows.forEach((ipo) => {
    const searchKey = `${ipo.company_name} ${ipo.symbol} ${ipo.sector} ${ipo.segment} ${ipo.brlm_lead_manager}`.toLowerCase();
    const attrs = `data-seg="${esc(ipo.segment || "Mainboard")}" data-search="${esc(searchKey)}"`;
    const action = `<button class="btn-open-cockpit" data-cockpit="${esc(ipo.symbol)}">Open <i class="fa-solid fa-arrow-right"></i></button>`;
    if (ipo.status === "Upcoming") {
      const dIn = relLabel(ipo.open_date);
      up.push(`<tr ${attrs}>
        <td class="col-company">${companyCell(ipo, `BRLM: ${ipo.brlm_lead_manager || "--"}`)}</td>
        <td class="col-sector"><span class="badge badge-muted">${esc(ipo.sector)}</span></td>
        <td class="col-segment">${segBadge(ipo.segment)}</td>
        <td class="col-price num"><strong>${priceBand(ipo)}</strong></td>
        <td class="col-size num"><strong>${n(ipo.total_issue_val_cr) ? fmtCr(ipo.total_issue_val_cr) : "TBA"}</strong></td>
        <td class="col-structure">${structureCell(ipo)}</td>
        <td class="col-date"><div class="cell-stack"><strong>${fmtDate(ipo.open_date)}</strong><small>${esc(dIn)}</small></div></td>
        <td class="col-gmp">${gmpCell(ipo)}</td>
        <td class="col-action">${action}</td></tr>`);
    } else if (ipo.status === "Open") {
      open.push(`<tr ${attrs}>
        <td class="col-company">${companyCell(ipo, `BRLM: ${ipo.brlm_lead_manager || "--"}`)}</td>
        <td class="col-sector"><span class="badge badge-muted">${esc(ipo.sector)}</span></td>
        <td class="col-segment">${segBadge(ipo.segment)}</td>
        <td class="col-price num"><strong>${priceBand(ipo)}</strong></td>
        <td class="col-size num"><strong>${fmtCr(ipo.total_issue_val_cr)}</strong></td>
        <td class="col-structure">${structureCell(ipo)}</td>
        <td class="col-date"><div class="cell-stack"><strong>${fmtDate(ipo.close_date)}</strong><small>closes ${esc(relLabel(ipo.close_date))}</small></div></td>
        <td class="col-bids"><span class="badge badge-amber">${ipo.latest_sub_multiple ? fmtX(ipo.latest_sub_multiple) : "Bidding live"}</span></td>
        <td class="col-gmp">${gmpCell(ipo)}</td>
        <td class="col-action">${action}</td></tr>`);
    } else {
      const real = Number(ipo.has_real_listing) === 1;
      done.push(`<tr ${attrs}>
        <td>${companyCell(ipo, `ISIN ${ipo.isin}${ipo.nse_symbol ? " · NSE " + ipo.nse_symbol : ""}`)}</td>
        <td><span class="badge badge-muted">${esc(ipo.sector)}</span></td>
        <td>${segBadge(ipo.segment)}</td>
        <td class="num"><strong>${fmtInr(ipo.issue_price)}</strong></td>
        <td>${fmtDate(ipo.listing_date)}</td>
        <td class="num">${real ? fmtInr(ipo.iep) : `<span class="text-muted">Awaited</span>`}</td>
        <td>${real ? `<div class="cell-stack">${gainHtml(ipo.listing_gain_percent)}<small>close ${fmtPct(ipo.listing_close_gain_pct, 1)}</small></div>` : `<span class="badge badge-muted">Not listed</span>`}</td>
        <td>${ipo.gmp_platform_count ? `<div class="cell-stack">${gainHtml(ipo.avg_gmp_gain_pct, 1)}<small>${ipo.gmp_platform_count} platforms</small></div>` : `<span class="text-muted">--</span>`}</td>
        <td class="num">${fmtCr(ipo.total_issue_val_cr)}</td>
        <td>${action}</td></tr>`);
    }
  });
  $("tbody-upcoming").innerHTML = up.join("") || `<tr><td colspan="9" class="empty">No upcoming offerings announced.</td></tr>`;
  $("tbody-open").innerHTML = open.join("") || `<tr><td colspan="10" class="empty">No books open right now.</td></tr>`;
  $("tbody-completed").innerHTML = done.join("") || `<tr><td colspan="10" class="empty">No recent listings.</td></tr>`;
  $("count-upcoming").textContent = `(${up.length})`;
  $("count-open").textContent = `(${open.length})`;
  $("count-completed").textContent = `(${done.length})`;
  if ($("nav-count-ipos")) $("nav-count-ipos").textContent = directoryRows.length || "";
  applyDirectoryFilters();
}

function applyDirectoryFilters() {
  const q = ($("company-search-input")?.value || "").toLowerCase().trim();
  document.querySelectorAll("#company-directory-view tbody tr[data-search]").forEach((tr) => {
    const segOk = directorySegment === "all" || tr.dataset.seg === directorySegment;
    const qOk = !q || tr.dataset.search.includes(q);
    tr.style.display = segOk && qOk ? "" : "none";
  });
  ["upcoming", "open", "completed"].forEach((st) => {
    const sec = $(`section-${st}`);
    if (!sec) return;
    const statusOk = directoryStatus === "all" || directoryStatus === st;
    const rows = sec.querySelectorAll("tbody tr[data-search]");
    const visible = [...rows].filter((tr) => tr.style.display !== "none").length;
    // hide a section when the status chip excludes it, or when a filter leaves it empty
    sec.classList.toggle("hidden", !statusOk || ((q || directorySegment !== "all") && rows.length > 0 && visible === 0));
    const cnt = $(`count-${st}`);
    if (cnt && rows.length) cnt.textContent = visible === rows.length ? `(${rows.length})` : `(${visible} of ${rows.length})`;
  });
}

// Order used by the cockpit's previous / next buttons
function directoryOrder() {
  const rank = { Upcoming: 0, Open: 1, Completed: 2 };
  return directoryRows.slice().sort((a, b) => (rank[a.status] ?? 3) - (rank[b.status] ?? 3)).map((r) => r.symbol);
}
function stepCompany(delta) {
  const order = directoryOrder();
  if (!order.length || !currentCompanySymbol) return;
  const i = order.indexOf(currentCompanySymbol);
  const next = order[(i + delta + order.length) % order.length];
  openCompanyCockpit(next, { keepTab: true });
}
function closeCockpit({ silent = false } = {}) {
  document.body.classList.remove("cockpit-open");
  currentCompanySymbol = null;
  if (!silent && location.hash.startsWith("#company/")) history.replaceState(null, "", `#${currentView}`);
}

// =====================================================================
// COMPANY COCKPIT
// =====================================================================
window.openCompanyCockpit = openCompanyCockpit;
async function openCompanyCockpit(symbol, opts = {}) {
  if (!symbol) return;
  currentCompanySymbol = symbol;
  document.querySelectorAll(".modal-backdrop.open").forEach((m) => m.classList.remove("open"));
  closePalette();
  document.body.classList.add("cockpit-open");
  paintWatchButton();
  const hash = `#company/${encodeURIComponent(symbol)}`;
  if (!opts.fromHash && location.hash !== hash) history.pushState(null, "", hash);
  if (!opts.keepTab) { const sc = $("cockpit-scroll"); if (sc) sc.scrollTop = 0; }

  let data;
  try {
    data = await getJSON(`/api/company/${encodeURIComponent(symbol)}`);
    if (!data || !data.primary) throw new Error((data && (data.error || data.message)) || "Offering profile could not be loaded");
  } catch (err) {
    toast("Could not open company", err.message, "err");
    return;
  }
  if (currentCompanySymbol !== symbol) return; // user moved on
  const p = data.primary;
  document.title = `${p.company_name} · AIIPO${IS_ADMIN ? " · Admin" : ""}`;

  // Header
  $("cockpit-company-name").textContent = p.company_name;
  $("cockpit-symbol").textContent = p.symbol;
  const sb = $("cockpit-status-badge");
  sb.textContent = p.status === "Completed" ? "Listed" : p.status;
  sb.className = statusBadge(p.status);
  const seg = p.segment || "Mainboard";
  const bb = $("cockpit-board-badge");
  bb.textContent = seg;
  bb.className = `badge ${seg === "SME" ? "badge-sme" : "badge-mainboard"}`;
  $("cockpit-meta-line").innerHTML = [
    `<b>${esc(p.sector)}</b>`, `ISIN ${esc(p.isin)}`, p.nse_symbol ? `NSE ${esc(p.nse_symbol)}` : null,
    `${esc(p.exchange || "")}`, `Registrar: ${esc(p.registrar_name)}`, `Lead managers: ${esc(p.brlm_lead_manager)}`,
  ].filter(Boolean).join(" &middot; ");

  // Metrics strip
  const lotVal = n(p.lot_size) && n(p.price_band_max) ? ` (₹${fmtNum(p.lot_size * p.price_band_max, 0)})` : "";
  $("metric-price-band").textContent = priceBand(p);
  $("metric-lot-size").textContent = `${fmtNum(p.lot_size, 0)} shares${lotVal}`;
  $("metric-issue-size").textContent = n(p.total_issue_val_cr) ? fmtCr(p.total_issue_val_cr) : "TBA";
  $("metric-fresh-ofs").textContent = `₹${fmtNum(p.fresh_issue_cr)} / ₹${fmtNum(p.ofs_val_cr)} Cr`;
  $("metric-dates").textContent = `${fmtDateShort(p.open_date)} – ${fmtDate(p.close_date)}`;
  const sec = data.analytics.secondary_metrics || {};
  const quotes = data.gmp_heatmap_with_accuracy || [];
  if (p.status === "Completed" && Number(sec.is_actual) === 1) {
    $("metric-outcome-lbl").textContent = "Listing-day gain";
    $("metric-outcome").innerHTML = `${gainHtml(sec.listing_gain_percent)} <span class="text-muted" style="font-size:12px">open ₹${fmtNum(sec.iep)}</span>`;
  } else {
    const avg = quotes.length ? quotes.reduce((a, q) => a + Number(q.gmp_inr || 0), 0) / quotes.length : null;
    $("metric-outcome-lbl").textContent = "Avg GMP";
    $("metric-outcome").innerHTML = avg === null ? "No quotes" : `₹${fmtNum(avg, 1)} ${n(p.price_band_max) ? gainHtml((avg / p.price_band_max) * 100, 1) : ""}`;
  }
  $("diff-company-label").textContent = p.company_name;

  // Reset inline scoreboard
  const wrap = $("inline-scoreboard-wrapper");
  if (wrap && wrap.style.display !== "none") window.toggleInlineScoreboard();

  renderCockpitGmp(data);
  renderCockpitDiffs(data);
  renderCockpitTimeline(data);
  renderCockpitMedia(data);
  renderCockpitAnalytics(data);
  renderCockpitFundamentals(data);

  const activeFeat = opts.keepTab ? (document.querySelector(".feature-tabs .feat-tab-btn.active")?.dataset.feat || "feat-gmp") : "feat-gmp";
  activateFeature(activeFeat);
}

// ---------------- Feature 1: GMP + accuracy ----------------
function scoreboardRowsHtml(rows, withSigned) {
  return rows.map((s, i) => {
    const medal = "";
    const verdict = s.mean_absolute_error_pct < 10 ? `<span class="badge badge-green"><i class="fa-solid fa-star"></i> Highly reliable</span>`
      : s.mean_absolute_error_pct < 25 ? `<span class="badge badge-amber">Moderate bias</span>` : `<span class="badge badge-red">Significant error</span>`;
    return `<tr>
      <td><span class="badge ${i === 0 ? "badge-sme" : "badge-muted"} mono">${medal}#${i + 1}</span></td>
      <td>${platformLink(s.platform_name)}</td>
      <td class="num">${s.total_evaluated_ipos} IPOs</td>
      <td class="num"><strong>${fmtNum(s.mean_absolute_error_pct)} pp</strong></td>
      <td class="num">${fmtNum(s.best_prediction_error_pct)} pp</td>
      <td class="num">${fmtNum(s.worst_prediction_error_pct)} pp</td>
      <td>${s.overestimation_count} times</td>
      <td>${s.underestimation_count} times</td>
      ${withSigned ? `<td class="num">${gainHtml(s.signed_bias_pct)}</td>` : ""}
      <td class="num">${fmtNum(s.direction_hit_rate_pct, 1)}%</td>
      <td>${verdict}</td></tr>`;
  }).join("");
}

function renderCockpitGmp(data) {
  const p = data.primary;
  const rows = data.gmp_heatmap_with_accuracy || [];
  const tb = $("cockpit-gmp-tbody");
  tb.innerHTML = rows.length ? rows.map((q) => {
    const priced = n(p.price_band_max) > 0;
    const verdictCls = q.reliability_verdict === "Highly Reliable" ? "badge-green" : q.reliability_verdict === "Moderate Bias" ? "badge-amber" : q.reliability_verdict === "Not Yet Benchmarked" ? "badge-muted" : "badge-red";
    const bias = !isNum(q.signed_bias_pct) ? `<span class="text-muted">No history</span>`
      : q.signed_bias_pct > 1 ? `<span class="gain down"><i class="fa-solid fa-arrow-trend-up"></i> Runs hot (${fmtPct(q.signed_bias_pct, 1)})</span>`
      : q.signed_bias_pct < -1 ? `<span style="color:var(--tone-blue)"><i class="fa-solid fa-arrow-trend-down"></i> Conservative (${fmtPct(q.signed_bias_pct, 1)})</span>`
      : `<span class="gain up"><i class="fa-solid fa-check"></i> Balanced</span>`;
    return `<tr>
      <td>${platformLink(q.platform_name)}</td>
      <td class="num"><strong>${q.gmp_inr >= 0 ? "+" : ""}₹${fmtNum(q.gmp_inr)}</strong></td>
      <td class="num">${priced ? fmtInr(q.estimated_listing_price) : "Price TBA"}</td>
      <td>${priced ? gainHtml(q.estimated_gain_percent) : "--"}</td>
      <td><span class="badge badge-muted">${esc(q.rating_sentiment)}</span></td>
      <td class="num"><strong>${isNum(q.mean_mae_pct) ? fmtNum(q.mean_mae_pct, 1) + " pp" : "--"}</strong>${q.sample_size ? `<div class="text-muted" style="font-size:11px">${q.sample_size} IPOs</div>` : ""}</td>
      <td>${bias}</td>
      <td><span class="badge ${verdictCls}">${esc(q.reliability_verdict)}</span></td></tr>`;
  }).join("") : `<tr><td colspan="8" class="empty">No platform has published a GMP for this offering yet.</td></tr>`;

  $("cockpit-scoreboard-tbody").innerHTML = scoreboardRowsHtml(data.scoreboard || [], false) || `<tr><td colspan="10" class="empty">No listed IPOs evaluated yet.</td></tr>`;

  // GMP trajectory chart
  const hist = (data.gmp_history || []).filter((h) => h.platform_name === "InvestorGain");
  const sec = data.analytics.secondary_metrics || {};
  const issue = n(p.issue_price) || n(p.price_band_max);
  const realPremium = Number(sec.is_actual) === 1 && issue ? Number(sec.iep) - issue : null;
  const legendItems = [{ label: "InvestorGain GMP (₹)", color: cssVar("--series-1"), type: "line" }];
  if (realPremium !== null) legendItems.push({ label: "Actual listing premium", color: cssVar("--text"), type: "line", dashed: true });
  $("legend-gmp-trend").innerHTML = legendItems.length > 1 ? legendHtml(legendItems) : "";
  $("gmp-trend-sub").textContent = hist.length
    ? `${hist.length} published quotes from ${String(hist[0].quote_label).slice(0, 6)} to ${String(hist[hist.length - 1].quote_label).slice(0, 6)}${realPremium !== null ? " · dashed line = real listing premium" : ""}`
    : "InvestorGain has not published a GMP history for this offering yet";
  makeChart("chart-gmp-trend", () => {
    if (hist.length < 2) return { empty: hist.length ? `Only one quote so far: ₹${fmtNum(hist[0].gmp_inr)}` : "No GMP history published yet." };
    const s1 = cssVar("--series-1");
    const datasets = [{
      label: "GMP", data: hist.map((h) => h.gmp_inr), borderColor: s1, backgroundColor: s1 + "22", fill: true, tension: 0.25,
      borderWidth: 2, pointRadius: 3, pointHoverRadius: 6, pointBackgroundColor: s1, pointBorderColor: cssVar("--surface"), pointBorderWidth: 2,
    }];
    if (realPremium !== null) {
      datasets.push({ label: "Actual listing premium", data: hist.map(() => realPremium), borderColor: cssVar("--text"), borderDash: [6, 4], borderWidth: 1.5, pointRadius: 0, fill: false });
    }
    return {
      type: "line",
      data: { labels: hist.map((h) => (String(h.quote_label).match(/^\d{1,2}-[A-Za-z]{3}/) || [h.quote_label])[0]), datasets },
      options: {
        responsive: true, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
        scales: {
          x: { ...axisCommon(), grid: { display: false }, ticks: { ...axisCommon().ticks, maxRotation: 0, autoSkipPadding: 14 } },
          y: { ...axisCommon(), title: axisTitle("Premium over issue (₹)"), ticks: { ...axisCommon().ticks, callback: (v) => "₹" + v } },
        },
        plugins: { tooltip: { callbacks: {
          title: (it) => (String(hist[it[0].dataIndex].quote_label).match(/^\d{1,2}-[A-Za-z]{3}(\s+\d{1,2}:\d{2})?/) || [hist[it[0].dataIndex].quote_label])[0],
          label: (c) => ` ${c.dataset.label}: ₹${fmtNum(c.parsed.y)}${issue ? ` (${fmtPct((c.parsed.y / issue) * 100, 1)})` : ""}`,
        } } },
      },
    };
  });

  // Forecast vs reality chart
  const evals = data.accuracy_for_this_ipo || [];
  const completed = evals.length > 0;
  $("gmp-verdict-title").textContent = completed ? "Forecast vs reality" : "Implied listing gain by platform";
  $("gmp-verdict-sub").textContent = completed
    ? `Each platform's last GMP before listing vs the real opening gain of ${fmtPct(evals[0].actual_listing_gain_pct, 2)}`
    : (n(p.price_band_max) ? "Latest quote from each platform as a gain over the upper price band" : "Gains appear once the price band is announced");
  makeChart("chart-gmp-verdict", () => {
    const src = completed ? evals.map((e) => ({ name: e.platform_name, v: e.last_gmp_predicted_gain_pct }))
      : rows.filter(() => n(p.price_band_max)).map((q) => ({ name: q.platform_name, v: q.estimated_gain_percent }));
    if (!src.length) return { empty: "No platform quotes to compare yet." };
    const labels = src.map((s) => s.name);
    const vals = src.map((s) => s.v);
    const colors = src.map((s) => platformColor(s.name));
    if (completed) { labels.push("Actual listing"); vals.push(evals[0].actual_listing_gain_pct); colors.push(cssVar("--text-2")); }
    return {
      type: "bar",
      data: { labels, datasets: [barDataset("Gain", vals, colors)] },
      options: { ...barOpts({ horizontal: true, valueFmt: (v) => `${Number(v).toFixed(1)}%`, title: "Gain over issue price" }) },
    };
  });
}

// ---------------- Feature 2: regulatory diffs ----------------
function renderCockpitDiffs(data) {
  const box = $("cockpit-diff-container");
  const diffs = data.regulatory_diffs || [];
  if (!diffs.length) { box.innerHTML = `<div class="empty-state">No post-SEBI review amendments filed for this offering.</div>`; return; }
  box.innerHTML = diffs.map((d) => {
    const pct = n(d.percentage_change);
    const pctBadge = pct ? `<span class="badge ${pct > 0 ? "badge-amber" : "badge-green"}">${pct > 0 ? "+" : ""}${fmtNum(pct, 2)}%</span>` : `<span class="badge badge-muted">Structural</span>`;
    return `<div class="diff-card">
      <div class="diff-title"><strong>${esc(d.parameter_name)}</strong>${pctBadge}</div>
      <div class="diff-compare-box">
        <div class="diff-side"><label>Draft (DRHP)</label><div>${esc(d.drhp_val)}</div></div>
        <div class="diff-arrow"><i class="fa-solid fa-arrow-right"></i></div>
        <div class="diff-side after"><label>Final (RHP)</label><div>${esc(d.rhp_val)}</div></div>
      </div>
      <div class="diff-outcome"><i class="fa-solid fa-circle-check"></i><span><strong>Regulatory outcome:</strong> ${esc(d.change_nature)}</span></div>
    </div>`;
  }).join("");
}

// ---------------- Feature 3: timeline ----------------
function timelineSteps(t) {
  return [
    { label: "Bidding opens", date: t.open_date },
    { label: "Bidding closes", date: t.close_date },
    { label: "Basis of allotment", date: t.allotment_date },
    { label: "Refunds", date: t.refund_date },
    { label: "Demat credit", date: t.demat_credit_date },
    { label: "Exchange listing", date: t.listing_date },
    { label: "30-day anchor unlock", date: t.anchor_lockin_30d, lockin: true },
    { label: "90-day anchor unlock", date: t.anchor_lockin_90d, lockin: true },
    { label: "Pre-IPO 180-day unlock", date: t.pre_ipo_lockin_180d, lockin: true },
  ].filter((s) => s.date);
}

function renderCockpitTimeline(data) {
  const t = { ...data.timeline, refund_date: data.primary.refund_date, demat_credit_date: data.primary.demat_credit_date };
  const steps = timelineSteps(t);
  const next = steps.find((s) => daysFromToday(s.date) >= 0);
  const doneCount = steps.filter((s) => daysFromToday(s.date) < 0).length;
  const custom = t.custom_milestones || [];
  $("cockpit-timeline-card").innerHTML = `
    <div class="tl-progress">
      <h4>${doneCount} of ${steps.length} milestones passed</h4>
      <div class="tl-countdown">${next ? `Next: <b>${esc(next.label)}</b> on ${fmtDate(next.date)} (${esc(relLabel(next.date))})` : "All tracked milestones have passed."}</div>
    </div>
    <div class="tl-track">
      ${steps.map((s) => {
        const k = daysFromToday(s.date);
        const cls = [k < 0 ? "done" : "", next && s === next ? "current" : "", s.lockin ? "lockin" : ""].join(" ");
        return `<div class="tl-step ${cls}"><span class="tl-node"></span>
          <div class="tl-label">${esc(s.label)}</div><div class="tl-date">${fmtDate(s.date)}</div><div class="tl-rel">${esc(relLabel(s.date))}</div></div>`;
      }).join("")}
    </div>
    ${custom.length ? `<div class="tl-custom"><div class="subsection-title">Milestones from your spreadsheet</div>
      <div class="table-card"><table class="data-table"><thead><tr><th>Milestone</th><th>Date</th><th>Details</th></tr></thead><tbody>
      ${custom.map((m) => `<tr><td><strong>${esc(m.milestone_name || m.milestone || "")}</strong></td><td>${fmtDate(m.milestone_date || m.date)}</td><td>${esc(m.event_details || m.details || "")}</td></tr>`).join("")}
      </tbody></table></div></div>` : ""}`;
}

// ---------------- Feature 4: prospectus & media ----------------
function renderCockpitMedia(data) {
  const p = data.primary;
  const pm = data.prospectus_and_media || {};
  const f = Array.isArray(pm.filings) ? pm.filings[0] || {} : pm.filings || {};
  const videos = pm.analyst_videos || pm.videos || [];
  const sym = esc(p.symbol);
  const videosHtml = videos.map((v) => `
    <div class="video-card">
      <div class="video-thumb"><i class="fa-brands fa-youtube"></i></div>
      <div>
        <strong>${esc(v.channel_name)}</strong>
        <div class="vt">${esc(v.video_title)}</div>
        <p>${esc(v.key_takeaway || "")}</p>
        <a href="${safeUrl(v.video_url)}" target="_blank" rel="noopener">Watch on YouTube <i class="fa-solid fa-arrow-up-right-from-square"></i></a>
      </div>
    </div>`).join("");
  $("cockpit-media-container").innerHTML = `
    <div class="prospectus-doc-card">
      <div class="prospectus-header-banner">
        <div>
          <h4><i class="fa-solid fa-file-shield icon-blue"></i> Statutory offer documents &amp; regulatory archive</h4>
          <p>${IS_ADMIN ? "Links synced with <code>IPO_Intelligence_Workbook.xlsx</code>; " : ""}SEBI RHP links are scraped live where published.</p>
        </div>
        <div class="doc-actions">
          <span class="badge badge-green"><i class="fa-solid fa-circle-check"></i> SEBI filings</span>
          ${adminOnly(`<button class="doc-action-btn" onclick="openSheetsModal('prospectus_media_links')"><i class="fa-solid fa-file-excel icon-green"></i> Edit links in Excel / CSV</button>`)}
        </div>
      </div>
      <div class="prospectus-action-grid">
        <div class="prospectus-single-card">
          <div><div class="doc-title"><i class="fa-solid fa-file-pdf icon-red"></i> Red Herring Prospectus (RHP)</div>
          <p class="doc-desc">Final offer document with the price band, capital structure and covenants.</p></div>
          <div class="doc-actions">
            <a class="doc-action-btn" href="${safeUrl(f.rhp_pdf_url, "https://www.bseindia.com/markets/PublicIssues/IPOIssues_new.aspx?issue_type=IPO&status=F")}" target="_blank" rel="noopener"><i class="fa-solid fa-download"></i> Open RHP</a>
            <button class="doc-action-btn" data-prospectus="${sym}" data-doc="RHP"><i class="fa-solid fa-eye"></i> Terminal inspector</button>
          </div>
        </div>
        <div class="prospectus-single-card">
          <div><div class="doc-title"><i class="fa-solid fa-file-lines icon-blue"></i> Draft Red Herring Prospectus (DRHP)</div>
          <p class="doc-desc">Preliminary filing with SEBI for risk-factor review and public observations.</p></div>
          <div class="doc-actions">
            <a class="doc-action-btn" href="${safeUrl(f.drhp_pdf_url, "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=10")}" target="_blank" rel="noopener"><i class="fa-solid fa-download"></i> Open DRHP</a>
            <button class="doc-action-btn" data-prospectus="${sym}" data-doc="DRHP"><i class="fa-solid fa-eye"></i> Terminal inspector</button>
          </div>
        </div>
        <div class="prospectus-single-card">
          <div><div class="doc-title"><i class="fa-solid fa-file-contract icon-amber"></i> Anchor allocation</div>
          <p class="doc-desc">Anchor book: allotted institutions, lot sizes and 30 / 90-day lock-in tranches.</p></div>
          <div class="doc-actions">
            <a class="doc-action-btn" href="${safeUrl(f.anchor_letter_pdf_url, "https://www.chittorgarh.net/reports/anchor-investor/")}" target="_blank" rel="noopener"><i class="fa-solid fa-file-pdf icon-red"></i> Anchor document</a>
            <a class="doc-action-btn" href="${safeUrl(f.bse_offer_doc_url, "https://www.bseindia.com/markets/PublicIssues/IPOIssues_new.aspx")}" target="_blank" rel="noopener"><i class="fa-solid fa-landmark"></i> BSE repository</a>
          </div>
        </div>
      </div>
      <div class="wide-strip">
        <div><div class="doc-title"><i class="fa-solid fa-video icon-purple"></i> SEBI audio-visual (AV) presentation</div>
        <p class="doc-desc">Statutory video disclosure prepared by the lead managers summarising business model and risks.</p></div>
        <div class="doc-actions">
          <a class="doc-action-btn" href="${safeUrl(f.drhp_av_mp4_url, "https://www.sebi.gov.in")}" target="_blank" rel="noopener"><i class="fa-solid fa-play"></i> DRHP AV (MP4)</a>
          <a class="doc-action-btn" href="${safeUrl(f.rhp_av_mp4_url, "https://www.sebi.gov.in")}" target="_blank" rel="noopener"><i class="fa-solid fa-play"></i> RHP AV (MP4)</a>
          ${f.chittorgarh_url ? `<a class="doc-action-btn" href="${safeUrl(f.chittorgarh_url)}" target="_blank" rel="noopener"><i class="fa-solid fa-globe"></i> Source dossier</a>` : ""}
        </div>
      </div>
      <div class="meta-strip">
        <span><i class="fa-solid fa-scale-balanced"></i> Legal counsel: <b>${esc(f.lead_counsel || "Per RHP")}</b> · Auditor: <b>${esc(f.statutory_auditors || "Per RHP")}</b></span>
        <span>Filing ref <code>${esc(f.filing_ref || "SEBI/CFD/2026/" + p.symbol)}</code></span>
      </div>
      <div class="subsection-title">
        <span><i class="fa-brands fa-youtube icon-red"></i> Analyst research &amp; video briefings (${videos.length})</span>
        ${adminOnly(`<button class="doc-action-btn" onclick="openSheetsModal('prospectus_media_links')"><i class="fa-solid fa-pen-to-square"></i> Add / edit video links</button>`)}
      </div>
      <div class="prospectus-videos-grid">${videosHtml || `<div class="empty-state">No analyst videos registered yet.</div>`}</div>
    </div>`;
}

// ---------------- Feature 5: analytics ----------------
function renderCockpitAnalytics(data) {
  const p = data.primary;
  const a = data.analytics || {};
  const cap = n(p.price_band_max) || 0;
  const res = a.reservations || [];
  const hasRealRes = res.length > 0 && res.some((r) => n(r.shares_reserved) > 0);

  // Quotas: real reservation table when scraped, otherwise SEBI default split
  let quotaRows = "", quotaBar = "";
  if (hasRealRes) {
    const parents = res.filter((r) => !r.parent_category);
    const palette = [cssVar("--series-1"), cssVar("--series-2"), cssVar("--series-3"), cssVar("--tone-purple"), cssVar("--muted")];
    quotaBar = `<div class="quota-bar">${parents.map((r, i) => `<span title="${esc(r.category_name)} ${fmtNum(r.quota_percent)}%" style="flex:${n(r.quota_percent) || 0};background:${palette[i % palette.length]}"></span>`).join("")}</div>
      <div class="legend" style="margin-bottom:10px">${legendHtml(parents.map((r, i) => ({ label: `${r.category_name} ${fmtNum(r.quota_percent, 2)}%`, color: palette[i % palette.length] })))}</div>`;
    quotaRows = res.map((r) => r.parent_category
      ? `<tr class="child-category-row"><td><span class="tree-line">↳</span>${esc(r.category_name)}</td><td class="num">${fmtNum(r.quota_percent, 2)}%</td><td class="num">${fmtNum(r.shares_reserved, 0)}</td><td class="num">${cap ? fmtCr((r.shares_reserved * cap) / 1e7) : "--"}</td><td class="num">${fmtInr(r.min_investment_inr, 0)}</td></tr>`
      : `<tr class="parent-category-row"><td>${esc(r.category_name)}</td><td class="num">${fmtNum(r.quota_percent, 2)}%</td><td class="num">${fmtNum(r.shares_reserved, 0)}</td><td class="num">${cap ? fmtCr((r.shares_reserved * cap) / 1e7) : "--"}</td><td class="num">${fmtInr(r.min_investment_inr, 0)}</td></tr>`).join("");
  } else if (cap && n(p.total_issue_val_cr)) {
    const total = Math.round((p.total_issue_val_cr * 1e7) / cap);
    const def = [["QIB", 50, null], ["Anchor Investor", 30, "QIB"], ["QIB (Ex. Anchor)", 20, "QIB"], ["NII (HNI)", 15, null], ["bNII > ₹10L", 10, "NII"], ["sNII < ₹10L", 5, "NII"], ["Retail", 35, null]];
    quotaRows = def.map(([c, pct, par]) => `<tr class="${par ? "child-category-row" : "parent-category-row"}"><td>${par ? '<span class="tree-line">↳</span>' : ""}${c}</td><td class="num">${pct}%</td><td class="num">${fmtNum(Math.round((total * pct) / 100), 0)}</td><td class="num">${fmtCr((p.total_issue_val_cr * pct) / 100)}</td><td class="num">--</td></tr>`).join("");
  }

  // Anchors
  const anchors = a.anchors || [];
  const as = a.anchor_summary || {};
  const anchorTotal = anchors.reduce((s, x) => s + (Number(x.amount_cr) || 0), 0);
  const anchorRows = anchors.map((x) => `<tr><td>${esc(x.investor_name)}</td><td><span class="badge badge-amber">${esc(x.investor_category)}</span></td><td class="num">${fmtNum(x.shares_allocated, 0)}</td><td class="num">₹${fmtNum(x.amount_cr)} Cr</td><td class="num">${anchorTotal ? fmtNum((100 * x.amount_cr) / anchorTotal, 1) + "%" : "--"}</td><td>${x.lockin_period_days} days · ${fmtDate(x.lockin_expiry_date)}</td></tr>`).join("");

  // Bids
  const bids = a.bids || [];
  const anyEst = bids.some((b) => Number(b.is_reconstructed) === 1);
  const bidRows = bids.map((b) => {
    const est = Number(b.is_reconstructed) === 1;
    return `<tr class="${est ? "muted-row" : ""}"><td><strong>${esc(b.day_number)}</strong>${est ? ' <span class="badge badge-muted">estimate</span>' : ""}</td>
      <td class="num">${fmtX(b.qib_multiple)}</td><td class="num">${fmtX(b.nii_multiple)}</td><td class="num">${fmtX(b.retail_multiple)}</td><td class="num"><strong>${fmtX(b.total_subscription_times)}</strong></td></tr>`;
  }).join("");

  // Category subscription
  const cats = a.category_subscription || [];
  const catRows = cats.map((c) => `<tr><td>${esc(c.category_name)}</td><td class="num"><strong>${fmtX(c.subscription_times)}</strong></td><td class="num">${fmtNum(c.shares_offered, 0)}</td><td class="num">${fmtNum(c.shares_bid, 0)}</td></tr>`).join("");

  // Lot tiers
  const tiers = a.lot_tiers || [];
  const tierRows = tiers.map((t) => `<tr><td>${esc(t.application_type)}</td><td class="num">${fmtNum(t.lots, 0)}</td><td class="num">${fmtNum(t.shares, 0)}</td><td class="num">${fmtInr(t.amount_inr, 0)}</td></tr>`).join("");

  // Listing day
  const ld = data.listing_day || [];
  const issue = n(p.issue_price) || cap;
  const listingHtml = ld.map((x) => {
    const lo = n(x.low_price), hi = n(x.high_price), op = n(x.open_price), last = n(x.last_trade_price);
    const minV = Math.min(issue, lo ?? issue), maxV = Math.max(issue, hi ?? issue);
    const pos = (v) => (maxV > minV ? ((v - minV) / (maxV - minV)) * 100 : 50);
    return `<div class="panel" style="margin-bottom:12px">
      <div class="panel-head"><h3>${esc(x.exchange)} listing day</h3><span>${gainHtml(((op - issue) / issue) * 100)} at open · ${gainHtml(((last - issue) / issue) * 100)} at close</span></div>
      <div class="ohlc-card">
        <div class="ohlc-cell"><div class="lbl">Issue price</div><div class="val">${fmtInr(issue)}</div></div>
        <div class="ohlc-cell"><div class="lbl">Open</div><div class="val">${fmtInr(op)}</div></div>
        <div class="ohlc-cell"><div class="lbl">High</div><div class="val">${fmtInr(hi)}</div></div>
        <div class="ohlc-cell"><div class="lbl">Low</div><div class="val">${fmtInr(lo)}</div></div>
        <div class="ohlc-cell"><div class="lbl">Last trade</div><div class="val">${fmtInr(last)}</div></div>
      </div>
      ${lo && hi ? `<div class="range-viz" aria-label="Day range">
        <div class="range-line"></div>
        <div class="range-fill" style="left:${pos(lo)}%;width:${pos(hi) - pos(lo)}%"></div>
        <div class="range-tick" style="left:${pos(issue)}%;background:${cssVar("--text-2")}"><span>Issue ₹${fmtNum(issue)}</span></div>
        <div class="range-tick" style="left:${pos(op)}%;background:${cssVar("--series-2")}"><span style="top:-16px">Open</span></div>
        <div class="range-tick" style="left:${pos(last)}%;background:${cssVar("--series-3")}"><span>Close</span></div>
      </div>` : ""}
    </div>`;
  }).join("");

  // Peers
  const peers = a.peer_competitors || [];
  const peerRows = peers.map((x) => `<tr><td><strong>${esc(x.name)}</strong></td><td>${esc(x.issue_type || "--")}</td><td class="num">${fmtCr(x.issue_size_cr ?? x.revenue_cr)}</td><td class="num">${fmtInr(x.issue_price)}</td><td class="num">${isNum(x.pe_ratio) ? fmtNum(x.pe_ratio) + "x" : "--"}</td><td>${gainHtml(x.listing_gain_pct)}</td><td class="num">${fmtInr(x.ltp)}</td><td>${gainHtml(x.return_since_issue_pct)}</td></tr>`).join("");

  $("cockpit-analytics-container").innerHTML = `
    <div class="subtable-block">
      <div class="subtable-title"><i class="fa-solid fa-sitemap"></i> Investor category reservations ${hasRealRes ? '<span class="badge badge-green">From offer document</span>' : '<span class="badge badge-muted">SEBI default split</span>'}</div>
      ${quotaBar}
      <div class="table-card"><table class="data-table nested-allocations-table">
        <thead><tr><th>Category &amp; nested tranches</th><th class="num">% of issue</th><th class="num">Shares reserved</th><th class="num">Value at cap</th><th class="num">Min. investment</th></tr></thead>
        <tbody>${quotaRows || `<tr><td colspan="5" class="empty">Reservation details not published yet.</td></tr>`}</tbody></table></div>
    </div>

    <div class="grid-2">
      <div class="panel panel-chart">
        <div class="panel-head"><div><h3>Bidding curve</h3><p class="panel-sub">${anyEst ? "Hollow points are estimates; the final point is the published figure" : "Cumulative subscription by investor category"}</p></div><div class="legend" id="legend-bids"></div></div>
        <div class="chart-box"><canvas id="chart-bids" role="img" aria-label="Bidding curve"></canvas></div>
      </div>
      <div class="panel panel-chart">
        <div class="panel-head"><div><h3>Demand by category</h3><p class="panel-sub">Times subscribed, including big (bNII) and small (sNII) HNI books</p></div></div>
        <div class="chart-box"><canvas id="chart-catsub" role="img" aria-label="Category subscription"></canvas></div>
      </div>
    </div>

    <div class="grid-2">
      <div class="table-card"><div class="table-caption"><strong>Day-by-day bidding multiples</strong>${anyEst ? "<span>Estimated rows reconstructed from the final figure</span>" : ""}</div>
        <table class="data-table"><thead><tr><th>Phase</th><th class="num">QIB</th><th class="num">NII</th><th class="num">Retail</th><th class="num">Total</th></tr></thead>
        <tbody>${bidRows || `<tr><td colspan="5" class="empty">Bidding has not started.</td></tr>`}</tbody></table></div>
      <div class="table-card"><div class="table-caption"><strong>Category subscription detail</strong>${data.fundamentals?.profile?.total_applications ? `<span>${fmtNum(data.fundamentals.profile.total_applications, 0)} applications</span>` : ""}</div>
        <table class="data-table"><thead><tr><th>Category</th><th class="num">Times</th><th class="num">Shares offered</th><th class="num">Shares bid</th></tr></thead>
        <tbody>${catRows || `<tr><td colspan="4" class="empty">Category-wise figures not published.</td></tr>`}</tbody></table></div>
    </div>

    <div class="subtable-block">
      <div class="subtable-title"><i class="fa-solid fa-anchor"></i> Anchor syndicate &amp; two-tier lock-in ${anchors.length ? `<span class="badge badge-amber">${anchors.length} anchors · ₹${fmtNum(anchorTotal)} Cr</span>` : ""}</div>
      <div class="anchor-summary-card">
        <div class="anchor-lead-banner"><i class="fa-solid fa-quote-left"></i><div>${esc(as.lead_text || "Anchor allocation not disclosed yet.")}</div></div>
        <div class="anchor-metrics-row">
          <div class="anchor-metric-box"><span class="lbl">Bid date</span><span class="val">${esc(as.bid_date || "--")}</span></div>
          <div class="anchor-metric-box"><span class="lbl">Anchor price</span><span class="val">${fmtInr(as.anchor_price)}</span></div>
          <div class="anchor-metric-box"><span class="lbl">% of QIB book</span><span class="val">${esc(as.qib_allotment_pct || "--")}</span></div>
          <div class="anchor-metric-box lockin-box-30"><span class="lbl">Locked 30 days</span><span class="val">${fmtNum(as.shares_locked_30d, 0)}</span><span class="sub-date">Unlocks ${fmtDate(p.anchor_lockin_30d)}</span></div>
          <div class="anchor-metric-box lockin-box-90"><span class="lbl">Locked 90 days</span><span class="val">${fmtNum(as.shares_locked_90d, 0)}</span><span class="sub-date">Unlocks ${fmtDate(p.anchor_lockin_90d)}</span></div>
        </div>
      </div>
      ${anchors.length > 1 ? `<div class="panel panel-chart" style="margin-bottom:12px"><div class="panel-head"><div><h3>Largest anchor allocations</h3><p class="panel-sub">Top ${Math.min(anchors.length, 12)} by amount, ₹ Cr</p></div></div><div class="chart-box" style="height:${Math.min(anchors.length, 12) * 26 + 40}px"><canvas id="chart-anchors" role="img" aria-label="Anchor allocations"></canvas></div></div>` : ""}
      <div class="table-card"><table class="data-table">
        <thead><tr><th>Investor</th><th>Group / category</th><th class="num">Shares</th><th class="num">Amount</th><th class="num">Share of book</th><th>Lock-in</th></tr></thead>
        <tbody>${anchorRows || `<tr><td colspan="6" class="empty">No individual anchor allocations published.</td></tr>`}</tbody></table></div>
    </div>

    ${listingHtml ? `<div class="subtable-block"><div class="subtable-title"><i class="fa-solid fa-bell"></i> Listing-day price discovery <span class="badge badge-green">Real exchange data</span></div>${listingHtml}</div>` : ""}

    ${tierRows ? `<div class="subtable-block"><div class="subtable-title"><i class="fa-solid fa-cubes"></i> Application size tiers</div>
      <div class="table-card"><table class="data-table"><thead><tr><th>Application</th><th class="num">Lots</th><th class="num">Shares</th><th class="num">Amount</th></tr></thead><tbody>${tierRows}</tbody></table></div></div>` : ""}

    ${peerRows ? `<div class="subtable-block"><div class="subtable-title"><i class="fa-solid fa-code-compare"></i> Recently listed sector peers <span class="badge badge-muted">${esc(p.sector)}</span></div>
      <div class="table-card"><table class="data-table"><thead><tr><th>Company</th><th>Board</th><th class="num">Issue size</th><th class="num">Issue price</th><th class="num">P/E</th><th>Listing gain</th><th class="num">LTP</th><th>Return since issue</th></tr></thead><tbody>${peerRows}</tbody></table></div></div>` : ""}
  `;

  // Charts
  const s = [cssVar("--series-1"), cssVar("--series-2"), cssVar("--series-3")];
  $("legend-bids").innerHTML = bids.length ? legendHtml([
    { label: "QIB", color: s[0], type: "line" }, { label: "NII", color: s[1], type: "line" }, { label: "Retail", color: s[2], type: "line" }, { label: "Total", color: cssVar("--text"), type: "line" },
  ]) : "";
  makeChart("chart-bids", () => {
    if (!bids.length) return { empty: "Bidding has not started." };
    const est = bids.map((b) => Number(b.is_reconstructed) === 1);
    const mk = (label, key, color, width = 2) => ({
      label, data: bids.map((b) => b[key]), borderColor: color, backgroundColor: color, borderWidth: width, tension: 0.2,
      pointRadius: 4, pointHoverRadius: 6, pointBorderColor: color, pointBorderWidth: 2,
      pointBackgroundColor: est.map((e) => (e ? cssVar("--surface") : color)),
      segment: { borderDash: (ctx) => (est[ctx.p1DataIndex] ? [5, 4] : undefined) },
    });
    return {
      type: "line",
      data: { labels: bids.map((b) => String(b.day_number).replace(" (est.)", "")), datasets: [mk("QIB", "qib_multiple", s[0]), mk("NII", "nii_multiple", s[1]), mk("Retail", "retail_multiple", s[2]), mk("Total", "total_subscription_times", cssVar("--text"), 2.5)] },
      options: {
        responsive: true, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
        scales: { x: { ...axisCommon(), grid: { display: false } }, y: { ...axisCommon(), title: axisTitle("Times subscribed"), ticks: { ...axisCommon().ticks, callback: (v) => v + "x" } } },
        plugins: { tooltip: { callbacks: { label: (c) => ` ${c.dataset.label}: ${fmtX(c.parsed.y)}${est[c.dataIndex] ? " (estimate)" : ""}` } } },
      },
    };
  });
  makeChart("chart-catsub", () => {
    const rows = cats.filter((c) => !/^total/i.test(c.category_name));
    const fb = !rows.length && bids.length ? [["QIB", bids[bids.length - 1].qib_multiple], ["NII", bids[bids.length - 1].nii_multiple], ["Retail", bids[bids.length - 1].retail_multiple]] : null;
    const src = rows.length ? rows.map((c) => [c.category_name, c.subscription_times]) : fb;
    if (!src || !src.length) return { empty: "No category-wise subscription yet." };
    return {
      type: "bar",
      data: { labels: src.map((r) => r[0]), datasets: [barDataset("Subscribed", src.map((r) => r[1]), cssVar("--series-1"))] },
      options: barOpts({ horizontal: true, valueFmt: (v) => fmtX(v), title: "Times subscribed" }),
    };
  });
  if (anchors.length > 1) {
    makeChart("chart-anchors", () => {
      const top = anchors.slice().sort((x, y) => y.amount_cr - x.amount_cr).slice(0, 12);
      return {
        type: "bar",
        data: { labels: top.map((x) => (x.investor_name.length > 38 ? x.investor_name.slice(0, 36) + "…" : x.investor_name)), datasets: [barDataset("Allotted", top.map((x) => x.amount_cr), cssVar("--series-2"), { maxBarThickness: 16 })] },
        options: barOpts({ horizontal: true, valueFmt: (v) => `₹${fmtNum(v, 1)} Cr`, title: "₹ Cr" }),
      };
    });
  }
}

// ---------------- Feature 6: fundamentals ----------------
function renderCockpitFundamentals(data) {
  const fd = data.fundamentals || {};
  const pr = fd.profile || {};
  const fin = fd.financials || [];
  const kpis = fd.kpis || [];
  const objects = fd.objects || [];
  const box = $("cockpit-fundamentals-container");

  const periods = [...new Set(fin.slice().sort((a, b) => b.period_seq - a.period_seq).map((f) => f.period_label))];
  const metrics = [...new Set(fin.map((f) => f.metric_name))];
  const finVal = (m, per) => fin.find((f) => f.metric_name === m && f.period_label === per)?.value_cr;
  const finTable = metrics.length ? `<div class="table-card"><table class="data-table"><thead><tr><th>₹ Crore</th>${periods.map((x) => `<th class="num">${esc(x)}</th>`).join("")}</tr></thead>
    <tbody>${metrics.map((m) => `<tr><td><strong>${esc(m)}</strong></td>${periods.map((per) => `<td class="num">${fmtNum(finVal(m, per))}</td>`).join("")}</tr>`).join("")}</tbody></table></div>` : "";

  const kpiPeriods = [...new Set(kpis.map((k) => k.period_label))];
  const kpiNames = [...new Set(kpis.map((k) => k.kpi_name))];
  const kpiTable = kpiNames.length ? `<div class="table-card"><table class="data-table"><thead><tr><th>KPI</th>${kpiPeriods.map((x) => `<th class="num">${esc(x)}</th>`).join("")}</tr></thead>
    <tbody>${kpiNames.map((k) => `<tr><td><strong>${esc(k)}</strong></td>${kpiPeriods.map((per) => `<td class="num">${esc(kpis.find((x) => x.kpi_name === k && x.period_label === per)?.value_text || "--")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>` : "";

  const strengths = Array.isArray(pr.competitive_strengths) ? pr.competitive_strengths : [];
  const strengthHtml = strengths.map((s) => {
    const m = String(s).match(/^([^:]{3,60}):\s*(.*)$/);
    return `<li><i class="fa-solid fa-check"></i><span>${m ? `<b>${esc(m[1])}:</b> ${esc(m[2])}` : esc(s)}</span></li>`;
  }).join("");

  const pre = n(pr.promoter_holding_pre_pct), post = n(pr.promoter_holding_post_pct);
  const recoRow = (who) => {
    const v = ["subscribe", "may_apply", "neutral", "avoid"].map((k) => Number(pr[`${who}_${k}`]) || 0);
    const tot = v.reduce((a, b) => a + b, 0);
    if (!tot) return "";
    const col = [cssVar("--good"), cssVar("--series-3"), cssVar("--muted"), cssVar("--bad")];
    return `<div class="reco-row"><span style="text-transform:capitalize">${who}</span><div class="reco-stack" title="Subscribe ${v[0]} · May apply ${v[1]} · Neutral ${v[2]} · Avoid ${v[3]}">${v.map((x, i) => (x ? `<span style="flex:${x};background:${col[i]}"></span>` : "")).join("")}</div></div>`;
  };
  const recos = recoRow("brokers") + recoRow("members");
  const objTotal = objects.reduce((s, o) => s + (Number(o.amount_cr) || 0), 0);

  box.innerHTML = `
    <div class="grid-2" style="margin-top:0">
      <div class="panel">
        <div class="panel-head"><h3>About the company</h3></div>
        <div class="about-block">${(pr.about_text || "").split(/\n\n+/).filter(Boolean).map((x) => `<p>${esc(x)}</p>`).join("") || '<p class="text-muted">Business description not available.</p>'}</div>
        ${strengthHtml ? `<div class="subsection-title">Competitive strengths</div><ul class="strength-list">${strengthHtml}</ul>` : ""}
      </div>
      <div class="panel">
        <div class="panel-head"><h3>Valuation at the offer price</h3></div>
        <div class="val-grid">
          <div class="val-tile"><div class="lbl">P/E pre-issue</div><div class="val">${isNum(pr.pe_pre) ? fmtNum(pr.pe_pre) + "x" : "--"}</div></div>
          <div class="val-tile"><div class="lbl">P/E post-issue</div><div class="val">${isNum(pr.pe_post) ? fmtNum(pr.pe_post) + "x" : "--"}</div></div>
          <div class="val-tile"><div class="lbl">EPS post-issue</div><div class="val">${fmtInr(pr.eps_post)}</div><div class="sub">pre ${fmtInr(pr.eps_pre)}</div></div>
          <div class="val-tile"><div class="lbl">Market cap pre</div><div class="val">${fmtCr(pr.mcap_pre_cr)}</div></div>
          <div class="val-tile"><div class="lbl">Market cap post</div><div class="val">${fmtCr(pr.mcap_post_cr)}</div></div>
          <div class="val-tile"><div class="lbl">Applications</div><div class="val">${fmtNum(pr.total_applications, 0)}</div></div>
        </div>
        ${pre !== null ? `<div class="subsection-title">Promoter holding</div>
          <div class="holding-bars">
            <div class="holding-row"><span>Pre-issue</span><div class="holding-track"><span style="width:${pre}%"></span></div><b class="num">${fmtNum(pre)}%</b></div>
            <div class="holding-row"><span>Post-issue</span><div class="holding-track"><span style="width:${post ?? 0}%;background:${cssVar("--series-2")}"></span></div><b class="num">${fmtNum(post)}%</b></div>
          </div>
          <p class="note-flag">Promoters: ${esc(pr.promoters || "--")}</p>` : ""}
        ${recos ? `<div class="subsection-title"><span>Broker &amp; member recommendations</span><span class="legend">${legendHtml([{ label: "Subscribe", color: cssVar("--good") }, { label: "May apply", color: cssVar("--series-3") }, { label: "Neutral", color: cssVar("--muted") }, { label: "Avoid", color: cssVar("--bad") }])}</span></div>${recos}` : ""}
        ${(pr.company_website || pr.company_email || pr.company_phone) ? `<div class="subsection-title">Company contact</div><div class="contact-list">
          ${pr.company_website ? `<div><i class="fa-solid fa-globe"></i><a href="${safeUrl(pr.company_website)}" target="_blank" rel="noopener">${esc(pr.company_website)}</a></div>` : ""}
          ${pr.company_email ? `<div><i class="fa-solid fa-envelope"></i>${esc(pr.company_email)}</div>` : ""}
          ${pr.company_phone ? `<div><i class="fa-solid fa-phone"></i>${esc(pr.company_phone)}</div>` : ""}</div>` : ""}
      </div>
    </div>

    <div class="grid-2">
      <div class="panel panel-chart">
        <div class="panel-head"><div><h3>Revenue &amp; profit trend</h3><p class="panel-sub">Restated, ₹ crore, oldest period first</p></div><div class="legend" id="legend-fin"></div></div>
        <div class="chart-box"><canvas id="chart-financials" role="img" aria-label="Financial trend"></canvas></div>
      </div>
      <div class="panel panel-chart">
        <div class="panel-head"><div><h3>Use of proceeds</h3><p class="panel-sub">${objTotal ? `₹${fmtNum(objTotal)} Cr earmarked across ${objects.length} objects` : "Objects of the issue"}</p></div></div>
        <div class="chart-box"><canvas id="chart-objects" role="img" aria-label="Objects of the issue"></canvas></div>
      </div>
    </div>

    ${finTable ? `<div class="subtable-block"><div class="subtable-title"><i class="fa-solid fa-table"></i> Restated financials</div>${finTable}</div>` : ""}
    ${kpiTable ? `<div class="subtable-block"><div class="subtable-title"><i class="fa-solid fa-gauge-high"></i> Key performance indicators</div>${kpiTable}</div>` : ""}
    ${objects.length ? `<div class="subtable-block"><div class="subtable-title"><i class="fa-solid fa-bullseye"></i> Objects of the issue</div>
      <div class="table-card"><table class="data-table"><thead><tr><th>#</th><th>Object</th><th class="num">Amount</th></tr></thead><tbody>
      ${objects.map((o) => `<tr><td>${o.seq}</td><td>${esc(o.object_text)}</td><td class="num">${isNum(o.amount_cr) ? "₹" + fmtNum(o.amount_cr) + " Cr" : "--"}</td></tr>`).join("")}</tbody></table></div></div>` : ""}
  `;

  const incomeKey = metrics.find((m) => /total income|revenue/i.test(m));
  const patKey = metrics.find((m) => /profit after tax|pat/i.test(m));
  $("legend-fin").innerHTML = incomeKey && patKey ? legendHtml([{ label: "Total income", color: cssVar("--series-1") }, { label: "Profit after tax", color: cssVar("--series-3") }]) : "";
  makeChart("chart-financials", () => {
    if (!incomeKey && !patKey) return { empty: "Financial statements not published on the dossier." };
    const ds = [];
    if (incomeKey) ds.push(barDataset("Total income", periods.map((x) => finVal(incomeKey, x)), cssVar("--series-1")));
    if (patKey) ds.push(barDataset("Profit after tax", periods.map((x) => finVal(patKey, x)), cssVar("--series-3")));
    return { type: "bar", data: { labels: periods, datasets: ds }, options: barOpts({ valueFmt: (v) => `₹${fmtNum(v, 0)}`, title: "₹ Cr" }) };
  });
  makeChart("chart-objects", () => {
    const rows = objects.filter((o) => isNum(o.amount_cr) && o.amount_cr > 0);
    if (!rows.length) return { empty: objects.length ? "Amounts are not split by object (e.g. a pure offer for sale)." : "Objects not published." };
    const short = (t) => (t.length > 34 ? t.slice(0, 32) + "…" : t);
    return {
      type: "bar",
      data: { labels: rows.map((o) => short(o.object_text)), datasets: [barDataset("Earmarked", rows.map((o) => o.amount_cr), cssVar("--series-1"), { maxBarThickness: 18 })] },
      options: { ...barOpts({ horizontal: true, valueFmt: (v) => `₹${fmtNum(v, 1)} Cr`, title: "₹ Cr" }),
        plugins: { tooltip: { callbacks: { title: (it) => rows[it[0].dataIndex].object_text, label: (c) => ` ₹${fmtNum(c.parsed.x)} Cr (${fmtNum((100 * c.parsed.x) / objTotal, 1)}%)` } } } },
    };
  });
}

// =====================================================================
// MARKET MODE
// =====================================================================
function loadMarketGmpHeatmap() {
  getJSON("/api/gmp/heatmap").then((rows) => { lastMarketHeatmap = rows || []; renderHeatmapMatrix(lastMarketHeatmap); })
    .catch((err) => { $("market-gmp-matrix").innerHTML = `<tbody><tr><td class="empty">Heatmap unavailable: ${esc(err.message)}</td></tr></tbody>`; });
}

function heatColor(v, maxAbs) {
  if (!isNum(v)) return "transparent";
  const t = Math.min(1, Math.abs(v) / (maxAbs || 1));
  const base = v >= 0 ? cssVar("--series-1") : cssVar("--bad");
  const alpha = Math.round((0.08 + t * 0.62) * 255).toString(16).padStart(2, "0");
  return base + alpha;
}

function renderHeatmapMatrix(rows) {
  const platforms = ["InvestorGain", "IPOWatch", "IPOPremium"];
  const extra = [...new Set(rows.map((r) => r.platform_name))].filter((pl) => !platforms.includes(pl));
  const cols = platforms.concat(extra);
  const groups = new Map();
  rows.forEach((r) => {
    if (heatmapStatus !== "all" && r.status !== heatmapStatus) return;
    if (!groups.has(r.symbol)) groups.set(r.symbol, { symbol: r.symbol, company: r.company_name, status: r.status, price: r.issue_price, q: {} });
    groups.get(r.symbol).q[r.platform_name] = r;
  });
  const list = [...groups.values()];
  const gains = rows.map((r) => Number(r.estimated_gain_percent)).filter((v) => !isNaN(v));
  const maxAbs = Math.max(10, ...gains.map(Math.abs));
  $("heatmap-legend").innerHTML = `<span>Implied gain:</span><span class="gain down">-${fmtNum(maxAbs, 0)}%</span>
    <div class="hm-scale">${[-1, -0.6, -0.3, -0.05, 0.05, 0.3, 0.6, 1].map((t) => `<span style="background:${heatColor(t * maxAbs, maxAbs)}"></span>`).join("")}</div>
    <span class="gain up">+${fmtNum(maxAbs, 0)}%</span><span>· Spread flags disagreement between platforms (≥5% of price)</span>`;
  if (!list.length) { $("market-gmp-matrix").innerHTML = `<tbody><tr><td class="empty">No GMP quotes for this filter.</td></tr></tbody>`; return; }
  $("market-gmp-matrix").innerHTML = `
    <thead><tr><th>Offering</th><th>Status</th>${cols.map((c) => `<th class="plat-col">${platformLink(c)}</th>`).join("")}<th class="num">Spread</th></tr></thead>
    <tbody>${list.map((g) => {
      const vals = Object.values(g.q).map((q) => Number(q.gmp_inr));
      const spread = vals.length > 1 ? Math.max(...vals) - Math.min(...vals) : null;
      const spreadPct = spread !== null && g.price ? (spread / g.price) * 100 : null;
      return `<tr>
        <td><div class="row-name" data-cockpit="${esc(g.symbol)}">${esc(g.company)}</div><div class="company-cell-sub mono">${esc(g.symbol)}${g.price ? ` · ₹${fmtNum(g.price)}` : " · price TBA"}</div></td>
        <td><span class="${statusBadge(g.status)}">${esc(g.status)}</span></td>
        ${cols.map((c) => {
          const q = g.q[c];
          if (!q) return `<td class="hm-cell empty">no quote</td>`;
          const gain = g.price ? Number(q.estimated_gain_percent) : null;
          return `<td class="hm-cell" style="background:${heatColor(gain, maxAbs)}" title="${esc(c)}: ₹${fmtNum(q.gmp_inr)}">${gain !== null ? fmtPct(gain, 1) : "--"}<small>₹${fmtNum(q.gmp_inr)}</small></td>`;
        }).join("")}
        <td class="num">${spread !== null ? `₹${fmtNum(spread, 1)}${spreadPct !== null && spreadPct >= 5 ? ' <span class="badge badge-amber">wide</span>' : ""}` : "--"}</td>
      </tr>`;
    }).join("")}</tbody>`;
}

function loadMarketScoreboard() {
  Promise.all([getJSON("/api/gmp/scoreboard"), getJSON("/api/accuracy/points")]).then(([scores, pts]) => {
    $("market-scoreboard-tbody").innerHTML = scoreboardRowsHtml(scores || [], true) || `<tr><td colspan="11" class="empty">No listed IPOs evaluated yet.</td></tr>`;
    const plats = [...new Set((pts || []).map((p) => p.platform_name))];
    $("legend-scatter").innerHTML = legendHtml(plats.map((pl) => ({ label: pl, color: platformColor(pl), type: "dot" })).concat([{ label: "Perfect forecast", color: cssVar("--muted"), type: "line", dashed: true }]));
    makeChart("chart-accuracy-scatter", () => {
      if (!pts || !pts.length) return { empty: "No evaluated forecasts yet." };
      const all = pts.flatMap((p) => [p.predicted_pct, p.actual_pct]).map(Number);
      const lo = Math.floor(Math.min(0, ...all) / 10) * 10, hi = Math.ceil(Math.max(...all) / 10) * 10;
      return {
        type: "scatter",
        data: {
          datasets: plats.map((pl) => ({
            label: pl, data: pts.filter((p) => p.platform_name === pl).map((p) => ({ x: p.predicted_pct, y: p.actual_pct, r: p })),
            backgroundColor: platformColor(pl), borderColor: cssVar("--surface"), borderWidth: 2, pointRadius: 5, pointHoverRadius: 8,
          })).concat([{ type: "line", label: "Perfect forecast", data: [{ x: lo, y: lo }, { x: hi, y: hi }], borderColor: cssVar("--muted"), borderDash: [5, 5], borderWidth: 1.5, pointRadius: 0 }]),
        },
        options: {
          responsive: true, maintainAspectRatio: false,
          scales: {
            x: { ...axisCommon(), min: lo, max: hi, title: axisTitle("GMP-implied gain (%)"), ticks: { ...axisCommon().ticks, callback: (v) => v + "%" } },
            y: { ...axisCommon(), min: lo, max: hi, title: axisTitle("Actual listing gain (%)"), ticks: { ...axisCommon().ticks, callback: (v) => v + "%" } },
          },
          plugins: { tooltip: { filter: (c) => !!c.raw.r, callbacks: {
            title: (it) => `${it[0].raw.r.company_name} · ${it[0].raw.r.platform_name}`,
            label: (c) => [` Predicted ${fmtPct(c.raw.x)} (₹${fmtNum(c.raw.r.last_gmp_inr)} GMP)`, ` Actual ${fmtPct(c.raw.y)}`, ` Error ${fmtNum(c.raw.r.absolute_error_pct)} pp`],
          } } },
          onClick: (_, els, chart) => { const r = els.length && chart.data.datasets[els[0].datasetIndex].data[els[0].index].r; if (r) openCompanyCockpit(r.symbol); },
        },
      };
    });
    makeChart("chart-accuracy-mae", () => {
      if (!scores || !scores.length) return { empty: "No evaluated forecasts yet." };
      return {
        type: "bar",
        data: { labels: scores.map((s) => s.platform_name), datasets: [barDataset("Mean absolute error", scores.map((s) => s.mean_absolute_error_pct), scores.map((s) => platformColor(s.platform_name)), { maxBarThickness: 44 })] },
        options: { ...barOpts({ valueFmt: (v) => `${Number(v).toFixed(1)} pp`, title: "Mean absolute error (pp)", suggestedMin: 0 }),
          plugins: { tooltip: { callbacks: { afterLabel: (c) => { const s = scores[c.dataIndex]; return ` Bias ${fmtPct(s.signed_bias_pct)} · ${s.total_evaluated_ipos} IPOs · direction ${fmtNum(s.direction_hit_rate_pct, 0)}%`; } } } } },
      };
    });
  }).catch((err) => toast("Scoreboard unavailable", err.message, "err"));
}

// ---------------- Regulatory variance tree ----------------
let allMarketDiffs = [];
let activeDiffSymbol = null;
let currentDiffsFilter = "all";

function loadMarketDiffs() {
  const container = $("diffs-company-source-list");
  container.innerHTML = `<div class="empty-state"><i class="fa-solid fa-spinner fa-spin"></i> Loading variances…</div>`;
  getJSON("/api/drhp-diffs").then((diffs) => {
    allMarketDiffs = diffs || [];
    const m = new Map();
    allMarketDiffs.forEach((d) => { if (!m.has(d.symbol)) m.set(d.symbol, { symbol: d.symbol, company_name: d.company_name, sector: d.sector, segment: d.segment || "Mainboard", status: d.status }); });
    window.diffCompaniesList = [...m.values()];
    if (!window.diffCompaniesList.length) { container.innerHTML = `<div class="empty-state">No regulatory variance records.</div>`; return; }
    if (!activeDiffSymbol || !m.has(activeDiffSymbol)) activeDiffSymbol = window.diffCompaniesList[0].symbol;
    document.querySelectorAll("#diffs-segment-filter-group .btn-segment-filter").forEach((btn) => {
      btn.onclick = () => {
        document.querySelectorAll("#diffs-segment-filter-group .btn-segment-filter").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        currentDiffsFilter = btn.dataset.filter;
        renderDiffsSidebar();
      };
    });
    $("diffs-search-input").oninput = renderDiffsSidebar;
    renderDiffsSidebar();
    renderDiffsActiveCanvas();
  }).catch((err) => { container.innerHTML = `<div class="empty-state">Failed to load variances: ${esc(err.message)}</div>`; });
}

function sidebarItemHtml(c, active) {
  const dot = c.status === "Upcoming" ? cssVar("--series-1") : c.status === "Open" ? cssVar("--series-3") : cssVar("--tone-purple");
  return `<div class="nlm-company-item ${active ? "active" : ""}" data-sym="${esc(c.symbol)}">
    <div class="nlm-company-top"><span class="nlm-symbol"><span class="legend-dot" style="background:${dot}"></span>${esc(c.symbol)}</span>${segBadge(c.segment)}</div>
    <div class="nlm-name" title="${esc(c.company_name)}">${esc(c.company_name)}</div></div>`;
}

function renderDiffsSidebar() {
  const container = $("diffs-company-source-list");
  const q = ($("diffs-search-input")?.value || "").toLowerCase().trim();
  const filtered = (window.diffCompaniesList || []).filter((c) => (currentDiffsFilter === "all" || c.segment === currentDiffsFilter) && (!q || `${c.company_name} ${c.symbol}`.toLowerCase().includes(q)));
  if (!filtered.length) { container.innerHTML = `<div class="empty-state">No issuers match.</div>`; return; }
  if (!filtered.find((c) => c.symbol === activeDiffSymbol)) { activeDiffSymbol = filtered[0].symbol; renderDiffsActiveCanvas(); }
  container.innerHTML = filtered.map((c) => sidebarItemHtml(c, c.symbol === activeDiffSymbol)).join("");
  container.querySelectorAll(".nlm-company-item").forEach((el) => el.addEventListener("click", () => { activeDiffSymbol = el.dataset.sym; renderDiffsSidebar(); renderDiffsActiveCanvas(); }));
}

function renderDiffsActiveCanvas() {
  const c = (window.diffCompaniesList || []).find((x) => x.symbol === activeDiffSymbol);
  if (!c) return;
  const items = allMarketDiffs.filter((d) => d.symbol === activeDiffSymbol);
  $("diffs-canvas-header").innerHTML = `
    <div class="nlm-header-left"><h3>${esc(c.company_name)}</h3><span class="badge badge-purple mono">${esc(c.symbol)}</span>${segBadge(c.segment)}<span class="badge badge-muted">${esc(c.sector || "")}</span><span class="badge badge-teal">${items.length} variances</span></div>
    <div class="doc-actions">
      ${adminOnly(`<button class="btn btn-sm" onclick="openSheetsModal('regulatory_variances')"><i class="fa-solid fa-table-cells"></i> Edit in Excel</button>`)}
      <button class="btn btn-sm btn-ink" data-cockpit="${esc(c.symbol)}"><i class="fa-solid fa-gauge-high"></i> Open cockpit</button>
    </div>`;
  $("diffs-tree-stage").innerHTML = `
    <div class="nlm-root-card"><div class="nlm-root-info"><div class="nlm-root-icon"><i class="fa-solid fa-file-shield"></i></div>
      <div><div class="nlm-root-title">DRHP → RHP variance map</div><div class="nlm-root-sub">Post-filing adjustments to capital structure, OFS and issue parameters</div></div></div>
      <span class="badge badge-green"><i class="fa-solid fa-check"></i> SEBI ICDR 2018</span></div>
    <div class="nlm-variance-grid">${items.map((d) => {
      const pct = n(d.percentage_change);
      return `<div class="nlm-variance-card">
        <div class="nlm-variance-header"><span class="nlm-param-title"><i class="fa-solid fa-scale-balanced"></i>${esc(d.parameter_name)}</span>${pct ? `<span class="badge ${pct > 0 ? "badge-amber" : "badge-green"}">${pct > 0 ? "+" : ""}${fmtNum(pct)}%</span>` : '<span class="badge badge-muted">Structural</span>'}</div>
        <div class="nlm-comparison-strip"><div class="nlm-comp-box"><div class="lbl">Draft (DRHP)</div><div class="val">${esc(d.drhp_val)}</div></div><div class="nlm-comp-box after"><div class="lbl">Approved (RHP)</div><div class="val">${esc(d.rhp_val)}</div></div></div>
        <div class="nlm-rationale"><i class="fa-solid fa-shield-halved"></i><strong>Rationale:</strong> ${esc(d.change_nature)}</div></div>`;
    }).join("") || '<div class="empty-state">No variances recorded.</div>'}</div>`;
}

// ---------------- Market timeline (Gantt + cards) ----------------
function loadMarketTimeline() {
  getJSON("/api/timeline").then((rows) => {
    rows = rows || [];
    renderGantt(rows);
    $("market-timeline-container").innerHTML = rows.map((it) => {
      const cell = (label, date, lock) => `<div class="milestone-item ${lock ? "milestone-lockin" : ""} ${daysFromToday(date) < 0 ? "past" : ""}"><div class="milestone-label">${label}</div><div class="milestone-date">${fmtDate(date)}</div></div>`;
      return `<div class="timeline-card">
        <div class="timeline-header"><h3 data-cockpit="${esc(it.symbol)}">${esc(it.company_name)} <span class="text-muted mono" style="font-size:11.5px">${esc(it.symbol)}</span></h3><span class="${statusBadge(it.status)}">${esc(it.status)}</span></div>
        <div class="milestones-track">
          ${cell("Bidding opens", it.open_date)}${cell("Bidding closes", it.close_date)}${cell("Allotment", it.allotment_date)}
          ${cell("Listing", it.listing_date)}${cell("30-day anchor unlock", it.anchor_lockin_30d, true)}${cell("90-day anchor unlock", it.anchor_lockin_90d, true)}
        </div></div>`;
    }).join("");
  }).catch((err) => toast("Timeline unavailable", err.message, "err"));
}

function renderGantt(rows) {
  const box = $("market-gantt");
  const t0 = today();
  const dated = rows.filter((r) => parseISO(r.open_date));
  if (!dated.length) { box.innerHTML = `<div class="empty-state">No dated offerings.</div>`; return; }
  // window: 45 days back to 100 days ahead, clipped to data
  const allDates = dated.flatMap((r) => [r.open_date, r.listing_date, r.anchor_lockin_30d, r.anchor_lockin_90d].map(parseISO).filter(Boolean));
  let start = new Date(Math.max(Math.min(...allDates), t0 - 50 * 86400000));
  let end = new Date(Math.min(Math.max(...allDates), +t0 + 110 * 86400000));
  start = new Date(start.getFullYear(), start.getMonth(), 1);
  end = new Date(end.getFullYear(), end.getMonth() + 1, 1);
  const span = end - start;
  const pos = (d) => { const x = parseISO(d) || d; return ((x - start) / span) * 100; };
  const inRange = (d) => { const x = parseISO(d); return x && x >= start && x <= end; };
  const weeks = [];
  for (let d = new Date(start); d <= end; d = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 7)) weeks.push(new Date(d));
  const ticks = [];
  for (let d = new Date(start); d < end; d = new Date(d.getFullYear(), d.getMonth() + 1, 1)) ticks.push(new Date(d));
  const grid = weeks.map((d) => `<span class="gantt-gridline" style="left:${pos(d)}%"></span>`).join("");
  const todayLine = t0 >= start && t0 <= end ? `<span class="gantt-todayline" style="left:${pos(t0)}%"></span>` : "";
  const visible = dated.filter((r) => [r.open_date, r.listing_date, r.anchor_lockin_30d, r.anchor_lockin_90d].some(inRange))
    .sort((a, b) => (parseISO(a.open_date) - parseISO(b.open_date)));
  box.innerHTML = `<div class="gantt-inner">
    <div class="gantt-axis"><div></div><div class="gantt-axis-track">${ticks.map((d) => `<span class="gantt-tick" style="left:${pos(d)}%">${MONTHS[d.getMonth()]} ${d.getFullYear()}</span>`).join("")}</div></div>
    ${visible.map((r) => {
      const clip = (d) => Math.max(0, Math.min(100, pos(d)));
      const bidL = clip(r.open_date), bidR = clip(r.close_date || r.open_date);
      const waitR = r.listing_date ? clip(r.listing_date) : bidR;
      const mark = (d, cls, label) => (inRange(d) ? `<span class="gantt-mark ${cls}" style="left:${pos(d)}%" title="${label} ${fmtDate(d)}"></span>` : "");
      return `<div class="gantt-row">
        <div class="gantt-name" data-cockpit="${esc(r.symbol)}" title="${esc(r.company_name)}"><span class="legend-dot" style="background:${r.status === "Upcoming" ? cssVar("--series-1") : r.status === "Open" ? cssVar("--series-3") : cssVar("--tone-purple")}"></span>${esc(r.company_name)}</div>
        <div class="gantt-track">${grid}${todayLine}
          <span class="gantt-bar wait" style="left:${bidR}%;width:${Math.max(0, waitR - bidR)}%" title="Allotment to listing"></span>
          <span class="gantt-bar bid" style="left:${bidL}%;width:${Math.max(0.6, bidR - bidL)}%" title="Bidding ${fmtDate(r.open_date)} – ${fmtDate(r.close_date)}"></span>
          ${mark(r.listing_date, "list", "Listing")}${mark(r.anchor_lockin_30d, "l30", "30-day anchor unlock")}${mark(r.anchor_lockin_90d, "l90", "90-day anchor unlock")}
        </div></div>`;
    }).join("")}</div>`;
}

// ---------------- Repository tree ----------------
let allRepoFilings = [];
let activeRepoSymbol = null;
let currentRepoFilter = "all";

function loadMarketRepository() {
  const container = $("repo-company-source-list");
  container.innerHTML = `<div class="empty-state"><i class="fa-solid fa-spinner fa-spin"></i> Loading sources…</div>`;
  getJSON("/api/filings").then((filings) => {
    allRepoFilings = filings || [];
    if (!allRepoFilings.length) { container.innerHTML = `<div class="empty-state">No filings found.</div>`; return; }
    if (!activeRepoSymbol || !allRepoFilings.find((f) => f.symbol === activeRepoSymbol)) activeRepoSymbol = allRepoFilings[0].symbol;
    document.querySelectorAll("#repo-segment-filter-group .btn-segment-filter").forEach((btn) => {
      btn.onclick = () => {
        document.querySelectorAll("#repo-segment-filter-group .btn-segment-filter").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        currentRepoFilter = btn.dataset.filter;
        renderRepoSidebar();
      };
    });
    $("repo-search-input").oninput = renderRepoSidebar;
    renderRepoSidebar();
    renderRepoActiveCanvas();
  }).catch((err) => { container.innerHTML = `<div class="empty-state">Failed to load filings: ${esc(err.message)}</div>`; });
}

function renderRepoSidebar() {
  const container = $("repo-company-source-list");
  const q = ($("repo-search-input")?.value || "").toLowerCase().trim();
  const filtered = allRepoFilings.filter((f) => (currentRepoFilter === "all" || f.segment === currentRepoFilter) && (!q || `${f.company_name} ${f.symbol}`.toLowerCase().includes(q)));
  if (!filtered.length) { container.innerHTML = `<div class="empty-state">No offerings match.</div>`; return; }
  if (!filtered.find((f) => f.symbol === activeRepoSymbol)) { activeRepoSymbol = filtered[0].symbol; renderRepoActiveCanvas(); }
  container.innerHTML = filtered.map((f) => sidebarItemHtml(f, f.symbol === activeRepoSymbol)).join("");
  container.querySelectorAll(".nlm-company-item").forEach((el) => el.addEventListener("click", () => { activeRepoSymbol = el.dataset.sym; renderRepoSidebar(); renderRepoActiveCanvas(); }));
}

function nodeCard(title, tag, tagCls, desc, url, icon, linkLabel) {
  return `<div class="nlm-node-card"><div class="nlm-node-title"><span>${title}</span><span class="badge ${tagCls}">${tag}</span></div>
    <div class="nlm-node-desc">${desc}</div><a href="${safeUrl(url)}" target="_blank" rel="noopener" class="nlm-link-btn"><i class="${icon}"></i> ${linkLabel} <i class="fa-solid fa-arrow-up-right-from-square" style="font-size:10px"></i></a></div>`;
}

function renderRepoActiveCanvas() {
  const f = allRepoFilings.find((x) => x.symbol === activeRepoSymbol);
  if (!f) { $("repo-canvas-header").innerHTML = ""; $("repo-tree-stage").innerHTML = `<div class="empty-state">Select an offering on the left.</div>`; return; }
  $("repo-canvas-header").innerHTML = `
    <div class="nlm-header-left"><h3>${esc(f.company_name)}</h3><span class="badge badge-purple mono">${esc(f.symbol)}</span>${segBadge(f.segment)}<span class="badge badge-muted">${esc(f.sector || "")}</span><span class="${statusBadge(f.status)}">${esc(f.status)}</span></div>
    <div class="doc-actions">
      ${adminOnly(`<button class="btn btn-sm" onclick="openSheetsModal('prospectus_media_links')"><i class="fa-solid fa-table-cells"></i> Edit links in Excel</button>`)}
      <button class="btn btn-sm btn-ink" data-cockpit="${esc(f.symbol)}"><i class="fa-solid fa-gauge-high"></i> Open cockpit</button>
    </div>`;
  const videos = (f.videos || []).map((v) => nodeCard(`<i class="fa-brands fa-youtube icon-red"></i> ${esc(v.channel_name)}`, "Video", "badge-muted", esc(v.video_title), v.video_url, "fa-solid fa-play", "Watch briefing")).join("");
  $("repo-tree-stage").innerHTML = `
    <div class="nlm-root-card"><div class="nlm-root-info"><div class="nlm-root-icon"><i class="fa-solid fa-cubes-stacked"></i></div>
      <div><div class="nlm-root-title">${esc(f.company_name)} knowledge &amp; media hub</div><div class="nlm-root-sub">Counsel: ${esc(f.lead_counsel || "Per RHP")} · Auditors: ${esc(f.statutory_auditors || "Per RHP")}</div></div></div>
      <span class="badge badge-teal mono">${esc(f.filing_ref || "SEBI/CFD/2026/" + f.symbol)}</span></div>
    <div class="nlm-branch-container">
      <div class="nlm-branch-cluster"><div class="nlm-cluster-header"><i class="fa-solid fa-file-pdf icon-red"></i> Statutory offer documents</div>
        ${nodeCard("Red Herring Prospectus (RHP)", "Final", "badge-teal", "SEBI-approved offer document with capital structure and allocation tranches.", f.rhp_pdf_url, "fa-solid fa-file-pdf", "Open RHP")}
        ${nodeCard("Draft Red Herring Prospectus (DRHP)", "Draft", "badge-slate", "Initial draft filed with SEBI CFD for observations.", f.drhp_pdf_url, "fa-solid fa-file-pdf", "Open DRHP")}
        ${nodeCard("Anchor allotment", "Syndicate", "badge-amber", "Anchor book with 30-day and 90-day lock-in disclosures.", f.anchor_letter_pdf_url, "fa-solid fa-file-pdf", "Open anchor document")}
      </div>
      <div class="nlm-branch-cluster"><div class="nlm-cluster-header"><i class="fa-solid fa-building-columns icon-blue"></i> Exchange &amp; regulator portals</div>
        ${nodeCard("BSE public issues", "Official", "badge-muted", "Exchange circulars, issue announcements and basis of allotment.", f.bse_offer_doc_url || "https://www.bseindia.com/markets/PublicIssues/IPOIssues_new.aspx", "fa-solid fa-globe", "Open BSE portal")}
        ${nodeCard("SEBI CFD issuance tracker", "Regulator", "badge-muted", "SEBI observation records and clearance status.", f.sebi_portal_url || "https://www.sebi.gov.in", "fa-solid fa-shield-halved", "Open SEBI portal")}
      </div>
      <div class="nlm-branch-cluster"><div class="nlm-cluster-header"><i class="fa-solid fa-clapperboard icon-purple"></i> Statutory AV presentations</div>
        ${nodeCard("DRHP audio-visual (MP4)", "Draft", "badge-purple", "ICDR-mandated AV presentation of the business model.", f.drhp_av_mp4_url, "fa-solid fa-video", "Open DRHP video")}
        ${nodeCard("RHP audio-visual (MP4)", "Final", "badge-purple", "Final management presentation before bidding opens.", f.rhp_av_mp4_url, "fa-solid fa-video", "Open RHP video")}
      </div>
      <div class="nlm-branch-cluster"><div class="nlm-cluster-header"><i class="fa-solid fa-microphone-lines icon-amber"></i> Analyst &amp; executive media</div>
        ${videos || '<div class="nlm-node-card"><div class="nlm-node-desc">No analyst briefings recorded yet.</div></div>'}
      </div>
    </div>`;
}

// ---------------- Reports engine ----------------
const REPORT_CHARTS = {
  1: { label: "sector", value: "total_capital_mobilized_cr", title: "Capital mobilised (₹ Cr)", fmt: (v) => `₹${fmtNum(v, 0)} Cr` },
  2: { label: "platform_name", value: "mean_absolute_error_pct", title: "Mean absolute error (pp)", fmt: (v) => `${fmtNum(v, 1)} pp`, platform: true },
  3: { label: "symbol", value: "listing_day_gain_pct", title: "Listing-day gain (%)", fmt: (v) => fmtPct(v, 1), signed: true },
  4: { label: "symbol", value: "total_locked_value_cr", title: "Anchor capital locked (₹ Cr)", fmt: (v) => `₹${fmtNum(v, 0)} Cr` },
  5: { label: "symbol", value: "actual_listing_gain_pct", title: "Actual listing gain (%)", fmt: (v) => fmtPct(v, 1), signed: true },
  6: { label: "symbol", value: "open_gain_pct", title: "Gain at listing open (%)", fmt: (v) => fmtPct(v, 1), signed: true },
  7: { label: "symbol", value: "spread_dispersion_pct", title: "GMP spread as % of price", fmt: (v) => `${fmtNum(v, 1)}%` },
};

function loadMarketReport(repId) {
  getJSON(`/api/reports/${repId}`).then((rep) => {
    $("report-title").textContent = rep.title || "Report";
    $("report-desc").textContent = rep.description || "";
    const data = rep.data || [];
    const thead = $("report-thead"), tbody = $("report-tbody");
    if (!data.length) {
      thead.innerHTML = ""; tbody.innerHTML = `<tr><td class="empty">No records returned.</td></tr>`;
    } else {
      const keys = Object.keys(data[0]);
      const numeric = keys.filter((k) => data.every((r) => r[k] === null || typeof r[k] === "number"));
      thead.innerHTML = `<tr>${keys.map((k) => `<th class="${numeric.includes(k) ? "num" : ""}">${esc(k.replace(/_/g, " "))}</th>`).join("")}</tr>`;
      tbody.innerHTML = data.map((r) => `<tr>${keys.map((k) => {
        const v = r[k];
        if (k === "symbol") return `<td><span class="company-clickable" data-cockpit="${esc(v)}"><span class="mono">${esc(v)}</span></span></td>`;
        if (k === "platform_name") return `<td>${platformLink(v)}</td>`;
        if (typeof v === "number") return `<td class="num">${/gain|pct|bias/.test(k) ? gainHtml(v) : fmtNum(v)}</td>`;
        return `<td>${v === null || v === undefined ? '<span class="text-muted">--</span>' : esc(v)}</td>`;
      }).join("")}</tr>`).join("");
    }
    const cfg = REPORT_CHARTS[repId];
    $("report-chart-panel").style.display = cfg && data.length ? "" : "none";
    if (cfg && data.length) {
      makeChart("chart-report", () => {
        const rows = data.filter((r) => isNum(r[cfg.value])).slice(0, 30);
        if (!rows.length) return { empty: "Nothing to chart." };
        const colors = rows.map((r) => (cfg.platform ? platformColor(r[cfg.label]) : cfg.signed && r[cfg.value] < 0 ? cssVar("--bad") : cssVar("--series-1")));
        return {
          type: "bar",
          data: { labels: rows.map((r) => r[cfg.label]), datasets: [barDataset(cfg.title, rows.map((r) => r[cfg.value]), colors)] },
          options: barOpts({ valueFmt: cfg.fmt, title: cfg.title }),
        };
      });
    }
  }).catch((err) => toast("Report unavailable", err.message, "err"));
}

// =====================================================================
// PLATFORM FORENSICS MODAL
// =====================================================================
window.openPlatformModal = openPlatformModal;
function openPlatformModal(platformName) {
  const modal = $("platform-modal");
  $("platform-modal-title").innerHTML = `${platformDot(platformName)} ${esc(platformName)} accuracy forensics`;
  const verdict = $("platform-modal-verdict");
  verdict.textContent = "Analyzing…";
  verdict.className = "badge badge-muted";
  $("platform-modal-subtitle").textContent = `Every listed IPO ${platformName} quoted, its last GMP before listing, and the real listing gain`;
  const body = $("platform-modal-body");
  body.innerHTML = `<div class="empty-state"><i class="fa-solid fa-spinner fa-spin"></i> Retrieving benchmark…</div>`;
  modal.classList.add("open");

  getJSON(`/api/platform/${encodeURIComponent(platformName)}`).then((data) => {
    if (!data.summary) throw new Error(data.error || `No evaluation records for ${platformName}`);
    const s = data.summary;
    verdict.textContent = s.verdict;
    verdict.className = `badge ${s.verdict_class === "badge-yellow" ? "badge-amber" : s.verdict_class}`;
    const bias = s.average_signed_bias_pct;
    const biasLbl = bias > 0 ? `<span class="gain down"><i class="fa-solid fa-arrow-trend-up"></i> Runs hot (${fmtPct(bias)})</span>`
      : bias < 0 ? `<span style="color:var(--tone-blue)"><i class="fa-solid fa-arrow-trend-down"></i> Conservative (${fmtPct(bias)})</span>` : `<span class="gain up">Balanced (0%)</span>`;
    const track = data.track_record || [];
    body.innerHTML = `
      <div class="platform-assessment-box"><strong><i class="fa-solid fa-shield-halved"></i> Reliability assessment:</strong> ${esc(s.assessment)}</div>
      <div class="platform-stat-grid">
        <div class="metric-pill"><div class="metric-lbl">Mean absolute error</div><div class="metric-val">${fmtNum(s.mean_mae_pct)} pp</div></div>
        <div class="metric-pill"><div class="metric-lbl">Sample size</div><div class="metric-val">${s.total_evaluated_ipos} listed IPOs</div></div>
        <div class="metric-pill"><div class="metric-lbl">Average signed bias</div><div class="metric-val">${biasLbl}</div></div>
        <div class="metric-pill"><div class="metric-lbl">Best prediction error</div><div class="metric-val gain up">${fmtNum(s.best_error_pct)} pp</div></div>
        <div class="metric-pill"><div class="metric-lbl">Worst prediction error</div><div class="metric-val gain down">${fmtNum(s.worst_error_pct)} pp</div></div>
        <div class="metric-pill"><div class="metric-lbl">Distribution</div><div class="metric-val" style="font-size:13px">Over ${s.overestimation_count} · Under ${s.underestimation_count} · Exact ${s.exact_match_count}</div></div>
      </div>
      <div class="panel panel-chart" style="margin-bottom:14px">
        <div class="panel-head"><div><h3>Predicted vs actual, per IPO</h3><p class="panel-sub">Most recent listings on the right</p></div>
          <div class="legend">${legendHtml([{ label: `${platformName} forecast`, color: platformColor(platformName) }, { label: "Actual listing gain", color: cssVar("--text-2") }])}</div></div>
        <div class="chart-box"><canvas id="chart-platform-track" role="img" aria-label="Platform track record"></canvas></div>
      </div>
      <div class="table-card">
        <div class="table-caption"><strong><i class="fa-solid fa-list-check"></i> Evaluated offerings (${track.length})</strong><span>Actual = opening price on NSE / BSE vs issue price</span></div>
        <table class="data-table"><thead><tr><th>Offering</th><th>Listed</th><th class="num">Issue price</th><th class="num">Last GMP</th><th>Predicted gain</th><th>Actual gain</th><th class="num">Abs. error</th><th>Direction</th></tr></thead>
        <tbody>${track.map((t) => {
          const errCls = t.absolute_error_pct < 10 ? "badge-green" : t.absolute_error_pct < 25 ? "badge-amber" : "badge-red";
          const dir = t.error_direction === "Exact" ? "badge-green" : t.error_direction === "Overestimated" ? "badge-amber" : "badge-teal";
          return `<tr><td><span class="company-clickable" data-cockpit="${esc(t.symbol)}"><span>${esc(t.company_name)}</span></span><div class="company-cell-sub">${esc(t.symbol)} · ${esc(t.sector)}</div></td>
            <td>${fmtDate(t.listing_date)}</td><td class="num">${fmtInr(t.issue_price)}</td><td class="num">₹${fmtNum(t.last_gmp_inr)}</td>
            <td>${gainHtml(t.last_gmp_predicted_gain_pct)}</td><td>${gainHtml(t.actual_listing_gain_pct)}</td>
            <td class="num"><span class="badge ${errCls}">±${fmtNum(t.absolute_error_pct)} pp</span></td><td><span class="badge ${dir}">${esc(t.error_direction)}</span></td></tr>`;
        }).join("") || `<tr><td colspan="8" class="empty">No historical records.</td></tr>`}</tbody></table>
      </div>`;
    body.addEventListener("click", (e) => { if (e.target.closest("[data-cockpit]")) modal.classList.remove("open"); }, { once: true });
    makeChart("chart-platform-track", () => {
      const rows = track.slice().reverse();
      if (!rows.length) return { empty: "No evaluations yet." };
      return {
        type: "bar",
        data: { labels: rows.map((r) => r.symbol), datasets: [
          barDataset(`${platformName} forecast`, rows.map((r) => r.last_gmp_predicted_gain_pct), platformColor(platformName)),
          barDataset("Actual listing gain", rows.map((r) => r.actual_listing_gain_pct), cssVar("--text-2")),
        ] },
        options: { ...barOpts({ valueFmt: (v) => `${Number(v).toFixed(0)}%`, title: "Gain over issue price" }),
          plugins: { tooltip: { callbacks: { title: (it) => rows[it[0].dataIndex].company_name, label: (c) => ` ${c.dataset.label}: ${fmtPct(c.parsed.y)}` } } } },
      };
    });
  }).catch((err) => {
    verdict.textContent = "No data";
    body.innerHTML = `<div class="platform-assessment-box" style="border-left-color:var(--bad)"><strong>Unable to load platform data:</strong> ${esc(err.message)}</div>`;
  });
}

// =====================================================================
// PROSPECTUS INSPECTOR MODAL
// =====================================================================
window.openProspectusViewer = openProspectusViewer;
function openProspectusViewer(symbol, docType) {
  const modal = $("prospectus-modal");
  const docLabel = (docType || "DRHP").toUpperCase();
  $("prospectus-modal-title").innerHTML = `<i class="fa-solid fa-file-shield icon-blue"></i> ${esc(symbol)} &mdash; ${docLabel} statutory disclosure`;
  $("prospectus-modal-ref").textContent = `SEBI/ICDR/2026/DOC-${docLabel}`;
  $("prospectus-modal-subtitle").textContent = docLabel === "DRHP" ? "Draft Red Herring Prospectus" : "Red Herring Prospectus";
  const body = $("prospectus-modal-body");
  body.innerHTML = `<div class="empty-state"><i class="fa-solid fa-spinner fa-spin"></i> Retrieving filing data…</div>`;
  modal.classList.add("open");

  Promise.all([getJSON(`/api/company/${encodeURIComponent(symbol)}`), getJSON("/api/filings")]).then(([c, filings]) => {
    const p = c.primary || {};
    const f = (filings || []).find((x) => x.symbol === symbol) || {};
    const pr = (c.fundamentals || {}).profile || {};
    const objects = (c.fundamentals || {}).objects || [];
    const docUrl = docLabel === "DRHP" ? (f.drhp_pdf_url || pr.drhp_url) : (pr.rhp_url || f.rhp_pdf_url);
    const videoUrl = docLabel === "DRHP" ? f.drhp_av_mp4_url : f.rhp_av_mp4_url;
    body.innerHTML = `
      <div class="platform-assessment-box">
        <div style="display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:6px">
          <div><h3 style="font-size:16px">${esc(p.company_name)}</h3><span class="text-muted" style="font-size:12px">${esc(p.sector)} · ISIN ${esc(p.isin)}${p.nse_symbol ? " · NSE " + esc(p.nse_symbol) : ""}</span></div>
          <span class="${statusBadge(p.status)}">${esc((p.status || "").toUpperCase())}</span>
        </div>
        <p>This ${docLabel} was filed under the SEBI (Issue of Capital and Disclosure Requirements) Regulations, 2018 for an aggregate issue of <strong>${fmtCr(p.total_issue_val_cr)}</strong>${p.issue_type ? ` (${esc(p.issue_type)})` : ""}.</p>
      </div>
      <div class="platform-stat-grid">
        <div class="metric-pill"><div class="metric-lbl">Price band</div><div class="metric-val">${priceBand(p)}</div></div>
        <div class="metric-pill"><div class="metric-lbl">Issue size</div><div class="metric-val">${fmtCr(p.total_issue_val_cr)}</div></div>
        <div class="metric-pill"><div class="metric-lbl">Fresh / OFS</div><div class="metric-val" style="font-size:13px">₹${fmtNum(p.fresh_issue_cr)} / ₹${fmtNum(p.ofs_val_cr)} Cr</div></div>
        <div class="metric-pill"><div class="metric-lbl">Market lot</div><div class="metric-val">${fmtNum(p.lot_size, 0)} shares</div></div>
        <div class="metric-pill"><div class="metric-lbl">Lead managers</div><div class="metric-val" style="font-size:12.5px">${esc(p.brlm_lead_manager)}</div></div>
        <div class="metric-pill"><div class="metric-lbl">Registrar</div><div class="metric-val" style="font-size:12.5px">${esc(p.registrar_name)}</div></div>
      </div>
      <div class="table-card">
        <div class="table-caption"><strong><i class="fa-solid fa-list-check icon-blue"></i> Objects of the offer</strong><span class="badge badge-teal">From offer document</span></div>
        <div class="objects-list" style="padding-top:12px">${objects.length ? objects.map((o) => `<div><i class="fa-solid fa-circle-check"></i><span>${esc(o.object_text)}${isNum(o.amount_cr) ? ` <b>(₹${fmtNum(o.amount_cr)} Cr)</b>` : ""}</span></div>`).join("") : '<div class="text-muted">Objects not published.</div>'}</div>
      </div>
      <div class="table-card" style="margin-top:14px">
        <div class="table-caption"><strong><i class="fa-solid fa-lock icon-amber"></i> Mandatory lock-in commitments</strong><span class="badge badge-amber">ICDR Reg. 16/17</span></div>
        <table class="data-table"><thead><tr><th>Tranche</th><th>Lock-in</th><th>Quota</th><th>Release date</th></tr></thead><tbody>
          <tr><td><strong>Anchor investors (first 50%)</strong></td><td>30 days from allotment</td><td>50% of anchor book</td><td><span class="badge badge-slate">${fmtDate(p.anchor_lockin_30d)}</span></td></tr>
          <tr><td><strong>Anchor investors (balance 50%)</strong></td><td>90 days from allotment</td><td>Remaining anchor book</td><td><span class="badge badge-slate">${fmtDate(p.anchor_lockin_90d)}</span></td></tr>
          <tr><td><strong>Promoters &amp; pre-IPO holders</strong></td><td>180 days / 18 months</td><td>Pre-issue capital</td><td><span class="badge badge-slate">${fmtDate(p.pre_ipo_lockin_180d)}</span></td></tr>
        </tbody></table>
      </div>
      <div class="wide-strip" style="margin-top:14px">
        <strong>Document repository</strong>
        <div class="doc-actions">
          <a class="doc-action-btn" href="${safeUrl(docUrl, "https://www.sebi.gov.in")}" target="_blank" rel="noopener"><i class="fa-solid fa-file-pdf icon-red"></i> Open ${docLabel}</a>
          <a class="doc-action-btn" href="${safeUrl(f.sebi_portal_url, "https://www.sebi.gov.in")}" target="_blank" rel="noopener"><i class="fa-solid fa-building-columns"></i> SEBI public issues</a>
          <a class="doc-action-btn" href="https://www.bseindia.com/markets/PublicIssues/IPOIssues_new.aspx?issue_type=IPO&status=F" target="_blank" rel="noopener"><i class="fa-solid fa-landmark"></i> BSE public issues</a>
          ${videoUrl ? `<a class="doc-action-btn" href="${safeUrl(videoUrl)}" target="_blank" rel="noopener"><i class="fa-solid fa-video"></i> AV presentation</a>` : ""}
        </div>
      </div>`;
  }).catch((err) => { body.innerHTML = `<div class="platform-assessment-box" style="border-left-color:var(--bad)"><strong>Unable to load prospectus:</strong> ${esc(err.message)}</div>`; });
}

// =====================================================================
// GOOGLE SHEETS / CSV SYNC
// =====================================================================
window.openSheetsModal = function (sheetType = "all") {
  const modal = $("sheets-sync-modal");
  if (!modal) { toast("Owner only", "Spreadsheet sync is available in the admin dashboard.", "err"); return; }
  modal.classList.add("open");
  if (sheetType !== "all") {
    if ($("select-local-sheet-type")) $("select-local-sheet-type").value = sheetType;
    if ($("select-url-sheet-type")) $("select-url-sheet-type").value = sheetType;
  }
  window.switchSyncMode("local");
  const st = $("sheets-sync-status");
  if (st) st.style.display = "none";
};
window.closeSheetsModal = function () { $("sheets-sync-modal")?.classList.remove("open"); };
window.switchSyncMode = function (mode) {
  ["local", "url", "templates"].forEach((m) => {
    const p = $(`sync-panel-${m}`), b = $(`tab-sync-${m}`);
    if (p) p.style.display = m === mode ? "block" : "none";
    if (b) b.classList.toggle("active", m === mode);
  });
};

async function executeSync(payload) {
  const st = $("sheets-sync-status");
  st.style.display = "block";
  st.className = "sync-status info";
  st.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i> Synchronizing with the live database…`;
  try {
    const data = await getJSON("/api/sheets/sync", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
    if (data.status !== "success") throw new Error(data.message || "Sync failed");
    st.className = "sync-status ok";
    st.innerHTML = `<i class="fa-solid fa-circle-check"></i> <strong>Sync successful:</strong> ${esc(data.message)}`;
    if (currentCompanySymbol) openCompanyCockpit(currentCompanySymbol, { keepTab: true });
    loadCompaniesDirectory();
    loadOverview();
  } catch (err) {
    st.className = "sync-status err";
    st.innerHTML = `<i class="fa-solid fa-circle-exclamation"></i> <strong>Error:</strong> ${esc(err.message)}`;
  }
}

function initSheetsSync() {
  $("btn-open-sheets-sync")?.addEventListener("click", () => window.openSheetsModal("all"));
  $("btn-trigger-local-sync")?.addEventListener("click", () => executeSync({ sheet_type: $("select-local-sheet-type")?.value || "all", source: "local" }));
  $("btn-trigger-url-sync")?.addEventListener("click", () => {
    const url = ($("input-google-sheets-url")?.value || "").trim();
    if (!/^https?:\/\//i.test(url)) { toast("Link needed", "Paste a published Google Sheets CSV link first.", "err"); return; }
    executeSync({ sheet_type: $("select-url-sheet-type")?.value || "regulatory_variances", source: "url", url });
  });
}

// =====================================================================
// COMMAND PALETTE (Ctrl+K or /)
// =====================================================================
let paletteItems = [];
let paletteIndex = 0;

function paletteSource() {
  const pages = Object.entries(VIEWS).filter(([, v]) => !v.adminOnly || IS_ADMIN).map(([k, v]) => ({
    kind: "Pages", icon: "fa-solid fa-arrow-turn-down fa-rotate-90", label: v.title, sub: GROUP_LABEL[v.group], side: `#${k}`, key: `${v.title} ${k}`, run: () => go(k),
  }));
  const companies = directoryRows.map((r) => ({
    kind: "Companies", icon: r.status === "Open" ? "fa-solid fa-circle-dot" : r.status === "Upcoming" ? "fa-regular fa-clock" : "fa-solid fa-flag-checkered",
    label: r.company_name, sub: r.symbol, side: r.status === "Completed" ? "Listed" : r.status,
    key: `${r.company_name} ${r.symbol} ${r.sector} ${r.segment}`, run: () => openCompanyCockpit(r.symbol),
  }));
  const platforms = ["InvestorGain", "IPOWatch", "IPOPremium"].map((pl) => ({
    kind: "GMP platforms", icon: "fa-solid fa-crosshairs", label: `${pl} accuracy forensics`, sub: "", side: "platform", key: `${pl} platform accuracy`, run: () => openPlatformModal(pl),
  }));
  const actions = [
    { kind: "Actions", icon: "fa-solid fa-circle-half-stroke", label: `Switch to ${currentTheme() === "dark" ? "light" : "dark"} mode`, sub: "", side: "theme", key: "theme dark light mode", run: () => setTheme(currentTheme() === "dark" ? "light" : "dark") },
  ];
  if (IS_ADMIN) {
    actions.push({ kind: "Actions", icon: "fa-solid fa-arrows-rotate", label: "Re-crawl live market data", sub: "", side: "admin", key: "crawl refresh recrawl update", run: () => $("btn-trigger-crawl")?.click() });
    actions.push({ kind: "Actions", icon: "fa-solid fa-table-cells", label: "Open Google Sheets / CSV sync", sub: "", side: "admin", key: "sheets csv sync excel", run: () => window.openSheetsModal("all") });
  }
  if (account) {
    actions.push({ kind: "Actions", icon: "fa-regular fa-id-card", label: "Account settings", sub: account.username, side: "account", key: "account profile password settings", run: () => openAccountModal("profile") });
    companies.forEach((c) => { if (isWatching(c.sub)) { c.kind = "Watchlist"; c.icon = "fa-solid fa-star"; } });
  } else {
    actions.push({ kind: "Actions", icon: "fa-solid fa-user-plus", label: "Sign in or create an account", sub: "", side: "account", key: "login sign in account register create", run: () => { location.href = "/login"; } });
  }
  return [...companies.filter((c) => c.kind === "Watchlist"), ...companies.filter((c) => c.kind !== "Watchlist"), ...pages, ...platforms, ...actions];
}

function renderPalette() {
  const q = ($("palette-input").value || "").toLowerCase().trim();
  const words = q.split(/\s+/).filter(Boolean);
  const all = paletteSource();
  paletteItems = (words.length ? all.filter((it) => words.every((w) => it.key.toLowerCase().includes(w))) : all.filter((it) => it.kind !== "Companies").concat(all.filter((it) => it.kind === "Companies").slice(0, 6)));
  // companies first when typing, pages first when empty
  if (!words.length) paletteItems.sort((a, b) => (a.kind === "Pages" ? -1 : 0) - (b.kind === "Pages" ? -1 : 0));
  paletteItems = paletteItems.slice(0, 40);
  if (paletteIndex >= paletteItems.length) paletteIndex = 0;
  const list = $("palette-list");
  if (!paletteItems.length) { list.innerHTML = `<li class="palette-empty">Nothing matches "${esc(q)}".</li>`; return; }
  let lastKind = "";
  list.innerHTML = paletteItems.map((it, i) => {
    const head = it.kind !== lastKind ? `<li class="palette-section" role="presentation">${esc(it.kind)}</li>` : "";
    lastKind = it.kind;
    return `${head}<li class="palette-item ${i === paletteIndex ? "active" : ""}" role="option" data-i="${i}" aria-selected="${i === paletteIndex}">
      <i class="${it.icon}"></i><span class="pi-main">${esc(it.label)}${it.sub ? `<small>${esc(it.sub)}</small>` : ""}</span><span class="pi-side">${esc(it.side)}</span></li>`;
  }).join("");
  list.querySelector(".palette-item.active")?.scrollIntoView({ block: "nearest" });
}

function openPalette() {
  const p = $("palette");
  if (!p) return;
  p.classList.add("open");
  $("palette-input").value = "";
  paletteIndex = 0;
  renderPalette();
  setTimeout(() => $("palette-input").focus(), 20);
}
function closePalette() { $("palette")?.classList.remove("open"); }

function runPaletteItem(i) {
  const it = paletteItems[i];
  if (!it) return;
  closePalette();
  it.run();
}

function initPalette() {
  $("btn-open-palette")?.addEventListener("click", openPalette);
  $("palette")?.addEventListener("click", (e) => {
    if (e.target.id === "palette") { closePalette(); return; }
    const li = e.target.closest(".palette-item");
    if (li) runPaletteItem(Number(li.dataset.i));
  });
  $("palette-input")?.addEventListener("input", () => { paletteIndex = 0; renderPalette(); });
  $("palette-input")?.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); paletteIndex = Math.min(paletteItems.length - 1, paletteIndex + 1); renderPalette(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); paletteIndex = Math.max(0, paletteIndex - 1); renderPalette(); }
    else if (e.key === "Enter") { e.preventDefault(); runPaletteItem(paletteIndex); }
  });
}

// =====================================================================
// DATABASE & SYNC VIEW
// =====================================================================
function loadDataView() {
  if (!IS_ADMIN || !$("data-run-stats")) return;
  getJSON("/api/status").then((st) => {
    const run = st.last_run || {};
    $("data-run-stats").innerHTML = [
      [run.offerings, "offerings tracked"],
      [run.gmp_quotes, "GMP quotes across platforms"],
      [run.accuracy_evals, "forecasts benchmarked"],
      [run.real_listings, "real NSE / BSE listings"],
    ].map(([v, l]) => `<div class="data-stat"><div class="v">${isNum(v) ? fmtNum(v, 0) : "--"}</div><div class="l">${l}</div></div>`).join("");
    $("data-last-crawl").textContent = st.last_crawled ? `Last crawled ${st.last_crawled}` : "No crawl recorded yet";
    const warns = run.warnings || [];
    $("data-warnings").innerHTML = warns.length ? warns.map((w) => `<li>${esc(w)}</li>`).join("") : `<li class="ok">No warnings: every source answered on the last run.</li>`;
  }).catch((err) => { $("data-run-stats").innerHTML = `<div class="empty-state" style="grid-column:1/-1">Status unavailable: ${esc(err.message)}</div>`; });
  loadAutoCrawl();
  getJSON("/api/admin/market-store").then((m) => {
    const ul = $("data-snapshots");
    if (!ul) return;
    if (!m.enabled) { ul.innerHTML = `<li>Not connected: set DATABASE_URL so crawls survive restarts.</li>`; return; }
    if (m.error) { ul.innerHTML = `<li>Neon could not be reached (${esc(m.error)}).</li>`; return; }
    ul.innerHTML = (m.snapshots || []).map((s, i) => `<li class="${i === 0 ? "ok" : ""}">${i === 0 ? "<b>Latest</b> · " : ""}${esc(s.saved_at)} · ${esc(s.reason || "update")} · ${s.size_kb} KB</li>`).join("") || `<li>No snapshot saved yet.</li>`;
  }).catch(() => {});
}

// =====================================================================
// VIEWER ACCOUNTS (sign in, profile, password, watchlist, preferences)
// =====================================================================
let account = null;

const postJSON = (url, body) => getJSON(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
const isWatching = (sym) => !!(account && account.watchlist.includes(sym));

function initials(name) {
  const parts = String(name || "").replace(/[_.-]+/g, " ").trim().split(/\s+/);
  return ((parts[0] || "?")[0] + (parts[1] ? parts[1][0] : "")).toUpperCase();
}

function renderAccountButton() {
  const av = $("account-avatar"), nm = $("account-name");
  if (!av) return;
  if (account) {
    av.className = "avatar signed";
    av.textContent = initials(account.display_name || account.username);
    nm.textContent = account.display_name || account.username;
  } else {
    av.className = "avatar";
    av.innerHTML = `<i class="fa-regular fa-user"></i>`;
    nm.textContent = "Sign in";
  }
  paintWatchButton();
}

function renderAccountMenu() {
  const m = $("account-menu");
  if (!m) return;
  if (!account) {
    m.innerHTML = `
      <div class="account-menu-head"><strong>Browse as a guest</strong><span>Create an account to keep a watchlist</span></div>
      <a class="menu-primary" href="/login#create" role="menuitem"><i class="fa-solid fa-user-plus"></i> Create free account</a>
      <a href="/login#signin" role="menuitem"><i class="fa-solid fa-arrow-right-to-bracket"></i> Sign in</a>
      ${IS_ADMIN ? "" : `<div class="menu-sep"></div><a href="/admin" role="menuitem"><i class="fa-solid fa-key"></i> Owner console</a>`}`;
    return;
  }
  m.innerHTML = `
    <div class="account-menu-head"><strong>${esc(account.display_name || account.username)}</strong><span>@${esc(account.username)} · ${account.watchlist.length} watched</span></div>
    <button type="button" data-acct-open="profile" role="menuitem"><i class="fa-regular fa-id-card"></i> Profile &amp; username</button>
    <button type="button" data-acct-open="password" role="menuitem"><i class="fa-solid fa-lock"></i> Change password</button>
    <button type="button" data-acct-open="watchlist" role="menuitem"><i class="fa-regular fa-star"></i> My watchlist</button>
    <button type="button" data-acct-open="prefs" role="menuitem"><i class="fa-solid fa-sliders"></i> Preferences</button>
    <div class="menu-sep"></div>
    <button type="button" id="btn-account-signout" role="menuitem"><i class="fa-solid fa-arrow-right-from-bracket"></i> Sign out</button>`;
}

function toggleAccountMenu(force) {
  const m = $("account-menu"), b = $("btn-account");
  if (!m) return;
  const open = force ?? m.hidden;
  if (open) renderAccountMenu();
  m.hidden = !open;
  b?.setAttribute("aria-expanded", String(open));
}

function openAccountModal(tab = "profile") {
  if (!account) { location.href = "/login#signin"; return; }
  toggleAccountMenu(false);
  $("account-modal-user").textContent = `@${account.username}`;
  $("acct-username").value = account.username;
  $("acct-display").value = account.display_name === account.username ? "" : (account.display_name || "");
  $("acct-profile-pw").value = "";
  $("acct-facts").innerHTML = [
    ["Member since", account.created_at], ["Last sign-in", account.last_login_at || "--"], ["Sign-ins", account.login_count],
  ].map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("");
  $("acct-pref-theme").value = account.preferences?.theme || "";
  $("acct-pref-view").value = account.preferences?.default_view || "";
  renderWatchlistPane();
  switchAccountTab(tab);
  $("acct-status").style.display = "none";
  $("account-modal").classList.add("open");
}

function switchAccountTab(tab) {
  document.querySelectorAll("#account-modal [data-acct]").forEach((b) => b.classList.toggle("active", b.dataset.acct === tab));
  document.querySelectorAll("#account-modal .acct-pane").forEach((p) => { p.hidden = p.dataset.pane !== tab; });
  $("acct-status").style.display = "none";
}

function acctStatus(msg, ok) {
  const st = $("acct-status");
  st.style.display = "block";
  st.className = `sync-status ${ok ? "ok" : "err"}`;
  st.textContent = msg;
}

function renderWatchlistPane() {
  const ul = $("acct-watch-list");
  if (!ul || !account) return;
  if (!account.watchlist.length) { ul.innerHTML = `<li class="text-muted">Nothing yet. Open a company and press <b>Watch</b>.</li>`; return; }
  ul.innerHTML = account.watchlist.map((sym) => {
    const r = directoryRows.find((x) => x.symbol === sym);
    return `<li><div><strong data-cockpit="${esc(sym)}">${esc(r ? r.company_name : sym)}</strong><div class="company-cell-sub mono">${esc(sym)}${r ? ` · ${esc(r.status === "Completed" ? "Listed" : r.status)}` : ""}</div></div>
      <button class="btn btn-sm" data-unwatch="${esc(sym)}"><i class="fa-solid fa-star watch-star"></i> Remove</button></li>`;
  }).join("");
}

function paintWatchButton() {
  const b = $("btn-cockpit-watch");
  if (!b) return;
  const on = isWatching(currentCompanySymbol);
  b.setAttribute("aria-pressed", String(on));
  b.innerHTML = `<i class="fa-${on ? "solid" : "regular"} fa-star"></i><span>${on ? "Watching" : "Watch"}</span>`;
  b.title = account ? (on ? "Remove from your watchlist" : "Add to your watchlist") : "Sign in to keep a watchlist";
}

async function toggleWatch(sym) {
  if (!account) { toast("Sign in to keep a watchlist", "Create a free account: username and password only.", "info"); setTimeout(() => { location.href = "/login#create"; }, 900); return; }
  try {
    const r = await postJSON("/api/account/watchlist", { symbol: sym });
    if (r.status !== "success") throw new Error(r.message);
    account.watchlist = r.watchlist;
    paintWatchButton();
    renderWatchlistPane();
    if (directoryRows.length) renderDirectory();
    toast(r.watching ? "Added to watchlist" : "Removed from watchlist", sym, "ok");
  } catch (err) { toast("Watchlist", err.message, "err"); }
}

function applyAccountPreferences(first) {
  const pref = account?.preferences || {};
  if (pref.theme && pref.theme !== currentTheme()) setTheme(pref.theme);
  if (first && pref.default_view && !location.hash) go(pref.default_view);
}

function loadAccount(first = false) {
  return getJSON("/api/account/me").then((r) => {
    account = r.signed_in ? r.account : null;
    renderAccountButton();
    if (account) applyAccountPreferences(first);
    if (directoryRows.length) renderDirectory();
  }).catch(() => { account = null; renderAccountButton(); });
}

function initAccounts() {
  $("btn-account")?.addEventListener("click", (e) => { e.stopPropagation(); toggleAccountMenu(); });
  document.addEventListener("click", (e) => {
    if (!e.target.closest(".account-wrap")) toggleAccountMenu(false);
    const open = e.target.closest("[data-acct-open]");
    if (open) openAccountModal(open.dataset.acctOpen);
    if (e.target.closest("#btn-account-signout")) {
      postJSON("/api/account/logout").finally(() => { account = null; toggleAccountMenu(false); renderAccountButton(); if (directoryRows.length) renderDirectory(); toast("Signed out", "See you soon.", "ok"); });
    }
    const un = e.target.closest("[data-unwatch]");
    if (un) toggleWatch(un.dataset.unwatch);
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") toggleAccountMenu(false); });
  $("btn-cockpit-watch")?.addEventListener("click", () => currentCompanySymbol && toggleWatch(currentCompanySymbol));
  document.querySelectorAll("#account-modal [data-acct]").forEach((b) => b.addEventListener("click", () => switchAccountTab(b.dataset.acct)));
  $("account-modal-close")?.addEventListener("click", () => $("account-modal").classList.remove("open"));
  $("account-modal")?.addEventListener("click", (e) => { if (e.target.id === "account-modal") $("account-modal").classList.remove("open"); });

  $("acct-profile")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const r = await postJSON("/api/account/profile", { username: $("acct-username").value.trim(), display_name: $("acct-display").value.trim(), current_password: $("acct-profile-pw").value });
      if (r.status !== "success") throw new Error(r.message);
      account = r.account; renderAccountButton(); $("account-modal-user").textContent = `@${account.username}`; $("acct-profile-pw").value = "";
      acctStatus(r.message, true);
    } catch (err) { acctStatus(err.message, false); }
  });
  $("acct-password")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    if ($("acct-pw-new").value !== $("acct-pw-new2").value) { acctStatus("The two new passwords do not match.", false); return; }
    try {
      const r = await postJSON("/api/account/password", { current_password: $("acct-pw-current").value, new_password: $("acct-pw-new").value });
      if (r.status !== "success") throw new Error(r.message);
      ["acct-pw-current", "acct-pw-new", "acct-pw-new2"].forEach((id) => { $(id).value = ""; });
      acctStatus(r.message, true);
    } catch (err) { acctStatus(err.message, false); }
  });
  $("acct-prefs")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const theme = $("acct-pref-theme").value, view = $("acct-pref-view").value;
    try {
      const r = await postJSON("/api/account/preferences", { theme: theme || null, default_view: view || null });
      if (r.status !== "success") throw new Error(r.message);
      account.preferences = { theme: theme || null, default_view: view || null };
      if (theme) setTheme(theme);
      acctStatus(r.message, true);
    } catch (err) { acctStatus(err.message, false); }
  });
  $("acct-danger")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!confirm("Delete your account and watchlist permanently? This cannot be undone.")) return;
    try {
      const r = await postJSON("/api/account/delete", { current_password: $("acct-del-pw").value });
      if (r.status !== "success") throw new Error(r.message);
      account = null; renderAccountButton(); $("account-modal").classList.remove("open");
      toast("Account deleted", r.message, "ok");
    } catch (err) { acctStatus(err.message, false); }
  });
  loadAccount(true);
}

// Owner-only: list of viewer accounts in the Database & sync view
function loadAdminAccounts() {
  if (!IS_ADMIN || !$("data-accounts")) return;
  getJSON("/api/admin/accounts").then((r) => {
    $("data-accounts-sub").textContent = `${r.count} account${r.count === 1 ? "" : "s"} · stored in ${r.storage}. Passwords are never shown.`;
    $("data-accounts").innerHTML = (r.accounts || []).map((a) => `<tr><td class="mono">${esc(a.username)}</td><td>${esc(a.display_name || "--")}</td><td>${esc(a.created_at)}</td><td>${esc(a.last_login_at || "--")}</td><td class="num">${a.login_count}</td><td class="num">${a.watchlist_size}</td></tr>`).join("")
      || `<tr><td colspan="6" class="empty">No one has created an account yet.</td></tr>`;
  }).catch(() => {});
}

// Owner-only: automatic crawl switch
function paintAutoCrawl(st) {
  const sw = $("auto-crawl-switch");
  if (!sw) return;
  sw.setAttribute("aria-checked", String(!!st.enabled));
  $("auto-crawl-state").textContent = st.enabled ? "On" : "Off";
  $("auto-crawl-interval").value = String(st.interval_hours || 24);
  const parts = [];
  if (st.running) parts.push("A crawl is running now.");
  parts.push(st.last_crawl_at ? `Last crawl ${st.last_crawl_at}.` : "No crawl recorded yet.");
  if (st.enabled) parts.push(st.next_due_at ? `Next one after ${st.next_due_at}, on the first visit.` : "Next one on the first visit.");
  else parts.push("Off: data only changes when you press Re-crawl.");
  if (st.last_auto_crawl_at) parts.push(`Last automatic run ${st.last_auto_crawl_at} (${st.last_auto_result || "?"}).`);
  parts.push(`Setting saved in ${st.persisted_in}.`);
  $("auto-crawl-sub").textContent = parts.join(" ");
}
function loadAutoCrawl() {
  if (!IS_ADMIN || !$("auto-crawl-switch")) return;
  getJSON("/api/admin/auto-crawl").then(paintAutoCrawl).catch(() => {});
}
function saveAutoCrawl(body) {
  const sw = $("auto-crawl-switch");
  sw.disabled = true;
  postJSON("/api/admin/auto-crawl", body).then((st) => {
    if (st.status !== "success") throw new Error(st.message);
    paintAutoCrawl(st);
    toast(st.enabled ? "Automatic crawl on" : "Automatic crawl off", st.enabled ? `Every ${st.interval_hours} hours.${st.running ? " Starting one now." : ""}` : "Data changes only when you press Re-crawl.", "ok");
  }).catch((err) => toast("Could not save", err.message, "err")).finally(() => { sw.disabled = false; });
}
document.addEventListener("DOMContentLoaded", () => {
  $("auto-crawl-switch")?.addEventListener("click", () => saveAutoCrawl({ enabled: $("auto-crawl-switch").getAttribute("aria-checked") !== "true" }));
  $("auto-crawl-interval")?.addEventListener("change", (e) => saveAutoCrawl({ interval_hours: Number(e.target.value) }));
});
