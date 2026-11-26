/* Atlas Terminal – Frontend (Vanilla JS). Liest ausschließlich die eigenen API-Endpunkte. */
"use strict";

const TABS = ["MKTS", "QUOTE", "FA", "RISK", "NEWS", "ECO"];
const TZ = "Europe/Berlin";
const LS_KEY = "atlas.watchlist";
const LS_TAB = "atlas.tab";

const S = {
  tab: "MKTS",
  symbol: null,
  range: "1J",
  newsLang: "en",
  newsSymbol: null,
  universe: [],
  defaultWatchlist: [],
  watchlist: [],
  status: null,
  charts: [],
  lastStamp: "",
};

/* ------------------------------------------------------------ Formatierung (de-DE) */
const nfCache = {};
function nf(d) {
  if (!nfCache[d]) nfCache[d] = new Intl.NumberFormat("de-DE", { minimumFractionDigits: d, maximumFractionDigits: d });
  return nfCache[d];
}
function isNum(v) { return typeof v === "number" && isFinite(v); }
function fmt(v, d = 2) { return isNum(v) ? nf(d).format(v) : "–"; }
function fmtSigned(v, d = 2) { return isNum(v) ? (v > 0 ? "+" : "") + nf(d).format(v) : "–"; }
function fmtPct(v, d = 2, signed = true) { return isNum(v) ? (signed ? fmtSigned(v, d) : fmt(v, d)) + " %" : "–"; }
function fmtBig(v) {
  if (!isNum(v)) return "–";
  const a = Math.abs(v);
  if (a >= 1e9) return nf(2).format(v / 1e9) + " Mrd.";
  if (a >= 1e6) return nf(1).format(v / 1e6) + " Mio.";
  return nf(0).format(v);
}
function fmtDate(s) {
  if (!s) return "–";
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(s));
  return m ? `${m[3]}.${m[2]}.${m[1]}` : String(s);
}
const dtf = new Intl.DateTimeFormat("de-DE", { timeZone: TZ, day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
function fmtTs(iso) {
  if (!iso) return "–";
  const d = new Date(iso);
  return isNaN(d) ? String(iso) : dtf.format(d).replace(",", "");
}
function cls(v) { return !isNum(v) ? "neu" : v > 0 ? "pos" : v < 0 ? "neg" : "neu"; }
function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function safeUrl(u) { return /^https?:\/\//i.test(u || "") ? u : "#"; }

/* ------------------------------------------------------------ localStorage (abgesichert) */
function lsGet(k, fallback) {
  try { const v = window.localStorage.getItem(k); return v == null ? fallback : JSON.parse(v); } catch (e) { return fallback; }
}
function lsSet(k, v) { try { window.localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* z. B. privater Modus */ } }

/* ------------------------------------------------------------ API */
async function api(path, opts) {
  const res = await fetch(path, opts);
  let body = null;
  try { body = await res.json(); } catch (e) { body = null; }
  if (!res.ok) {
    const msg = body && body.detail ? body.detail : `HTTP ${res.status}`;
    throw new Error(msg);
  }
  return body;
}

/* ------------------------------------------------------------ Panels */
function panel(title, body, meta, span) {
  return `<section class="panel ${span || ""}"><div class="ph"><span class="pt">${title}</span>${meta ? `<span class="meta">${meta}</span>` : ""}</div><div class="pb">${body}</div></section>`;
}
function metaLine(st, origin, delayed) {
  const parts = [];
  parts.push("Quelle: " + esc(origin || (st && st.origin) || "–"));
  parts.push("Stand: " + (st && st.updated_at ? fmtTs(st.updated_at) : "–"));
  return parts.join(" · ") + (delayed ? ' <span class="tag">verzögert</span>' : "");
}
function loadingText() {
  const p = S.status && S.status.progress;
  if (p && p.active && p.label) return `${esc(p.label)} ${p.done}/${p.total}`;
  return null;
}
function emptyState(msg) {
  const lt = loadingText();
  if (lt) return `<div class="loading">${lt}</div>`;
  return `<div class="na"><b>Daten nicht verfügbar</b>${esc(msg || "Keine Daten in der Datenbank")}</div>`;
}
function errorState(msg) { return `<div class="na"><b>Daten nicht verfügbar</b>${esc(msg)}</div>`; }

function destroyCharts() { S.charts.forEach((c) => { try { c.destroy(); } catch (e) { /* ignorieren */ } }); S.charts = []; }
function chartReady() { return typeof window.Chart !== "undefined"; }

function baseChartOptions(extra) {
  const grid = { color: "rgba(255,160,40,0.10)" };
  const ticks = { color: "#b38a50", font: { family: "monospace", size: 10 } };
  return Object.assign({
    responsive: true, maintainAspectRatio: false, animation: false,
    interaction: { mode: "index", intersect: false },
    plugins: {
      legend: { labels: { color: "#ffb347", font: { family: "monospace", size: 11 } } },
      tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${fmt(c.parsed.y, 2)}` } },
    },
    scales: {
      x: { grid, ticks: Object.assign({ maxTicksLimit: 10, autoSkip: true, callback: function (v) { return fmtDate(this.getLabelForValue(v)); } }, ticks) },
      y: { grid, ticks: Object.assign({ callback: (v) => fmt(v, 2) }, ticks) },
    },
  }, extra || {});
}

/* ------------------------------------------------------------ Uhr + Status */
function tickClock() {
  const el = document.getElementById("clock");
  if (el) el.textContent = "BERLIN " + dtf.format(new Date()).replace(",", "");
}

async function pollStatus() {
  let next = 30000;
  try {
    const st = await api("/api/status");
    const wasActive = S.status && S.status.progress && S.status.progress.active;
    S.status = st;
    const p = st.progress;
    const bar = document.getElementById("loadbar");
    if (p && p.active) {
      const pct = p.total ? Math.round((p.done / p.total) * 100) : 0;
      bar.innerHTML = `${esc(p.label || "Initial-Load")} ${p.done}/${p.total} …<span class="bar"><i style="width:${pct}%"></i></span>`;
      next = 2500;
    } else {
      const s = st.sources || {};
      const pr = s.prices;
      bar.innerHTML = pr ? `Kurse Stand ${fmtTs(pr.updated_at)} <span class="tag">verzögert</span>` + (st.sec_placeholder_email ? ' <span class="tag" title="config.yaml: sec_contact_email">SEC-Kontakt fehlt</span>' : "") : "";
    }
    const stamp = JSON.stringify(Object.values(st.sources || {}).map((x) => x && x.updated_at)) + (p && p.active ? p.phase + p.done : "");
    if (stamp !== S.lastStamp && (!(p && p.active) || p.done % 5 === 0 || wasActive)) {
      const first = S.lastStamp === "";
      S.lastStamp = stamp;
      if (!first) render();
    }
  } catch (e) {
    document.getElementById("loadbar").innerHTML = `<span class="neg">Server nicht erreichbar: ${esc(e.message)}</span>`;
    next = 5000;
  }
  setTimeout(pollStatus, next);
}

/* ------------------------------------------------------------ Universum / Watchlist */
function tick(sym) { return S.universe.find((t) => t.symbol.toUpperCase() === String(sym).toUpperCase()); }
function loadWatchlist() {
  const stored = lsGet(LS_KEY, null);
  const valid = Array.isArray(stored) ? stored.filter((s) => tick(s)) : null;
  S.watchlist = valid && valid.length ? valid : S.defaultWatchlist.slice();
}
function saveWatchlist() { lsSet(LS_KEY, S.watchlist); }
function wlParam() { return encodeURIComponent(S.watchlist.join(",")); }
async function loadUniverse() {
  const u = await api("/api/universe");
  S.universe = u.tickers;
  S.defaultWatchlist = u.default_watchlist;
  loadWatchlist();
  if (!S.symbol) S.symbol = S.watchlist[0] || (S.universe[0] && S.universe[0].symbol);
}

/* ------------------------------------------------------------ Befehlszeile */
function msg(text, kind) {
  const el = document.getElementById("cmdmsg");
  el.className = "cmdmsg " + (kind || "");
  el.textContent = text || "";
}

async function runCommand(raw) {
  const line = String(raw || "").trim().toUpperCase().replace(/\s+/g, " ");
  if (!line) return;
  const parts = line.split(" ");
  const head = parts[0];
  if (head === "HELP" || head === "?") { showHelp(); msg("Hilfe geöffnet", "ok"); return; }
  if (TABS.includes(head) && parts.length === 1) { switchTab(head); msg(`${head} geöffnet`, "ok"); return; }
  if (head === "ADD") {
    if (!parts[1]) { msg("Syntax: ADD <TICKER>", "err"); return; }
    msg(`Prüfe ${parts[1]} bei Yahoo Finance …`);
    try {
      const r = await api("/api/add", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ symbol: parts[1] }) });
      await loadUniverse();
      if (!S.watchlist.includes(r.symbol)) { S.watchlist.push(r.symbol); saveWatchlist(); }
      S.symbol = r.symbol;
      msg(r.message, "ok");
      switchTab("QUOTE");
    } catch (e) { msg(`ADD fehlgeschlagen: ${e.message}`, "err"); }
    return;
  }
  if (head === "WL") {
    const t = parts[1] && tick(parts[1]);
    if (!t) { msg("Syntax: WL <TICKER> (Ticker muss im Universum sein)", "err"); return; }
    const i = S.watchlist.indexOf(t.symbol);
    if (i >= 0) S.watchlist.splice(i, 1); else S.watchlist.push(t.symbol);
    saveWatchlist();
    msg(`${t.symbol} ${i >= 0 ? "aus Watchlist entfernt" : "zur Watchlist hinzugefügt"}`, "ok");
    render();
    return;
  }
  const t = tick(head);
  if (!t) { msg(`Unbekannter Befehl oder Ticker „${head}“. Mit ADD ${head} aufnehmen oder HELP eingeben.`, "err"); return; }
  const fn = parts[1] || "QUOTE";
  S.symbol = t.symbol;
  if (fn === "FA") { switchTab("FA"); msg(`${t.symbol} Fundamentaldaten`, "ok"); return; }
  if (fn === "NEWS" || fn === "N") { S.newsSymbol = t.symbol; switchTab("NEWS"); msg(`${t.symbol} News`, "ok"); return; }
  if (fn === "RISK") {
    if (!S.watchlist.includes(t.symbol)) { S.watchlist.push(t.symbol); saveWatchlist(); }
    switchTab("RISK"); msg(`${t.symbol} Risiko`, "ok"); return;
  }
  if (fn === "QUOTE" || fn === "Q" || fn === "GP") { switchTab("QUOTE"); msg(`${t.symbol} Quote`, "ok"); return; }
  msg(`Unbekannte Funktion „${fn}“. HELP zeigt alle Befehle.`, "err");
}

async function showHelp() {
  const box = document.getElementById("helpbody");
  document.getElementById("help").classList.remove("hidden");
  try {
    const h = await api("/api/help");
    box.innerHTML = `<table><tr><th class="l">Befehl</th><th class="l">Wirkung</th></tr>${h.commands.map((c) => `<tr><td class="l sym">${esc(c.cmd)}</td><td class="l">${esc(c.desc)}</td></tr>`).join("")}</table>
      <p class="muted">Tasten: F1 MKTS · F2 QUOTE · F3 FA · F4 RISK · F5 NEWS · F6 ECO · ESC schließt. Universum: ${S.universe.map((t) => esc(t.symbol)).join(", ")}</p>`;
  } catch (e) { box.innerHTML = errorState(e.message); }
}
function hideHelp() { document.getElementById("help").classList.add("hidden"); }

/* ------------------------------------------------------------ Tabs */
function switchTab(tab) {
  if (!TABS.includes(tab)) return;
  S.tab = tab;
  lsSet(LS_TAB, tab);
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  render();
}

let renderSeq = 0;
async function render() {
  const seq = ++renderSeq;
  const view = document.getElementById("view");
  const fn = { MKTS: renderMkts, QUOTE: renderQuote, FA: renderFa, RISK: renderRisk, NEWS: renderNews, ECO: renderEco }[S.tab];
  try {
    const html = await fn(true);
    if (seq !== renderSeq) return;
    destroyCharts();
    view.innerHTML = html;
    await fn(false);
  } catch (e) {
    if (seq !== renderSeq) return;
    destroyCharts();
    view.innerHTML = panel(S.tab, errorState(e.message));
  }
}

function symbolSelect(id, filter) {
  const opts = S.universe.filter(filter || (() => true)).map((t) => `<option value="${esc(t.symbol)}" ${t.symbol === S.symbol ? "selected" : ""}>${esc(t.symbol)} – ${esc(t.name)}</option>`).join("");
  return `<select id="${id}">${opts}</select>`;
}

/* ---------- MKTS */
let mktsData = null;
function quoteTable(rows, showType) {
  if (!rows.length) return emptyState("Keine Ticker ausgewählt");
  const body = rows.map((q) => {
    if (!isNum(q.last)) {
      const lt = loadingText();
      return `<tr><td class="l sym">${esc(q.symbol)}</td><td class="l">${esc(q.name)}</td><td colspan="5" class="l ${lt ? "" : "neg"}">${lt ? lt + " …" : "Daten nicht verfügbar: " + esc(q.error || "")}</td></tr>`;
    }
    return `<tr data-sym="${esc(q.symbol)}" style="cursor:pointer"><td class="l sym">${esc(q.symbol)}</td><td class="l">${esc(q.name)}${showType ? ` <span class="muted">${esc(q.type || "")}</span>` : ""}</td>
      <td>${fmt(q.last, q.symbol === "EURUSD=X" ? 4 : 2)}</td><td class="${cls(q.change)}">${fmtSigned(q.change, q.symbol === "EURUSD=X" ? 4 : 2)}</td><td class="${cls(q.pct)}">${fmtPct(q.pct)}</td>
      <td class="l">${esc(q.currency || "–")}</td><td>${fmtDate(q.date)}</td></tr>`;
  }).join("");
  return `<table><tr><th class="l">Ticker</th><th class="l">Name</th><th>Kurs</th><th>Veränd.</th><th>Veränd. %</th><th class="l">Währ.</th><th>Datum</th></tr>${body}</table>`;
}
function macroKpi(m, isSpread) {
  if ((!m || !isNum(m.value)) && loadingText() && !(m && m.status)) return `<div class="kpi"><div class="k">${esc(m ? m.label : "")}</div><div class="v loading" style="font-size:12px;padding:0">${loadingText()}</div></div>`;
  if (!m || !isNum(m.value)) return `<div class="kpi"><div class="k">${esc(m ? m.label : "")}</div><div class="v neg" style="font-size:12px">Daten nicht verfügbar</div><div class="d">${esc((m && m.error) || "")}</div></div>`;
  const v = isSpread ? `${fmtSigned(m.value * 100, 0)} Bp` : fmtPct(m.value, 2, false);
  return `<div class="kpi"><div class="k">${esc(m.label)}</div><div class="v ${isSpread ? cls(m.value) : ""}">${v}</div><div class="d">${esc(m.series)} · ${fmtDate(m.date)}</div></div>`;
}
async function renderMkts(phase1) {
  if (phase1) {
    mktsData = await api(`/api/markets?symbols=${wlParam()}`);
    const d = mktsData;
    const ps = d.prices_status;
    const m = d.macro;
    const macro = `<div class="strip">${[m.ecb_rate, m.fed_rate, m.us10y, m.bund10y].map((x) => macroKpi(x)).join("")}${macroKpi(m.spread_2s10s, true)}${macroKpi(m.cpi_us)}${macroKpi(m.hicp_ez)}</div>`;
    const wlEditor = `<div class="wl">${S.universe.map((t) => `<label><input type="checkbox" data-wl="${esc(t.symbol)}" ${S.watchlist.includes(t.symbol) ? "checked" : ""}> ${esc(t.symbol)}</label>`).join("")}</div>`;
    return panel("Märkte – Indizes, ETFs, Devisen", quoteTable(d.overview, true), metaLine(ps, d.price_origin, true), "span6") +
      panel("Watchlist", quoteTable(d.watchlist), metaLine(ps, d.price_origin, true), "span6") +
      panel("Makro-Streifen", macro, metaLine(d.fred_status, "FRED (St. Louis Fed)")) +
      panel("Watchlist bearbeiten (wird im Browser gespeichert)", wlEditor, "Auswahl aus dem Universum (config.yaml)");
  }
  document.querySelectorAll("[data-wl]").forEach((cb) => cb.addEventListener("change", () => {
    const s = cb.dataset.wl;
    if (cb.checked && !S.watchlist.includes(s)) S.watchlist.push(s);
    if (!cb.checked) S.watchlist = S.watchlist.filter((x) => x !== s);
    saveWatchlist();
    render();
  }));
  document.querySelectorAll("tr[data-sym]").forEach((tr) => tr.addEventListener("click", () => { S.symbol = tr.dataset.sym; switchTab("QUOTE"); }));
}

/* ---------- QUOTE */
let quoteData = null;
async function renderQuote(phase1) {
  if (phase1) {
    const controls = `<div class="controls">${symbolSelect("qsym")}${["1M", "6M", "1J", "5J"].map((r) => `<button class="${r === S.range ? "active" : ""}" data-range="${r}">${r}</button>`).join("")}</div>`;
    try { quoteData = await api(`/api/quote/${encodeURIComponent(S.symbol)}?range=${S.range}`); } catch (e) { return panel("Quote", controls + errorState(e.message)); }
    const d = quoteData;
    const q = d.quote;
    const meta = metaLine(d.status, d.origin, true);
    if (!d.series) return panel(`Quote ${esc(S.symbol)}`, controls + emptyState(d.error), meta);
    const s = d.series;
    const lastIdx = s.close.length - 1;
    const dec = q.symbol === "EURUSD=X" ? 4 : 2;
    const head = `<div class="strip">
      <div class="kpi"><div class="k">${esc(q.symbol)} · ${esc(q.name)}</div><div class="v">${fmt(q.last, dec)} <span class="muted" style="font-size:12px">${esc(q.currency || "")}</span></div><div class="d">Schluss/letzter Kurs ${fmtDate(q.date)} <span class="tag">verzögert</span></div></div>
      <div class="kpi"><div class="k">Veränderung</div><div class="v ${cls(q.change)}">${fmtSigned(q.change, dec)}</div><div class="d ${cls(q.pct)}">${fmtPct(q.pct)}</div></div>
      <div class="kpi"><div class="k">52-Wochen-Hoch</div><div class="v">${fmt(d.high52, dec)}</div></div>
      <div class="kpi"><div class="k">52-Wochen-Tief</div><div class="v">${fmt(d.low52, dec)}</div></div>
      <div class="kpi"><div class="k">GD50</div><div class="v">${fmt(s.sma50[lastIdx], dec)}</div></div>
      <div class="kpi"><div class="k">GD200</div><div class="v">${fmt(s.sma200[lastIdx], dec)}</div></div></div>`;
    const chart = chartReady() ? `<div class="chartbox"><canvas id="qchart"></canvas></div>` : errorState("Chart-Bibliothek (Chart.js, CDN) konnte nicht geladen werden");
    let vs;
    if (d.vs_msci) {
      const v = d.vs_msci;
      vs = `<div class="verdict ${v.beat ? "yes" : "no"}">${v.beat ? "JA" : "NEIN"}</div>
        <p>${esc(q.symbol)} hat den MSCI World (URTH) im letzten Jahr ${v.beat ? "<b class='pos'>geschlagen</b>" : "<b class='neg'>nicht geschlagen</b>"}.</p>
        <table><tr><th class="l">Zeitraum</th><td class="l">${fmtDate(v.from)} – ${fmtDate(v.to)}</td></tr>
        <tr><th class="l">${esc(q.symbol)}</th><td class="l ${cls(v.title_pct)}">${fmtPct(v.title_pct)}</td></tr>
        <tr><th class="l">MSCI World (URTH)</th><td class="l ${cls(v.msci_pct)}">${fmtPct(v.msci_pct)}</td></tr>
        <tr><th class="l">Differenz</th><td class="l ${cls(v.diff_pp)}">${fmtSigned(v.diff_pp)} Prozentpunkte</td></tr></table>
        ${v.currency_note ? `<p class="muted">${esc(v.currency_note)}</p>` : ""}`;
    } else vs = emptyState(d.vs_msci_error);
    return panel(`Quote ${esc(q.symbol)}`, controls + head, meta) +
      panel(`Kursverlauf ${esc(d.range)} · Schlusskurs, GD50, GD200, Volumen`, chart, meta, "span8") +
      panel("Performance vs. MSCI World (1J)", vs, metaLine(d.status, d.origin, true), "span4");
  }
  const sel = document.getElementById("qsym");
  if (sel) sel.addEventListener("change", () => { S.symbol = sel.value; render(); });
  document.querySelectorAll("[data-range]").forEach((b) => b.addEventListener("click", () => { S.range = b.dataset.range; render(); }));
  const cv = document.getElementById("qchart");
  if (cv && quoteData && quoteData.series && chartReady()) {
    const s = quoteData.series;
    const opts = baseChartOptions();
    opts.scales.y1 = { position: "right", grid: { display: false }, ticks: { color: "#6a5030", font: { size: 9 }, callback: (v) => fmtBig(v) } };
    opts.plugins.tooltip.callbacks.label = (c) => `${c.dataset.label}: ${c.dataset.yAxisID === "y1" ? fmtBig(c.parsed.y) : fmt(c.parsed.y, 2)}`;
    S.charts.push(new Chart(cv, {
      data: {
        labels: s.dates,
        datasets: [
          { type: "line", label: "Schluss", data: s.close, borderColor: "#ffa028", borderWidth: 1.5, pointRadius: 0, yAxisID: "y" },
          { type: "line", label: "GD50", data: s.sma50, borderColor: "#4fb3ff", borderWidth: 1, pointRadius: 0, yAxisID: "y" },
          { type: "line", label: "GD200", data: s.sma200, borderColor: "#e8e8e8", borderWidth: 1, borderDash: [4, 3], pointRadius: 0, yAxisID: "y" },
          { type: "bar", label: "Volumen", data: s.volume, backgroundColor: "rgba(255,160,40,0.25)", yAxisID: "y1" },
        ],
      },
      options: opts,
    }));
  }
}

/* ---------- FA */
let faData = null;
function faCell(v, field, computed, formatter) {
  const isCalc = computed.some((c) => c.startsWith(field));
  return `<td class="${isCalc ? "calc" : ""}" ${isCalc ? 'title="berechnet"' : ""}>${formatter(v)}</td>`;
}
async function renderFa(phase1) {
  if (!phase1) {
    const sel = document.getElementById("fasym");
    if (sel) sel.addEventListener("change", () => { S.symbol = sel.value; render(); });
    return;
  }
  const controls = `<div class="controls">${symbolSelect("fasym")}</div>`;
  try { faData = await api(`/api/fa/${encodeURIComponent(S.symbol)}`); } catch (e) { return panel("Fundamentaldaten", controls + errorState(e.message)); }
  const d = faData;
  if (!d.applicable) return panel(`Fundamentaldaten ${esc(d.symbol)}`, controls + `<div class="loading" style="color:var(--amber)">${esc(d.message)}</div>`, "–");
  const meta = metaLine(d.status, d.source);
  if (!d.quarters.length) return panel(`Fundamentaldaten ${esc(d.symbol)} – letzte 8 Quartale`, controls + emptyState(d.error), meta);
  const cur = d.currency || "";
  const rows = d.quarters.map((q) => `<tr><td class="l sym">${esc(q.label || "")}</td><td class="l">${fmtDate(q.period_end)}</td>
      ${faCell(q.revenue, "Umsatz", q.computed, fmtBig)}${faCell(q.net_income, "Nettogewinn", q.computed, fmtBig)}
      ${faCell(q.eps_diluted, "EPS", q.computed, (v) => fmt(v, 2))}
      ${faCell(isNum(q.gross_margin) ? q.gross_margin * 100 : null, "Bruttomarge", q.computed, (v) => fmtPct(v, 1, false))}
      <td class="${q.computed.some((c) => c === "Umsatz" || c === "Nettogewinn") ? "calc" : ""}">${fmtPct(isNum(q.net_margin) ? q.net_margin * 100 : null, 1, false)}</td></tr>`).join("");
  const legend = `<p class="muted"><span class="calc">blau</span> = berechnet (Q4 = Geschäftsjahr − Q1 bis Q3, oder Bruttomarge = (Umsatz − Umsatzkosten) / Umsatz). Werte in ${esc(cur)}${d.region === "DE" ? "; Quelle Yahoo Finance – es wird nur angezeigt, was vorhanden ist" : ""}${d.region === "US" ? "; GJ = Geschäftsjahr des Unternehmens" : "; KJ = Kalenderjahr"}.</p>`;
  let html = panel(`Fundamentaldaten ${esc(d.symbol)} – ${esc(d.name)} – letzte ${d.quarters.length} Quartale`, controls +
    `<table><tr><th class="l">Quartal</th><th class="l">Periodenende</th><th>Umsatz</th><th>Nettogewinn</th><th>EPS verw.</th><th>Bruttomarge</th><th>Nettomarge</th></tr>${rows}</table>${legend}`, meta);
  if (d.region === "US") {
    const f = d.filings.length ? `<table><tr><th class="l">Formular</th><th class="l">Eingereicht</th><th class="l">Berichtsdatum</th><th class="l">Dokument</th></tr>${d.filings.map((x) => `<tr><td class="l sym">${esc(x.form)}</td><td class="l">${fmtDate(x.filing_date)}</td><td class="l">${fmtDate(x.report_date)}</td><td class="l"><a href="${esc(safeUrl(x.url))}" target="_blank" rel="noopener">${esc(x.description || x.form)}</a></td></tr>`).join("")}</table>` : emptyState("Keine Meldungen geladen");
    html += panel(`SEC-Meldungen 10-K / 10-Q / 8-K${d.cik ? " · CIK " + esc(d.cik) : ""}`, f, metaLine(d.status, "SEC EDGAR submissions"));
  }
  return html;
}

/* ---------- RISK */
function heatColor(v) {
  if (!isNum(v)) return "#222";
  const a = Math.min(1, Math.abs(v));
  return v >= 0 ? `rgba(46,232,107,${0.15 + 0.85 * a})` : `rgba(255,75,75,${0.15 + 0.85 * a})`;
}
async function renderRisk(phase1) {
  if (!phase1) return;
  if (!S.watchlist.length) return panel("Risiko", emptyState("Watchlist ist leer – Ticker im Tab MKTS auswählen"));
  const d = await api(`/api/risk?symbols=${wlParam()}`);
  const meta = metaLine(d.status, d.origin, true);
  const rows = d.metrics.map((m) => {
    if (m.error || !isNum(m.volatility)) {
      const lt = loadingText();
      return `<tr><td class="l sym">${esc(m.symbol)}</td><td colspan="10" class="l ${lt ? "" : "neg"}">${lt ? lt : "Daten nicht verfügbar: " + esc(m.error || "zu wenig Historie")}</td></tr>`;
    }
    return `<tr><td class="l sym">${esc(m.symbol)}</td><td class="l">${esc(m.currency || "")}</td>
      <td>${fmtPct(m.volatility * 100, 2, false)}</td><td class="${cls(m.ann_return)}">${fmtPct(m.ann_return * 100)}</td>
      <td class="${cls(m.sharpe)}">${fmt(m.sharpe, 2)}</td><td>${fmt(m.beta_spy, 2)}</td><td>${fmt(m.beta_urth, 2)}</td>
      <td class="neg">${fmtPct(m.max_drawdown * 100, 2)}</td><td class="neg">${fmtPct(m.var95 * 100, 2)}</td>
      <td title="${esc(m.risk_free_source)}">${fmtPct(isNum(m.risk_free) ? m.risk_free * 100 : null, 2, false)}</td>
      <td>${m.n_returns}</td></tr>`;
  }).join("");
  const table = `<table><tr><th class="l">Ticker</th><th class="l">Währ.</th><th>Vol. p.a.</th><th>Rendite p.a.</th><th>Sharpe</th><th>Beta SPY</th><th>Beta MSCI W.</th><th>Max DD</th><th>VaR 95 % 1T</th><th>Risikolos</th><th>Renditen</th></tr>${rows}</table>
    <p class="muted">Log-Renditen der letzten ${d.window} Handelstage auf adjustierten Schlusskursen. Rendite p.a. = Mittelwert × 252, Vol. = Std.-Abw. (ddof=1) × √252. Sharpe mit DGS3MO (USD) bzw. EZB-Einlagezins (EUR). Beta auf gemeinsamen Handelstagen (Inner Join). VaR = 5-%-Quantil der Tagesrenditen.</p>`;
  let heat;
  if (d.correlation) {
    const c = d.correlation;
    heat = `<table class="heat"><tr><th></th>${c.symbols.map((s) => `<th>${esc(s)}</th>`).join("")}</tr>${c.matrix.map((row, i) => `<tr><th class="l sym">${esc(c.symbols[i])}</th>${row.map((v) => `<td style="background:${heatColor(v)}">${fmt(v, 2)}</td>`).join("")}</tr>`).join("")}</table>
      <p class="muted">Korrelation der täglichen Log-Renditen auf gemeinsamen Handelstagen (letzte ${d.window}). Grün = positiv, Rot = negativ.</p>`;
  } else heat = emptyState(d.correlation_error);
  return panel("Risikokennzahlen – Watchlist", table, meta) + panel("Korrelations-Heatmap", heat, meta);
}

/* ---------- NEWS */
function sentLabel(s) {
  if (!s) return "";
  const map = { positive: ["positiv", "pos"], negative: ["negativ", "neg"], neutral: ["neutral", "neu"] };
  const [t, c] = map[s.label] || [s.label, "neu"];
  return `<span class="${c}">${t}</span> <span class="muted">${fmt(s.confidence * 100, 0)} %</span>`;
}
async function renderNews(phase1) {
  if (!phase1) {
    document.querySelectorAll("[data-lang]").forEach((b) => b.addEventListener("click", () => { S.newsLang = b.dataset.lang; render(); }));
    const sel = document.getElementById("nsym");
    if (sel) sel.addEventListener("change", () => { S.newsSymbol = sel.value || null; render(); });
    return;
  }
  const syms = S.newsSymbol ? [S.newsSymbol] : S.watchlist;
  const opts = `<option value="">Watchlist (${S.watchlist.length})</option>` + S.universe.map((t) => `<option value="${esc(t.symbol)}" ${t.symbol === S.newsSymbol ? "selected" : ""}>${esc(t.symbol)}</option>`).join("");
  const controls = `<div class="controls">Sprache: <button data-lang="en" class="${S.newsLang === "en" ? "active" : ""}">EN</button><button data-lang="de" class="${S.newsLang === "de" ? "active" : ""}">DE</button> &nbsp; Ticker: <select id="nsym">${opts}</select></div>`;
  if (!syms.length) return panel("News", controls + emptyState("Watchlist ist leer"));
  const d = await api(`/api/news?symbols=${encodeURIComponent(syms.join(","))}&lang=${S.newsLang}`);
  const ss = d.sentiment_status;
  const sentWarn = ss && !ss.ok ? `<div class="na"><b>Sentiment nicht verfügbar</b>${esc(ss.message)}</div>` : "";
  const summary = `<table><tr><th class="l">Ticker</th><th class="l">Name</th><th>Schlagzeilen</th><th>bewertet</th><th>Ø Sentiment (−1 … +1)</th></tr>${d.tickers.map((t) => `<tr><td class="l sym">${esc(t.symbol)}</td><td class="l">${esc(t.name)}</td><td>${t.items.length}</td><td>${t.n_scored}</td><td class="${cls(t.avg_sentiment)}">${d.lang === "de" ? '<span class="muted">kein Score (FinBERT versteht nur Englisch)</span>' : isNum(t.avg_sentiment) ? fmtSigned(t.avg_sentiment, 2) : '<span class="muted">' + (ss && !ss.ok ? "Sentiment nicht verfügbar" : "–") + "</span>"}</td></tr>`).join("")}</table>
    <p class="muted">Ø Sentiment = Mittelwert von P(positiv) − P(negativ) über alle bewerteten englischen Schlagzeilen.</p>`;
  let html = panel("News – Übersicht & Ø Sentiment", controls + sentWarn + summary, metaLine(ss, "FinBERT (ProsusAI/finbert, lokal)") );
  for (const t of d.tickers) {
    const items = t.items.length ? t.items.map((n) => `<div class="news-item"><div><a class="t" href="${esc(safeUrl(n.link))}" target="_blank" rel="noopener">${esc(n.title)}</a>
        <div class="s">${esc(n.publisher || "–")} · ${fmtTs(n.published)} · Quelle: ${esc(n.source)}</div></div>
        <div class="sent">${n.sentiment ? sentLabel(n.sentiment) : `<span class="muted">${esc(n.sentiment_note || "")}</span>`}</div></div>`).join("") : emptyState(t.note);
    html += panel(`${esc(t.symbol)} · ${esc(t.name)} · ${d.lang.toUpperCase()}`, items, metaLine(t.status, "Yahoo Finance / Google News RSS"), "span6");
  }
  return html;
}

/* ---------- ECO */
let ecoData = null;
function lineChart(id, labels, sets, unit) {
  const cv = document.getElementById(id);
  if (!cv || !chartReady()) return;
  const opts = baseChartOptions();
  opts.scales.y.ticks.callback = (v) => fmt(v, 1) + (unit || "");
  opts.plugins.tooltip.callbacks.label = (c) => `${c.dataset.label}: ${fmt(c.parsed.y, 2)}${unit || ""}`;
  S.charts.push(new Chart(cv, { type: "line", data: { labels, datasets: sets.map((s) => Object.assign({ borderWidth: 1.5, pointRadius: 0, spanGaps: true }, s)) }, options: opts }));
}
function seriesOk(id) { const s = ecoData && ecoData.series_status[id]; return s && s.ok; }
function ecoPanel(title, canvasId, ids, span) {
  const bad = ids.filter((i) => !seriesOk(i));
  const warn = bad.map((i) => { const s = ecoData.series_status[i]; return `<div class="na"><b>Daten nicht verfügbar: ${esc(i)} (${esc(s.label)})</b>${esc(s.message || "")}</div>`; }).join("");
  const chart = chartReady() ? (bad.length === ids.length ? "" : `<div class="chartbox small"><canvas id="${canvasId}"></canvas></div>`) : errorState("Chart-Bibliothek (Chart.js, CDN) konnte nicht geladen werden");
  const st = ecoData.series_status[ids[0]];
  const body = (warn || chart) ? warn + chart : emptyState();
  return panel(title, (bad.length === ids.length && loadingText()) ? emptyState() : body, metaLine(st, `FRED: ${ids.join(", ")}`), span);
}
async function renderEco(phase1) {
  if (phase1) {
    ecoData = await api("/api/eco");
    const d = ecoData;
    const curve = d.curve.map((c) => `<tr><td class="l sym">${esc(c.tenor)}</td><td class="l">${esc(c.series)}</td><td>${isNum(c.value) ? fmtPct(c.value, 2, false) : '<span class="neg">Daten nicht verfügbar</span>'}</td><td>${fmtDate(c.date)}</td></tr>`).join("");
    const statusTable = `<table><tr><th class="l">Serie</th><th class="l">Bezeichnung</th><th class="l">Status</th></tr>${Object.entries(d.series_status).map(([k, s]) => `<tr><td class="l sym">${esc(k)}</td><td class="l">${esc(s.label)}</td><td class="l ${s.ok ? "pos" : "neg"}">${s.ok ? "OK – " : "Daten nicht verfügbar – "}${esc(s.message || "")}</td></tr>`).join("")}</table>`;
    return ecoPanel("Leitzinsen: Fed (DFF) vs. EZB (Einlagezins)", "c_rates", ["DFF", "ECBDFR"], "span6") +
      ecoPanel("Inflation ggü. Vorjahr: USA (CPI) vs. Eurozone (HVPI)", "c_infl", ["CPIAUCSL", "CP0000EZ19M086NEST"], "span6") +
      ecoPanel("Arbeitslosenquote: USA vs. Deutschland", "c_unemp", ["UNRATE", "LRHUTTTTDEM156S"], "span6") +
      ecoPanel("Bundesanleihe 10J (monatlich)", "c_bund", ["IRLTLT01DEM156N"], "span6") +
      panel("Aktuelle US-Zinskurve (3M, 2J, 10J)", (seriesOk("DGS3MO") || seriesOk("DGS2") || seriesOk("DGS10") ? `<div class="chartbox small"><canvas id="c_curve"></canvas></div>` : "") + `<table><tr><th class="l">Laufzeit</th><th class="l">Serie</th><th>Rendite</th><th>Datum</th></tr>${curve}</table>`, metaLine(d.status, "FRED: DGS3MO, DGS2, DGS10"), "span6") +
      panel("Status der FRED-Serien", statusTable, metaLine(d.status, d.origin), "span6");
  }
  const d = ecoData;
  lineChart("c_rates", d.rates.dates, [{ label: "Fed Funds", data: d.rates.a, borderColor: "#ffa028" }, { label: "EZB-Einlagezins", data: d.rates.b, borderColor: "#4fb3ff" }], " %");
  lineChart("c_infl", d.inflation.dates, [{ label: "USA CPI", data: d.inflation.a, borderColor: "#ffa028" }, { label: "Eurozone HVPI", data: d.inflation.b, borderColor: "#4fb3ff" }], " %");
  lineChart("c_unemp", d.unemployment.dates, [{ label: "USA", data: d.unemployment.a, borderColor: "#ffa028" }, { label: "Deutschland", data: d.unemployment.b, borderColor: "#4fb3ff" }], " %");
  lineChart("c_bund", d.bund.dates, [{ label: "Bund 10J", data: d.bund.values, borderColor: "#ffa028" }], " %");
  const cv = document.getElementById("c_curve");
  if (cv && chartReady()) {
    const opts = baseChartOptions();
    opts.scales.x.ticks.callback = function (v) { return this.getLabelForValue(v); };
    opts.scales.y.ticks.callback = (v) => fmt(v, 2) + " %";
    S.charts.push(new Chart(cv, { type: "line", data: { labels: d.curve.map((c) => c.tenor), datasets: [{ label: "US-Treasury-Rendite", data: d.curve.map((c) => c.value), borderColor: "#ffa028", backgroundColor: "#ffa028", pointRadius: 4 }] }, options: opts }));
  }
}

/* ------------------------------------------------------------ Start */
function initEvents() {
  document.getElementById("cmdform").addEventListener("submit", (e) => {
    e.preventDefault();
    const inp = document.getElementById("cmd");
    const v = inp.value;
    inp.value = "";
    runCommand(v);
  });
  document.querySelectorAll("#tabs button").forEach((b) => b.addEventListener("click", () => { if (b.dataset.tab === "NEWS") S.newsSymbol = null; switchTab(b.dataset.tab); }));
  document.getElementById("helpclose").addEventListener("click", hideHelp);
  document.addEventListener("keydown", (e) => {
    const m = /^F([1-6])$/.exec(e.key);
    if (m) { e.preventDefault(); if (TABS[+m[1] - 1] === "NEWS") S.newsSymbol = null; switchTab(TABS[+m[1] - 1]); return; }
    if (e.key === "Escape") { hideHelp(); return; }
    const tag = (e.target && e.target.tagName) || "";
    if (tag !== "INPUT" && tag !== "SELECT" && e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) document.getElementById("cmd").focus();
  });
}

async function boot() {
  initEvents();
  tickClock();
  setInterval(tickClock, 1000);
  try { await loadUniverse(); } catch (e) { msg("Universum konnte nicht geladen werden: " + e.message, "err"); }
  const savedTab = lsGet(LS_TAB, "MKTS");
  await pollStatus();
  switchTab(TABS.includes(savedTab) ? savedTab : "MKTS");
}
document.addEventListener("DOMContentLoaded", boot);
