"""Motore di esecuzione su barre giornaliere (SPEC v3). Funzioni pure: nessuna rete, nessun file.

Il segnale nasce alla chiusura del giorno S, l'ordine vale solo per la seduta S+1. `bars` contiene le sole
sedute DOPO S (la prima e' S+1). Lo short e' calcolato cambiando segno a prezzi e livelli (massimo <-> minimo):
le regole scritte sotto per il long valgono cosi' identiche, a specchio.

Scelte dove la specifica lascia spazio:
- R e' sempre in multipli del rischio PIANIFICATO |ingresso - stop| (quello con cui si dimensiona l'ordine),
  anche se l'esecuzione e' migliore (LIMIT) o peggiore (STOP-LIMIT) del prezzo d'ingresso del setup;
- il pareggio dopo T1 e' il prezzo di esecuzione reale e vale dalla seduta successiva a quella di T1;
- un target superato in gap viene comunque pagato al prezzo del target (prudente);
- nel giorno d'ingresso con LIMIT, se l'apertura aveva gia' superato T1 nessun target conta in quella seduta;
- nel giorno d'ingresso con STOP-LIMIT eseguito sopra l'apertura, l'apertura oltre lo stop non conta (la
  posizione non esisteva ancora), ma un minimo sotto lo stop si' (ipotesi prudente).
"""
from __future__ import annotations

STATI_TRADE = ("in_attesa", "non_eseguito", "aperto", "chiuso")
ESITI = ("stop", "pareggio", "t2", "tempo")
NOTA_GAP = "gap oltre il limite"
NOTA_PREZZO = "prezzo non raggiunto"


def _result(status: str, **kw) -> dict:
    out = {"status": status, "reason": None, "note": None, "fill": None, "fill_i": None, "exit_i": None,
           "x1": None, "x2": None, "t1_hit": False, "r": None, "sessions": 0, "mfe": None, "mae": None}
    out.update(kw)
    return out


def simulate(setup: dict, opens, highs, lows, closes, max_sedute: int = 10) -> dict:
    """Esegue un setup (entry, stop, t1, t2, limit, order_type, direction) sulle sedute successive al segnale.

    Ritorna un dict: status (in_attesa | non_eseguito | aperto | chiuso), reason (stop | pareggio | t2 | tempo),
    note (perche' non eseguito), fill, fill_i/exit_i (indici in `bars`), x1/x2 (prezzo di uscita delle due
    meta'), t1_hit, r, sessions, mfe, mae (in R)."""
    n = len(opens)
    if n == 0:
        return _result("in_attesa")
    k = 1.0 if setup.get("direction", "long") == "long" else -1.0
    entry, stop, t1, t2 = (k * float(setup[x]) for x in ("entry", "stop", "t1", "t2"))
    risk = entry - stop
    if not risk > 0:
        raise ValueError("rischio nullo o stop dalla parte sbagliata")
    is_limit = setup.get("order_type", "LIMIT") == "LIMIT"
    m = min(n, max_sedute)

    def bar(i):
        o, h, lo, c = float(opens[i]), float(highs[i]), float(lows[i]), float(closes[i])
        return (o, h, lo, c) if k > 0 else (-o, -lo, -h, -c)

    o0, h0, l0, _ = bar(0)
    if is_limit:
        if not l0 <= entry:
            return _result("non_eseguito", note=NOTA_PREZZO)
        fill, at_open = min(entry, o0), o0 <= entry
    else:
        limit = k * float(setup["limit"])
        if not h0 >= entry:
            return _result("non_eseguito", note=NOTA_PREZZO)
        if o0 > limit:
            return _result("non_eseguito", note=NOTA_GAP)
        fill, at_open = max(entry, o0), o0 >= entry      # max(trigger, open) <= limite per costruzione

    cur_stop, half = stop, False
    x1 = x2 = reason = exit_i = None
    mfe = mae = 0.0
    for i in range(m):
        o, h, lo, c = bar(i)
        first = i == 0
        px = None
        if (not first or at_open) and o <= cur_stop:
            px = o                                        # gap oltre lo stop: si esce all'apertura
        elif lo <= cur_stop:
            px = cur_stop                                 # se nella barra ci sono anche target, prima lo stop
        if px is not None:
            x2 = px
            if not half:
                x1 = px
            reason, exit_i = ("pareggio" if half else "stop"), i
            if not first:
                mfe = max(mfe, o - fill)
            mae = min(mae, px - fill)
            break
        targets = not (first and is_limit and o0 >= t1)
        if targets and not half and h >= t1:
            x1, half, cur_stop = t1, True, fill
        if targets and half and h >= t2:
            x2, reason, exit_i = t2, "t2", i
            mfe, mae = max(mfe, t2 - fill), min(mae, lo - fill)
            break
        mfe = max(mfe, (h if targets else max(c, fill)) - fill)
        mae = min(mae, lo - fill)
        if i == max_sedute - 1:
            x2, reason, exit_i = c, "tempo", i
            if not half:
                x1 = c
    closed = exit_i is not None
    r = None
    if closed:
        r = 0.5 * (x1 - fill) / risk + 0.5 * (x2 - fill) / risk
    back = lambda v: None if v is None else k * v
    return _result("chiuso" if closed else "aperto", reason=reason, fill=back(fill), fill_i=0, exit_i=exit_i,
                   x1=back(x1), x2=back(x2), t1_hit=half, r=r, sessions=(exit_i + 1) if closed else m,
                   mfe=mfe / risk, mae=mae / risk)


def simulate_frame(setup: dict, bars, max_sedute: int = 10) -> dict:
    """Come `simulate`, con un DataFrame OHLC (sole sedute successive al segnale)."""
    return simulate(setup, bars["Open"].to_numpy(), bars["High"].to_numpy(), bars["Low"].to_numpy(),
                    bars["Close"].to_numpy(), max_sedute)
