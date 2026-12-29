"use strict";
/* Screener swing – pagina statica. Tutti i testi dei dati entrano nel DOM via textContent (mai innerHTML).
   I calcoli di denaro stanno in money.js (funzioni pure, testate con node). */

const REGIONS = [["asia", "Asia"], ["europe", "Europa"], ["us", "USA"]];
const SETUP_LABEL = { retest_13ema: "Retest 13EMA", rottura_massimo: "Rottura massimo" };
const SETUP_HELP = { retest_13ema: "setup-retest", rottura_massimo: "setup-rottura" };
const FILTER_LABEL = {
  prezzo: "1. Prezzo", gap: "2. Gap/movimento", float: "3. Float", notizia: "4. Notizia",
  pattern: "5. Pattern", volume: "6. Volume", spazio: "7. Spazio sul giornaliero", giorni_caldi: "8. Giorni caldi",
};
const FILTER_HELP = {
  prezzo: "f-prezzo", gap: "f-gap", float: "f-float", notizia: "f-notizia", pattern: "f-pattern",
  volume: "f-volume", spazio: "f-spazio", giorni_caldi: "f-giorni-caldi",
};
const CLASS_LABEL = { setup_completo: "Setup completo", setup_con_riserve: "Setup con riserve", solo_osservazione: "Solo osservazione" };
const STATE_LABEL = { forte: "Forte", discreto: "Discreto", debole: "Debole", nd: "n/d" };
const PILLAR_HELP = {
  catalizzatore: "p-catalizzatore", struttura: "p-struttura", rischio_rendimento: "p-rischio-rendimento",
  titolo: "p-titolo", costi: "p-costi",
};
const SCENARIOS = [1000, 2500, 5000, 10000, 25000];
const DEFAULT_SETTINGS = { importoTipico: 1000, sogliaCosti: 10, showShort: false };
const LS_KEY = "screener.settings.v2";
const IS_DEMO = new URLSearchParams(location.search).get("demo") === "1";

const state = { payloads: {}, missing: [], settings: loadSettings(), amounts: new Map(), archive: "", archiveIndex: null, bars: [] };
const diario = Diario.create({});   // watchlist: copia locale + repository privato (se collegato)

/* ---------- utilità DOM ---------- */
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
/* piccolo link "?" alla voce della guida */
function help(anchor, label) {
  return h("a", { class: "help", href: "guida.html#" + anchor, title: "Spiegazione nella guida: " + label,
    "aria-label": "Spiegazione nella guida: " + label, text: "?" });
}

/* ---------- formattazione italiana ---------- */
const G = { useGrouping: "always" };   // "1.000" anche a 4 cifre
const nf = new Intl.NumberFormat("it-IT", { minimumFractionDigits: 2, maximumFractionDigits: 2, ...G });
const nf0 = new Intl.NumberFormat("it-IT", { maximumFractionDigits: 0, ...G });
const nf1 = new Intl.NumberFormat("it-IT", { minimumFractionDigits: 1, maximumFractionDigits: 1, ...G });
const isNum = (x) => typeof x === "number" && isFinite(x);
const fmt = (x) => (isNum(x) ? nf.format(x) : "n/d");
const fmtSigned = (x, f = nf1) => (isNum(x) ? (x >= 0 ? "+" : "−") + f.format(Math.abs(x)) : "n/d");
const fmtEur = (x) => (isNum(x) ? nf.format(x) + " €" : "n/d");
/* importi "tondi" per le frasi: senza decimali da 100 € in su */
const fmtEurShort = (x) => (isNum(x) ? (Math.abs(x) >= 100 ? nf0.format(x) : nf.format(x)) + " €" : "n/d");
const fmtPct = (x) => (isNum(x) ? (Math.abs(x) >= 10 ? nf0.format(x) : nf1.format(x)) + "%" : "n/d");

/* ---------- impostazioni (localStorage) ---------- */
function loadSettings() {
  let s = {};
  try { s = JSON.parse(localStorage.getItem(LS_KEY) || "{}") || {}; } catch (_) { s = {}; }
  const num = (v, d) => (typeof v === "number" && isFinite(v) && v >= 0 ? v : d);
  const fees = {};
  for (const [k] of REGIONS) {
    const f = (s.fees && s.fees[k]) || {};
    fees[k] = { fixed: num(f.fixed, 0), pct: num(f.pct, 0), min: num(f.min, 0) };
  }
  return {
    importoTipico: num(s.importoTipico, DEFAULT_SETTINGS.importoTipico),
    sogliaCosti: num(s.sogliaCosti, DEFAULT_SETTINGS.sogliaCosti),
    showShort: s.showShort === true,
    fees,
    updated_at: typeof s.updated_at === "string" ? s.updated_at : undefined,
  };
}
function saveSettings() {
  try { localStorage.setItem(LS_KEY, JSON.stringify(state.settings)); } catch (_) { /* modalità privata */ }
}

/* importo, soglia e commissioni cambiati: segna l'ora e (se collegato) copia in config.json del repo privato */
let shareTimer = null;
function changedSettings() {
  state.settings.updated_at = new Date().toISOString();
  saveSettings();
  clearTimeout(shareTimer);
  shareTimer = setTimeout(() => { if (diario.connected()) diario.shareSettings(); }, 1500);
}
/* impostazioni arrivate da un altro dispositivo */
function reloadSettings() {
  const s = loadSettings();
  if (s.updated_at === state.settings.updated_at) return false;
  state.settings = s;
  state.amounts.clear();
  showSettings();
  return true;
}
function showSettings() {
  const s = state.settings;
  const put = (id, v) => { const el = document.getElementById(id); if (el && el !== document.activeElement) el.value = String(v); };
  put("s-importo", s.importoTipico);
  put("s-soglia", s.sogliaCosti);
  for (const [k] of REGIONS) for (const [field] of FEE_FIELDS) put(`fee-${k}-${field}`, s.fees[k][field]);
}

/* ---------- caricamento dati ---------- */
async function fetchJson(url) {
  const r = await fetch(url, { cache: "no-cache" });
  if (!r.ok) throw new Error(url + " " + r.status);
  return r.json();
}
async function loadArchiveIndex() {
  const sel = document.getElementById("f-archive");
  if (IS_DEMO) { sel.closest("label").hidden = true; return; }
  try {
    state.archiveIndex = await fetchJson("data/archive/index.json");
    for (const d of Object.keys(state.archiveIndex.dates || {}).sort().reverse()) {
      const regions = state.archiveIndex.dates[d];
      const n = Object.values(regions).reduce((a, r) => a + (r.results || 0), 0);
      sel.append(h("option", { value: d, text: `${d.slice(8)}/${d.slice(5, 7)}/${d.slice(0, 4)} (${n})` }));
    }
  } catch (_) { /* nessun archivio ancora */ }
}
async function loadData() {
  state.payloads = {};
  state.missing = [];
  if (state.archive) {
    const day = state.archive;
    const regions = (state.archiveIndex && state.archiveIndex.dates[day]) || {};
    const loaded = {};
    await Promise.all(Object.keys(regions).map(async (k) => {
      try { loaded[k] = await fetchJson(`data/archive/${day}/${k}.json`); } catch (_) { /* manca: «nessun dato» */ }
    }));
    if (day === state.archive) state.payloads = loaded;   // nel frattempo la data può essere cambiata
    return;
  }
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

/* ---------- rendering: scansioni ---------- */
function fmtDateTime(iso) {
  const d = new Date(iso);
  if (isNaN(d)) return "n/d";
  return d.toLocaleString("it-IT", { dateStyle: "short", timeStyle: "short" });
}

function renderScans() {
  const box = document.getElementById("scans");
  box.replaceChildren(h("strong", { text: "Ultime scansioni " }), help("orari", "orari delle scansioni"));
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
      !IS_DEMO && !state.archive && ageDays > 4 ? h("span", { class: "stale", text: "dati vecchi" }) : null,
      h("span", { text: `universo ${m.universe ?? "?"} · scaricati ${m.downloaded ?? "?"} · scartati ${m.skipped ?? "?"} · pre-candidati ${m.prefiltered ?? "?"} · risultati ${m.results ?? "?"}` }),
      m.errors && m.errors.length ? h("span", { class: "stale", text: m.errors.length + " avvisi di scansione" }) : null));
  }
}

/* ---------- rendering: scheda ---------- */
function fxRow(label, price, cur, fx) {
  return h("tr", {},
    h("th", { text: label }),
    h("td", { text: fmt(price) + " " + cur }),
    cur === "EUR" ? null : h("td", { class: "eur", text: fx ? fmtEur(price * fx) : "n/d" }));
}

const pct = (a, b) => (isNum(a) && isNum(b) && b !== 0 ? (Math.abs(a - b) / b) * 100 : null);

function bestSetup(setups) {
  return setups.reduce((b, s) => (!b || (s.rr_realistico ?? -1) > (b.rr_realistico ?? -1) ? s : b), null);
}

/* parte statica del setup (prezzi, movimenti %, R:R): non dipende dall'importo */
function renderSetupStatic(r, s, payload) {
  const cur = r.currency;
  const fx = payload.fx_to_eur ? payload.fx_to_eur[cur] : null;
  const long = s.direction === "long";
  const wrap = h("div", { class: "setup" });
  wrap.append(h("h3", {},
    (SETUP_LABEL[s.type] || s.type) + " · " + (long ? "LONG" : "SHORT") + " ",
    help(SETUP_HELP[s.type] || "setup", SETUP_LABEL[s.type] || "setup"), " ",
    h("span", { class: "order", text: s.order_type + (s.limit ? " (limite " + fmt(s.limit) + ")" : "") + " · vale solo per la sessione successiva" })));
  wrap.append(h("table", { class: "px" },
    h("tr", {}, h("th", { text: "" }), h("th", { text: cur }), cur === "EUR" ? null : h("th", { class: "eur", text: "EUR" })),
    fxRow("Ingresso", s.entry, cur, fx),
    fxRow("Stop", s.stop, cur, fx),
    fxRow("T1 (1,5R)", s.t1, cur, fx),
    fxRow("T2 (2R)", s.t2, cur, fx)));
  wrap.append(h("div", { class: "chips" },
    h("span", { class: "chip", text: "a T1 " + fmtSigned(pct(s.t1, s.entry)) + "%" }),
    h("span", { class: "chip", text: "a T2 " + fmtSigned(pct(s.t2, s.entry)) + "%" }),
    h("span", { class: "chip", text: "allo stop " + fmtSigned(-pct(s.stop, s.entry)) + "%" }),
    h("span", { class: "chip" }, "R:R lordo " + fmt(s.rr_t2) + " ", help("g-rr", "R:R")),
    h("span", { class: "chip" }, "R:R realistico " + fmt(s.rr_realistico) + " ", help("g-rr", "R:R realistico")),
    s.resistance !== null && s.resistance !== undefined
      ? h("span", { class: "chip", text: (long ? "resistenza " : "supporto ") + fmt(s.resistance) }) : null,
    s.stop_clamped ? h("span", { class: "chip", text: "stop corretto da regola ATR" }) : null));
  if (s.warnings && s.warnings.length)
    wrap.append(h("ul", { class: "warns" }, s.warnings.map((w) => h("li", { text: w }))));
  return wrap;
}

function simParams(s, fx, amount, fee) {
  return { amount, entry: s.entry, stop: s.stop, t1: s.t1, t2: s.t2, fx, fee };
}

/* parte dinamica: dipende da importo e commissioni della regione */
function renderSimOut(r, s, payload, region, amount) {
  const fx = payload.fx_to_eur ? payload.fx_to_eur[r.currency] : null;
  const fee = state.settings.fees[region];
  const thr = state.settings.sogliaCosti;
  const box = h("div", { class: "pos" });
  if (!(fx > 0)) {
    box.append(h("div", { class: "alert", text: "Simulazione non disponibile: cambio verso EUR non disponibile." }));
    return box;
  }
  const sim = Money.simulate(simParams(s, fx, amount, fee));
  const min = Money.minConvenientAmount({ entry: s.entry, t2: s.t2, fx, fee, thresholdPct: thr });
  const unset = Money.feeIsUnset(fee);
  const dl = h("dl", {});
  const row = (t, v) => { dl.append(h("dt", { text: t }), h("dd", { text: v })); };
  row("Azioni", nf0.format(sim.shares));
  row("Controvalore effettivo", fmtEur(sim.value));
  row("Perdita allo stop", sim.zero ? "n/d" : fmtEur(sim.lossStop));
  row("Commissioni (andata+ritorno)", sim.zero ? "n/d" : fmtEur(sim.commT2));
  row("Guadagno netto a T1", sim.zero ? "n/d" : fmtEur(sim.netT1));
  row("Guadagno netto a T2", sim.zero ? "n/d" : fmtEur(sim.netT2));
  row("R:R netto (T2)", sim.rrNet === null ? "n/d" : fmt(sim.rrNet));
  box.append(dl);
  if (sim.zero) box.append(h("div", { class: "alert", text: `L'importo non basta per comprare 1 azione (prezzo 1 azione = ${fmtEur(sim.sharePriceEur)}).` }));
  if (unset) box.append(h("div", { class: "info", text: "Commissioni non impostate per questa regione: i guadagni netti sono al lordo. Imposta le commissioni del tuo broker nelle Impostazioni." }));

  const minLine = h("div", { class: "minline" }, h("b", { text: "Importo minimo di convenienza " }), help("importo-minimo", "importo minimo di convenienza"), ": ");
  if (unset) minLine.append("n/d (imposta le commissioni)");
  else if (min.na) minLine.append("n/d");
  else if (min.never) minLine.append("mai conveniente con queste commissioni: la parte in percentuale supera da sola la soglia del " + fmtPct(thr) + ".");
  else minLine.append(`${fmtEurShort(min.amount)} (${min.shares} ${min.shares === 1 ? "azione" : "azioni"}), cioè commissioni ≤ ${fmtPct(thr)} del guadagno lordo a T2.`);
  box.append(minLine);

  const tbl = h("table", { class: "scen" },
    h("tr", {}, ["Importo", "Azioni", "Perdita stop", "Netto T2", "R:R netto"].map((t) => h("th", { text: t }))));
  for (const a of SCENARIOS) {
    const x = Money.simulate(simParams(s, fx, a, fee));
    tbl.append(h("tr", { class: x.zero ? "zero" : "" },
      h("td", { text: nf0.format(a) + " €" }),
      h("td", { text: nf0.format(x.shares) }),
      h("td", { text: x.zero ? "n/d" : fmtEur(x.lossStop) }),
      h("td", { text: x.zero ? "n/d" : fmtEur(x.netT2) }),
      h("td", { text: x.rrNet === null ? "n/d" : fmt(x.rrNet) })));
  }
  box.append(h("details", { class: "scen-box" },
    h("summary", {}, "Scenari d'importo ", help("scenari", "scenari d'importo")), tbl));
  return box;
}

/* pilastro "costi" (calcolato qui: dipende da importo e commissioni) */
function costsPillar(r, setups, payload, region, amount) {
  const s = bestSetup(setups);
  const fx = payload.fx_to_eur ? payload.fx_to_eur[r.currency] : null;
  const fee = state.settings.fees[region];
  const thr = state.settings.sogliaCosti;
  const unset = Money.feeIsUnset(fee);
  let sim = null, min = null;
  if (fx > 0) {
    sim = Money.simulate(simParams(s, fx, amount, fee));
    min = Money.minConvenientAmount({ entry: s.entry, t2: s.t2, fx, fee, thresholdPct: thr });
  }
  const c = Money.costsPillar({ sim, min, amount, feeUnset: unset, thresholdPct: thr, fmtEur: fmtEurShort, fmtPct, sharePriceEur: sim && sim.sharePriceEur });
  return { id: "costi", titolo: "Costi", stato: c.stato, valore_sintetico: c.valore, spiegazione: c.frase };
}

function renderPillar(p) {
  return h("li", { class: "pil st-" + p.stato },
    h("details", {},
      h("summary", {},
        h("span", { class: "badge st-" + p.stato, text: STATE_LABEL[p.stato] || p.stato }),
        h("span", { class: "pt" }, p.titolo + " ", help(PILLAR_HELP[p.id] || "pilastri", "pilastro " + p.titolo.toLowerCase())),
        h("span", { class: "pv", text: p.valore_sintetico || "" })),
      h("p", { class: "pexp", text: p.spiegazione || "" })));
}

function renderCard(item) {
  const { r, setups, payload, region } = item;
  const prof = r.profile;
  const dir = setups[0].direction;
  const key = region + ":" + r.ticker;
  const card = h("article", { class: "card " + dir });
  const conf = prof && prof.conformita_corso;
  card.append(h("div", { class: "card-head" },
    h("div", {}, h("h2", { text: r.name }), h("div", { class: "tk", text: `${r.ticker} · ${r.index} · ${r.exchange || r.tradingview}` })),
    h("div", { class: "cls-box" },
      h("span", { class: "cls cls-" + (prof ? prof.classe : "nd"), text: prof ? CLASS_LABEL[prof.classe] || prof.classe : "n/d" }), " ",
      help("classe", "classe"),
      conf ? h("div", { class: "tk" }, `${conf.soddisfatti}/${conf.totale} filtri del corso` + (conf.nd ? ` (${conf.nd} n/d)` : "")) : null)));
  card.append(h("div", { class: "chips" },
    h("span", { class: "chip dir-" + dir, text: dir === "long" ? "LONG" : "SHORT" }),
    h("span", { class: "chip", text: "prezzo " + fmt(r.price) + " " + r.currency }),
    h("span", { class: "chip" }, "RVOL oggi " + fmt(r.rvol) + " ", help("g-rvol", "RVOL")),
    r.cult ? h("span", { class: "chip", text: "titolo cult" }) : null));
  if (prof) card.append(h("p", { class: "motivo", text: prof.classe_motivo }));
  if (r.warnings && r.warnings.length)
    card.append(h("ul", { class: "warns" }, r.warnings.map((w) => h("li", { text: w }))));

  /* pilastri (4 da Python + costi calcolato qui) */
  const pillList = h("ul", { class: "pillars" });
  if (prof) {
    for (const p of prof.pilastri) pillList.append(renderPillar(p));
    card.append(h("h3", { class: "blk" }, "Pilastri ", help("pilastri", "pilastri")), pillList);
    const pf = prof.punti_forza || [], pd = prof.punti_deboli || [];
    card.append(h("div", { class: "pp" },
      h("details", { class: "pp-col bad", open: true },
        h("summary", {}, "Punti deboli (" + pd.length + ")"),
        pd.length ? h("ul", {}, pd.map((t) => h("li", { text: t }))) : h("p", { class: "none", text: "Nessun punto debole rilevato." })),
      h("details", { class: "pp-col good" },
        h("summary", {}, "Punti di forza (" + pf.length + ") ", help("punti-forza", "punti di forza e deboli")),
        pf.length ? h("ul", {}, pf.map((t) => h("li", { text: t }))) : h("p", { class: "none", text: "Nessuno in particolare." }))));
  }

  /* simulatore */
  let amount = state.amounts.has(key) ? state.amounts.get(key) : state.settings.importoTipico;
  const input = h("input", { id: "amt-" + key.replace(/[^A-Za-z0-9]/g, "_"), type: "number", min: "0", step: "any", inputmode: "decimal", value: String(amount) });
  card.append(h("div", { class: "amountbox" },
    h("label", {}, h("span", {}, "Importo da investire (€) ", help("simulatore", "simulatore d'importo")), input)));
  const setupBoxes = setups.map((s) => ({ s, stat: renderSetupStatic(r, s, payload), out: null }));
  const costLi = h("li", { class: "pil" });
  function refresh() {
    for (const b of setupBoxes) {
      const out = renderSimOut(r, b.s, payload, region, amount);
      if (b.out) b.out.replaceWith(out); else b.stat.append(out);
      b.out = out;
    }
    const cp = renderPillar(costsPillar(r, setups, payload, region, amount));
    costLi.className = cp.className;
    costLi.replaceChildren(...cp.childNodes);
  }
  if (prof) pillList.append(costLi);
  for (const b of setupBoxes) card.append(b.stat);
  input.addEventListener("input", () => {
    const v = parseFloat(String(input.value).replace(",", "."));
    if (isFinite(v) && v >= 0) { amount = v; state.amounts.set(key, v); refresh(); }
  });
  refresh();
  card.append(watchlistBar(item, () => amount));
  const news = importedNews(r);
  if (news.length) card.append(renderNews(news));
  card.append(renderDetails(r, news));
  return card;
}

/* ---------- watchlist e notizie importate (dati privati, solo da questo browser) ---------- */
function watchlistBar(item, getAmount) {
  const { r, setups, payload, region } = item;
  const scanDate = r.bar_date || payload.session_date;
  const box = h("div", { class: "wl-add" });
  const link = () => h("a", { href: "watchlist.html", text: "Apri la watchlist" });
  function draw(message) {
    const found = !IS_DEMO && Lean.findFromScan(diario.items("watchlist"), r.ticker, region, scanDate);
    if (found) {
      box.replaceChildren(h("span", { text: message || "✓ Già in watchlist" }), link());
      return;
    }
    const btn = h("button", { type: "button", class: "btn", text: "Aggiungi alla watchlist" });
    btn.addEventListener("click", () => {
      if (IS_DEMO) { box.replaceChildren(h("span", { text: "In modalità demo non si salva nulla." })); return; }
      if (Lean.findFromScan(diario.items("watchlist"), r.ticker, region, scanDate)) { draw(); return; }
      const now = new Date().toISOString();
      const entry = Lean.fromScan(r, region, payload, scanDate, Store.newId("w"), now, r.setups.indexOf(bestSetup(setups)));
      entry.plan.importo_eur = getAmount();
      if (!diario.save("watchlist", entry)) { box.replaceChildren(h("span", { class: "dirty", text: diario.syncState().testo })); return; }
      draw(diario.connected() ? "✓ Aggiunta alla watchlist"
        : "✓ Salvata solo su questo dispositivo: collega il diario privato per conservarla.");
    });
    box.replaceChildren(btn);
  }
  draw();
  state.bars.push(() => { if (box.querySelector("button")) draw(); });   // dopo la sincronizzazione
  return box;
}

function importedNews(r) {
  if (!diario.newsEnabled()) return [];
  return Csv.matchNews(diario.items("notizie"), { ticker: r.ticker, name: r.name, date: r.catalyst && r.catalyst.date });
}

function renderNews(news) {
  return h("details", { class: "newsbox" },
    h("summary", { text: `Notizie importate (${news.length})` }),
    h("ul", {}, news.map((n) => {
      const link = Csv.safeLink(n.link);
      return h("li", {}, h("b", { text: n.data.slice(8) + "/" + n.data.slice(5, 7) + " " }),
        link ? linkEl(link, n.titolo) : n.titolo, n.fonte ? h("span", { class: "tk", text: " · " + n.fonte }) : null);
    })));
}

function renderChecklist(r, news) {
  const ul = h("ul", { class: "checklist" });
  for (const k of Object.keys(FILTER_LABEL)) {
    const f = (r.filters || {})[k];
    if (!f) continue;
    const [sym, cls] = f.ok === true ? ["✓", "ok"] : f.ok === false ? ["✗", "ko"] : ["n/d", "nd"];
    const val = f.value === null || f.value === undefined ? "" : " · " + (typeof f.value === "number" ? fmt(f.value) : f.value);
    ul.append(h("li", {},
      h("span", { class: "mark " + cls, text: sym }),
      h("span", {}, FILTER_LABEL[k] + val + " ", help(FILTER_HELP[k], FILTER_LABEL[k].replace(/^\d+\.\s*/, "filtro ")),
        h("span", { class: "note", text: [f.note, k === "notizia" && news && news.length ? "verificata con notizia importata" : ""].filter(Boolean).join(" · ") }))));
  }
  return ul;
}

function linkEl(url, text) {
  return h("a", { href: url, target: "_blank", rel: "noopener noreferrer", text });
}

function renderDetails(r, news) {
  const c = r.catalyst || {};
  const lv = r.levels || {};
  const kv = (pairs) => h("div", { class: "kv" }, pairs.flatMap(([a, b]) => [h("span", {}, a), h("span", { text: b })]));
  const lab = (t, anchor, what) => h("span", {}, t + " ", help(anchor, what));
  const tv = "https://www.tradingview.com/chart/?symbol=" + encodeURIComponent(r.tradingview).replace("%3A", ":");
  const inv = "https://www.investing.com/search/?q=" + encodeURIComponent(r.ticker);
  return h("details", { class: "more" },
    h("summary", { text: "Dettagli e checklist degli 8 filtri" }),
    renderChecklist(r, news),
    kv([[lab("Catalizzatore", "g-catalizzatore", "catalizzatore"), `${c.date} (${c.days_ago} sess. fa) · ${c.direction}`],
        [lab("Gap / variazione", "g-gap", "gap"), `${fmt(c.gap_pct)}% / ${fmt(c.change_pct)}%`],
        [lab("RVOL catalizzatore", "g-rvol", "RVOL"), fmt(c.rvol)],
        [lab("ATR", "g-atr", "ATR"), `${fmt(r.atr)} ${r.currency} (${fmt(r.atr_usd)} USD)`],
        ["Volume medio 20", r.avg_volume === null ? "n/d" : nf0.format(r.avg_volume)],
        ["Settore", r.sector || "n/d"],
        [lab("EMA13 / EMA20", "g-ema", "EMA"), `${fmt(lv.ema13)} / ${fmt(lv.ema20)}`],
        [lab("SMA100 / SMA200", "g-sma", "SMA"), `${fmt(lv.sma100)} / ${fmt(lv.sma200)}`],
        [lab("Max / min 52 sett.", "g-max52", "massimo 52 settimane"), `${fmt(lv.high52)} / ${fmt(lv.low52)}`]]),
    h("div", { class: "links" }, linkEl(tv, "TradingView"), linkEl(inv, "Investing (notizie)")));
}

/* ---------- elenco, filtri, ordinamento ---------- */
function strongCount(r) {
  return r.profile ? r.profile.pilastri.filter((p) => p.stato === "forte").length : 0;
}

function currentItems() {
  const fRegion = document.getElementById("f-region").value;
  const fSetup = document.getElementById("f-setup").value;
  const fDir = document.getElementById("f-dir").value;
  const fClass = document.getElementById("f-class").value;
  const s = state.settings;
  const items = [];
  for (const [k] of REGIONS) {
    if (fRegion && fRegion !== k) continue;
    const p = state.payloads[k];
    if (!p) continue;
    for (const r of p.results || []) {
      if (fClass && !(r.profile && r.profile.classe === fClass)) continue;
      const setups = (r.setups || []).filter((x) =>
        (!fSetup || x.type === fSetup) && (!fDir || x.direction === fDir) && (s.showShort || x.direction !== "short"));
      if (!setups.length) continue;
      items.push({ r, setups, payload: p, region: k });
    }
  }
  const sort = document.getElementById("f-sort").value;
  const best = (it) => Math.max(...it.setups.map((x) => (x.rr_realistico === null ? -1 : x.rr_realistico)));
  const cls = (it) => Money.classRank(it.r.profile && it.r.profile.classe);
  items.sort((a, b) => {
    if (sort === "rr") return best(b) - best(a) || cls(a) - cls(b);
    if (sort === "rvol") return ((b.r.catalyst.rvol ?? -1) - (a.r.catalyst.rvol ?? -1)) || cls(a) - cls(b);
    return cls(a) - cls(b) || strongCount(b.r) - strongCount(a.r) || best(b) - best(a);
  });
  return items;
}

function renderList() {
  const items = currentItems();
  const list = document.getElementById("list");
  state.bars = [];
  list.replaceChildren(...items.map(renderCard));
  document.getElementById("count").textContent = items.length + (items.length === 1 ? " candidato" : " candidati");
  const note = document.getElementById("feenote");
  const unset = REGIONS.filter(([k]) => items.some((i) => i.region === k) && Money.feeIsUnset(state.settings.fees[k])).map((r) => r[1]);
  note.hidden = !unset.length;
  note.textContent = unset.length
    ? "Commissioni non impostate per: " + unset.join(", ") + ". I guadagni netti sono al lordo: imposta le commissioni del tuo broker nelle Impostazioni."
    : "";
  const empty = document.getElementById("empty");
  if (!items.length) {
    empty.hidden = false;
    empty.textContent = Object.keys(state.payloads).length
      ? "Nessun candidato con questi filtri. Prova a cambiare classe, direzione o attiva «Mostra short» nelle impostazioni."
      : "Nessun dato disponibile: la prima scansione non è ancora stata eseguita.";
  } else empty.hidden = true;
}

function renderAll() { renderScans(); renderList(); renderFeeWarnings(); }

/* ---------- impostazioni e filtri ---------- */
const FEE_FIELDS = [["fixed", "Fissa (€)"], ["pct", "Perc. (%)"], ["min", "Minimo (€)"]];

function renderFeeWarnings() {
  for (const [k] of REGIONS) {
    const el = document.getElementById("feewarn-" + k);
    if (el) el.hidden = !Money.feeIsUnset(state.settings.fees[k]);
  }
}

function bindSettings() {
  const s = state.settings;
  const $ = (id) => document.getElementById(id);
  const readNum = (el, apply) => el.addEventListener("input", () => {
    const v = parseFloat(el.value.replace(",", "."));
    if (isFinite(v) && v >= 0) apply(v);
  });
  $("s-importo").value = s.importoTipico;
  $("s-soglia").value = s.sogliaCosti;
  $("s-short").checked = s.showShort;
  readNum($("s-importo"), (v) => { state.settings.importoTipico = v; changedSettings(); state.amounts.clear(); renderList(); });
  readNum($("s-soglia"), (v) => { state.settings.sogliaCosti = v; changedSettings(); renderList(); });
  $("s-short").addEventListener("change", () => { state.settings.showShort = $("s-short").checked; saveSettings(); renderList(); });

  const groups = $("fee-groups");
  for (const [k, label] of REGIONS) {
    const g = h("fieldset", { class: "fee-group" }, h("legend", { text: label }));
    const grid = h("div", { class: "fee-grid" });
    for (const [field, text] of FEE_FIELDS) {
      const inp = h("input", { id: `fee-${k}-${field}`, type: "number", min: "0", step: "any", inputmode: "decimal", value: String(s.fees[k][field]) });
      readNum(inp, (v) => { state.settings.fees[k][field] = v; changedSettings(); renderList(); renderFeeWarnings(); });
      grid.append(h("label", {}, text, inp));
    }
    g.append(grid, h("p", { class: "info", id: "feewarn-" + k, hidden: true, text: "Imposta le commissioni del tuo broker per questa regione: finché sono a zero i guadagni netti sono al lordo." }));
    groups.append(g);
  }
  for (const id of ["f-region", "f-setup", "f-dir", "f-class", "f-sort"]) $(id).addEventListener("change", renderList);
  $("f-archive").addEventListener("change", async () => {
    state.archive = $("f-archive").value;
    state.amounts.clear();
    const banner = $("archive-banner");
    banner.hidden = !state.archive;
    banner.textContent = state.archive
      ? `Archivio: scansione della seduta del ${state.archive.split("-").reverse().join("/")}. Gli ordini di allora non sono più validi.` : "";
    await loadData();
    renderAll();
  });
}

(async function init() {
  document.getElementById("demo-banner").hidden = !IS_DEMO;
  bindSettings();
  if (location.hash === "#impostazioni") document.getElementById("settings").open = true;
  await Promise.all([loadArchiveIndex(), loadData()]);
  renderAll();
  window.addEventListener("online", () => diario.sync());
  diario.on((kind) => {
    if (kind !== "data") return;
    if (reloadSettings()) renderAll();
    else for (const f of state.bars) f();
  });
  diario.sync();             // se collegato: allinea la watchlist e invia le modifiche in coda
  window.__screener = { state }; // utile per verifiche manuali
})();
