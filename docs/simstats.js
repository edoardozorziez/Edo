"use strict";
/* Statistiche dei trade simulati: funzioni pure, nessun accesso al DOM (usate da simulatore.js, testate con
   node). Stesse definizioni di screener/stats.py; formato dei file in SPEC.md. */
const SimStats = (() => {
  const SETUPS = ["retest_13ema", "rottura_massimo"];
  const DIRS = ["long", "short"];
  const CLASSES = ["setup_completo", "setup_con_riserve", "solo_osservazione"];
  const PILLARS = ["catalizzatore", "struttura", "rischio_rendimento", "titolo"];
  const STATES = { f: "forte", d: "discreto", x: "debole", n: "nd" };
  const STATUS = ["in_attesa", "non_eseguito", "aperto", "chiuso"];
  const EXITS = ["stop", "pareggio", "t2", "tempo"];
  const SMALL_SAMPLE = 30, BOOTSTRAP_N = 2000, SEED = 12345, APPROX_OVER = 1000;

  const addDays = (iso, n) => new Date(Date.parse(iso + "T00:00:00Z") + n * 864e5).toISOString().slice(0, 10);

  /* file data/backtest/<regione>.json -> trade */
  function decodeBacktest(payload) {
    if (!payload || payload.format !== 1) return [];
    const at = {};
    payload.fields.forEach((f, i) => { at[f] = i; });
    return payload.trades.map((row) => {
      const v = (f) => row[at[f]];
      const tk = payload.tickers[v("ticker")];
      const status = STATUS[v("stato")];
      const gap = v("uscita_dopo_giorni");
      const pillars = {};
      PILLARS.forEach((p, i) => { pillars[p] = STATES[v("pilastri")[i]]; });
      return {
        region: payload.region, date: v("data"), ticker: tk[0], tradingview: tk[1], currency: tk[2],
        setup: SETUPS[v("setup")], direction: DIRS[v("direzione")], classe: CLASSES[v("classe")],
        pilastri: pillars, conformita: v("conformita"), status, r: v("R"), sessions: v("sedute"),
        reason: status === "chiuso" ? EXITS[v("esito")] : null,
        note: status === "non_eseguito" && v("esito") === 1 ? "gap oltre il limite" : null,
        entry: v("ingresso"), stop: v("stop"), t1: v("t1"), t2: v("t2"), fill: v("eseguito"),
        x1: v("uscita1"), x2: v("uscita2"), fx_eur: v("eur"),
        exit_date: gap === null || gap === undefined ? null : addDays(v("data"), gap),
        /* v4: file precedenti non hanno queste colonne (ambigua resta undefined) */
        ambigua: at.ambigua === undefined ? undefined : v("ambigua"),
        r_max: at.r_max === undefined || v("r_max") === null ? v("R") : v("r_max"),
        r_giornaliero: at.r_giornaliero === undefined || v("r_giornaliero") === null ? v("R") : v("r_giornaliero"),
      };
    });
  }

  /* data/journal.json -> trade (gia' oggetti con gli stessi nomi) */
  const decodeJournal = (j) => (j && Array.isArray(j.trades) ? j.trades : []);

  /* filtri: { region, setup, direction, classe, period } (vuoto = tutto).
     period: "" | "anno:2025" | "mesi:12" (contati indietro da `today`, ISO) */
  function filterTrades(trades, f, today) {
    let from = "", to = "";
    const [kind, val] = String(f.period || "").split(":");
    if (kind === "anno") { from = val + "-01-01"; to = val + "-12-31"; }
    if (kind === "mesi" && today) {
      const d = new Date(today + "T00:00:00Z");
      d.setUTCMonth(d.getUTCMonth() - Number(val));
      from = d.toISOString().slice(0, 10);
    }
    return trades.filter((t) =>
      (!f.region || t.region === f.region) && (!f.setup || t.setup === f.setup) &&
      (!f.direction || t.direction === f.direction) && (!f.classe || t.classe === f.classe) &&
      (!from || t.date >= from) && (!to || t.date <= to));
  }

  const isClosed = (t) => t.status === "chiuso" && typeof t.r === "number";
  const cmp = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
  const key = (t) => [t.exit_date || "", t.date, t.ticker || "", t.setup || ""].join("|");
  /* trade chiusi in ordine di uscita (a parita', di segnale, ticker, setup) */
  const chronological = (trades) => trades.filter(isClosed)
    .sort((a, b) => cmp(key(a), key(b)));

  function mulberry32(seed) {
    let a = seed >>> 0;
    return () => {
      a = (a + 0x6d2b79f5) >>> 0;
      let t = Math.imul(a ^ (a >>> 15), a | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function percentile(sorted, q) {
    const i = (sorted.length - 1) * q, lo = Math.floor(i), hi = Math.ceil(i);
    return sorted[lo] + (sorted[hi] - sorted[lo]) * (i - lo);
  }

  /* IC 95% della media: bootstrap con seme fisso; oltre 1000 valori usa l'approssimazione normale
     (a quella numerosita' coincide col bootstrap e il telefono non si blocca). null con meno di 2 valori. */
  function confidence(values) {
    const n = values.length;
    if (n < 2) return null;
    if (n > APPROX_OVER) {
      const mean = values.reduce((s, x) => s + x, 0) / n;
      const sd = Math.sqrt(values.reduce((s, x) => s + (x - mean) * (x - mean), 0) / (n - 1));
      const half = (1.96 * sd) / Math.sqrt(n);
      return [mean - half, mean + half];
    }
    const rnd = mulberry32(SEED), means = new Float64Array(BOOTSTRAP_N);
    for (let b = 0; b < BOOTSTRAP_N; b++) {
      let s = 0;
      for (let i = 0; i < n; i++) s += values[(rnd() * n) | 0];
      means[b] = s / n;
    }
    means.sort();
    return [percentile(means, 0.025), percentile(means, 0.975)];
  }

  function maxDrawdown(values) {
    let peak = 0, cum = 0, worst = 0;
    for (const x of values) {
      cum += x;
      peak = Math.max(peak, cum);
      worst = Math.max(worst, peak - cum);
    }
    return worst;
  }

  function losingStreak(values) {
    let best = 0, cur = 0;
    for (const x of values) {
      cur = x < 0 ? cur + 1 : 0;
      best = Math.max(best, cur);
    }
    return best;
  }

  function median(values) {
    if (!values.length) return null;
    return percentile([...values].sort((a, b) => a - b), 0.5);
  }

  function summarize(trades, opts) {
    const closed = chronological(trades);
    const r = closed.map((t) => t.r), n = r.length;
    let executed = 0, missed = 0, waiting = 0, open = 0, gains = 0, losses = 0, wins = 0, total = 0, sessions = 0;
    for (const t of trades) {
      if (t.status === "aperto" || t.status === "chiuso") executed++;
      if (t.status === "aperto") open++;
      if (t.status === "non_eseguito") missed++;
      if (t.status === "in_attesa") waiting++;
    }
    const exits = { stop: 0, pareggio: 0, t2: 0, tempo: 0 };
    for (const t of closed) {
      if (t.r > 0) { wins++; gains += t.r; } else losses -= t.r;
      total += t.r;
      sessions += t.sessions || 0;
      if (t.reason in exits) exits[t.reason]++;
    }
    return {
      segnali: trades.length, eseguiti: executed, non_eseguiti: missed, in_attesa: waiting, aperti: open, chiusi: n,
      tasso_esecuzione: executed + missed ? executed / (executed + missed) : null,
      perc_vincenti: n ? wins / n : null,
      r_medio: n ? total / n : null,
      r_mediano: median(r),
      r_totale: total,
      profit_factor: losses > 0 ? gains / losses : null,
      max_drawdown: maxDrawdown(r),
      serie_perdite: losingStreak(r),
      sedute_medie: n ? sessions / n : null,
      esiti: exits,
      ci95: opts && opts.ci === false ? null : confidence(r),
      campione_piccolo: n < SMALL_SAMPLE,
    };
  }

  function groupBy(trades, key, opts) {
    const groups = new Map();
    for (const t of trades) {
      const k = key(t);
      if (k === undefined || k === null) continue;
      if (!groups.has(k)) groups.set(k, []);
      groups.get(k).push(t);
    }
    const out = {};
    for (const [k, v] of groups) out[k] = summarize(v, opts);
    return out;
  }

  /* un punto per data di uscita: somma cumulata in R e discesa massima della giornata */
  function equityCurve(trades) {
    const out = [];
    let cum = 0, peak = 0;
    for (const t of chronological(trades)) {
      cum += t.r;
      peak = Math.max(peak, cum);
      const day = t.exit_date || t.date, last = out[out.length - 1];
      if (last && last.date === day) {
        last.cum = cum; last.n++; last.sum += t.r; last.dd = Math.max(last.dd, peak - cum);
      } else out.push({ date: day, cum, dd: peak - cum, n: 1, sum: t.r });
    }
    return out;
  }

  function monthlyTable(curve) {
    const out = [];
    for (const p of curve) {
      const m = p.date.slice(0, 7), last = out[out.length - 1];
      if (last && last.month === m) { last.n += p.n; last.sum += p.sum; last.cum = p.cum; }
      else out.push({ month: m, n: p.n, sum: p.sum, cum: p.cum });
    }
    return out;
  }

  /* media in EUR con un importo fisso per trade; `trade` = Money.tradeResult, fees = { regione: fee } */
  function euroSummary(trades, amount, fees, tradeResult) {
    let n = 0, net = 0, commissions = 0, tooExpensive = 0, noFx = 0;
    for (const t of trades) {
      if (!isClosed(t)) continue;
      const res = tradeResult({ amount, fee: fees[t.region], entry: t.entry, fill: t.fill, x1: t.x1, x2: t.x2,
        fx: t.fx_eur, direction: t.direction });
      if (!res) noFx++;
      else if (res.shares === 0) tooExpensive++;
      else { n++; net += res.net; commissions += res.commissions; }
    }
    return { n, total: net, mean: n ? net / n : null, commissions, tooExpensive, noFx };
  }

  /* La classe e' predittiva? Confronta l'R medio di "completo" e "solo osservazione" con i loro IC 95%.
     -> "poco_dati" | "si" | "forse" | "no" */
  function classVerdict(byClass) {
    const a = byClass.setup_completo, b = byClass.setup_con_riserve, c = byClass.solo_osservazione;
    if (!a || !c || a.chiusi < SMALL_SAMPLE || c.chiusi < SMALL_SAMPLE) return "poco_dati";
    const ordered = a.r_medio > c.r_medio && (!b || b.chiusi < SMALL_SAMPLE || a.r_medio >= b.r_medio);
    if (!ordered) return "no";
    return a.ci95 && c.ci95 && a.ci95[0] > c.ci95[1] ? "si" : "forse";
  }

  /* Stop o target, chi prima? Stesse definizioni di screener/stats.py:ambiguity. null se i dati non hanno
     l'informazione. ambigua: 0 nessun dubbio, 1 risolta, 2 dubbio nella barra intraday, 3 barre mancanti,
     4 seduta troppo vecchia. */
  function ambiguity(trades) {
    const done = trades.filter((t) => (t.status === "aperto" || t.status === "chiuso") && typeof t.ambigua === "number");
    if (!done.length) return null;
    const amb = done.filter((t) => t.ambigua > 0);
    const closed = done.filter(isClosed);
    const doubt = closed.filter((t) => t.ambigua >= 2);
    const mean = (list, f) => (list.length ? list.reduce((s, t) => s + f(t), 0) / list.length : null);
    const real = (t) => t.r;
    const best = (t) => (typeof t.r_max === "number" ? t.r_max : t.r);
    const old = (t) => (typeof t.r_giornaliero === "number" ? t.r_giornaliero : t.r);
    const count = (code) => amb.filter((t) => t.ambigua === code).length;
    return {
      eseguiti: done.length, ambigue: amb.length, risolte: count(1), non_risolte: count(2) + count(3) + count(4),
      motivi: { barra: count(2), dati: count(3), vecchia: count(4) },
      chiusi: closed.length,
      r_medio_giornaliero: mean(closed, old), r_medio: mean(closed, real), r_medio_ottimista: mean(closed, best),
      non_risolte_chiuse: doubt.length,
      r_non_risolte_prudente: mean(doubt, real), r_non_risolte_ottimista: mean(doubt, best),
    };
  }

  return { ambiguity, SETUPS, DIRS, CLASSES, PILLARS, EXITS, SMALL_SAMPLE, decodeBacktest, decodeJournal, filterTrades,
    chronological, confidence, maxDrawdown, losingStreak, median, summarize, groupBy, equityCurve, monthlyTable,
    euroSummary, classVerdict };
})();

if (typeof module !== "undefined" && module.exports) module.exports = SimStats;
