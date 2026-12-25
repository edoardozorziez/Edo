"use strict";
/* "Azioni da fare": confronta i livelli di una scheda (pianificata / in corso) con le barre giornaliere
   pubblicate in data/recent_prices/. Sono PROMEMORIA: i dati veri sono quelli del broker.
   Modulo puro, testato con node. */
const Monitor = (() => {
  const MAX_SEDUTE = 10;
  const itDate = (d) => (/^\d{4}-\d{2}-\d{2}$/.test(d || "") ? d.slice(8, 10) + "/" + d.slice(5, 7) : "n/d");
  const num = (x) => (typeof x === "number" && isFinite(x) && x > 0 ? x : null);

  /* i prezzi pubblicati hanno 4 cifre significative: metà dell'ultima cifra è il margine di errore */
  const tolerance = (x) => 0.5 * Math.pow(10, Math.floor(Math.log10(Math.abs(x))) - 3) + 1e-9;

  const direction = (item) => {
    const p = item.plan || {};
    if (p.direzione === "long" || p.direzione === "short") return p.direzione;
    return num(p.stop) && num(p.ingresso) && p.stop > p.ingresso ? "short" : "long";
  };

  /* reach(bar, level, up): il prezzo ha raggiunto il livello salendo (up) o scendendo? */
  function reach(bar, level, up) {
    const px = up ? bar.high : bar.low, tol = tolerance(level);
    const hit = up ? px >= level - tol : px <= level + tol;
    return { hit, limite: hit && Math.abs(px - level) <= tol && Math.abs(px - level) > 1e-6 };
  }
  const toBars = (rows) => (rows || []).map((r) => ({ date: r[0], open: r[1], high: r[2], low: r[3], close: r[4] }));
  const note = (r) => (r.limite ? " (livello appena sfiorato, dati arrotondati)" : "");

  function actions(item, rows, opts = {}) {
    const out = [];
    const add = (tipo, urgenza, testo, data) => out.push({ id: item.id, ticker: item.ticker, tipo, urgenza, testo: `${item.ticker}: ${testo}`, data: data || null });
    if (item.deleted) return out;
    if (item.stato === "chiusa") { add("analisi", 2, "operazione chiusa ma non analizzata: compila la sezione «Agisci» (obbligatoria per chiudere il ciclo)."); return out; }
    if (item.stato !== "pianificata" && item.stato !== "in_corso") return out;

    const p = item.plan || {}, d = item.do || {}, c = item.check || {};
    const long = direction(item) === "long";
    const entry = num(p.ingresso), stop = num(p.stop), t1 = num(p.t1), t2 = num(p.t2);
    const extreme = (up) => (up ? "massimo" : "minimo");
    if (!entry || !stop) { add("dati", 2, "nel piano mancano ingresso o stop: completali."); return out; }
    const bars = toBars(rows);
    if (!bars.length) { add("dati", 3, "prezzi recenti non disponibili per questo titolo: controlla il grafico sul broker."); return out; }
    const last = bars[bars.length - 1].date;
    const maxSedute = opts.maxSedute || MAX_SEDUTE;

    if (item.stato === "pianificata") {
      const ref = p.data_piano || (item.origine && item.origine.scan_date) || String(item.created_at || "").slice(0, 10);
      const after = bars.filter((b) => b.date > ref);
      if (!after.length) { add("attesa", 4, `ordine valido nella seduta successiva al ${itDate(ref)}: nessun prezzo nuovo (dati al ${itDate(last)}).`); return out; }
      if (bars[0].date > ref) { add("dati", 2, `il piano del ${itDate(ref)} è più vecchio dei prezzi disponibili: aggiorna la scheda.`); return out; }
      const b = after[0];
      const stopLimit = String(p.order_type || "").toUpperCase().includes("STOP");
      const up = stopLimit ? long : !long;           // stop-limit long: sale; limit long: scende
      const e = reach(b, entry, up);
      const limit = num(p.limite);
      if (stopLimit && limit && (long ? b.open > limit + tolerance(limit) : b.open < limit - tolerance(limit))) {
        add("scaduto", 2, `la seduta del ${itDate(b.date)} ha aperto oltre il prezzo limite: ordine probabilmente non eseguito. Verifica sul broker e annullalo; poi scarta la scheda o aggiorna il piano.`, b.date);
        return out;
      }
      if (!e.hit) {
        add("scaduto", 2, `ordine scaduto senza esecuzione (la seduta del ${itDate(b.date)} non ha toccato l'ingresso): annullalo se è ancora attivo, poi scarta la scheda o aggiorna il piano.`, b.date);
        return out;
      }
      add("eseguito", 1, `il ${extreme(up)} del ${itDate(b.date)} ha toccato l'ingresso${note(e)}: ordine probabilmente eseguito, inserisci stop e target; poi porta la scheda «in corso».`, b.date);
      walk(after, false);
      return out;
    }

    /* in corso */
    const from = d.data_ingresso;
    if (!from) { add("dati", 2, "manca la data d'ingresso nella sezione «Esegui»."); return out; }
    if (bars[0].date > from) add("dati", 3, `l'ingresso del ${itDate(from)} è più vecchio dei prezzi disponibili: controllo parziale.`);
    walk(bars.filter((b) => b.date >= from), true);
    return out;

    function walk(list, inCorso) {
      const partial = (c.prezzi_uscita || []).filter((x) => x && num(x.prezzo));
      let t1Done = inCorso && partial.some((x) => x.motivo === "t1");
      const breakeven = inCorso && num(d.prezzo_ingresso) ? d.prezzo_ingresso : entry;
      const entryDay = list.length ? list[0].date : null;
      let sessions = 0;
      for (const b of list) {
        sessions++;
        const first = b.date === entryDay;
        const level = t1Done ? breakeven : stop;
        const s = !(t1Done && first) && reach(b, level, !long);
        const a = !t1Done && t1 ? reach(b, t1, long) : null;
        const z = t2 ? reach(b, t2, long) : null;
        const early = first ? " Attenzione: è la seduta d'ingresso, può essere successo prima del tuo acquisto." : "";
        const target = (a && a.hit) || (z && z.hit);
        if (s && s.hit && target) {
          add("ambiguo", 1, `il ${itDate(b.date)} toccati stop e obiettivo nella stessa seduta: controlla sul broker cosa è successo.${early}`, b.date);
          return;
        }
        if (s && s.hit) {
          add("stop", 1, (t1Done ? `il ${itDate(b.date)} il prezzo è tornato al pareggio${note(s)}` : `stop toccato il ${itDate(b.date)}${note(s)}`)
            + `: verifica sul broker che la posizione sia chiusa e registra l'uscita in «Verifica».${early}`, b.date);
          return;
        }
        if (z && z.hit) {
          add("t2", 1, `T2 toccato il ${itDate(b.date)}${note(z)}: chiudi il resto (se non è già successo) e registra l'uscita.${early}`, b.date);
          return;
        }
        if (a && a.hit) {
          add("t1", 1, `T1 toccato il ${itDate(b.date)}${note(a)}: vendi metà se non è già successo e sposta lo stop a pareggio sulla metà restante.${early}`, b.date);
          t1Done = true;
        }
      }
      if (sessions >= maxSedute) add("tempo", 2, `sono passate ${sessions} sedute dall'ingresso: la regola dell'uscita a tempo (${maxSedute} sedute) dice di chiudere alla chiusura.`, last);
      else if (inCorso && !out.some((x) => x.tipo === "t1")) add("ok", 5, `nessun livello toccato fino al ${itDate(last)}: stop ${t1Done ? "a pareggio" : "invariato"}.`, last);
    }
  }

  /* tutte le schede -> azioni ordinate per urgenza. prices = { regione: {tickers:{T:{bars}}} } */
  function allActions(items, prices, opts) {
    const out = [];
    for (const it of items || []) {
      const t = prices && prices[it.region] && prices[it.region].tickers && prices[it.region].tickers[it.ticker];
      out.push(...actions(it, t ? t.bars : null, opts));
    }
    return out.sort((a, b) => a.urgenza - b.urgenza || String(a.ticker).localeCompare(String(b.ticker)));
  }

  return { actions, allActions, tolerance, direction };
})();

if (typeof module !== "undefined" && module.exports) module.exports = Monitor;
