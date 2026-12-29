// auto.js (esito automatico), impostazioni condivise (store.js) e lettura di automatico.json (diario.js). Dati inventati.
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const Auto = require("../../docs/auto.js");
const Lean = require("../../docs/lean.js");
const Store = require("../../docs/store.js");
const Diario = require("../../docs/diario.js");

const NOW = "2025-03-20T10:00:00.000Z";
const card = (extra = {}) => ({ id: "w1", ticker: "AAA", region: "us", currency: "USD", stato: "pianificata", updated_at: "2025-03-10T10:00:00Z",
  origine: { fx_eur: 0.9 }, plan: { ingresso: 100, stop: 98 }, do: { data_ingresso: "", prezzo_ingresso: null, azioni: null },
  check: { prezzi_uscita: [] }, act: { errori: [] }, log: [], ...extra });
const ev = (tipo, prezzo, data = "2025-03-11") => ({ tipo, prezzo, data, ora: "16:00" });
const out = (extra = {}) => ({ status: "chiuso", modo: "teorico", chiave: "k1", fill: 100, azioni: 11, r: 1.75, netto_eur: 30, exit_date: "2025-03-13",
  eventi: [ev("ingresso", 100), ev("t1", 103), ev("t2", 104, "2025-03-13")], diagnosi: [{ codice: "t2_raggiunto", testo: "x" }], ...extra });

test("parse: solo documenti riconoscibili", () => {
  assert.equal(Auto.parse("non json"), null);
  assert.equal(Auto.parse('{"items":[]}'), null);
  assert.equal(Auto.parse('{"updated_utc":"x","items":{}}').updated_utc, "x");
  assert.equal(Auto.outcomeFor({ items: {} }, "toString"), null);
});

test("usa questi dati: riempie i campi vuoti con metà a T1", () => {
  const before = card();
  const { item, filled } = Auto.useData(before, out(), NOW);
  assert.ok(filled > 0);
  assert.equal(item.do.prezzo_ingresso, 100);
  assert.equal(item.do.note, "da automatico");
  assert.deepEqual(item.check.prezzi_uscita.map((x) => [x.motivo, x.azioni]), [["t1", 5], ["t2", 6]]);
  assert.equal(item.check.data_uscita, "2025-03-13");
  assert.equal(before.do.prezzo_ingresso, null);              // l'originale non cambia
  assert.ok(Lean.theoryCopy(item));
  assert.ok(!Lean.theoryCopy({ ...item, do: { ...item.do, prezzo_ingresso: 100.2 } }));
  assert.equal(Auto.useData(item, out(), NOW).filled, 0);
});

test("usa questi dati: non sovrascrive mai", () => {
  const mine = card({ do: { data_ingresso: "2025-03-12", prezzo_ingresso: 101, azioni: 4, note: "mia" },
    check: { prezzi_uscita: [{ prezzo: 99, azioni: 4, motivo: "manuale" }], data_uscita: "2025-03-14" } });
  const { item, filled } = Auto.useData(mine, out({ modo: "reale" }), NOW);
  assert.equal(filled, 0);
  assert.deepEqual(item, mine);
  assert.equal(Auto.useData(card(), out({ status: "non_eseguito" }), NOW).filled, 0);
});

test("stato: chiusa in automatico una sola volta per esito", () => {
  const c = Auto.transition(card(), out(), NOW);
  assert.equal(c.stato, "chiusa");
  assert.equal(Auto.transition(c, out(), NOW), null);
  assert.equal(Auto.transition({ ...c, stato: "in_corso" }, out(), NOW), null);       // riportata indietro dall'utente
  for (const stato of ["analizzata", "scartata"]) assert.equal(Auto.transition(card({ stato }), out(), NOW), null);
  assert.equal(Auto.transition(card(), out({ status: "aperto" }), NOW), null);
  assert.equal(Auto.transition(c, out({ status: "aperto", modo: "reale", chiave: "k2" }), NOW).stato, "in_corso");
});

test("la copia teorica non conta nei risultati reali del cruscotto", () => {
  const copy = Auto.useData(card({ stato: "chiusa" }), out(), NOW).item;
  assert.equal(Lean.stats([copy]).r_n, 0);
  copy.do.auto.confermato = true;
  assert.equal(Lean.stats([copy]).r_n, 1);
});

test("esiti automatici e Pareto delle diagnosi", () => {
  const items = [card(), card({ id: "w2" }), card({ id: "w3" }), card({ id: "w4", stato: "scartata" })];
  const doc = { items: { w1: out(), w2: out({ modo: "reale", r: -1, netto_eur: -20, diagnosi: [{ codice: "stop_prima_seduta" }, { codice: "reale_diverso" }] }),
    w3: out({ status: "non_eseguito", r: null, netto_eur: null, diagnosi: [{ codice: "non_raggiunto" }] }), w4: out() } };
  const s = Auto.stats(items, doc);
  assert.deepEqual([s.seguite, s.chiuse, s.vincenti, s.non_eseguite, s.r_teorico, s.r_reale, s.netto_eur], [3, 2, 1, 1, 1.75, -1, 10]);
  const p = Auto.pareto(items, doc);
  assert.equal(p.total, 4);
  assert.equal(Math.round(p.rows.at(-1).cum), 100);
  assert.equal(Auto.pareto(items, null).total, 0);
});

test("impostazioni condivise: vince la più recente, le predefinite non si caricano", () => {
  const local = { importoTipico: 1500, sogliaCosti: 10, showShort: true, fees: { us: { fixed: 2 } } };
  const first = Store.reconcileSettings(local, undefined, NOW);
  assert.equal(first.push.importo_tipico, 1500);
  assert.equal(first.push.commissioni.us.fixed, 2);
  assert.equal(first.local.updated_at, NOW);
  assert.deepEqual(Store.reconcileSettings(first.local, first.push, NOW), { push: null, local: null });
  assert.deepEqual(Store.reconcileSettings(null, undefined, NOW), { push: null, local: null });
  assert.deepEqual(Store.reconcileSettings({ importoTipico: 1000, sogliaCosti: 10, fees: {} }, undefined, NOW), { push: null, local: null });
  const other = Store.reconcileSettings({ showShort: true }, first.push, NOW);       // secondo dispositivo, vecchie impostazioni
  assert.equal(other.local.importoTipico, 1500);
  assert.equal(other.local.showShort, true);
  const newer = Store.reconcileSettings({ ...first.local, importoTipico: 2000, updated_at: "2025-03-21T00:00:00Z" }, first.push, NOW);
  assert.equal(newer.push.importo_tipico, 2000);
});

test("diario: legge automatico.json, non lo scrive mai e salva le impostazioni", async () => {
  const files = { "config.json": '{"version":1,"items":[]}', "automatico.json": JSON.stringify({ version: 1, updated_utc: NOW, items: { w1: out() } }) };
  const puts = [];
  const res = (status, body) => ({ ok: status < 300, status, json: async () => body, headers: { get: () => null } });
  const fetchImpl = async (url, o) => {
    if (!url.includes("/contents/")) return res(200, { private: true });
    const path = url.split("/contents/")[1];
    if (o.method === "PUT") { puts.push(path); files[path] = Store.b64decode(JSON.parse(o.body).content); return res(200, { content: { sha: "s" } }); }
    return path in files ? res(200, { content: Store.b64encode(files[path]), encoding: "base64", sha: "s" }) : res(404, {});
  };
  const mem = new Map([["screener.diario.token", "tok"], ["screener.settings.v2", JSON.stringify({ importoTipico: 1500 })]]);
  const storage = { getItem: (k) => mem.get(k) ?? null, setItem: (k, v) => mem.set(k, String(v)), removeItem: (k) => mem.delete(k) };
  const d = Diario.create({ storage, fetchImpl });
  assert.equal(await d.sync(), true);
  await d.sync();
  assert.equal(d.auto().updated_utc, NOW);
  assert.deepEqual(puts, ["config.json"]);
  assert.equal(JSON.parse(files["config.json"]).items[0].importo_tipico, 1500);
  d.save("watchlist", card());
  await d.sync();
  assert.ok(d.lastSaved());
  assert.ok(!puts.includes("automatico.json"));
  d.clearLocal();
  assert.equal(d.auto(), null);
});
