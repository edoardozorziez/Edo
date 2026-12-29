"""Chi e' arrivato prima: stop o target? (SPEC v4 A).

La barra giornaliera dice quali prezzi sono stati toccati, non in che ordine. Qui ogni seduta viene "giocata" su
tutti gli ordini possibili dei prezzi (prima il massimo o prima il minimo, con un ritorno indietro): se gli ordini
portano a risultati diversi la seduta e' AMBIGUA. In quel caso si usano le barre intraday (5 minuti o 1 ora), in
ordine di tempo e con le stesse regole; se non ci sono, non tornano con la barra giornaliera o una singola barra
intraday e' a sua volta ambigua, si registra il caso PEGGIORE (ipotesi prudente) e si conserva anche il migliore
(`r_max`): il risultato vero sta in mezzo.

Differenza dal motore giornaliero v3 (`simulator.simulate`, invariato): qui lo stop a pareggio vale SUBITO dopo
T1, anche nella stessa seduta (l'utente sposta lo stop appena incassa la meta'), e un target "forse toccato prima
dell'ingresso" non viene dato per buono.

Prima parte: funzioni pure. In fondo, separate, le funzioni che scaricano le barre da Yahoo (cache in .cache/).
"""
from __future__ import annotations

import pickle
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import NamedTuple
from zoneinfo import ZoneInfo

from .config import ROOT
from .simulator import simulate

ROME = ZoneInfo("Europe/Rome")
# codice di ambiguita' di un'operazione
AMB_NESSUNA, AMB_RISOLTA, AMB_BARRA, AMB_DATI, AMB_VECCHIA = 0, 1, 2, 3, 4
# giorni di calendario (con un margine) entro cui Yahoo fornisce le barre intraday
MAX_GIORNI = {"5m": 59, "1h": 729}


class _State(NamedTuple):
    pos: str                    # wait | open | done
    half: bool
    x1: float | None
    x2: float | None
    reason: str | None
    exit_i: int | None
    events: tuple = ()          # (tipo, prezzo, indice seduta, istante|None, intervallo|None)
    mfe: float = 0.0
    mae: float = 0.0

    @property
    def key(self):
        return self[:6]


class _Levels(NamedTuple):
    entry: float
    stop: float
    t1: float
    t2: float
    fill: float
    is_limit: bool


def _paths(o, h, lo, c):
    """Ordini possibili dei prezzi dentro una barra: bastano gli estremi, con un eventuale ritorno."""
    return ((o, h, lo, c), (o, lo, h, c), (o, h, lo, h, c), (o, lo, h, lo, c))


def _walk(st: _State, lv: _Levels, path, i: int, ts, interval) -> _State:
    """Percorre una sequenza di prezzi (long; lo short arriva gia' cambiato di segno). Il primo punto e'
    l'apertura (puo' essere un gap), poi il prezzo si muove con continuita'."""
    pos, half, x1, x2, reason, exit_i, events, mfe, mae = st
    ev = list(events)

    def event(kind, price):
        ev.append((kind, price, i, ts, interval))

    prev = None
    for p in path:
        if pos == "done":
            break
        gap = prev is None
        up, down = gap or p > prev, gap or p < prev
        prev = p
        if pos == "wait":
            if not (p <= lv.entry if lv.is_limit else p >= lv.entry):
                continue
            pos = "open"
            event("ingresso", lv.fill)
        cur_stop = lv.fill if half else lv.stop
        if down and p <= cur_stop:
            price = p if gap else cur_stop
            x2, x1 = price, (x1 if half else price)
            reason = "pareggio" if half else "stop"
            pos, exit_i = "done", i
            event(reason, price)
            mae = min(mae, price - lv.fill)
            break
        if up and not half and p >= lv.t1:
            x1, half = lv.t1, True
            event("t1", lv.t1)
        if up and half and p >= lv.t2:
            x2, reason, pos, exit_i = lv.t2, "t2", "done", i
            event("t2", lv.t2)
            mfe = max(mfe, lv.t2 - lv.fill)
            break
        mfe, mae = max(mfe, p - lv.fill), min(mae, p - lv.fill)
    return _State(pos, half, x1, x2, reason, exit_i, tuple(ev), mfe, mae)


def _bar_outcomes(st: _State, lv: _Levels, bar, i, ts=None, interval=None) -> list[_State]:
    """Stati distinti raggiungibili con una barra, al variare dell'ordine dei prezzi."""
    if st.pos == "done":
        return [st]
    out: dict = {}
    for path in _paths(*bar):
        s = _walk(st, lv, path, i, ts, interval)
        out.setdefault(s.key, s)
    return list(out.values())


def _dedup(states) -> list[_State]:
    out: dict = {}
    for s in states:
        out.setdefault(s.key, s)
    return list(out.values())


def _consistent(rows, daily, lv: _Levels) -> bool:
    """Le barre intraday devono toccare gli stessi livelli della barra giornaliera, altrimenti non ci si fida."""
    if not rows:
        return False
    _, h, lo, _ = daily
    hi_i, lo_i = max(r[2] for r in rows), min(r[3] for r in rows)
    return all((h >= x) == (hi_i >= x) and (lo <= x) == (lo_i <= x)
               for x in (lv.entry, lv.stop, lv.t1, lv.t2, lv.fill))


def _signed_rows(rows, k, daily_open) -> list[tuple]:
    out = []
    for ts, o, h, lo, c in sorted(rows, key=lambda r: r[0]):
        o, h, lo, c = float(o), float(h), float(lo), float(c)
        out.append((ts, o, h, lo, c) if k > 0 else (ts, -o, -lo, -h, -c))
    if out:                       # l'apertura ufficiale e' quella giornaliera (asta di apertura)
        ts, _, h, lo, c = out[0]
        out[0] = (ts, daily_open, max(h, daily_open), min(lo, daily_open), c)
    return out


def _play_intraday(states, lv, rows, i, interval) -> list[list[_State]]:
    """Per ogni stato di partenza, gli stati possibili dopo tutte le barre intraday della seduta."""
    result = []
    for start in states:
        live = [start]
        for ts, *bar in rows:
            live = _dedup(s for st in live for s in _bar_outcomes(st, lv, bar, i, ts, interval))
        result.append(live)
    return result


def event_out(tipo: str, price: float, seduta: str | None, ts: datetime | None, interval: str | None) -> dict:
    """Evento leggibile: `data`/`ora` in ora italiana (se nota), `ora_borsa` nel fuso del mercato."""
    out = {"tipo": tipo, "prezzo": round(price, 4), "seduta": seduta, "data": seduta, "ora": None,
           "ora_borsa": None, "barra": None}
    if ts is not None:
        local = ts.astimezone(ROME)
        out.update(data=local.strftime("%Y-%m-%d"), ora=local.strftime("%H:%M"),
                   ora_borsa=ts.strftime("%H:%M"), barra=interval)
    return out


def replay(setup: dict, opens, highs, lows, closes, max_sedute: int = 10, days: list[str] | None = None,
           intraday=None, orari: bool = False, open_fill: float | None = None) -> dict:
    """Come `simulator.simulate`, ma risolvendo l'ordine dei prezzi.

    intraday(i, ambigua) -> None (seduta troppo vecchia) oppure lista di (intervallo, righe) in ordine di
    preferenza; righe = (istante con fuso, open, high, low, close). Con `orari=True` viene chiamata anche per le
    sedute non ambigue in cui succede qualcosa, per sapere a che ora. Con `open_fill` la posizione e' GIA' aperta a
    quel prezzo nella prima seduta (operazione reale dell'utente): la prima barra deve partire da `open_fill`.

    Ritorna le chiavi di `simulate` piu': r_giornaliero (motore v3), r_max (caso migliore; = r se non ci sono
    dubbi), ambigua (codice AMB_*), risoluzione (giornaliera | intraday_5m | intraday_1h | prudente),
    sedute_ambigue, sedute_risolte, eventi."""
    if open_fill is None:
        base = simulate(setup, opens, highs, lows, closes, max_sedute)
    else:
        base = {"status": "aperto", "reason": None, "note": None, "fill": float(open_fill), "r": None}
    extra = {"r_giornaliero": base["r"], "r_max": base["r"], "ambigua": AMB_NESSUNA, "risoluzione": None,
             "sedute_ambigue": 0, "sedute_risolte": 0, "eventi": []}
    if base["status"] in ("in_attesa", "non_eseguito"):
        extra["risoluzione"] = None if base["status"] == "in_attesa" else "giornaliera"
        return {**base, **extra}
    k = 1.0 if setup.get("direction", "long") == "long" else -1.0
    entry, stop, t1, t2 = (k * float(setup[x]) for x in ("entry", "stop", "t1", "t2"))
    fill = k * base["fill"]
    lv = _Levels(entry, stop, t1, t2, fill, setup.get("order_type", "LIMIT") == "LIMIT")
    risk = entry - stop
    n = min(len(opens), max_sedute)

    def daily_bar(i):
        o, h, lo, c = float(opens[i]), float(highs[i]), float(lows[i]), float(closes[i])
        return (o, h, lo, c) if k > 0 else (-o, -lo, -h, -c)

    states = [_State("wait", False, None, None, None, None) if open_fill is None else
              _State("open", False, None, None, None, None, (("ingresso", fill, 0, None, None),))]
    ambiguous = resolved = 0
    worst_code, used = AMB_NESSUNA, set()
    last = 0
    for i in range(n):
        if all(s.pos == "done" for s in states):
            break
        last = i
        bar = daily_bar(i)
        outs = [_bar_outcomes(s, lv, bar, i) for s in states]
        is_amb = any(len(o) > 1 for o in outs)
        code = None
        happens = any(len(x.events) > len(s.events) for s, o in zip(states, outs) for x in o)
        if intraday is not None and (is_amb or (orari and happens)):
            candidates = intraday(i, is_amb)
            code = AMB_VECCHIA if candidates is None else AMB_DATI
            for interval, raw in candidates or []:
                rows = _signed_rows(raw, k, bar[0])
                if not _consistent(rows, bar, lv):
                    continue
                got = _play_intraday(states, lv, rows, i, interval)
                if any(x.pos == "wait" for g in got for x in g):
                    continue
                if not is_amb:        # serve solo l'orario: il risultato deve coincidere con quello giornaliero
                    if [[x.key for x in g] for g in got] != [[x.key for x in o] for o in outs]:
                        continue
                    outs = got
                    break
                outs = got
                used.add(interval)
                code = AMB_RISOLTA if all(len(g) == 1 for g in got) else AMB_BARRA
                break
        if is_amb:
            ambiguous += 1
            if code == AMB_RISOLTA:
                resolved += 1
            else:
                worst_code = max(worst_code, AMB_DATI if code is None else code)
        states = _dedup(s for o in outs for s in o)
        if i == max_sedute - 1:                 # tempo scaduto: si esce alla chiusura
            c = bar[3]
            states = _dedup(
                s if s.pos == "done" else
                s._replace(pos="done", x1=s.x1 if s.half else c, x2=c, reason="tempo", exit_i=i,
                           events=s.events + (("tempo", c, i, None, None),))
                for s in states)

    c = daily_bar(last)[3]

    def value(s):
        a = s.x1 if (s.half or s.pos == "done") else c
        b = s.x2 if s.pos == "done" else c
        return 0.5 * (a - fill) / risk + 0.5 * (b - fill) / risk

    worst, best = min(states, key=value), max(states, key=value)
    closed = worst.pos == "done"
    back = lambda v: None if v is None else k * v
    if ambiguous == 0:
        risoluzione, ambigua = "giornaliera", AMB_NESSUNA
    elif resolved == ambiguous:
        risoluzione, ambigua = "intraday_" + ("1h" if "1h" in used else "5m"), AMB_RISOLTA
    else:
        risoluzione, ambigua = "prudente", worst_code
    day = lambda i: days[i] if days is not None else None
    return {
        "status": "chiuso" if closed else "aperto", "reason": worst.reason, "note": None, "fill": back(fill),
        "fill_i": 0, "exit_i": worst.exit_i, "x1": back(worst.x1), "x2": back(worst.x2), "t1_hit": worst.half,
        "r": value(worst) if closed else None, "sessions": worst.exit_i + 1 if closed else n,
        "mfe": worst.mfe / risk, "mae": worst.mae / risk, "r_giornaliero": base["r"],
        "r_max": value(best) if closed else None, "ambigua": ambigua, "risoluzione": risoluzione,
        "sedute_ambigue": ambiguous, "sedute_risolte": resolved,
        "eventi": [event_out(t, back(p), day(i), ts, iv) for t, p, i, ts, iv in worst.events],
    }


# ====================================================================== scaricamento (rete)
CACHE_DIR = ROOT / ".cache" / "intraday"


def frame_to_days(df) -> dict[str, list[tuple]]:
    """DataFrame intraday di Yahoo (indice con fuso del mercato) -> {seduta: [(istante, o, h, l, c)]}."""
    out: dict[str, list[tuple]] = {}
    if df is None or not len(df) or getattr(df.index, "tz", None) is None:
        return out
    d = df[["Open", "High", "Low", "Close"]].dropna()
    for ts, o, h, lo, c in zip(d.index, d["Open"], d["High"], d["Low"], d["Close"]):
        when = ts.to_pydatetime()
        out.setdefault(when.strftime("%Y-%m-%d"), []).append((when, float(o), float(h), float(lo), float(c)))
    return out


def _download(ticker: str, interval: str, today: date):
    import yfinance as yf

    start = today - timedelta(days=MAX_GIORNI[interval])
    return yf.Ticker(ticker).history(start=start.isoformat(), interval=interval, auto_adjust=False,
                                     prepost=False, timeout=30)


class Fetcher:
    """Barre intraday con cache su disco. Un errore di rete non interrompe nulla: restituisce {} e il motore
    ripiega sull'ipotesi prudente."""

    def __init__(self, cache_dir: Path = CACHE_DIR, download=_download, today: date | None = None, log=print,
                 retries: int = 2, pause_s: float = 2.0):
        self.cache_dir, self.download, self.log = Path(cache_dir), download, log
        self.today = today or datetime.now(timezone.utc).date()
        self.retries, self.pause_s = retries, pause_s
        self.memory: dict[tuple, dict] = {}
        self.failed: set[tuple] = set()

    def sessions(self, ticker: str, interval: str, day: str | None = None) -> dict[str, list[tuple]]:
        """{seduta: righe}. La cache su disco vale se contiene gia' `day` o se e' stata scritta da meno di 12 ore."""
        key = (ticker, interval)
        if key in self.memory:
            return self.memory[key]
        path = self.cache_dir / interval / f"{ticker}.pkl"
        try:
            if path.exists():
                with open(path, "rb") as fh:
                    got = pickle.load(fh)            # file scritto da questa classe
                fresh = time.time() - path.stat().st_mtime < 12 * 3600
                if fresh or (day is not None and got and day < max(got)):
                    self.memory[key] = got
                    return got
        except Exception as e:
            self.log(f"  intraday {ticker}: cache illeggibile ({type(e).__name__})")
        got = {}
        for attempt in range(self.retries):
            try:
                got = frame_to_days(self.download(ticker, interval, self.today))
                if got:
                    break
            except Exception as e:
                self.log(f"  intraday {interval} {ticker}: {type(e).__name__}")
            if attempt + 1 < self.retries:
                time.sleep(self.pause_s * (attempt + 1))
        if got:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                with open(path, "wb") as fh:
                    pickle.dump(got, fh)
            except OSError as e:
                self.log(f"  intraday {ticker}: cache non scritta ({e})")
        else:
            self.failed.add(key)
        self.memory[key] = got
        return got

    def available(self, interval: str, day: str) -> bool:
        return (self.today - date.fromisoformat(day)).days <= MAX_GIORNI[interval]

    def provider(self, ticker: str, days: list[str], intervals=("5m", "1h"), scale: float = 1.0):
        """Funzione `intraday` per `replay`: prova gli intervalli nell'ordine dato (il secondo solo per le sedute
        ambigue). `scale` riporta i prezzi alla scala dei livelli (non serve, di norma)."""
        def get(i, ambiguous):
            day = days[i]
            usable = [iv for iv in intervals if self.available(iv, day)]
            if not usable:
                return None
            out = []
            for iv in (usable if ambiguous else usable[:1]):
                rows = self.sessions(ticker, iv, day).get(day)
                if rows:
                    out.append((iv, rows if scale == 1.0 else
                                [(t, o * scale, h * scale, lo * scale, c * scale) for t, o, h, lo, c in rows]))
            return out

        return get
