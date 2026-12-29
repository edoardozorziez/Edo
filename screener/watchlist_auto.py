"""Esito automatico delle schede della watchlist (SPEC v5): che cosa e' successo a ogni scheda.

Le regole di esecuzione sono quelle del diario (`intraday.replay`), e cosi' calendario di borsa, frazionamenti e
"esiti chiusi congelati" (`journal`). Qui c'e' solo: tradurre una scheda in un ordine (teorico o reale), calcolare
gli euro e scrivere la diagnosi. Funzioni pure tranne `run`/`main`.

Il repository con le schede e' privato: nei log si stampano solo conteggi, mai titoli o note.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from . import journal as J
from .config import ROOT, load_settings
from .indicators import wilder_atr
from .intraday import ROME, Fetcher, replay
from .report import sanitize
from .simulator import NOTA_GAP

NOME_FILE = "automatico.json"
FINALI = ("chiuso", "non_eseguito")
TICKER = re.compile(r"^[A-Za-z0-9^][A-Za-z0-9.^=-]{0,19}$")     # finisce nel percorso della cache
SOGLIA_REALE_ATR = 0.25


def _num(x):
    ok = isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
    return float(x) if ok else None


def _pos(x):
    v = _num(x)
    return v if v is not None and v > 0 else None


def _date(x):
    try:
        return date.fromisoformat(str(x)[:10]).isoformat()
    except ValueError:
        return None


def _time(x):
    m = re.match(r"^(\d{1,2}):(\d{2})", str(x or ""))
    return f"{int(m[1]):02d}:{m[2]}" if m and int(m[1]) < 24 and int(m[2]) < 60 else None


def _it(x: float) -> str:
    return f"{x:.2f}".replace(".", ",")


# ---------------------------------------------------------------- impostazioni e denaro (come docs/money.js)
def settings_from_config(doc: dict | None) -> dict:
    """config.json del repository privato: elemento «impostazioni» (o chiavi al primo livello)."""
    doc = doc or {}
    item = next((x for x in doc.get("items") or [] if isinstance(x, dict) and x.get("id") == "impostazioni"
                 and not x.get("deleted")), None)
    s = item or doc
    fees = s.get("commissioni") if isinstance(s.get("commissioni"), dict) else {}
    return {"importo_tipico": _pos(s.get("importo_tipico")), "commissioni": fees,
            "soglia_costi": _num(s.get("soglia_costi"))}


def norm_fee(fee) -> dict:
    fee = fee if isinstance(fee, dict) else {}
    return {k: max(0.0, _num(fee.get(k)) or 0.0) for k in ("fixed", "pct", "min")}


def commission(value: float, fee: dict) -> float:
    return max(fee["min"], fee["fixed"] + fee["pct"] / 100 * value) if value > 0 else 0.0


def money(out: dict, entry: float, fx: float | None, amount: float | None, fee: dict,
          shares: float | None = None) -> dict:
    """Euro di un esito chiuso, con azioni intere (meta' a T1, per difetto), come `Money.tradeResult`."""
    res = {"importo_eur": amount, "azioni": None, "lordo_eur": None, "commissioni_eur": None, "netto_eur": None}
    fill = out.get("fill")
    if fx and fill:
        if shares:
            res["azioni"] = int(shares)
        elif amount:
            res["azioni"] = int(amount / (entry * fx) + 1e-9)
    n, x1, x2 = res["azioni"], out.get("x1"), out.get("x2")
    if out.get("status") != "chiuso" or not n or x1 is None or x2 is None:
        return res
    sign = -1 if out.get("direzione") == "short" else 1
    first = n // 2 if x1 != x2 else 0
    rest = n - first
    gross = sign * fx * (first * (x1 - fill) + rest * (x2 - fill))
    comm = sum(commission(q * px * fx, fee) for q, px in ((n, fill), (first, x1), (rest, x2)))
    res.update(lordo_eur=round(gross, 2), commissioni_eur=round(comm, 2), netto_eur=round(gross - comm, 2))
    return res


# ---------------------------------------------------------------- dalla scheda all'ordine
def theory_copy(do: dict) -> bool:
    """I campi «Esegui» sono la copia non confermata dell'esito teorico («Usa questi dati»): non sono un'operazione."""
    a = do.get("auto")
    return bool(isinstance(a, dict) and a.get("modo") == "teorico" and not a.get("confermato")
                and do.get("prezzo_ingresso") == a.get("prezzo_ingresso")
                and do.get("data_ingresso") == a.get("data_ingresso"))


def order_from_card(card: dict) -> tuple[dict | None, str | None]:
    """(ordine, None) oppure (None, motivo per cui la scheda si ignora)."""
    if card.get("stato") == "scartata":
        return None, "scheda scartata"
    plan, do, origin = card.get("plan") or {}, card.get("do") or {}, card.get("origine") or {}
    ticker = str(card.get("ticker") or "")
    if not TICKER.match(ticker):
        return None, "ticker mancante o non valido"
    entry, stop, t1, t2 = (_pos(plan.get(k)) for k in ("ingresso", "stop", "t1", "t2"))
    missing = [n for n, v in (("ingresso", entry), ("stop", stop), ("T1", t1), ("T2", t2)) if v is None]
    if missing:
        return None, "nel piano mancano: " + ", ".join(missing)
    direction = plan.get("direzione")
    if direction not in ("long", "short"):
        direction = "short" if stop > entry else "long"
    k = 1 if direction == "long" else -1
    if not (k * stop < k * entry < k * t1 <= k * t2):
        return None, "livelli incoerenti: per un long deve essere stop < ingresso < T1 ≤ T2 (short al contrario)"
    avvisi = []
    order_type = "STOP-LIMIT" if "STOP" in str(plan.get("order_type") or "").upper() else "LIMIT"
    limit = _pos(plan.get("limite"))
    if order_type == "STOP-LIMIT" and limit is None:
        limit = entry * (10 if k > 0 else 0.1)
        avvisi.append("prezzo limite non indicato: si assume eseguito a qualsiasi prezzo di apertura")

    o = {"ticker": ticker, "region": card.get("region"), "direction": direction, "order_type": order_type,
         "entry": entry, "limit": limit, "stop": stop, "t1": t1, "t2": t2, "modo": "teorico", "ora": None,
         "fill": None, "shares": None, "avvisi": avvisi}
    if o["region"] not in J.REGIONS:
        return None, "mercato della scheda non riconosciuto"
    real_px, real_day = _pos(do.get("prezzo_ingresso")), _date(do.get("data_ingresso"))
    if real_px and real_day and not theory_copy(do):
        if not (k * stop < k * real_px < k * t1):
            return None, "ingresso reale fuori dall'intervallo stop–T1 del piano: controlla i numeri"
        o.update(modo="reale", date=real_day, fill=real_px, ora=_time(do.get("ora_ingresso")),
                 shares=_pos(do.get("azioni")))
    else:
        if (real_px or real_day) and not theory_copy(do):
            avvisi.append("ingresso reale incompleto (servono data e prezzo): esito teorico")
        o["date"] = _date(plan.get("valido_dal")) or _date(plan.get("data_piano")) or _date(origin.get("scan_date"))
        if not o["date"]:
            return None, "manca la data del piano"
    return o, None


def fingerprint(o: dict) -> str:
    """Cambia solo se cambiano i dati che decidono l'esito: altrimenti un esito chiuso resta com'e'."""
    keys = ("ticker", "region", "modo", "date", "ora", "fill", "direction", "order_type", "limit", "entry", "stop",
            "t1", "t2")
    return hashlib.sha1(json.dumps([o[k] for k in keys]).encode()).hexdigest()[:12]


# ---------------------------------------------------------------- esecuzione
def _atr(card: dict, df: pd.DataFrame, day: str, factor: float):
    snap = _pos(((card.get("origine") or {}).get("snapshot") or {}).get("atr"))
    if snap:
        return snap * factor
    past = df[df.index <= pd.Timestamp(day)]
    if len(past) < 15:
        return None
    return _pos(float(wilder_atr(past["High"], past["Low"], past["Close"]).iloc[-1]))


def _after_purchase(o: dict, day: str, fetcher: Fetcher | None):
    """Barre intraday della seduta d'ingresso dal momento dell'acquisto (ora italiana): (intervallo, righe)."""
    if fetcher is None or not o["ora"]:
        return None
    bought = datetime.fromisoformat(f"{o['date']}T{o['ora']}").replace(tzinfo=ROME)
    for iv, step in (("5m", 5), ("1h", 60)):
        if not fetcher.available(iv, day):
            continue
        rows = fetcher.sessions(o["ticker"], iv, day).get(day)
        if not rows:
            continue
        rows = [r for r in sorted(rows, key=lambda r: r[0]) if r[0] + timedelta(minutes=step) > bought]
        if rows:                                  # la prima barra parte dal prezzo pagato
            t, _, h, lo, c = rows[0]
            px = o["fill"]
            rows[0] = (t, px, max(h, px), min(lo, px), c)
            return iv, rows
    return None


def play(o: dict, df: pd.DataFrame, max_sedute: int, fetcher: Fetcher | None) -> dict:
    """Riesegue l'ordine sulle barre concluse. `df` e' gia' limitato all'ultima seduta chiusa."""
    real = o["modo"] == "reale"
    start = pd.Timestamp(o["date"])
    bars = df[df.index >= start] if real else df[df.index > start]
    days = [d.strftime("%Y-%m-%d") for d in bars.index]
    opens, highs, lows, closes = (bars[k].to_numpy(dtype=float).copy() for k in ("Open", "High", "Low", "Close"))
    provider = fetcher.provider(o["ticker"], days) if fetcher else None
    avvisi = []
    if real and not days:
        return {"status": "aperto", "reason": None, "fill": o["fill"], "fill_date": o["date"], "exit_date": None,
                "x1": None, "x2": None, "t1_hit": False, "r": None, "r_max": None, "sessions": 0, "mfe": 0.0,
                "mae": 0.0, "ambigua": 0, "risoluzione": None, "note": None,
                "eventi": [{"tipo": "ingresso", "prezzo": o["fill"], "seduta": o["date"], "data": o["date"],
                            "ora": o["ora"], "ora_borsa": None, "barra": None}],
                "avvisi": ["la seduta d'ingresso non è ancora chiusa"]}
    if real:
        px = o["fill"]
        if not lows[0] * 0.98 <= px <= highs[0] * 1.02:
            avvisi.append("il prezzo d'ingresso è fuori dai prezzi di quella seduta: controllalo")
        first = _after_purchase(o, days[0], fetcher)
        if first:
            rows = first[1]
            opens[0], closes[0] = px, rows[-1][4]
            highs[0], lows[0] = max(r[2] for r in rows), min(r[3] for r in rows)
        else:        # ora ignota: prudente, lo stop conta, i target solo se la chiusura li conferma
            opens[0], highs[0], lows[0] = px, max(px, closes[0]), min(px, lows[0])
            avvisi.append("seduta d'ingresso senza orario dell'acquisto: stima prudente (lo stop conta per tutta la "
                          "seduta, i target solo se confermati dalla chiusura)")
        base = provider

        def provider(i, ambiguous, _base=base):       # noqa: F811
            if i == 0:
                return [first] if first else []
            return _base(i, ambiguous) if _base else []
    setup = {k: o[k] for k in ("direction", "order_type", "entry", "limit", "stop", "t1", "t2")}
    res = replay(setup, opens, highs, lows, closes, max_sedute=max_sedute, days=days, intraday=provider,
                 orari=fetcher is not None, open_fill=o["fill"] if real else None)
    out = {k: (round(v, 4) if isinstance(v := res[k], float) else v)
           for k in ("status", "reason", "note", "fill", "x1", "x2", "t1_hit", "r", "r_max", "sessions", "mfe", "mae",
                     "ambigua", "risoluzione", "eventi")}
    day = lambda i: None if i is None else days[i]
    out["fill_date"], out["exit_date"] = day(res["fill_i"]) if "fill_i" in res else None, day(res.get("exit_i"))
    if real:
        out["fill_date"] = days[0]
        entry_ev = out["eventi"][0]
        entry_ev.update(data=o["date"], ora=o["ora"], ora_borsa=None, barra=None)
    out["avvisi"] = avvisi
    return out


# ---------------------------------------------------------------- diagnosi
def diagnose(o: dict, out: dict, df: pd.DataFrame, atr: float | None) -> list[dict]:
    """Esito del METODO (non gli errori personali, che l'utente indica in «Agisci»)."""
    d: list[dict] = []
    add = lambda code, text: d.append({"codice": code, "testo": text})
    k = 1 if o["direction"] == "long" else -1
    entry, fill, status, reason = o["entry"], out.get("fill"), out.get("status"), out.get("reason")
    risk = abs(entry - o["stop"])
    if status == "non_eseguito":
        if out.get("note") == NOTA_GAP:
            add("gap_oltre_limite", "L'apertura ha superato il prezzo limite: ordine non eseguito (gap).")
            return d
        after = df[df.index > pd.Timestamp(o["date"])]
        if len(after):
            bar = after.iloc[0]
            up = (o["order_type"] == "STOP-LIMIT") == (k > 0)          # per eseguire il prezzo doveva salire
            gap = max(0.0, entry - float(bar["High"]) if up else float(bar["Low"]) - entry)
            text = f"Il prezzo non è arrivato all'ingresso: mancava lo {_it(100 * gap / entry)}%"
            add("non_raggiunto", text + (f" ({_it(gap / atr)} ATR)." if atr else "."))
        return d
    if not fill:
        return d
    if o["modo"] == "teorico" and abs(fill - entry) > max(0.005, entry * 1e-4):
        better = k * (fill - entry) < 0
        add("ingresso_in_gap", f"Eseguito all'apertura a {_it(fill)}, prezzo {'migliore' if better else 'peggiore'} "
                               f"dell'ingresso previsto ({_it(entry)}).")
    if o["modo"] == "reale" and atr and abs(fill - entry) > SOGLIA_REALE_ATR * atr:
        slip = k * (fill - entry) / risk
        add("reale_diverso", f"Ingresso reale {_it(fill)} contro {_it(entry)} del piano: slittamento di "
                             f"{_it(abs(slip))} R {'a sfavore' if slip > 0 else 'a favore'}.")
    if status != "chiuso":
        return d
    if reason == "stop":
        if (out.get("sessions") or 99) <= 2:
            add("stop_prima_seduta", "Stop già nella seduta d'ingresso o in quella dopo: possibile falsa rottura.")
        if (out.get("mfe") or 0) >= 1:
            add("favorevole_poi_stop", f"Era arrivato a +{_it(out['mfe'])} R prima di tornare allo stop.")
    elif reason == "pareggio":
        add("t1_poi_pareggio", "T1 raggiunto, poi il resto è uscito a pareggio.")
    elif reason == "t2":
        add("t2_raggiunto", "Raggiunto il secondo obiettivo (T2).")
    elif reason == "tempo":
        r = out.get("r") or 0
        add("tempo_scaduto", f"Uscita a tempo dopo {out.get('sessions')} sedute con "
                             f"{'+' if r >= 0 else '−'}{_it(abs(r))} R.")
    return d


# ---------------------------------------------------------------- una scheda
def ignored(reason: str, now: str) -> dict:
    return {"status": "ignorata", "motivo": reason, "diagnosi": [], "eventi": [], "avvisi": [], "aggiornato": now}


def _waiting(o: dict, key: str, status: str, note: str, now: str) -> dict:
    return {"status": status, "modo": o["modo"], "chiave": key, "date": o["date"], "direzione": o["direction"],
            "note": note, "diagnosi": [], "eventi": [], "avvisi": o["avvisi"], "aggiornato": now}


def evaluate(card: dict, old: dict | None, data: dict[str, pd.DataFrame], settings: dict, now_utc: datetime,
             fetcher: Fetcher | None = None, calendars: dict | None = None, fx_rates: dict | None = None,
             max_sedute: int = 10) -> dict:
    """Esito di una scheda. `old` = esito precedente (congelato se chiuso e la scheda non e' cambiata)."""
    now = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    o, why = order_from_card(card)
    if o is None:
        return ignored(why, now)
    key = fingerprint(o)
    if old and old.get("chiave") != key:
        old = None
    plan, origin = card.get("plan") or {}, card.get("origine") or {}
    fx = _pos(origin.get("fx_eur")) or (1.0 if card.get("currency") == "EUR" else
                                        _pos((fx_rates or {}).get(card.get("currency"))))
    amount = _pos(plan.get("importo_eur")) or settings.get("importo_tipico")
    fee = norm_fee(settings.get("commissioni", {}).get(o["region"]))
    unset = not any(fee.values())
    frozen = bool(old and old.get("status") in FINALI)

    def with_money(out: dict, entry: float) -> dict:
        out.update(money(out, entry, fx, amount, fee, o["shares"]))
        avvisi = [a for a in out.get("avvisi") or [] if not a.startswith(("commissioni", "importo", "cambio"))]
        if not fx:
            avvisi.append("cambio verso EUR non disponibile: solo R")
        elif not amount and not o["shares"]:
            avvisi.append("importo non indicato (né nella scheda né nelle impostazioni): solo R")
        elif unset:
            avvisi.append("commissioni non impostate per questo mercato: euro al lordo")
        out["avvisi"], out["commissioni_mancanti"] = avvisi, unset
        return out

    def keep_old() -> dict:
        kept = dict(old)
        # euro mancanti o senza commissioni: si completano dai prezzi congelati
        if kept.get("status") == "chiuso" and (kept.get("netto_eur") is None
                                              or (kept.get("commissioni_mancanti") and not unset)):
            with_money(kept, kept.get("entry") or o["entry"])
        return kept

    if frozen and not (old["status"] == "chiuso" and J._missing_times(old)
                       and (now_utc.date() - date.fromisoformat(old["date"])).days <= 55):
        return keep_old()

    df = data.get(o["ticker"])
    if df is None or not len(df):
        return dict(old) if old else _waiting(o, key, "dati_mancanti", "prezzi non disponibili per questo titolo", now)
    limit = pd.Timestamp(J.last_complete_date(o["region"], now_utc))
    snap = origin.get("snapshot") or {}
    factor = J._split_factor({"price": _pos(snap.get("price")), "date": _date(origin.get("scan_date")) or o["date"]}, df)
    lv = dict(o)
    if factor != 1.0:
        for k in ("entry", "limit", "stop", "t1", "t2"):
            if lv[k] is not None:
                lv[k] = round(lv[k] * factor, 6)
        day = pd.Timestamp(o["date"])
        if o["fill"] and day in df.index:     # prezzo reale nella vecchia o nella nuova scala?
            row = df.loc[day]
            if row["Low"] * 0.98 <= o["fill"] * factor <= row["High"] * 1.02:
                lv["fill"] = round(o["fill"] * factor, 6)
                lv["shares"] = o["shares"] / factor if o["shares"] else None
                o["shares"] = lv["shares"]
        lv["avvisi"] = o["avvisi"] + ["livelli riscalati per frazionamento"]

    if not frozen and calendars is not None:
        start = o["date"] if o["modo"] == "teorico" else (date.fromisoformat(o["date"]) - timedelta(days=1)).isoformat()
        gaps = J.missing_sessions({"date": start, "max_sedute": max_sedute}, df,
                                  calendars.get(J.benchmark_for(o["ticker"]) or ""), limit)
        if gaps:       # senza la barra di una seduta non si sa cosa e' successo
            late = (now_utc.date() - date.fromisoformat(gaps[0])).days > J.GIORNI_ATTESA_DATI
            note = f"mancano i dati del {gaps[0]}" + ("" if late else ": riprovo al prossimo aggiornamento")
            if old and old.get("status") != "in_attesa":
                return {**old, "note": note, "aggiornato": now}
            return _waiting(o, key, "dati_mancanti" if late else "in_attesa", note, now)

    done = df[df.index <= limit]
    res = play(lv, done, max_sedute, fetcher)
    atr = _atr(card, df, o["date"], factor)
    out = {"modo": o["modo"], "chiave": key, "date": o["date"], "direzione": o["direction"], "entry": lv["entry"],
           **res, "avvisi": lv["avvisi"] + res["avvisi"], "aggiornato": now}
    out["diagnosi"] = diagnose(lv, out, done, atr)
    if frozen:                                   # solo per aggiungere orari, mai per cambiare la storia
        return {**out, **{k: old.get(k) for k in ("importo_eur", "azioni", "lordo_eur", "commissioni_eur",
                                                  "netto_eur", "commissioni_mancanti")}} \
            if J._improves(old, out) else keep_old()
    return with_money(out, lv["entry"])


def evaluate_all(cards: list, previous: dict, data: dict, settings: dict, now_utc: datetime, **kw) -> dict:
    """{id scheda: esito}. Le schede eliminate spariscono; un errore su una non ferma le altre."""
    items = {}
    for card in cards:
        if not isinstance(card, dict) or not card.get("id") or card.get("deleted"):
            continue
        old = previous.get(card["id"])
        old = old if isinstance(old, dict) and old.get("status") != "ignorata" else None
        try:
            items[card["id"]] = evaluate(card, old, data, settings, now_utc, **kw)
        except Exception as e:
            print(f"  una scheda non è stata calcolata ({type(e).__name__})", file=sys.stderr)
            items[card["id"]] = old or ignored("errore nel calcolo: controlla i numeri della scheda",
                                               now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"))
    return items


# ---------------------------------------------------------------- file e rete
def _read(path: Path, default: dict) -> dict:
    """File assente o vuoto -> default. Illeggibile -> errore: non si scrive nulla."""
    if not path.exists() or not path.read_text(encoding="utf-8").strip():
        return default
    doc = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        raise ValueError(f"{path.name}: formato non valido")
    return doc


def fx_from_scans(data_dir: Path) -> dict:
    rates = {}
    for r in J.REGIONS:
        try:
            rates.update(json.loads((data_dir / f"{r}.json").read_text(encoding="utf-8")).get("fx_to_eur") or {})
        except (OSError, ValueError):
            pass
    return rates


def run(diario: Path, cfg: dict, now_utc: datetime | None = None, download=None, fetcher: Fetcher | None = None,
        data_dir: Path = ROOT / "docs" / "data", log=print) -> dict:
    now_utc = now_utc or datetime.now(timezone.utc)
    diario = Path(diario)
    if not (diario / "watchlist.json").exists():
        raise FileNotFoundError(f"watchlist.json non trovato in {diario}")
    cards = _read(diario / "watchlist.json", {}).get("items") or []
    settings = settings_from_config(_read(diario / "config.json", {}))
    previous = _read(diario / NOME_FILE, {}).get("items") or {}

    need: dict[str, str] = {}                      # ticker -> prima data che serve
    for card in cards:
        if not isinstance(card, dict) or card.get("deleted"):
            continue
        o, _ = order_from_card(card)
        if o is None:
            continue
        old = previous.get(card.get("id")) or {}
        done = old.get("chiave") == fingerprint(o) and old.get("status") in FINALI and not (
            old["status"] == "chiuso" and J._missing_times(old))
        if not done:
            need[o["ticker"]] = min(need.get(o["ticker"], o["date"]), o["date"])

    data, calendars = {}, None
    if need:
        if download is None:
            from .data import download_ohlcv as download
            fetcher = fetcher or Fetcher(today=now_utc.date(), log=log)
        start = (date.fromisoformat(min(need.values())) - timedelta(days=60)).isoformat()
        data, errors = download(sorted(need), cfg, log=lambda *_: None, start=start)
        if not data:
            raise RuntimeError("nessun prezzo scaricato (rete o Yahoo non disponibili): non scrivo nulla")
        for t in data:
            data[t].index = pd.DatetimeIndex(data[t].index).normalize()
        benches = sorted({b for t in need if (b := J.benchmark_for(t))})
        try:
            got, _ = download(benches, cfg, log=lambda *_: None, start=start)
            calendars = {b: pd.DatetimeIndex(got[b].index).normalize() for b in benches if b in got}
        except Exception as e:
            log(f"  calendario di borsa non disponibile ({type(e).__name__})")

    items = evaluate_all(cards, previous, data, settings, now_utc, fetcher=fetcher, calendars=calendars,
                         fx_rates=fx_from_scans(data_dir), max_sedute=cfg["simulator"]["max_sedute"])
    doc = {"version": 1, "updated_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"), "items": items}
    tmp = diario / (NOME_FILE + ".tmp")
    tmp.write_text(json.dumps(sanitize(doc), ensure_ascii=False, indent=1, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(diario / NOME_FILE)
    counts: dict[str, int] = {}
    for x in items.values():
        counts[x["status"]] = counts.get(x["status"], 0) + 1
    log(f"esiti: {len(items)} schede " + json.dumps(counts, ensure_ascii=False))
    return doc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Esito automatico delle schede della watchlist")
    ap.add_argument("--diario", required=True, help="cartella del repository privato")
    ap.add_argument("--config")
    a = ap.parse_args(argv)
    try:
        run(Path(a.diario), load_settings(a.config))
    except Exception as e:
        print(f"esiti non aggiornati: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    return 0
