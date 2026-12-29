"use strict";
/* Esito automatico delle schede (automatico.json, scritto dal workflow del repository privato): funzioni pure.
   Il browser lo legge soltanto. Gli esiti sono del METODO; gli errori personali li scrive l'utente. */
const Auto = (() => {
  const isNode = typeof module !== "undefined" && !!module.exports;
  const L = isNode ? require("./lean.js") : Lean;

  const STATUS = { in_attesa: "In attesa", non_eseguito: "Ordine non eseguito", aperto: "Posizione aperta",
    chiuso: "Chiusa", dati_mancanti: "Dati mancanti", ignorata: "Non seguita" };
  const DIAGNOSI = [
    ["non_raggiunto", "Ingresso non raggiunto", "Non eseg."], ["gap_oltre_limite", "Gap oltre il limite", "Gap"],
    ["stop_prima_seduta", "Stop subito", "Stop sub."], ["favorevole_poi_stop", "+1R e poi stop", "+1R stop"],
    ["t1_poi_pareggio", "T1 poi pareggio", "Pareggio"], ["t2_raggiunto", "T2 raggiunto", "T2"],
    ["tempo_scaduto", "Tempo scaduto", "Tempo"], ["ingresso_in_gap", "Ingresso in gap", "In gap"],
    ["reale_diverso", "Ingresso diverso dal piano", "Slittam."]];
  const EVENTI = { ingresso: "Ingresso", t1: "T1", t2: "T2", stop: "Stop", pareggio: "Pareggio", tempo: "Uscita a tempo" };

  const isObj = (x) => !!x && typeof x === "object" && !Array.isArray(x);
  const num = (x) => typeof x === "number" && isFinite(x);
  const empty = (x) => x === undefined || x === null || x === "";

  /* testo di automatico.json -> documento, oppure null se non riconosciuto */
  function parse(text) {
    try {
      const d = JSON.parse(text);
      return isObj(d) && isObj(d.items) ? { version: 1, updated_utc: String(d.updated_utc || ""), items: d.items } : null;
    } catch (_) { return null; }
  }
  const outcomeFor = (doc, id) => (doc && doc.items && Object.prototype.hasOwnProperty.call(doc.items, id) && isObj(doc.items[id]) ? doc.items[id] : null);

  /* «Usa questi dati»: copia SOLO nei campi vuoti. Ritorna { item, filled }. */
  function useData(card, out, now) {
    const item = JSON.parse(JSON.stringify(card));
    const d = (item.do = item.do || {}), c = (item.check = item.check || {});
    let filled = 0;
    const set = (o, k, v) => { if (empty(o[k]) && !empty(v)) { o[k] = v; filled++; return true; } return false; };
    if (!out || !["aperto", "chiuso"].includes(out.status) || !num(out.fill)) return { item, filled };
    const events = Array.isArray(out.eventi) ? out.eventi : [];
    const entry = events.find((e) => e.tipo === "ingresso") || {};
    const hadEntry = !empty(d.prezzo_ingresso) || !empty(d.data_ingresso);
    const gotPrice = set(d, "prezzo_ingresso", out.fill);
    set(d, "data_ingresso", entry.data || out.fill_date);
    if (!hadEntry) set(d, "ora_ingresso", entry.ora);
    if (num(out.azioni) && out.azioni > 0) set(d, "azioni", out.azioni);
    if (gotPrice) d.auto = { modo: out.modo, data_ingresso: d.data_ingresso, ora_ingresso: d.ora_ingresso || "", prezzo_ingresso: d.prezzo_ingresso, confermato: false };

    if (!(c.prezzi_uscita || []).length) {
      const exits = events.filter((e) => ["t1", "t2", "stop", "pareggio", "tempo"].includes(e.tipo));
      const shares = num(d.azioni) && d.azioni > 0 ? d.azioni : null;
      let left = shares;
      c.prezzi_uscita = [];
      for (const e of exits) {
        const q = shares === null ? null : e.tipo === "t1" ? Math.floor(shares / 2) : left;
        if (q === 0) continue;                      // con 1 sola azione a T1 non si vende nulla
        if (q !== null) left -= q;
        c.prezzi_uscita.push({ data: e.data || "", ora: e.ora || "", prezzo: e.prezzo, azioni: q, motivo: e.tipo });
        filled++;
      }
    }
    if (out.status === "chiuso") set(c, "data_uscita", out.exit_date);
    if (filled) {
      set(d, "note", "da automatico");
      item.log = [...(item.log || []), { ts: now, testo: `Dati copiati da automatico (esito ${out.modo})` }];
    }
    return { item, filled };
  }

  /* esito chiuso -> la scheda passa a «chiusa» una sola volta per quell'esito. Se poi i dati reali dicono che la
     posizione è ancora aperta (e non ci sono uscite registrate) torna «in corso». Ritorna la scheda nuova o null. */
  function transition(card, out, now) {
    if (!out || !out.chiave || card.deleted) return null;
    if (card.stato === "chiusa" && card.auto_chiusa && card.auto_chiusa !== out.chiave && out.modo === "reale"
        && out.status === "aperto" && !((card.check && card.check.prezzi_uscita) || []).length) {
      return { ...card, stato: "in_corso", auto_chiusa: "", updated_at: now,
        log: [...(card.log || []), { ts: now, testo: "Con l'ingresso reale la posizione risulta ancora aperta: torna «In corso»" }] };
    }
    if (out.status !== "chiuso") return null;
    if (!["osservazione", "pianificata", "in_corso"].includes(card.stato) || card.auto_chiusa === out.chiave) return null;
    return { ...card, stato: "chiusa", auto_chiusa: out.chiave, updated_at: now,
      log: [...(card.log || []), { ts: now, testo: `Chiusa in automatico (esito ${out.modo}): da analizzare` }] };
  }

  const avg = (a) => (a.length ? a.reduce((s, x) => s + x, 0) / a.length : null);
  const outcomes = (items, doc) => (items || []).filter((x) => !x.deleted && x.stato !== "scartata")
    .map((x) => outcomeFor(doc, x.id)).filter((o) => o && o.status !== "ignorata");

  function stats(items, doc) {
    const all = outcomes(items, doc);
    const closed = all.filter((o) => o.status === "chiuso" && num(o.r));
    const by = (modo) => closed.filter((o) => o.modo === modo).map((o) => o.r);
    const eur = closed.map((o) => o.netto_eur).filter(num);
    return {
      seguite: all.length, chiuse: closed.length, aperte: all.filter((o) => o.status === "aperto").length,
      non_eseguite: all.filter((o) => o.status === "non_eseguito").length,
      vincenti: closed.filter((o) => o.r > 0).length,
      r_teorico: avg(by("teorico")), n_teorico: by("teorico").length,
      r_reale: avg(by("reale")), n_reale: by("reale").length,
      netto_eur: eur.length ? eur.reduce((a, b) => a + b, 0) : null, netto_n: eur.length,
      al_lordo: closed.some((o) => num(o.netto_eur) && o.commissioni_mancanti),
    };
  }

  function pareto(items, doc) {
    const count = new Map();
    for (const o of outcomes(items, doc)) for (const d of o.diagnosi || []) count.set(d.codice, (count.get(d.codice) || 0) + 1);
    const total = [...count.values()].reduce((a, b) => a + b, 0);
    let cum = 0;
    const rows = DIAGNOSI.map(([id, label, short], i) => ({ id, label, short, n: count.get(id) || 0, i }))
      .filter((x) => x.n > 0).sort((a, b) => b.n - a.n || a.i - b.i)
      .map(({ id, label, short, n }) => { cum += n; return { id, label, short, n, pct: (100 * n) / total, cum: (100 * cum) / total }; });
    const knownTotal = rows.reduce((s, r) => s + r.n, 0);
    return { total: knownTotal, rows };
  }

  return { STATUS, DIAGNOSI, EVENTI, parse, outcomeFor, useData, transition, stats, pareto, theoryCopy: L.theoryCopy };
})();

if (typeof module !== "undefined" && module.exports) module.exports = Auto;
