// node --test tests/js/
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const Money = require("../../docs/money.js");

const close = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) <= eps, `${a} != ${b}`);

test("commission: fissa, percentuale, minimo", () => {
  assert.equal(Money.commission(1000, { fixed: 5, pct: 0, min: 0 }), 5);
  close(Money.commission(2000, { fixed: 0, pct: 0.19, min: 0 }), 3.8);
  assert.equal(Money.commission(500, { fixed: 0, pct: 0.19, min: 2.95 }), 2.95);   // minimo vince
  close(Money.commission(10000, { fixed: 1, pct: 0.1, min: 2 }), 11);              // fissa + %
  assert.equal(Money.commission(0, { fixed: 5, pct: 0, min: 0 }), 0);               // nessun ordine
  assert.equal(Money.commission(1000, {}), 0);
  assert.equal(Money.commission(1000, { fixed: -3, pct: "x" }), 0);                 // valori non validi -> 0
});

test("feeIsUnset", () => {
  assert.equal(Money.feeIsUnset({ fixed: 0, pct: 0, min: 0 }), true);
  assert.equal(Money.feeIsUnset(undefined), true);
  assert.equal(Money.feeIsUnset({ fixed: 0, pct: 0.1, min: 0 }), false);
});

test("roundTrip: due ordini a prezzi diversi", () => {
  close(Money.roundTrip(10, 100, 104, { fixed: 0, pct: 0.5, min: 0 }), 5 + 5.2);
  assert.equal(Money.roundTrip(0, 100, 104, { fixed: 5, pct: 0, min: 0 }), 0);
});

test("simulate: azioni intere, perdita, guadagni netti, R:R netto", () => {
  const s = Money.simulate({ amount: 1000, entry: 100, stop: 98, t1: 103, t2: 104, fx: 1, fee: { fixed: 5, pct: 0, min: 0 } });
  assert.equal(s.shares, 10);
  assert.equal(s.value, 1000);
  assert.equal(s.lossStop, 20);
  assert.equal(s.grossT1, 30);
  assert.equal(s.grossT2, 40);
  assert.equal(s.commT2, 10);
  assert.equal(s.netT1, 20);
  assert.equal(s.netT2, 30);
  close(s.rrNet, 30 / (20 + 10));
  close(s.commShareOfT2, 0.25);
});

test("simulate: cambio verso EUR e arrotondamento per difetto", () => {
  const s = Money.simulate({ amount: 1000, entry: 6000, stop: 5900, t1: 6150, t2: 6200, fx: 0.0058, fee: { fixed: 0, pct: 0, min: 0 } });
  // 1 azione = 34,8 EUR -> floor(1000/34,8) = 28
  assert.equal(s.shares, 28);
  close(s.lossStop, 28 * 100 * 0.0058);
  assert.equal(s.commT2, 0);
});

test("simulate: importo insufficiente -> 0 azioni; rrNet null", () => {
  const s = Money.simulate({ amount: 50, entry: 100, stop: 98, t1: 103, t2: 104, fx: 1, fee: { fixed: 5, pct: 0, min: 0 } });
  assert.equal(s.shares, 0);
  assert.equal(s.zero, true);
  assert.equal(s.commT2, 0);
  assert.equal(s.rrNet, null);
  assert.equal(s.sharePriceEur, 100);
  assert.equal(Money.simulate({ amount: 1000, entry: 100, stop: 98, t1: 103, t2: 104, fx: 0, fee: {} }).na, true);
});

test("simulate: short (guadagno verso il basso)", () => {
  const s = Money.simulate({ amount: 1000, entry: 100, stop: 102, t1: 97, t2: 96, fx: 1, fee: {} });
  assert.equal(s.shares, 10);
  assert.equal(s.lossStop, 20);
  assert.equal(s.grossT2, 40);
});

test("netRR", () => {
  close(Money.netRR(30, 20, 10), 1);
  assert.equal(Money.netRR(30, 0, 0), null);
  close(Money.netRR(-5, 20, 10), -5 / 30);
});

// verifica a forza bruta: il minimo e' il primo n per cui la condizione vale (e vale da li' in poi fino a 5000)
function brute(p, maxN = 20000) {
  const e = p.entry * p.fx, x = p.t2 * p.fx, g = Math.abs(p.t2 - p.entry) * p.fx, thr = p.thresholdPct / 100;
  for (let n = 1; n <= maxN; n++) {
    const cost = Money.commission(n * e, p.fee) + Money.commission(n * x, p.fee);
    if (cost <= thr * n * g + 1e-9) return n;
  }
  return null;
}

test("minConvenientAmount: commissione fissa", () => {
  // guadagno lordo a T2 per azione = 4; soglia 10% -> costi <= 0,4 per azione; costi 10 fissi -> n >= 25
  const m = Money.minConvenientAmount({ entry: 100, t2: 104, fx: 1, fee: { fixed: 5, pct: 0, min: 0 }, thresholdPct: 10 });
  assert.equal(m.never, false);
  assert.equal(m.shares, 25);
  assert.equal(m.amount, 2500);
});

test("minConvenientAmount: solo minimo", () => {
  const m = Money.minConvenientAmount({ entry: 50, t2: 52, fx: 1, fee: { fixed: 0, pct: 0, min: 2.5 }, thresholdPct: 10 });
  // costi 5, guadagno per azione 2, soglia 0,2 per azione -> n >= 25 -> 1250 EUR
  assert.equal(m.shares, 25);
  assert.equal(m.amount, 1250);
});

test("minConvenientAmount: percentuale che supera la soglia -> mai", () => {
  // g = 4 su prezzo 100 (4%); percentuale 0,3% su entrambe le gambe = ~0,61 per azione > 0,4 (10% di 4)
  const m = Money.minConvenientAmount({ entry: 100, t2: 104, fx: 1, fee: { fixed: 0, pct: 0.3, min: 0 }, thresholdPct: 10 });
  assert.equal(m.never, true);
  const m2 = Money.minConvenientAmount({ entry: 100, t2: 104, fx: 1, fee: { fixed: 1, pct: 0.3, min: 0 }, thresholdPct: 10 });
  assert.equal(m2.never, true);
});

test("minConvenientAmount: percentuale piccola + fissa + minimo = forza bruta", () => {
  const cases = [
    { entry: 100, t2: 104, fx: 1, fee: { fixed: 1, pct: 0.05, min: 2 }, thresholdPct: 10 },
    { entry: 37.5, t2: 40.1, fx: 0.92, fee: { fixed: 0, pct: 0.1, min: 3.5 }, thresholdPct: 8 },
    { entry: 6000, t2: 6300, fx: 0.0058, fee: { fixed: 2, pct: 0.02, min: 5 }, thresholdPct: 10 },
    { entry: 12.3, t2: 13.0, fx: 1.0, fee: { fixed: 4.95, pct: 0, min: 0 }, thresholdPct: 15 },
    { entry: 200, t2: 192, fx: 0.93, fee: { fixed: 0, pct: 0.0, min: 7 }, thresholdPct: 5 },   // short: t2 < entry
  ];
  for (const c of cases) {
    const m = Money.minConvenientAmount(c);
    const b = brute(c);
    assert.equal(m.never, false, JSON.stringify(c));
    assert.equal(m.shares, b, JSON.stringify(c));
    close(m.amount, b * c.entry * c.fx, 1e-6);
  }
});

test("minConvenientAmount: nessuna commissione -> 1 azione; soglia 0 con costi -> mai", () => {
  const m = Money.minConvenientAmount({ entry: 100, t2: 104, fx: 1, fee: {}, thresholdPct: 10 });
  assert.equal(m.never, false);
  assert.equal(m.shares, 1);
  assert.equal(Money.minConvenientAmount({ entry: 100, t2: 104, fx: 1, fee: { fixed: 1 }, thresholdPct: 0 }).never, true);
});

test("minConvenientAmount: coerente con simulate al limite", () => {
  const p = { entry: 100, t2: 104, fx: 1, fee: { fixed: 5, pct: 0, min: 0 }, thresholdPct: 10 };
  const m = Money.minConvenientAmount(p);
  const at = Money.simulate({ amount: m.amount, entry: 100, stop: 98, t1: 103, t2: 104, fx: 1, fee: p.fee });
  const below = Money.simulate({ amount: m.amount - 100, entry: 100, stop: 98, t1: 103, t2: 104, fx: 1, fee: p.fee });
  assert.ok(at.commShareOfT2 <= 0.1 + 1e-9);
  assert.ok(below.commShareOfT2 > 0.1);
});

const f$ = (x) => `${Math.round(x)} €`;
const fp = (x) => `${Math.round(x)}%`;
const base = { thresholdPct: 10, fmtEur: f$, fmtPct: fp, sharePriceEur: 100, feeUnset: false };

test("costsPillar: stati forte / discreto / debole / nd", () => {
  const fee = { fixed: 5, pct: 0, min: 0 };
  const mk = (amount) => {
    const sim = Money.simulate({ amount, entry: 100, stop: 98, t1: 103, t2: 104, fx: 1, fee });
    const min = Money.minConvenientAmount({ entry: 100, t2: 104, fx: 1, fee, thresholdPct: 10 });
    return Money.costsPillar({ ...base, sim, min, amount });
  };
  assert.equal(mk(5000).stato, "forte");       // >= 2 x 2500
  assert.equal(mk(2500).stato, "discreto");    // = minimo
  const low = mk(1000);
  assert.equal(low.stato, "debole");
  assert.match(low.frase, /1000 €/);
  assert.match(low.frase, /25%/);
  assert.match(low.frase, /servono almeno 2500 €/);
  assert.equal(Money.costsPillar({ ...base, feeUnset: true }).stato, "nd");
  const zero = mk(50);
  assert.equal(zero.stato, "debole");
  assert.match(zero.frase, /non basta per comprare 1 azione \(prezzo 1 azione = 100 €\)/);
  assert.doesNotMatch(low.frase, /non conviene con questo capitale/);
});

test("costsPillar: mai conveniente", () => {
  const fee = { fixed: 0, pct: 0.3, min: 0 };
  const sim = Money.simulate({ amount: 5000, entry: 100, stop: 98, t1: 103, t2: 104, fx: 1, fee });
  const min = Money.minConvenientAmount({ entry: 100, t2: 104, fx: 1, fee, thresholdPct: 10 });
  const p = Money.costsPillar({ ...base, sim, min, amount: 5000 });
  assert.equal(p.stato, "debole");
  assert.match(p.frase, /non conviene mai/);
});

test("classRank", () => {
  assert.ok(Money.classRank("setup_completo") < Money.classRank("setup_con_riserve"));
  assert.ok(Money.classRank("setup_con_riserve") < Money.classRank("solo_osservazione"));
  assert.ok(Money.classRank(undefined) > Money.classRank("solo_osservazione"));
});
