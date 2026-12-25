// monitor.js (azioni da fare) e lean.js (risultati, cruscotto, Pareto)
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const Monitor = require("../../docs/monitor.js");
const Lean = require("../../docs/lean.js");

const card = (stato, extra = {}) => ({ id: "w1", ticker: "ENTG", region: "us", currency: "USD", stato,
  origine: { scan_date: "2026-12-22", fx_eur: 0.9 },
  plan: { direzione: "long", order_type: "LIMIT", ingresso: 100, stop: 95, t1: 107.5, t2: 110, data_piano: "2026-12-22" },
  do: {}, check: { prezzi_uscita: [] }, act: { errori: [] }, ...extra });
/* [data, open, high, low, close] */
const flat = (d) => [d, 102, 103, 101, 102];
const tipi = (a) => a.map((x) => x.tipo);
const run = (stato, bars, extra) => Monitor.actions(card(stato, extra), [flat("2026-12-22"), ...bars]);

test("pianificata: in attesa, eseguita, scaduta", () => {
  assert.deepEqual(tipi(run("pianificata", [])), ["attesa"]);
  const ex = run("pianificata", [["2026-12-23", 102, 103, 99.5, 101]]);
  assert.deepEqual(tipi(ex), ["eseguito", "ok"].slice(0, ex.length));
  assert.match(ex[0].testo, /ENTG: il minimo del 23\/12 ha toccato l'ingresso: ordine probabilmente eseguito/);
  const no = run("pianificata", [flat("2026-12-23"), ["2026-12-24", 100, 101, 98, 99]]);   // vale solo la prima seduta
  assert.deepEqual(tipi(no), ["scaduto"]);
  assert.match(no[0].testo, /scaduto senza esecuzione/);
});

test("pianificata stop-limit: apertura oltre il limite = non eseguito", () => {
  const extra = { plan: { direzione: "long", order_type: "STOP-LIMIT", ingresso: 100, limite: 101, stop: 95, t1: 107.5, t2: 110, data_piano: "2026-12-22" } };
  assert.deepEqual(tipi(run("pianificata", [["2026-12-23", 103, 104, 102, 103]], extra)), ["scaduto"]);
  assert.equal(run("pianificata", [["2026-12-23", 99, 100.5, 98, 100]], extra)[0].tipo, "eseguito");
});

const inCorso = { do: { data_ingresso: "2026-12-23", prezzo_ingresso: 100, azioni: 10 } };
const entry = ["2026-12-23", 101, 102, 99, 101];

test("in corso: T1 -> stop a pareggio, poi ritorno al pareggio", () => {
  const a = run("in_corso", [entry, ["2026-12-24", 103, 108, 102, 107]], inCorso);
  assert.deepEqual(tipi(a), ["t1"]);
  assert.match(a[0].testo, /T1 toccato il 24\/12.*sposta lo stop a pareggio sulla metà restante/);
  const b = run("in_corso", [entry, ["2026-12-24", 103, 108, 102, 107], ["2026-12-28", 104, 105, 99.8, 100]], inCorso);
  assert.deepEqual(tipi(b), ["t1", "stop"]);
  assert.match(b[1].testo, /tornato al pareggio/);
});

test("in corso: stop e T1 nella stessa seduta -> ambiguo; T2; stop; short", () => {
  const amb = run("in_corso", [entry, ["2026-12-24", 100, 108, 94, 100]], inCorso);
  assert.deepEqual(tipi(amb), ["ambiguo"]);
  assert.match(amb[0].testo, /controlla sul broker cosa è successo/);
  assert.deepEqual(tipi(run("in_corso", [entry, ["2026-12-24", 105, 111, 104, 110]], inCorso)), ["t2"]);
  assert.deepEqual(tipi(run("in_corso", [entry, ["2026-12-24", 99, 100, 94, 95]], inCorso)), ["stop"]);
  const short = { ...inCorso, plan: { direzione: "short", ingresso: 100, stop: 105, t1: 92.5, t2: 90 } };
  assert.deepEqual(tipi(run("in_corso", [entry, ["2026-12-24", 98, 99, 92, 93]], short)), ["t1"]);
});

test("uscita a tempo, niente di nuovo, dati mancanti, chiusa da analizzare", () => {
  const quiet = Array.from({ length: 3 }, (_, i) => flat("2026-12-" + (24 + i)));
  assert.deepEqual(tipi(run("in_corso", [entry, ...quiet], inCorso)), ["ok"]);
  assert.deepEqual(tipi(Monitor.actions(card("in_corso", inCorso), [entry, ...quiet], { maxSedute: 3 })), ["tempo"]);
  assert.deepEqual(tipi(Monitor.actions(card("in_corso", inCorso), null)), ["dati"]);
  assert.deepEqual(tipi(Monitor.actions(card("chiusa"), null)), ["analisi"]);
  assert.deepEqual(Monitor.actions(card("osservazione"), null), []);
});

test("livello entro l'arrotondamento a 4 cifre: segnalato come sfiorato", () => {
  const extra = { plan: { direzione: "long", order_type: "LIMIT", ingresso: 152.75, stop: 145, t1: 165, t2: 168, data_piano: "2026-12-22" } };
  const a = run("pianificata", [["2026-12-23", 155, 156, 152.8, 154]], extra);
  assert.equal(a[0].tipo, "eseguito");
  assert.match(a[0].testo, /sfiorato/);
});

test("allActions ordina per urgenza", () => {
  const prices = { us: { tickers: { ENTG: { bars: [flat("2026-12-22"), entry, ["2026-12-24", 99, 100, 94, 95]] } } } };
  const all = Monitor.allActions([card("chiusa"), card("in_corso", { ...inCorso, id: "w2" })], prices);
  assert.deepEqual(tipi(all), ["stop", "analisi"]);
});

const closed = (stato, exits, extra = {}) => card(stato, { do: { prezzo_ingresso: 100, azioni: 10 }, check: { prezzi_uscita: exits, ...extra.check }, ...("act" in extra ? { act: extra.act } : {}) });
const fee = { fixed: 2, pct: 0, min: 0 };

test("metrics: R e € con uscite parziali, commissioni stimate o reali", () => {
  const m = Lean.metrics(closed("chiusa", [{ prezzo: 107.5, azioni: 5 }, { prezzo: 100, azioni: 5 }]), fee);
  assert.equal(m.r, 0.75);
  assert.ok(Math.abs(m.eur - (37.5 * 0.9 - 6)) < 1e-9);
  const real = closed("chiusa", [{ prezzo: 95, azioni: 4 }]);
  real.do.commissioni_eur = 3;
  const x = Lean.metrics(real, fee);
  assert.equal(x.r, -1);
  assert.ok(x.parziale && x.commissioniReali);
  assert.ok(Math.abs(x.eur - (-20 * 0.9 - 3)) < 1e-9);
  assert.equal(Lean.metrics(card("in_corso"), fee).r, null);
  const short = closed("chiusa", [{ prezzo: 90, azioni: 10 }]);
  short.plan = { direzione: "short", ingresso: 100, stop: 105 };
  assert.equal(Lean.metrics(short, fee).r, 2);
});

test("Pareto degli errori: ordine decrescente e cumulata", () => {
  const p = Lean.pareto([{ act: { errori: ["gestione", "emotivita"] } }, { act: { errori: ["emotivita"] } }, { act: { errori: ["emotivita", "tempi"] } }, {}]);
  assert.equal(p.total, 5);
  assert.deepEqual(p.rows.map((r) => [r.id, r.n, Math.round(r.cum)]), [["emotivita", 3, 60], ["tempi", 1, 80], ["gestione", 1, 100]]);
});

test("cruscotto: piani rispettati, R medio, da analizzare, giorni fino all'analisi", () => {
  const a = closed("analizzata", [{ prezzo: 110, azioni: 10, motivo: "t2" }], { check: { regole_rispettate: { stop_rispettato: true, uscita_a_t1: true } }, act: { errori: [], lezione: "ok", data_analisi: "2026-12-30" } });
  const b = closed("chiusa", [{ prezzo: 95, azioni: 10, motivo: "stop" }], { check: { regole_rispettate: { stop_rispettato: false } } });
  const s = Lean.stats([a, b, card("scartata"), card("osservazione"), { ...card("chiusa"), deleted: true }], () => fee);
  assert.equal(s.schede, 4);
  assert.equal(s.piani_rispettati_pct, 50);
  assert.equal(s.r_medio, 0.5);
  assert.equal(s.da_analizzare, 1);
  assert.equal(s.scartate, 1);
  assert.equal(s.giorni_analisi, 8);
  assert.deepEqual(s.esiti.map((e) => [e.id, e.n]), [["stop", 1], ["t2", 1]]);
});

test("scheda dalla scansione: copia integrale, livelli nel piano, niente doppioni", () => {
  const result = { ticker: "ENI.MI", name: "Eni", currency: "EUR", tradingview: "MIL:ENI", setups: [{ type: "retest_13ema", direction: "long", order_type: "LIMIT", entry: 15, stop: 14, t1: 16.5, t2: 17 }] };
  const e = Lean.fromScan(result, "europe", { fx_to_eur: { EUR: 1 } }, "2026-12-23", "w1", "2026-12-23T20:00:00Z");
  assert.deepEqual(e.origine.snapshot, result);
  assert.notEqual(e.origine.snapshot, result);
  assert.deepEqual([e.stato, e.plan.ingresso, e.plan.stop, e.plan.data_piano], ["osservazione", 15, 14, "2026-12-23"]);
  assert.ok(Lean.findFromScan([e], "ENI.MI", "europe", "2026-12-23"));
  assert.equal(Lean.findFromScan([{ ...e, deleted: true }], "ENI.MI", "europe", "2026-12-23"), null);
  assert.equal(Lean.canAnalyze(e), false);
});
