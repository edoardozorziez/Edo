"use strict";
/* Screener swing – pagina statica. Tutti i testi dei dati entrano nel DOM via textContent (mai innerHTML). */

const REGIONS = [["asia", "Asia"], ["europe", "Europa"], ["us", "USA"]];
const SETUP_LABEL = { retest_13ema: "Retest 13EMA", rottura_massimo: "Rottura massimo" };
const FILTER_LABEL = {
  prezzo: "1. Prezzo", gap: "2. Gap/movimento", float: "3. Float", notizia: "4. Notizia",
  pattern: "5. Pattern", volume: "6. Volume", spazio: "7. Spazio sul giornaliero", giorni_caldi: "8. Giorni caldi",
};
const DEFAULT_SETTINGS = { capital: 1500, risk: 20, fee: 5, showShort: false, minScore: 6 };
const LS_KEY = "screener.settings.v1";
const IS_DEMO = new URLSearchParams(location.search).get("demo") === "1";

const state = { payloads: {}, missing: [], settings: loadSettings() };

/* ---------- utilità ---------- */
function h(tag, props, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else e.setAttribute(k, v === true ? "" : String(v));
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    e.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return e;
}
const nf = new Intl.NumberFormat("it-IT", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const nf0 = new Intl.NumberFormat("it-IT", { maximumFractionDigits: 0 });
const fmt = (x) => (x === null || x === undefined || Number.isNaN(x) ? "n/d" : nf.format(x));
const fmtEur = (x) => (x === null || x === undefined || Number.isNaN(x) ? "n/d" : nf.format(x) + " €");

function loadSettings() {
  let s = {};
  try { s = JSON.parse(localStorage.getItem(LS_KEY) || "{}") || {}; } catch (_) { s = {}; }
  const num = (v, d) => (typeof v === "number" && isFinite(v) && v >= 0 ? v : d);
  return {
    capital: num(s.capital, DEFAULT_SETTINGS.capital),
    risk: num(s.risk, DEFAULT_SETTINGS.risk),
    fee: num(s.fee, DEFAULT_SETTINGS.fee),
    showShort: s.showShort === true,
    minScore: [5, 6, 7, 8].includes(s.minScore) ? s.minScore : DEFAULT_SETTINGS.minScore,
  };
}
function saveSettings() {
  try { localStorage.setItem(LS_KEY, JSON.stringify(state.settings)); } catch (_) { /* modalità privata */ }
}

/* ---------- calcolo posizione (spec) ----------
   azioni = floor(min(rischio€ / rischio per azione€, capitale€ / ingresso€))
   tutto convertito in € con fx_to_eur[valuta]; commissione applicata a ingresso e uscita (2 ordini). */
function computePosition(setup, currency, fxToEur, s) {
  const fx = fxToEur ? fxToEur[currency] : undefined;
  if (!fx || !(fx > 0)) return { na: true, reason: "cambio verso EUR non disponibile" };
  const riskPerShareEur = setup.risk_per_share * fx;
  const entryEur = setup.entry * fx;
  if (!(riskPerShareEur > 0) || !(entryEur > 0)) return { na: true, reason: "dati del setup non validi" };
  const shares = Math.floor(Math.min(s.risk / riskPerShareEur, s.capital / entryEur) + 1e-9);
  const commissions = 2 * s.fee;
  const grossT1 = shares * Math.abs(setup.t1 - setup.entry) * fx;
  const grossT2 = shares * Math.abs(setup.t2 - setup.entry) * fx;
  const riskEff = shares * riskPerShareEur;
  const out = {
    na: false, shares, entryEur, riskPerShareEur, riskEff, commissions,
    netT1: grossT1 - commissions, netT2: grossT2 - commissions, grossT2,
    outlay: shares * entryEur,
    rrNet: shares > 0 && riskEff + commissions > 0 ? (grossT2 - commissions) / (riskEff + commissions) : null,
    zero: shares === 0,
    notWorth: shares > 0 && commissions > 0.2 * grossT2,
  };
  return out;
}

/* ---------- caricamento dati ---------- */
async function fetchJson(url) {
  const r = await fetch(url, { cache: "no-cache" });
  if (!r.ok) throw new Error(url + " " + r.status);
  return r.json();
}
async function loadData() {
  state.payloads = {};
  state.missing = [];
  if (IS_DEMO) {
    try {
      const d = await fetchJson("data/demo.json");
      for (const [k] of REGIONS) if (d.regions && d.regions[k]) state.payloads[k] = d.regions[k];
    } catch (_) { state.missing = REGIONS.map((r) => r[0]); }
    return;
  }
  await Promise.all(REGIONS.map(async ([k]) => {
    try { state.payloads[k] = await fetchJson("data/" + k + ".json"); } catch (_) { state.missing.push(k); }
  }));
}

/* ---------- rendering ---------- */
function fmtDateTime(iso) {
  const d = new Date(iso);
  if (isNaN(d)) return "n/d";
  return d.toLocaleString("it-IT", { dateStyle: "short", timeStyle: "short" });
}

function renderScans() {
  const box = document.getElementById("scans");
  box.replaceChildren(h("strong", { text: "Ultime scansioni" }));
  for (const [k, label] of REGIONS) {
    const p = state.payloads[k];
    if (!p) {
      box.append(h("div", { class: "scan-row" }, h("b", { text: label }), h("span", { class: "missing", text: "nessun dato" })));
      continue;
    }
    const m = p.meta || {};
    const ageDays = (Date.now() - new Date(p.generated_utc).getTime()) / 864e5;
    box.append(h("div", { class: "scan-row" },
      h("b", { text: label }),
      h("span", { text: "sessione " + p.session_date }),
      h("span", { text: "scansione " + fmtDateTime(p.generated_utc) }),
      !IS_DEMO && ageDays > 4 ? h("span", { class: "stale", text: "dati vecchi" }) : null,
      h("span", { text: `universo ${m.universe ?? "?"} · scaricati ${m.downloaded ?? "?"} · scartati ${m.skipped ?? "?"} · pre-candidati ${m.prefiltered ?? "?"} · risultati ${m.results ?? "?"}` }),
      m.errors && m.errors.length ? h("span", { class: "stale", text: m.errors.length + " avvisi di scansione" }) : null));
  }
}

function gradeClass(g) { return g === "A+" ? "Ap" : g === "A" ? "A" : ""; }

function fxRow(label, price, cur, fx, isRisk) {
  return h("tr", {},
    h("th", { text: label }),
    h("td", { text: fmt(price) + " " + cur }),
    h("td", { class: "eur", text: fx ? fmtEur(price * fx) : "n/d" }));
}

function renderSetup(r, s, payload) {
  const cur = r.currency;
  const fx = payload.fx_to_eur ? payload.fx_to_eur[cur] : null;
  const pos = computePosition(s, cur, payload.fx_to_eur, state.settings);
  const long = s.direction === "long";
  const wrap = h("div", { class: "setup" });
  wrap.append(h("h3", {},
    (SETUP_LABEL[s.type] || s.type) + " · " + (long ? "LONG" : "SHORT") + " ",
    h("span", { class: "order", text: s.order_type + (s.limit ? " (limite " + fmt(s.limit) + ")" : "") + " · vale solo per la sessione successiva" })));
  wrap.append(h("table", { class: "px" },
    h("tr", {}, h("th", { text: "" }), h("th", { text: cur }), h("th", { class: "eur", text: "EUR" })),
    fxRow("Ingresso", s.entry, cur, fx),
    fxRow("Stop", s.stop, cur, fx),
    fxRow("T1 (1,5R)", s.t1, cur, fx),
    fxRow("T2 (2R)", s.t2, cur, fx)));
  const rr = s.rr_realistico;
  wrap.append(h("div", { class: "chips" },
    h("span", { class: "chip", text: "rischio/azione " + fmt(s.risk_per_share) + " " + cur }),
    h("span", { class: "chip", text: "R:R T2 " + fmt(s.rr_t2) }),
    h("span", { class: "chip", text: "R:R realistico " + fmt(rr) }),
    s.resistance !== null && s.resistance !== undefined
      ? h("span", { class: "chip", text: (long ? "resistenza " : "supporto ") + fmt(s.resistance) }) : null,
    s.stop_clamped ? h("span", { class: "chip", text: "stop corretto da regola ATR" }) : null));
  if (s.warnings && s.warnings.length)
    wrap.append(h("ul", { class: "warns" }, s.warnings.map((w) => h("li", { text: w }))));

  const box = h("div", { class: "pos" });
  if (pos.na) {
    box.append(h("div", { class: "alert", text: "Calcolo posizione non disponibile: " + pos.reason }));
  } else {
    const dl = h("dl", {});
    const row = (t, v) => { dl.append(h("dt", { text: t }), h("dd", { text: v })); };
    row("Azioni", nf0.format(pos.shares));
    row("Controvalore", fmtEur(pos.outlay));
    row("Rischio effettivo", fmtEur(pos.riskEff));
    row("Commissioni (2 ordini)", fmtEur(pos.commissions));
    row("Guadagno netto a T1", pos.zero ? "n/d" : fmtEur(pos.netT1));
    row("Guadagno netto a T2", pos.zero ? "n/d" : fmtEur(pos.netT2));
    row("R:R netto (T2)", pos.rrNet === null ? "n/d" : fmt(pos.rrNet));
    if (pos.zero) dl.append(h("div", { class: "alert", text: "0 azioni: capitale o rischio massimo insufficienti per questo titolo." }));
    else if (pos.notWorth) dl.append(h("div", { class: "alert", text: "Con questo capitale il trade non conviene: le commissioni superano il 20% del guadagno a T2." }));
    box.append(dl);
  }
  wrap.append(box);
  return wrap;
}

function renderChecklist(r) {
  const ul = h("ul", { class: "checklist" });
  for (const k of Object.keys(FILTER_LABEL)) {
    const f = (r.filters || {})[k];
    if (!f) continue;
    const [sym, cls] = f.ok === true ? ["✓", "ok"] : f.ok === false ? ["✗", "ko"] : ["n/d", "nd"];
    const val = f.value === null || f.value === undefined ? "" : " · " + (typeof f.value === "number" ? fmt(f.value) : f.value);
    ul.append(h("li", {},
      h("span", { class: "mark " + cls, text: sym }),
      h("span", {}, FILTER_LABEL[k] + val, h("span", { class: "note", text: f.note || "" }))));
  }
  return ul;
}

function linkEl(url, text) {
  return h("a", { href: url, target: "_blank", rel: "noopener noreferrer", text });
}

function renderDetails(r) {
  const c = r.catalyst || {};
  const lv = r.levels || {};
  const kv = (pairs) => h("div", { class: "kv" }, pairs.flatMap(([a, b]) => [h("span", { text: a }), h("span", { text: b })]));
  const tv = "https://www.tradingview.com/chart/?symbol=" + encodeURIComponent(r.tradingview).replace("%3A", ":");
  const inv = "https://www.investing.com/search/?q=" + encodeURIComponent(r.ticker);
  return h("details", { class: "more" },
    h("summary", { text: "Dettagli e checklist" }),
    renderChecklist(r),
    kv([["Catalizzatore", `${c.date} (${c.days_ago} sess. fa) · ${c.direction}`],
        ["Gap / variazione", `${fmt(c.gap_pct)}% / ${fmt(c.change_pct)}%`],
        ["RVOL catalizzatore", fmt(c.rvol)],
        ["ATR", `${fmt(r.atr)} ${r.currency} (${fmt(r.atr_usd)} USD)`],
        ["Volume medio 20", r.avg_volume === null ? "n/d" : nf0.format(r.avg_volume)],
        ["Settore", r.sector || "n/d"],
        ["EMA13 / EMA20", `${fmt(lv.ema13)} / ${fmt(lv.ema20)}`],
        ["SMA100 / SMA200", `${fmt(lv.sma100)} / ${fmt(lv.sma200)}`],
        ["Max / min 52 sett.", `${fmt(lv.high52)} / ${fmt(lv.low52)}`]]),
    h("div", { class: "links" }, linkEl(tv, "TradingView"), linkEl(inv, "Investing (notizie)")));
}

function renderCard(item) {
  const { r, setups, payload } = item;
  const dir = setups[0].direction;
  const card = h("article", { class: "card " + dir });
  card.append(h("div", { class: "card-head" },
    h("div", {}, h("h2", { text: r.name }), h("div", { class: "tk", text: `${r.ticker} · ${r.index} · ${r.exchange || r.tradingview}` })),
    h("div", { style: "text-align:right" }, h("span", { class: "grade " + gradeClass(r.grade), text: r.grade || "–" }),
      h("div", { class: "tk", text: "score " + r.score + "/8" }))));
  card.append(h("div", { class: "chips" },
    h("span", { class: "chip dir-" + dir, text: dir === "long" ? "LONG" : "SHORT" }),
    h("span", { class: "chip", text: "prezzo " + fmt(r.price) + " " + r.currency }),
    h("span", { class: "chip", text: "RVOL oggi " + fmt(r.rvol) }),
    r.cult ? h("span", { class: "chip", text: "titolo cult" }) : null));
  if (r.warnings && r.warnings.length)
    card.append(h("ul", { class: "warns" }, r.warnings.map((w) => h("li", { text: w }))));
  for (const s of setups) card.append(renderSetup(r, s, payload));
  card.append(renderDetails(r));
  return card;
}

function currentItems() {
  const fRegion = document.getElementById("f-region").value;
  const fSetup = document.getElementById("f-setup").value;
  const fDir = document.getElementById("f-dir").value;
  const fGrade = document.getElementById("f-grade").value;
  const s = state.settings;
  const items = [];
  for (const [k] of REGIONS) {
    if (fRegion && fRegion !== k) continue;
    const p = state.payloads[k];
    if (!p) continue;
    for (const r of p.results || []) {
      if (r.score < s.minScore) continue;
      if (fGrade && r.grade !== fGrade) continue;
      const setups = (r.setups || []).filter((x) =>
        (!fSetup || x.type === fSetup) && (!fDir || x.direction === fDir) && (s.showShort || x.direction !== "short"));
      if (!setups.length) continue;
      items.push({ r, setups, payload: p, region: k });
    }
  }
  const sort = document.getElementById("f-sort").value;
  const best = (it) => Math.max(...it.setups.map((x) => (x.rr_realistico === null ? -1 : x.rr_realistico)));
  items.sort((a, b) => {
    if (sort === "rr") return best(b) - best(a) || b.r.score - a.r.score;
    if (sort === "rvol") return ((b.r.catalyst.rvol ?? -1) - (a.r.catalyst.rvol ?? -1)) || b.r.score - a.r.score;
    return b.r.score - a.r.score || best(b) - best(a);
  });
  return items;
}

function renderList() {
  const items = currentItems();
  const list = document.getElementById("list");
  list.replaceChildren(...items.map(renderCard));
  document.getElementById("count").textContent = items.length + (items.length === 1 ? " candidato" : " candidati");
  const empty = document.getElementById("empty");
  if (!items.length) {
    empty.hidden = false;
    empty.textContent = Object.keys(state.payloads).length
      ? "Nessun candidato con questi filtri. Prova ad abbassare lo score minimo nelle impostazioni."
      : "Nessun dato disponibile: la prima scansione non è ancora stata eseguita.";
  } else empty.hidden = true;
}

function renderAll() { renderScans(); renderList(); }

/* ---------- impostazioni e filtri ---------- */
function bindSettings() {
  const s = state.settings;
  const $ = (id) => document.getElementById(id);
  $("s-capital").value = s.capital;
  $("s-risk").value = s.risk;
  $("s-fee").value = s.fee;
  $("s-minscore").value = String(s.minScore);
  $("s-short").checked = s.showShort;
  const readNum = (id, key) => $(id).addEventListener("input", () => {
    const v = parseFloat($(id).value.replace(",", "."));
    if (isFinite(v) && v >= 0) { state.settings[key] = v; saveSettings(); renderList(); }
  });
  readNum("s-capital", "capital"); readNum("s-risk", "risk"); readNum("s-fee", "fee");
  $("s-minscore").addEventListener("change", () => { state.settings.minScore = parseInt($("s-minscore").value, 10); saveSettings(); renderList(); });
  $("s-short").addEventListener("change", () => { state.settings.showShort = $("s-short").checked; saveSettings(); renderList(); });
  for (const id of ["f-region", "f-setup", "f-dir", "f-grade", "f-sort"]) $(id).addEventListener("change", renderList);
}

(async function init() {
  document.getElementById("demo-banner").hidden = !IS_DEMO;
  bindSettings();
  await loadData();
  renderAll();
  window.__screener = { computePosition, state }; // utile per verifiche manuali
})();
