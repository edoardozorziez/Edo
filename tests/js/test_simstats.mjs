// node --test tests/js/
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const S = require("../../docs/simstats.js");
const Money = require("../../docs/money.js");

const close = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) <= eps, `${a} != ${b}`);
const T = (r, i = 0, extra = {}) => {
  const d = `2025-01-${String(i + 1).padStart(2, "0")}`;
  return { status: "chiuso", r, date: d, exit_date: d, reason: "stop", sessions: 2, classe: "setup_completo",
    region: "us", setup: "retest_13ema", direction: "long", ...extra };
};

test("summarize: stesse definizioni di screener/stats.py", () => {
  const s = S.summarize([T(1.75, 0, { reason: "t2" }), T(-1, 1), T(0.75, 2, { reason: "pareggio" }), T(-1, 3),
    T(null, 4, { status: "non_eseguito", reason: null }), T(null, 5, { status: "aperto", reason: null }),
    T(null, 6, { status: "in_attesa", reason: null })]);
  assert.deepEqual([s.segnali, s.eseguiti, s.non_eseguiti, s.chiusi, s.aperti, s.in_attesa], [7, 5, 1, 4, 1, 1]);
  close(s.tasso_esecuzione, 5 / 6);
  close(s.perc_vincenti, 0.5);
  close(s.r_medio, 0.125);
  close(s.r_mediano, -0.125);
  close(s.profit_factor, 1.25);
  assert.deepEqual(s.esiti, { stop: 2, pareggio: 1, t2: 1, tempo: 0 });
  assert.equal(s.campione_piccolo, true);
  const e = S.summarize([]);
  assert.deepEqual([e.r_medio, e.profit_factor, e.ci95, e.tasso_esecuzione], [null, null, null, null]);
});

test("drawdown, serie di perdite, ordine cronologico per uscita", () => {
  const r = [1, -1, -1, 2, -1, -1, -1, 0.5];
  close(S.maxDrawdown(r), 3);
  assert.equal(S.losingStreak(r), 3);
  assert.equal(S.summarize([T(2, 2), T(-1, 0), T(-1, 1)]).max_drawdown, 2);
});

test("intervallo di confidenza: deterministico, contiene la media, approssimazione oltre 1000", () => {
  const v = Array.from({ length: 200 }, (_, i) => (i % 3 ? -1 : 1.75));
  const a = S.confidence(v), mean = v.reduce((x, y) => x + y) / v.length;
  assert.deepEqual(a, S.confidence(v));
  assert.ok(a[0] < mean && mean < a[1]);
  assert.equal(S.confidence([1]), null);
  const big = Array.from({ length: 6000 }, (_, i) => (i % 2 ? -1 : 1));
  close(S.confidence(big)[0], -1.96 / Math.sqrt(6000), 1e-5);
});

test("equityCurve e tabella mensile", () => {
  const c = S.equityCurve([T(1, 0), T(-1, 1), T(-1, 1), T(2, 2, { exit_date: "2025-02-03" })]);
  assert.deepEqual(c.map((p) => [p.date, p.cum, p.dd, p.n]), [["2025-01-01", 1, 0, 1], ["2025-01-02", -1, 2, 2], ["2025-02-03", 1, 0, 1]]);
  assert.deepEqual(S.monthlyTable(c).map((m) => [m.month, m.n, m.sum, m.cum]), [["2025-01", 3, -1, -1], ["2025-02", 1, 2, 1]]);
});

test("filterTrades: campi e periodo", () => {
  const all = [T(1, 0), T(1, 0, { date: "2024-03-01", region: "asia", direction: "short" })];
  assert.equal(S.filterTrades(all, {}, "2025-06-01").length, 2);
  assert.equal(S.filterTrades(all, { region: "asia" }, "2025-06-01").length, 1);
  assert.equal(S.filterTrades(all, { direction: "long" }, "2025-06-01").length, 1);
  assert.equal(S.filterTrades(all, { period: "anno:2024" }, "2025-06-01")[0].date, "2024-03-01");
  assert.equal(S.filterTrades(all, { period: "mesi:6" }, "2025-06-01").length, 1);
});

test("decodeBacktest: formato compatto", () => {
  const fields = ["data", "ticker", "setup", "direzione", "classe", "pilastri", "conformita", "stato", "R", "esito",
    "sedute", "ingresso", "stop", "t1", "t2", "eseguito", "uscita1", "uscita2", "eur", "mfe", "mae", "uscita_dopo_giorni"];
  const [t, miss] = S.decodeBacktest({ format: 1, region: "us", fields, tickers: [["AAA", "NYSE:AAA", "USD"]], trades: [
    ["2024-12-30", 0, 1, 1, 2, "fdxn", 6, 3, 0.75, 1, 4, 100, 102, 97, 96, 100, 97, 100, 0.9, 1.6, -0.2, 5],
    ["2024-12-30", 0, 0, 0, 0, "ffff", 8, 1, null, 1, 0, 10, 9, 11, 12, null, null, null, 0.9, null, null, null]] });
  assert.equal(t.setup, "rottura_massimo");
  assert.equal(t.direction, "short");
  assert.equal(t.classe, "solo_osservazione");
  assert.deepEqual(t.pilastri, { catalizzatore: "forte", struttura: "discreto", rischio_rendimento: "debole", titolo: "nd" });
  assert.deepEqual([t.status, t.reason, t.exit_date], ["chiuso", "pareggio", "2025-01-04"]);
  assert.deepEqual([miss.status, miss.reason, miss.note], ["non_eseguito", null, "gap oltre il limite"]);
  assert.deepEqual(S.decodeBacktest(null), []);
});

test("Money.tradeResult: stop, T1+T2 con 3 ordini, short, 1 azione, importo insufficiente", () => {
  const fee = { fixed: 2, pct: 0, min: 0 };
  const stop = Money.tradeResult({ amount: 1000, fee, entry: 100, fill: 100, x1: 98, x2: 98, fx: 1, direction: "long" });
  assert.deepEqual([stop.shares, stop.gross, stop.commissions, stop.net], [10, -20, 4, -24]);
  const t2 = Money.tradeResult({ amount: 1100, fee, entry: 100, fill: 100, x1: 103, x2: 104, fx: 1, direction: "long" });
  assert.deepEqual([t2.shares, t2.gross, t2.commissions], [11, 5 * 3 + 6 * 4, 6]);
  const sh = Money.tradeResult({ amount: 1000, fee: {}, entry: 100, fill: 100, x1: 97, x2: 100, fx: 0.5, direction: "short" });
  assert.deepEqual([sh.shares, sh.net], [20, 15]);
  const one = Money.tradeResult({ amount: 150, fee, entry: 100, fill: 100, x1: 103, x2: 104, fx: 1, direction: "long" });
  assert.deepEqual([one.shares, one.gross, one.commissions], [1, 4, 4]);
  assert.equal(Money.tradeResult({ amount: 50, fee, entry: 100, fill: 100, x1: 98, x2: 98, fx: 1 }).shares, 0);
  assert.equal(Money.tradeResult({ amount: 50, fee, entry: 100, fill: 100, x1: 98, x2: 98, fx: null }), null);
});

test("euroSummary usa le commissioni della regione e conta gli esclusi", () => {
  const base = { entry: 100, fill: 100, x1: 98, x2: 98, fx_eur: 1 };
  const e = S.euroSummary([T(-1, 0, base), T(-1, 1, { ...base, region: "asia" }), T(-1, 2, { ...base, entry: 5000, fill: 5000 })],
    1000, { us: { fixed: 1 }, asia: { fixed: 5 } }, Money.tradeResult);
  assert.deepEqual([e.n, e.total, e.mean, e.tooExpensive], [2, -22 - 30, -26, 1]);
});

test("classVerdict", () => {
  const g = (r_medio, ci95, chiusi = 100) => ({ r_medio, ci95, chiusi });
  assert.equal(S.classVerdict({ setup_completo: g(0.3, [0.2, 0.4]), solo_osservazione: g(0, [-0.1, 0.1]) }), "si");
  assert.equal(S.classVerdict({ setup_completo: g(0.1, [0, 0.2]), solo_osservazione: g(0, [-0.1, 0.1]) }), "forse");
  assert.equal(S.classVerdict({ setup_completo: g(-0.1, [0, 0]), solo_osservazione: g(0, [0, 0]) }), "no");
  assert.equal(S.classVerdict({ setup_completo: g(1, [1, 1], 5), solo_osservazione: g(0, [0, 0]) }), "poco_dati");
});

test("stop o target: conteggi, forbice e file senza le colonne v4", () => {
  const t = (r, ambigua, r_max = r, r_giornaliero = r) => T(r, 0, { ambigua, r_max, r_giornaliero });
  const a = S.ambiguity([t(1, 0), t(-1, 1, -1, 1.75), t(-1, 3, 0.75, 1.75), t(-1, 4, 0.75), t(null, 0, null, null)]);
  assert.deepEqual([a.eseguiti, a.ambigue, a.risolte, a.non_risolte, a.non_risolte_chiuse], [5, 3, 1, 2, 2]);
  assert.deepEqual(a.motivi, { barra: 0, dati: 1, vecchia: 1 });
  close(a.r_medio, -0.5);
  close(a.r_medio_ottimista, (1 - 1 + 0.75 + 0.75) / 4);
  close(a.r_medio_giornaliero, (1 + 1.75 + 1.75 - 1) / 4);
  close(a.r_non_risolte_prudente, -1);
  close(a.r_non_risolte_ottimista, 0.75);
  assert.equal(S.ambiguity([T(1)]), null);
  const fields = ["data", "ticker", "setup", "direzione", "classe", "pilastri", "conformita", "stato", "R", "esito",
    "sedute", "ingresso", "stop", "t1", "t2", "eseguito", "uscita1", "uscita2", "eur", "mfe", "mae",
    "uscita_dopo_giorni", "ambigua", "r_max", "r_giornaliero"];
  const row = ["2025-01-02", 0, 0, 0, 0, "ffff", 7, 3, -1, 0, 1, 100, 98, 103, 104, 100, 98, 98, 0.9, 0, -1, 1, 3, 0.75, null];
  const [d] = S.decodeBacktest({ format: 1, region: "us", fields, tickers: [["A", "NYSE:A", "USD"]], trades: [row] });
  assert.deepEqual([d.ambigua, d.r_max, d.r_giornaliero], [3, 0.75, -1]);
  const [old] = S.decodeBacktest({ format: 1, region: "us", fields: fields.slice(0, 22), tickers: [["A", "NYSE:A", "USD"]], trades: [row.slice(0, 22)] });
  assert.equal(old.ambigua, undefined);
  assert.equal(S.ambiguity([old]), null);
});
