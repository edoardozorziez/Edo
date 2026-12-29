"use strict";
/* Ciclo LEAN/PDCA: risultati di una scheda, stato, cruscotto e Pareto degli errori. Modulo puro (testato). */
const Lean = (() => {
  const isNode = typeof module !== "undefined" && !!module.exports;
  const M = isNode ? require("./money.js") : Money;

  const STATI = [["osservazione", "In osservazione"], ["pianificata", "Pianificata"], ["in_corso", "In corso"],
    ["chiusa", "Chiusa (da analizzare)"], ["analizzata", "Analizzata"], ["scartata", "Scartata"]];
  const ERRORI = [["selezione", "Selezione"], ["tempi", "Tempi"], ["esecuzione", "Esecuzione"], ["gestione", "Gestione"],
    ["emotivita", "Emotività"], ["dati_strumento", "Dati / strumento"]];
  const REGOLE = [["ingresso_al_livello", "Ingresso al livello previsto"], ["stop_rispettato", "Stop rispettato"],
    ["uscita_a_t1", "Metà venduta a T1"], ["nessuna_modifica_emotiva", "Nessuna modifica emotiva"]];
  const MOTIVI = [["stop", "Stop"], ["t1", "T1"], ["t2", "T2"], ["pareggio", "Pareggio"], ["tempo", "Tempo scaduto"], ["manuale", "Uscita manuale"]];
  const CHECKLIST = [["notizia_verificata", "Notizia verificata"], ["grafico_visto", "Grafico guardato"],
    ["importo_deciso", "Importo deciso"], ["ordini_preparati", "Ordini preparati"]];

  const num = (x) => (typeof x === "number" && isFinite(x) ? x : null);
  const pos = (x) => (num(x) !== null && x > 0 ? x : null);

  /* R e € di una scheda dai dati inseriti. fee = commissioni della regione (usate se non inserite quelle reali).
     risultato = sulle quantità effettivamente uscite; R in multipli del rischio pianificato |ingresso − stop|. */
  function metrics(item, fee) {
    const p = item.plan || {}, d = item.do || {}, c = item.check || {};
    const fx = pos(item.origine && item.origine.fx_eur) || (item.currency === "EUR" ? 1 : pos(item.fx_eur));
    const fill = pos(d.prezzo_ingresso), shares = pos(d.azioni);
    const exits = (c.prezzi_uscita || []).filter((x) => x && pos(x.prezzo) && pos(x.azioni));
    const sold = exits.reduce((s, x) => s + x.azioni, 0);
    const short = p.direzione === "short" || (p.direzione !== "long" && pos(p.stop) && pos(p.ingresso) && p.stop > p.ingresso);
    const sign = short ? -1 : 1;
    const out = { r: null, eur: null, lordo: null, commissioni: null, commissioniReali: false, parziale: false, troppe: false, sold };
    if (!fill || !exits.length) return out;
    out.parziale = !!shares && sold < shares;
    out.troppe = !!shares && sold > shares;
    const move = exits.reduce((s, x) => s + sign * (x.prezzo - fill) * x.azioni, 0);   // in valuta del titolo
    const risk = pos(p.ingresso) && pos(p.stop) ? Math.abs(p.ingresso - p.stop) : 0;
    if (risk > 0) out.r = move / (risk * sold);
    if (!fx) return out;
    out.lordo = move * fx;
    const real = num(d.commissioni_eur);
    if (real !== null && real >= 0) { out.commissioni = real; out.commissioniReali = true; }
    else out.commissioni = M.commission((shares || sold) * fill * fx, fee)
      + exits.reduce((s, x) => s + M.commission(x.azioni * x.prezzo * fx, fee), 0);
    out.eur = out.lordo - out.commissioni;
    return out;
  }

  /* campi «Esegui» copiati dall'esito TEORICO e non confermati: non sono un'operazione reale */
  function theoryCopy(item) {
    const d = (item && item.do) || {}, a = d.auto;
    return !!a && a.modo === "teorico" && !a.confermato && d.prezzo_ingresso === a.prezzo_ingresso && d.data_ingresso === a.data_ingresso;
  }

  /* piano rispettato: null se le domande non hanno risposta; false se almeno una è «no» */
  function planRespected(item) {
    const r = (item.check && item.check.regole_rispettate) || {};
    const ans = REGOLE.map(([k]) => r[k]).filter((v) => v === true || v === false);
    return ans.length ? ans.every(Boolean) : null;
  }

  /* motivo dell'ultima uscita -> esito */
  function outcome(item) {
    const exits = ((item.check && item.check.prezzi_uscita) || []).filter((x) => x && x.motivo);
    return exits.length ? exits[exits.length - 1].motivo : null;
  }

  /* per chiudere il ciclo serve almeno la lezione */
  function canAnalyze(item) {
    return !!(item.act && String(item.act.lezione || "").trim());
  }

  function pareto(items) {
    const count = new Map(ERRORI.map(([k]) => [k, 0]));
    for (const it of items) for (const e of (it.act && it.act.errori) || []) if (count.has(e)) count.set(e, count.get(e) + 1);
    const total = [...count.values()].reduce((a, b) => a + b, 0);
    let cum = 0;
    const rows = ERRORI.map(([k, label], i) => ({ id: k, label, n: count.get(k), i }))
      .filter((x) => x.n > 0).sort((a, b) => b.n - a.n || a.i - b.i)
      .map((x) => { cum += x.n; return { id: x.id, label: x.label, n: x.n, pct: (100 * x.n) / total, cum: (100 * cum) / total }; });
    return { total, rows };
  }

  const avg = (a) => (a.length ? a.reduce((s, x) => s + x, 0) / a.length : null);

  /* feeFor(region) -> commissioni di quella regione */
  function stats(items, feeFor = () => null) {
    const live = (items || []).filter((x) => !x.deleted);
    const done = live.filter((x) => x.stato === "chiusa" || x.stato === "analizzata");
    const m = done.filter((x) => !theoryCopy(x)).map((x) => metrics(x, feeFor(x.region)));
    const rs = m.map((x) => x.r).filter((x) => x !== null);
    const eur = m.map((x) => x.eur).filter((x) => x !== null);
    const resp = done.map(planRespected).filter((x) => x !== null);
    const esiti = MOTIVI.map(([k, label]) => ({ id: k, label, n: done.filter((x) => !theoryCopy(x) && outcome(x) === k).length })).filter((x) => x.n);
    const delays = live.filter((x) => x.stato === "analizzata" && x.origine && x.origine.scan_date && x.act && x.act.data_analisi)
      .map((x) => (Date.parse(x.act.data_analisi) - Date.parse(x.origine.scan_date)) / 864e5).filter((x) => isFinite(x) && x >= 0);
    return {
      schede: live.length,
      chiuse: done.length,
      da_analizzare: live.filter((x) => x.stato === "chiusa").length,
      scartate: live.filter((x) => x.stato === "scartata").length,
      piani_valutati: resp.length,
      piani_rispettati_pct: resp.length ? (100 * resp.filter(Boolean).length) / resp.length : null,
      r_medio: avg(rs), r_n: rs.length,
      eur_totale: eur.length ? eur.reduce((a, b) => a + b, 0) : null, eur_medio: avg(eur), eur_n: eur.length,
      in_guadagno: eur.filter((x) => x > 0).length, in_perdita: eur.filter((x) => x < 0).length,
      esiti, giorni_analisi: avg(delays),
      pareto: pareto(done),
    };
  }

  /* nuova scheda da un risultato di scansione (copia integrale) */
  function fromScan(result, region, payload, scanDate, id, now, setupIndex = 0) {
    const s = (result.setups || [])[setupIndex] || (result.setups || [])[0] || {};
    const fx = payload && payload.fx_to_eur ? payload.fx_to_eur[result.currency] : null;
    return {
      id, created_at: now, updated_at: now, ticker: result.ticker, name: result.name, region,
      tradingview: result.tradingview, currency: result.currency, stato: "osservazione",
      origine: { scan_date: scanDate, region, fx_eur: num(fx), snapshot: JSON.parse(JSON.stringify(result)) },
      plan: { perche: "", checklist: Object.fromEntries(CHECKLIST.map(([k]) => [k, false])), setup: s.type || "",
        direzione: s.direction || "long", order_type: s.order_type || "", limite: num(s.limit),
        ingresso: num(s.entry), stop: num(s.stop), t1: num(s.t1), t2: num(s.t2), importo_eur: null, data_piano: scanDate, note: "" },
      do: { data_ingresso: "", ora_ingresso: "", prezzo_ingresso: null, azioni: null, commissioni_eur: null, ordini_usati: "", note: "" },
      check: { data_uscita: "", prezzi_uscita: [], risultato_eur: null, risultato_r: null, regole_rispettate: {}, note: "" },
      act: { errori: [], cinque_perche: ["", "", "", "", ""], lezione: "", miglioramento_id: "", data_analisi: "" },
      scarto: { motivo: "", data: "" },
      log: [{ ts: now, testo: `Aggiunta dalla scansione del ${scanDate}` }],
    };
  }

  const findFromScan = (items, ticker, region, scanDate) => (items || []).find((x) => !x.deleted && x.ticker === ticker
    && x.region === region && x.origine && x.origine.scan_date === scanDate) || null;

  return { STATI, ERRORI, REGOLE, MOTIVI, CHECKLIST, metrics, theoryCopy, planRespected, outcome, canAnalyze, pareto, stats, fromScan, findFromScan };
})();

if (typeof module !== "undefined" && module.exports) module.exports = Lean;
