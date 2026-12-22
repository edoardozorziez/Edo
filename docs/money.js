"use strict";
/* Calcoli di denaro dello screener: funzioni pure, nessun accesso al DOM.
   Usate da app.js (browser) e testate con `node --test tests/js/`.
   Convenzioni: importi in EUR; fee = { fixed, pct, min } con
   commissione per ordine = max(min, fixed + pct/100 * controvalore). */
const Money = (() => {
  const EPS = 1e-9;
  const num = (x, d = 0) => (typeof x === "number" && isFinite(x) && x >= 0 ? x : d);

  function normFee(fee) {
    fee = fee || {};
    return { fixed: num(fee.fixed), pct: num(fee.pct), min: num(fee.min) };
  }
  /* true se non e' stata impostata nessuna commissione (tutto a zero) */
  function feeIsUnset(fee) {
    const f = normFee(fee);
    return f.fixed === 0 && f.pct === 0 && f.min === 0;
  }
  /* commissione di UN ordine su un controvalore (0 se non c'e' ordine) */
  function commission(value, fee) {
    const f = normFee(fee);
    if (!(value > 0)) return 0;
    return Math.max(f.min, f.fixed + (f.pct / 100) * value);
  }
  /* commissioni andata+ritorno: acquisto a entryPx, uscita a exitPx */
  function roundTrip(shares, entryPx, exitPx, fee) {
    if (!(shares > 0)) return 0;
    return commission(shares * entryPx, fee) + commission(shares * exitPx, fee);
  }

  /* Simulazione di un setup per un importo.
     p = { amount, entry, stop, t1, t2, fx (EUR per 1 unita' di valuta), fee } -> prezzi nella valuta del titolo */
  function simulate(p) {
    const fx = p.fx, entryEur = p.entry * fx;
    if (!(fx > 0) || !(entryEur > 0)) return { na: true };
    const amount = num(p.amount);
    const shares = Math.floor(amount / entryEur + EPS);
    const riskPer = Math.abs(p.entry - p.stop) * fx;
    const gainT1 = Math.abs(p.t1 - p.entry) * fx, gainT2 = Math.abs(p.t2 - p.entry) * fx;
    const value = shares * entryEur;
    const commT1 = roundTrip(shares, entryEur, p.t1 * fx, p.fee);
    const commT2 = roundTrip(shares, entryEur, p.t2 * fx, p.fee);
    const lossStop = shares * riskPer;
    const grossT1 = shares * gainT1, grossT2 = shares * gainT2;
    return {
      na: false, shares, zero: shares === 0, sharePriceEur: entryEur, value, lossStop,
      grossT1, grossT2, commT1, commT2, netT1: grossT1 - commT1, netT2: grossT2 - commT2,
      rrNet: netRR(grossT2 - commT2, lossStop, commT2),
      commShareOfT2: grossT2 > 0 ? commT2 / grossT2 : null, // quota del guadagno lordo a T2 mangiata dalle commissioni
    };
  }
  /* R:R netto = guadagno netto a T2 / (perdita allo stop + commissioni); null se non calcolabile */
  function netRR(netGainT2, lossStop, comm) {
    const den = lossStop + comm;
    return den > 0 ? netGainT2 / den : null;
  }

  /* Importo minimo di convenienza: il piu' piccolo numero di azioni intere per cui
        commissioni (andata+ritorno a T2) <= thresholdPct% * guadagno lordo a T2.
     Soluzione esatta: la somma di due max(minimo, fissa+%) e' il massimo di 4 rette A+B*n,
     quindi la condizione e' n*(thr*g - B) >= A per ciascuna retta.
     p = { entry, t2, fx, fee, thresholdPct }
     Ritorna { never:true } se con queste commissioni non conviene mai, altrimenti { never:false, shares, amount } */
  function minConvenientAmount(p) {
    const f = normFee(p.fee), fx = p.fx;
    const e = p.entry * fx, x = p.t2 * fx, g = Math.abs(p.t2 - p.entry) * fx;
    const thr = num(p.thresholdPct) / 100;
    if (!(fx > 0) || !(e > 0) || !(g > 0)) return { never: true, na: true };
    const entryLegs = [[f.min, 0], [f.fixed, (f.pct / 100) * e]];
    const exitLegs = [[f.min, 0], [f.fixed, (f.pct / 100) * x]];
    let n = 1;
    for (const [a1, b1] of entryLegs) {
      for (const [a2, b2] of exitLegs) {
        const A = a1 + a2, B = b1 + b2, D = thr * g - B;
        if (D > EPS * Math.max(1, thr * g)) n = Math.max(n, Math.ceil(A / D - EPS));
        else if (A > EPS) return { never: true };           // la % da sola (o col minimo) supera la soglia
        // D <= 0 e A == 0: costo proporzionale pari/oltre la soglia ma senza parte fissa: vedi sotto
        else if (D < -EPS * Math.max(1, thr * g)) return { never: true };
      }
    }
    return { never: false, shares: n, amount: n * e };
  }

  /* Pilastro "costi" per un importo (stati: forte | discreto | debole | nd).
     Ritorna { stato, valore, frase }. fmtEur / fmtPct sono iniettati per tenere questo modulo senza locale. */
  function costsPillar(p) {
    const { sim, min, amount, feeUnset, thresholdPct, fmtEur, fmtPct, sharePriceEur } = p;
    if (feeUnset) {
      return { stato: "nd", valore: "commissioni non impostate",
        frase: "Imposta le commissioni del tuo broker nelle Impostazioni: senza non si può valutare se i costi pesano troppo." };
    }
    if (!sim || sim.na) return { stato: "nd", valore: "n/d", frase: "Cambio verso EUR non disponibile: costi non calcolabili." };
    if (sim.zero) {
      return { stato: "debole", valore: "0 azioni",
        frase: `L'importo non basta per comprare 1 azione (prezzo 1 azione = ${fmtEur(sharePriceEur)}).` };
    }
    const quota = sim.commShareOfT2;
    if (min.never) {
      return { stato: "debole", valore: `costi ${fmtPct(quota * 100)} del guadagno`,
        frase: `Con ${fmtEur(amount)} le commissioni si mangiano il ${fmtPct(quota * 100)} del guadagno lordo a T2; con queste commissioni non conviene mai: la parte in percentuale supera da sola la soglia del ${fmtPct(thresholdPct)}.` };
    }
    const minTxt = `servono almeno ${fmtEur(min.amount)} (${min.shares} ${min.shares === 1 ? "azione" : "azioni"})`;
    if (amount >= 2 * min.amount) {
      return { stato: "forte", valore: `costi ${fmtPct(quota * 100)} del guadagno`,
        frase: `Con ${fmtEur(amount)} le commissioni sono il ${fmtPct(quota * 100)} del guadagno lordo a T2 (soglia ${fmtPct(thresholdPct)}): costi sotto controllo, l'importo è almeno il doppio del minimo di ${fmtEur(min.amount)}.` };
    }
    if (amount >= min.amount) {
      return { stato: "discreto", valore: `costi ${fmtPct(quota * 100)} del guadagno`,
        frase: `Con ${fmtEur(amount)} le commissioni sono il ${fmtPct(quota * 100)} del guadagno lordo a T2: entro la soglia del ${fmtPct(thresholdPct)} ma vicino al minimo di ${fmtEur(min.amount)}.` };
    }
    return { stato: "debole", valore: `costi ${fmtPct(quota * 100)} del guadagno`,
      frase: `Con ${fmtEur(amount)} le commissioni si mangiano il ${fmtPct(quota * 100)} del guadagno lordo a T2 (soglia ${fmtPct(thresholdPct)}); ${minTxt}.` };
  }

  /* Risultato in EUR di un trade simulato, con importo fisso per trade e azioni intere.
     p = { amount, fee, entry, fill, x1, x2, fx, direction } (x1/x2: prezzi di uscita delle due meta';
     x1 != x2 significa che T1 e' stato raggiunto: 3 ordini). Azioni = floor(importo / ingresso previsto);
     a T1 ne esce la meta' per difetto (con 1 sola azione non si vende nulla a T1: 2 ordini).
     Ritorna { shares, gross, commissions, net }, oppure null se non calcolabile (cambio mancante). */
  function tradeResult(p) {
    const fx = p.fx;
    if (!(fx > 0) || !(p.entry > 0) || !(p.fill > 0) || !(p.x1 > 0) || !(p.x2 > 0)) return null;
    const shares = Math.floor(num(p.amount) / (p.entry * fx) + EPS);
    if (shares === 0) return { shares: 0, gross: 0, commissions: 0, net: 0 };
    const sign = p.direction === "short" ? -1 : 1;
    const first = p.x1 !== p.x2 ? Math.floor(shares / 2) : 0;
    const rest = shares - first;
    const gross = sign * fx * (first * (p.x1 - p.fill) + rest * (p.x2 - p.fill));
    const commissions = commission(shares * p.fill * fx, p.fee) + commission(first * p.x1 * fx, p.fee)
      + commission(rest * p.x2 * fx, p.fee);
    return { shares, gross, commissions, net: gross - commissions };
  }

  /* Ordinamento per classe: indice piu' basso = migliore */
  const CLASS_RANK = { setup_completo: 0, setup_con_riserve: 1, solo_osservazione: 2 };
  const classRank = (c) => (c in CLASS_RANK ? CLASS_RANK[c] : 3);

  return { normFee, feeIsUnset, commission, roundTrip, tradeResult, simulate, netRR, minConvenientAmount, costsPillar, classRank };
})();

if (typeof module !== "undefined" && module.exports) module.exports = Money;
