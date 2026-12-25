"use strict";
/* Pagina Simulatore. I dati entrano nel DOM solo via textContent. Statistiche in simstats.js, soldi in money.js. */

const REGIONS = [["asia", "Asia"], ["europe", "Europa"], ["us", "USA"]];
const REGION_LABEL = Object.fromEntries(REGIONS);
const SETUP_LABEL = { retest_13ema: "Retest 13EMA", rottura_massimo: "Rottura massimo" };
const CLASS_LABEL = { setup_completo: "Setup completo", setup_con_riserve: "Setup con riserve", solo_osservazione: "Solo osservazione" };
const PILLAR_LABEL = { catalizzatore: "Catalizzatore", struttura: "Struttura", rischio_rendimento: "Rischio/rendimento", titolo: "Titolo" };
const STATE_LABEL = { forte: "Forte", discreto: "Discreto", debole: "Debole", nd: "n/d" };
const EXIT_LABEL = { stop: "Stop", pareggio: "Pareggio dopo T1", t2: "Target T2", tempo: "Tempo scaduto" };
const STATUS_LABEL = { in_attesa: "In attesa", non_eseguito: "Non eseguito", aperto: "Aperto", chiuso: "Chiuso", dati_mancanti: "Non verificabile (dati mancanti)" };
const EVENT_LABEL = { ingresso: "Ingresso", t1: "T1 (venduta metà)", t2: "Target T2", stop: "Stop", pareggio: "Stop a pareggio", tempo: "Uscita a tempo scaduto" };
const RESOLUTION_LABEL = { giornaliera: "nessun dubbio sull'ordine dei prezzi", intraday_5m: "ordine ricostruito con barre a 5 minuti",
  intraday_1h: "ordine ricostruito con barre a 1 ora", prudente: "ordine non ricostruibile: registrato il caso peggiore" };
const LS_KEY = "screener.settings.v2";      // stesse impostazioni della pagina principale (sola lettura)
const LIST_MAX = 200;

const G = { useGrouping: "always" };
const nf = new Intl.NumberFormat("it-IT", { minimumFractionDigits: 2, maximumFractionDigits: 2, ...G });
const nf0 = new Intl.NumberFormat("it-IT", { maximumFractionDigits: 0, ...G });
const nf1 = new Intl.NumberFormat("it-IT", { minimumFractionDigits: 1, maximumFractionDigits: 1, ...G });
const isNum = (x) => typeof x === "number" && isFinite(x);
const fmt = (x) => (isNum(x) ? nf.format(x).replace("-", "−") : "n/d");
const signed = (x, f = nf) => (isNum(x) ? (f.format(Math.abs(x)) === f.format(0) ? "" : x > 0 ? "+" : "−") + f.format(Math.abs(x)) : "n/d");
const fmtR = (x, f = nf) => (isNum(x) ? signed(x, f) + " R" : "n/d");
const fmtPct = (x) => (isNum(x) ? nf0.format(x * 100) + "%" : "n/d");
const fmtEur = (x) => (isNum(x) ? signed(x) + " €" : "n/d");
const fmtDate = (iso) => (iso ? iso.slice(8, 10) + "/" + iso.slice(5, 7) + "/" + iso.slice(0, 4) : "n/d");
const fmtMonth = (m) => m.slice(5, 7) + "/" + m.slice(0, 4);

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
function svg(tag, attrs, text) {
  const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, String(v));
  if (text !== undefined) e.textContent = text;
  return e;
}
const $ = (id) => document.getElementById(id);

function loadSettings() {
  let s = {};
  try { s = JSON.parse(localStorage.getItem(LS_KEY) || "{}") || {}; } catch (_) { s = {}; }
  const num = (v, d) => (isNum(v) && v >= 0 ? v : d);
  const fees = {};
  for (const [k] of REGIONS) fees[k] = Money.normFee(s.fees && s.fees[k]);
  return { importoTipico: num(s.importoTipico, 1000), showShort: s.showShort === true, fees };
}

const state = {
  tab: location.hash === "#diario" ? "diario" : "backtest",
  settings: loadSettings(),
  amount: 0,
  data: { backtest: [], diario: [] },
  info: { backtest: {}, journal: null },
  loaded: false,
  chartData: [],
};

/* ---------- caricamento ---------- */
async function fetchJson(url) {
  const r = await fetch(url, { cache: "no-cache" });
  if (!r.ok) throw new Error(url + " " + r.status);
  return r.json();
}
async function loadData() {
  await Promise.all([
    ...REGIONS.map(async ([k]) => {
      try {
        const p = await fetchJson("data/backtest/" + k + ".json");
        state.info.backtest[k] = p;
        state.data.backtest = state.data.backtest.concat(SimStats.decodeBacktest(p));
      } catch (_) { /* regione non ancora simulata */ }
    }),
    (async () => {
      try {
        state.info.journal = await fetchJson("data/journal.json");
        state.data.diario = SimStats.decodeJournal(state.info.journal);
      } catch (_) { state.info.journal = null; }
    })(),
  ]);
  state.loaded = true;
}

/* ---------- filtri ---------- */
function filters() {
  return { region: $("f-region").value, setup: $("f-setup").value, direction: $("f-dir").value,
    classe: $("f-class").value, period: $("f-period").value };
}
function fillPeriods() {
  const sel = $("f-period"), cur = sel.value;
  const years = [...new Set(state.data[state.tab].map((t) => t.date.slice(0, 4)))].sort().reverse();
  sel.replaceChildren(h("option", { value: "", text: "Tutto" }),
    ...[12, 6, 3].map((m) => h("option", { value: "mesi:" + m, text: "Ultimi " + m + " mesi" })),
    ...years.map((y) => h("option", { value: "anno:" + y, text: "Anno " + y })));
  sel.value = [...sel.options].some((o) => o.value === cur) ? cur : "";
}

function renderFeeLine() {
  const parts = REGIONS.map(([k, label]) => {
    const f = state.settings.fees[k];
    if (Money.feeIsUnset(f)) return label + ": non impostate";
    const bits = [];
    if (f.fixed) bits.push(nf.format(f.fixed) + " € fissi");
    if (f.pct) bits.push(nf.format(f.pct) + "%");
    if (f.min) bits.push("minimo " + nf.format(f.min) + " €");
    return label + ": " + bits.join(" + ");
  });
  $("feeline").replaceChildren("Commissioni per ordine — " + parts.join(" · ") + ". ",
    h("a", { href: "index.html#impostazioni", text: "Modifica nelle Impostazioni" }));
}

/* ---------- intestazione dei dati ---------- */
function renderMeta() {
  if (state.tab === "backtest") {
    const parts = REGIONS.filter(([k]) => state.info.backtest[k]).map(([k, label]) => {
      const p = state.info.backtest[k];
      return `${label}: ${fmtDate(p.period.from)}–${fmtDate(p.period.to)}, ${nf0.format(p.counts.usable)} titoli`;
    });
    const missing = REGIONS.filter(([k]) => !state.info.backtest[k]).map((r) => r[1]);
    $("meta").textContent = (parts.length ? "Periodo simulato — " + parts.join(" · ") : "") +
      (missing.length && parts.length ? " · non disponibile: " + missing.join(", ") : "");
  } else {
    const j = state.info.journal;
    $("meta").textContent = j ? `Diario iniziato il ${fmtDate(j.start)} · ultimo aggiornamento: ` +
      (REGIONS.filter(([k]) => j.updated && j.updated[k]).map(([k, l]) => `${l} ${fmtDate(j.updated[k].slice(0, 10))}`).join(", ") || "n/d") : "";
  }
}

/* ---------- sintesi ---------- */
function tile(label, value, sub) {
  return h("div", { class: "tile" }, h("dt", { text: label }), h("dd", {}, h("b", { text: value }), sub ? h("span", { text: sub }) : null));
}

function renderSummary(trades, s) {
  const eur = SimStats.euroSummary(trades, state.amount, state.settings.fees, Money.tradeResult);
  const regions = [...new Set(trades.map((t) => t.region))];
  const unset = regions.filter((k) => Money.feeIsUnset(state.settings.fees[k])).map((k) => REGION_LABEL[k]);
  const sum = $("summary");
  if (!s.chiusi) {
    sum.textContent = `${nf0.format(s.segnali)} segnali, nessun trade ancora chiuso: ` +
      `${s.in_attesa} in attesa, ${s.aperti} aperti, ${s.non_eseguiti} non eseguiti. I risultati compariranno quando i primi trade si chiudono.`;
  } else {
    let text = `Su ${nf0.format(s.chiusi)} trade eseguiti e chiusi, il ${fmtPct(s.perc_vincenti)} è andato in guadagno; ` +
      `in media ogni trade ha reso ${fmtR(s.r_medio)} (cioè ${signed(s.r_medio)} volte il rischio). `;
    if (eur.n) {
      text += `Con ${nf0.format(state.amount)} € per trade` + (unset.length === regions.length ? " (commissioni non impostate, risultato al lordo)" : " e le tue commissioni") +
        `: ${fmtEur(eur.mean)} in media per trade.`;
      if (unset.length && unset.length < regions.length) text += ` Per ${unset.join(", ")} le commissioni non sono impostate (al lordo).`;
    } else text += `Con ${nf0.format(state.amount)} € non si compra nemmeno un'azione di questi titoli.`;
    if (eur.n && eur.tooExpensive) text += ` Esclusi ${nf0.format(eur.tooExpensive)} trade in cui l'importo non bastava per un'azione.`;
    sum.textContent = text;
  }
  const ci = s.ci95;
  const v = $("verdict");
  v.textContent = !s.chiusi || !ci ? "" :
    ci[0] > 0 ? "In questo campione la strategia ha reso in modo positivo: anche il limite basso dell'intervallo è sopra zero. Restano i limiti elencati in fondo." :
    ci[1] < 0 ? "In questo campione la strategia ha perso: anche il limite alto dell'intervallo è sotto zero. Con queste regole non ci sono basi per usare soldi veri." :
    "Il risultato medio non si distingue da zero: non c'è prova che la strategia guadagni (né che perda).";
  v.className = "verdict" + (ci && s.chiusi ? (ci[0] > 0 ? " pos-v" : ci[1] < 0 ? " neg-v" : "") : "");
  const warn = $("smallwarn");
  warn.hidden = !s.campione_piccolo;
  warn.textContent = `Campione troppo piccolo per conclusioni: ${s.chiusi} trade chiusi (ne servono almeno ${SimStats.SMALL_SAMPLE}).`;
  $("tiles").replaceChildren(
    tile("R medio (aspettativa)", fmtR(s.r_medio), ci ? `95%: ${signed(ci[0])} … ${signed(ci[1])}` : "intervallo n/d"),
    tile("Trade in guadagno", fmtPct(s.perc_vincenti), `R mediano ${fmtR(s.r_mediano)}`),
    tile("Segnali", nf0.format(s.segnali), `eseguiti ${fmtPct(s.tasso_esecuzione)}`),
    tile("Profit factor", fmt(s.profit_factor), "guadagni / perdite"),
    tile("R totale", s.chiusi ? fmtR(s.r_totale, nf1) : "n/d", eur.n ? fmtEur(eur.total) + " in totale" : null),
    tile("Max drawdown", isNum(s.max_drawdown) && s.chiusi ? nf1.format(s.max_drawdown) + " R" : "n/d", "discesa peggiore"),
    tile("Perdite di fila", s.chiusi ? nf0.format(s.serie_perdite) : "n/d", "serie peggiore"),
    tile("Durata media", s.chiusi ? nf1.format(s.sedute_medie) + " sedute" : "n/d", null));
  $("outcomes").textContent = s.chiusi ? "Esiti dei trade chiusi: " + SimStats.EXITS
    .map((k) => `${k === "stop" || k === "tempo" ? EXIT_LABEL[k].toLowerCase() : EXIT_LABEL[k]} ${fmtPct(s.esiti[k] / s.chiusi)}`).join(" · ") +
    ` · aperti ${s.aperti}, in attesa ${s.in_attesa}, non eseguiti ${nf0.format(s.non_eseguiti)}.` : "";
}

/* ---------- stop o target: chi e' arrivato prima? ---------- */
function renderWhoFirst(trades) {
  const a = SimStats.ambiguity(trades);
  $("who-first").hidden = !a;
  if (!a) return;
  const share = (x, y) => {
    if (!y) return "n/d";
    const p = (x / y) * 100;
    return (p > 0 && p < 10 ? nf1.format(p) : nf0.format(p)) + "%";
  };
  const r3 = new Intl.NumberFormat("it-IT", { minimumFractionDigits: 3, maximumFractionDigits: 3 });
  const R = (x) => fmtR(x, r3);
  let text = a.ambigue
    ? `Su ${nf0.format(a.eseguiti)} trade eseguiti, ${nf0.format(a.ambigue)} (${share(a.ambigue, a.eseguiti)}) hanno almeno una seduta dubbia. ` +
      `Di questi, ${nf0.format(a.risolte)} (${share(a.risolte, a.ambigue)}) sono stati chiariti con le barre intraday e ${nf0.format(a.non_risolte)} no.`
    : `Su ${nf0.format(a.eseguiti)} trade eseguiti nessuno ha sedute dubbie: l'ordine di stop e target è sempre certo.`;
  if (a.chiusi && a.ambigue) {
    text += ` R medio dei trade chiusi: ${R(a.r_medio)}; il risultato vero sta fra ${R(a.r_medio)} (tutti i dubbi andati male) e ${R(a.r_medio_ottimista)} (tutti andati bene). ` +
      `Con la vecchia regola sulle sole barre giornaliere era ${R(a.r_medio_giornaliero)}.`;
  }
  $("first-text").textContent = text;
  $("first-tiles").hidden = !a.ambigue;
  $("first-tiles").replaceChildren(
    tile("Trade con sedute dubbie", share(a.ambigue, a.eseguiti), nf0.format(a.ambigue) + " trade"),
    tile("Dubbi chiariti", a.ambigue ? share(a.risolte, a.ambigue) : "n/d", nf0.format(a.risolte) + " con barre intraday"),
    tile("Forbice: caso peggiore", R(a.r_medio), "R medio registrato"),
    tile("Forbice: caso migliore", R(a.r_medio_ottimista), "R medio"),
    tile("Solo i non chiariti", a.non_risolte_chiuse ? `${signed(a.r_non_risolte_prudente)} … ${signed(a.r_non_risolte_ottimista)} R` : "nessuno",
      a.non_risolte_chiuse ? nf0.format(a.non_risolte_chiuse) + " trade: peggiore … migliore" : null),
    tile("Vecchia regola", R(a.r_medio_giornaliero), "solo barre giornaliere"));
  const why = [];
  if (a.motivi.vecchia) why.push(`${nf0.format(a.motivi.vecchia)} perché la seduta è troppo vecchia per avere barre intraday`);
  if (a.motivi.barra) why.push(`${nf0.format(a.motivi.barra)} perché stop e target stanno nella stessa barra intraday`);
  if (a.motivi.dati) why.push(`${nf0.format(a.motivi.dati)} perché le barre intraday mancano o non tornano con quella giornaliera`);
  $("first-note").textContent = why.length ? "Non chiariti: " + why.join("; ") + "." : "";
}

/* ---------- grafico: R cumulato e drawdown (due riquadri, stesso asse del tempo) ---------- */
function niceTicks(lo, hi, n) {
  if (hi - lo < 1e-9) hi = lo + 1;
  const raw = (hi - lo) / n, mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 5, 10].map((m) => m * mag).find((x) => x >= raw);
  const out = [];
  for (let v = Math.floor(lo / step) * step; v <= hi + step * 0.999; v += step) out.push(Math.round(v * 1e6) / 1e6);
  return out;
}

function renderChart(curve) {
  const box = $("chart");
  state.chartData = curve;
  box.replaceChildren();
  renderCurveTable(curve);
  if (!curve.length) { box.append(h("p", { class: "empty", text: "Ancora nessun trade chiuso da disegnare." })); return; }
  const W = Math.max(280, box.clientWidth || 320), H1 = 190, H2 = 70, L = 46, R = 10, T = 18, GAP = 26, B = 22;
  const H = T + H1 + GAP + H2 + B;
  const times = curve.map((p) => Date.parse(p.date + "T00:00:00Z"));
  const t0 = times[0], t1 = times[times.length - 1];
  const x = (t) => (t1 === t0 ? L + (W - L - R) / 2 : L + ((t - t0) / (t1 - t0)) * (W - L - R));
  const yt = niceTicks(Math.min(0, ...curve.map((p) => p.cum)), Math.max(0, ...curve.map((p) => p.cum)), 4);
  const y = (v) => T + H1 - ((v - yt[0]) / (yt[yt.length - 1] - yt[0])) * H1;
  const maxDd = curve.reduce((m, p) => Math.max(m, p.dd), 0);
  const dt = niceTicks(0, maxDd, 2);
  const top2 = T + H1 + GAP;
  const y2 = (v) => top2 + (v / dt[dt.length - 1]) * H2;
  const last = curve[curve.length - 1];
  const label = `Risultato cumulato dal ${fmtDate(curve[0].date)} al ${fmtDate(last.date)}: ${fmtR(last.cum, nf1)}. ` +
    `Discesa massima ${nf1.format(maxDd)} R. Usa le frecce per scorrere i giorni.`;
  const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img", "aria-label": label, tabindex: 0 });
  root.append(svg("title", {}, "Risultati cumulati in R e drawdown"));
  const grid = (yy, text, cls) => {
    root.append(svg("line", { x1: L, x2: W - R, y1: yy, y2: yy, class: cls || "c-grid" }));
    root.append(svg("text", { x: L - 6, y: yy + 3.5, "text-anchor": "end", class: "c-tick" }, text));
  };
  for (const v of yt) grid(y(v), nf0.format(v), v === 0 ? "c-zero" : "c-grid");
  for (const v of dt) grid(y2(v), v ? "−" + nf0.format(v) : "0");
  root.append(svg("text", { x: L, y: 11, class: "c-title" }, "R cumulato"));
  root.append(svg("text", { x: L, y: top2 - 9, class: "c-title" }, "Drawdown (R)"));
  const path = curve.map((p, i) => `${i ? "L" : "M"}${x(times[i]).toFixed(1)},${y(p.cum).toFixed(1)}`).join("");
  root.append(svg("path", { d: path, class: "c-line" }));
  root.append(svg("path", { d: `M${x(t0).toFixed(1)},${top2}` + curve.map((p, i) => `L${x(times[i]).toFixed(1)},${y2(p.dd).toFixed(1)}`).join("") + `L${x(t1).toFixed(1)},${top2}Z`, class: "c-area" }));
  root.append(svg("circle", { cx: x(t1), cy: y(last.cum), r: 4, class: "c-dot" }));
  const fmtTick = (t) => { const d = new Date(t); return String(d.getUTCMonth() + 1).padStart(2, "0") + "/" + String(d.getUTCFullYear()).slice(2); };
  const nx = t1 === t0 ? 1 : W < 500 ? 3 : 6;
  for (let i = 0; i < nx; i++) {
    const t = nx === 1 ? t0 : t0 + ((t1 - t0) * i) / (nx - 1);
    const short = t1 - t0 < 100 * 864e5;
    const txt = short ? fmtDate(new Date(t).toISOString().slice(0, 10)).slice(0, 5) : fmtTick(t);
    root.append(svg("text", { x: x(t), y: H - 6, "text-anchor": nx === 1 ? "middle" : i === 0 ? "start" : i === nx - 1 ? "end" : "middle", class: "c-tick" }, txt));
  }
  const cross = svg("line", { y1: T, y2: top2 + H2, class: "c-cross", visibility: "hidden" });
  const dot = svg("circle", { r: 4, class: "c-dot", visibility: "hidden" });
  root.append(cross, dot);
  const tip = h("div", { class: "c-tip", hidden: true });
  let idx = curve.length - 1;
  const show = (i) => {
    idx = Math.max(0, Math.min(curve.length - 1, i));
    const p = curve[idx], px = x(times[idx]);
    cross.setAttribute("x1", px); cross.setAttribute("x2", px); cross.setAttribute("visibility", "visible");
    dot.setAttribute("cx", px); dot.setAttribute("cy", y(p.cum)); dot.setAttribute("visibility", "visible");
    tip.hidden = false;
    tip.replaceChildren(h("b", { text: fmtDate(p.date) }), h("span", { text: "cumulato " + fmtR(p.cum, nf1) }),
      h("span", { text: `${p.n} trade chiusi: ${fmtR(p.sum)}` }), h("span", { text: "drawdown " + nf1.format(p.dd) + " R" }));
    tip.style.left = Math.max(0, Math.min(W - tip.offsetWidth, px + (px > W / 2 ? -tip.offsetWidth - 8 : 8))) + "px";
  };
  const hide = () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); };
  const pointer = (ev) => {
    const px = (ev.clientX - root.getBoundingClientRect().left) * (W / root.getBoundingClientRect().width);
    let lo = 0, hi = curve.length - 1;
    while (lo < hi) { const m = (lo + hi) >> 1; if (x(times[m]) < px) lo = m + 1; else hi = m; }
    show(lo > 0 && px - x(times[lo - 1]) < x(times[lo]) - px ? lo - 1 : lo);
  };
  root.addEventListener("pointermove", pointer);
  root.addEventListener("pointerdown", pointer);
  root.addEventListener("pointerleave", (ev) => { if (ev.pointerType === "mouse") hide(); });
  root.addEventListener("blur", hide);
  root.addEventListener("keydown", (ev) => {
    const step = { ArrowLeft: -1, ArrowRight: 1, Home: -1e9, End: 1e9 }[ev.key];
    if (step === undefined) { if (ev.key === "Escape") hide(); return; }
    ev.preventDefault();
    show(idx + step);
  });
  box.append(root, tip);
}

function renderCurveTable(curve) {
  const rows = SimStats.monthlyTable(curve).reverse();
  $("curve-table").replaceChildren(h("table", { class: "stat-tbl" },
    h("thead", {}, h("tr", {}, ["Mese di uscita", "Trade", "R del mese", "R cumulato"].map((t) => h("th", { text: t })))),
    h("tbody", {}, rows.map((m) => h("tr", {}, h("td", { text: fmtMonth(m.month) }), h("td", { text: nf0.format(m.n) }),
      h("td", { text: fmtR(m.sum, nf1) }), h("td", { text: fmtR(m.cum, nf1) }))))));
}

/* ---------- la classificazione funziona? ---------- */
const VERDICT = {
  poco_dati: "Non si può ancora dire: servono almeno 30 trade chiusi sia fra i «setup completi» sia fra quelli in «solo osservazione».",
  si: "Sì, in questo campione: i «setup completi» hanno reso nettamente più dei titoli in «solo osservazione».",
  forse: "Forse: l'ordine è quello atteso (completo meglio di osservazione), ma la differenza è piccola rispetto all'incertezza e può essere caso.",
  no: "No, in questo campione: i «setup completi» non hanno reso più delle altre classi. Non usarla come garanzia di qualità.",
};

function statTable(caption, groups, order, labels) {
  const rows = order.filter((k) => groups[k]).map((k) => {
    const s = groups[k];
    return h("tr", { class: s.campione_piccolo ? "small" : null },
      h("th", { scope: "row", text: labels[k] || k }),
      h("td", { text: nf0.format(s.chiusi) }),
      h("td", { text: s.chiusi ? signed(s.r_medio) : "n/d" }),
      h("td", { text: fmtPct(s.perc_vincenti) }),
      h("td", { class: "ci", text: s.ci95 ? `${signed(s.ci95[0])} … ${signed(s.ci95[1])}` : "n/d" }));
  });
  if (!rows.length) return null;
  return h("table", { class: "stat-tbl" },
    h("caption", { text: caption }),
    h("thead", {}, h("tr", {}, ["", "Trade", "R medio", "Vincenti", "Intervallo 95%"].map((t) => h("th", { scope: "col", text: t })))),
    h("tbody", {}, rows));
}

function renderBreakdowns(trades) {
  const closed = SimStats.chronological(trades);
  const box = $("breakdowns");
  if (!closed.length) {
    $("classverdict").textContent = VERDICT.poco_dati;
    box.replaceChildren();
    return;
  }
  const by = (key) => SimStats.groupBy(closed, key);
  const classes = by((t) => t.classe);
  $("classverdict").textContent = VERDICT[SimStats.classVerdict(classes)];
  const tables = [statTable("Per classe", classes, SimStats.CLASSES, CLASS_LABEL)];
  const more = [];
  for (const p of SimStats.PILLARS)
    more.push(statTable("Pilastro " + PILLAR_LABEL[p].toLowerCase(), by((t) => t.pilastri && t.pilastri[p]), ["forte", "discreto", "debole", "nd"], STATE_LABEL));
  more.push(statTable("Per setup", by((t) => t.setup), SimStats.SETUPS, SETUP_LABEL));
  more.push(statTable("Per direzione", by((t) => t.direction), SimStats.DIRS, { long: "Long", short: "Short" }));
  const conf = by((t) => t.conformita);
  more.push(statTable("Per filtri del corso soddisfatti", conf, Object.keys(conf).sort((a, b) => b - a),
    Object.fromEntries(Object.keys(conf).map((k) => [k, k + " su 8"]))));
  more.push(statTable("Per regione", by((t) => t.region), REGIONS.map((r) => r[0]), REGION_LABEL));
  const years = by((t) => t.date.slice(0, 4));
  more.push(statTable("Per anno del segnale", years, Object.keys(years).sort(), {}));
  box.replaceChildren(...tables.filter(Boolean), h("p", { class: "hint", text: "Le righe in grigio hanno meno di 30 trade: non significative." }),
    h("div", { class: "stat-grid" }, more.filter(Boolean)));
}

/* ---------- elenco trade ---------- */
function eventList(t) {
  if (!Array.isArray(t.eventi) || !t.eventi.length) return null;
  return h("ul", { class: "tr-events" }, t.eventi.map((e) => h("li", { class: "tk" },
    h("b", { text: EVENT_LABEL[e.tipo] || e.tipo }),
    ` ${fmt(e.prezzo)} — ${fmtDate(e.data)}` +
    (e.ora ? ` ore ${e.ora} (ora italiana)` : e.tipo === "tempo" ? ", in chiusura" : ", ora non disponibile"))));
}

function tradeRow(t) {
  const res = t.status === "chiuso" ? Money.tradeResult({ amount: state.amount, fee: state.settings.fees[t.region], entry: t.entry,
    fill: t.fill, x1: t.x1, x2: t.x2, fx: t.fx_eur, direction: t.direction }) : null;
  const tv = "https://www.tradingview.com/chart/?symbol=" + encodeURIComponent(t.tradingview || t.ticker).replace("%3A", ":");
  const outcome = t.status === "chiuso" ? EXIT_LABEL[t.reason] || "Chiuso"
    : t.status === "non_eseguito" ? "Non eseguito" + (t.note ? " (" + t.note + ")" : "") : STATUS_LABEL[t.status] || t.status;
  const bits = [`ingresso ${fmt(t.entry)}`, `stop ${fmt(t.stop)}`, `T1 ${fmt(t.t1)}`, `T2 ${fmt(t.t2)}`];
  if (isNum(t.fill)) bits.push(`eseguito ${fmt(t.fill)}`);
  if (t.status === "chiuso") bits.push(`uscita ${fmtDate(t.exit_date)} dopo ${t.sessions} ${t.sessions === 1 ? "seduta" : "sedute"}`);
  const events = eventList(t);
  const doubt = t.ambigua > 0 || (events && t.risoluzione);
  const label = t.risoluzione || (t.ambigua === 1 ? "intraday_1h" : t.ambigua >= 2 ? "prudente" : null);
  return h("li", {},
    h("div", { class: "tr-head" },
      h("span", {}, h("a", { href: tv, target: "_blank", rel: "noopener noreferrer", text: t.ticker }),
        ` · segnale ${fmtDate(t.date)}`),
      h("b", { class: "tr-r" + (t.r > 0 ? " up" : t.r < 0 ? " down" : ""), text: t.status === "chiuso" ? fmtR(t.r) : "—" })),
    h("div", { class: "tk", text: `${SETUP_LABEL[t.setup] || t.setup} · ${t.direction === "long" ? "long" : "short"} · ${CLASS_LABEL[t.classe] || "n/d"}` }),
    h("div", { class: "tk" }, h("b", { text: outcome }),
      res && res.shares ? ` · ${fmtEur(res.net)} (${nf0.format(res.shares)} az.)` : res ? " · importo insufficiente per 1 azione" : ""),
    h("div", { class: "tk", text: bits.join(" · ") }),
    events,
    doubt && label ? h("div", { class: "tk tr-res", text: "Stop o target: " + RESOLUTION_LABEL[label] +
      (label === "prudente" && isNum(t.r_max) && t.r_max !== t.r ? ` (nel caso migliore ${fmtR(t.r_max)})` : "") }) : null);
}

function renderTrades(trades) {
  const sorted = [...trades].sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : a.ticker.localeCompare(b.ticker)));
  const shown = sorted.slice(0, LIST_MAX);
  $("listnote").textContent = trades.length > LIST_MAX
    ? `I ${LIST_MAX} segnali più recenti su ${nf0.format(trades.length)}. Usa i filtri per restringere.`
    : `${nf0.format(trades.length)} segnali.`;
  $("trades").replaceChildren(...shown.map(tradeRow));
}

/* ---------- pagina ---------- */
function render() {
  for (const tab of ["backtest", "diario"]) {
    const b = $("tab-" + tab), on = state.tab === tab;
    b.setAttribute("aria-selected", on ? "true" : "false");
    b.tabIndex = on ? 0 : -1;
  }
  $("view").setAttribute("aria-labelledby", "tab-" + state.tab);
  if (!state.loaded) return;
  renderMeta();
  const all = state.data[state.tab];
  const today = new Date().toISOString().slice(0, 10);
  const trades = SimStats.filterTrades(all, filters(), today);
  const status = $("status"), content = $("content");
  if (!trades.length) {
    content.hidden = true;
    status.hidden = false;
    status.textContent = all.length ? "Nessun segnale con questi filtri. Prova a cambiare direzione, classe o periodo."
      : state.tab === "backtest" ? "Il backtest non è ancora stato eseguito (Actions → backtest → Run workflow)."
      : state.info.journal ? "Il diario è partito ma non contiene ancora segnali: si riempie a ogni scansione."
      : "Il diario non è ancora partito: comincia con la prossima scansione.";
    return;
  }
  status.hidden = true;
  content.hidden = false;
  const s = SimStats.summarize(trades);
  renderSummary(trades, s);
  renderWhoFirst(trades);
  renderChart(SimStats.equityCurve(trades));
  renderBreakdowns(trades);
  renderTrades(trades);
}

function selectTab(tab) {
  state.tab = tab;
  history.replaceState(null, "", tab === "diario" ? "#diario" : location.pathname + location.search);
  fillPeriods();
  render();
}

(async function init() {
  state.amount = state.settings.importoTipico;
  $("f-amount").value = state.amount;
  if (!state.settings.showShort) $("f-dir").value = "long";   // come la pagina principale: short nascosti
  $("limits").open = window.matchMedia("(min-width: 720px)").matches;
  renderFeeLine();
  for (const tab of ["backtest", "diario"]) {
    const b = $("tab-" + tab);
    b.addEventListener("click", () => selectTab(tab));
    b.addEventListener("keydown", (ev) => {
      if (ev.key !== "ArrowLeft" && ev.key !== "ArrowRight") return;
      const other = tab === "backtest" ? "diario" : "backtest";
      selectTab(other);
      $("tab-" + other).focus();
    });
  }
  for (const id of ["f-region", "f-setup", "f-dir", "f-class", "f-period"]) $(id).addEventListener("change", render);
  let timer = null;
  $("f-amount").addEventListener("input", () => {
    const v = parseFloat(String($("f-amount").value).replace(",", "."));
    if (!isFinite(v) || v < 0) return;
    state.amount = v;
    clearTimeout(timer);
    timer = setTimeout(render, 300);
  });
  let width = window.innerWidth;
  window.addEventListener("resize", () => {
    if (window.innerWidth === width) return;
    width = window.innerWidth;
    if (state.loaded && !$("content").hidden) renderChart(state.chartData);
  });
  await loadData();
  fillPeriods();
  render();
  window.__sim = { state };   // utile per verifiche manuali
})();
