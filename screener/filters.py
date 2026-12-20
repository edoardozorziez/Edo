"""Gli 8 filtri (corso p.16-17, adattati). Ogni filtro -> {ok: True|False|None, value, note}. None = n/d."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from .indicators import nearest_barrier

FILTER_KEYS = ["prezzo", "gap", "float", "notizia", "pattern", "volume", "spazio", "giorni_caldi"]
TECH_KEYS = ["prezzo", "gap", "pattern", "volume", "spazio", "giorni_caldi"]  # senza fondamentali


def _f(ok, value=None, note=""):
    return {"ok": ok, "value": value, "note": note}


def f_prezzo(price: float, fx_usd: float | None, cfg: dict) -> dict:
    lo, hi = cfg["filters"]["price_usd"]
    if fx_usd is None or price is None or np.isnan(price):
        return _f(None, None, "n/d: cambio non disponibile")
    p = price * fx_usd
    return _f(lo <= p <= hi, round(float(p), 2), f"prezzo in USD, range {lo}-{hi}")


def f_gap(cat: dict | None, cfg: dict) -> dict:
    thr = cfg["catalyst"]["threshold_pct"]
    if cat is None:
        return _f(False, None, f"nessuna sessione con |gap| o |var| >= {thr}% negli ultimi {cfg['catalyst']['lookback']} giorni")
    return _f(True, cat["gap_pct"] if abs(cat["gap_pct"]) >= abs(cat["change_pct"]) else cat["change_pct"],
              f"catalizzatore del {cat['date']}: gap {cat['gap_pct']:+.2f}%, var {cat['change_pct']:+.2f}%")


def f_float(fund: dict | None, cfg: dict) -> dict:
    lo, hi = cfg["filters"]["float_m"]
    if not fund:
        return _f(None, None, "n/d: fondamentali non disponibili")
    fl, so = fund.get("float_shares"), fund.get("shares_outstanding")
    note = f"milioni di azioni, range {lo}-{hi}"
    if _num(fl):
        v = fl / 1e6
    elif _num(so):
        v, note = so / 1e6, f"da outstanding; {note}"
    else:
        return _f(None, None, "n/d: float non disponibile")
    return _f(lo <= v <= hi, round(float(v), 1), note)


def _num(x) -> bool:
    return x is not None and isinstance(x, (int, float, np.integer, np.floating)) and not np.isnan(x) and x > 0


def _to_date(x) -> date | None:
    if x is None:
        return None
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    try:
        return pd.Timestamp(x).date()
    except Exception:
        return None


def f_notizia(cat: dict | None, fund: dict | None, cfg: dict) -> dict:
    if cat is None:
        return _f(False, None, "nessun catalizzatore")
    days = cfg["filters"]["news_days_before"]
    cdate = _to_date(cat["date"])
    edates = None if not fund else fund.get("earnings_dates")
    if edates is None:
        return _f(None, None, "n/d: date earnings non disponibili; verifica notizia su Investing")
    for e in edates:
        d = _to_date(e)
        if d and cdate - timedelta(days=days) <= d <= cdate:
            return _f(True, d.isoformat(), f"earnings del {d.isoformat()} (entro {days} giorni dal catalizzatore)")
    if cat["rvol"] is not None and cat["rvol"] >= cfg["filters"]["rvol_min"]:
        return _f(None, None, "verifica notizia su Investing")
    return _f(False, None, "nessun earnings vicino e volume del catalizzatore non eccezionale")


def f_pattern(ind: pd.DataFrame, cat: dict | None, cfg: dict) -> dict:
    if cat is None:
        return _f(False, None, "nessun catalizzatore")
    top = cfg["filters"]["pattern_top"]
    i = cat["pos"]
    row = ind.iloc[i]
    pos = row["pos"]
    if np.isnan(pos):
        return _f(None, None, "n/d: candela senza range")
    long = cat["direction"] == "long"
    close_ok = pos >= top - 1e-9 if long else pos <= round(1 - top, 9) + 1e-9
    body = abs(row["Close"] - row["Open"])
    after = ind["Close"].iloc[i + 1:]
    r = cfg["filters"]["retrace_max"]
    if long:
        level = row["Close"] - r * body
        retr_ok = bool((after >= level).all()) if len(after) else True
    else:
        level = row["Close"] + r * body
        retr_ok = bool((after <= level).all()) if len(after) else True
    ok = bool(close_ok and retr_ok)
    note = (f"chiusura a {pos:.2f} del range ({'>=' if long else '<='} {top if long else round(1 - top, 2)}: "
            f"{'ok' if close_ok else 'no'}); ritracciamento oltre {int(r * 100)}% del corpo: {'no' if retr_ok else 'si'}")
    return _f(ok, round(float(pos), 2), note)


def f_volume(cat: dict | None, cfg: dict) -> dict:
    if cat is None:
        return _f(False, None, "nessun catalizzatore")
    if cat["rvol"] is None:
        return _f(None, None, "n/d: media volumi non disponibile")
    m = cfg["filters"]["rvol_min"]
    return _f(cat["rvol"] >= m, cat["rvol"], f"RVOL del catalizzatore (soglia {m})")


def f_spazio(levels: dict, close: float, atr: float, cat: dict | None, cfg: dict) -> dict:
    if cat is None:
        return _f(None, None, "n/d: direzione non definita (nessun catalizzatore)")
    if np.isnan(atr) or atr <= 0:
        return _f(None, None, "n/d: ATR non disponibile")
    direction = cat["direction"]
    val, name = nearest_barrier(levels, close, direction)
    m = cfg["filters"]["space_atr"]
    if val is None:
        return _f(True, None, "nessuna resistenza sopra (massimi)" if direction == "long"
                  else "nessun supporto sotto (minimi)")
    dist = abs(val - close) / atr
    kind = "resistenza" if direction == "long" else "supporto"
    return _f(dist >= m, round(float(dist), 2), f"{kind} piu' vicina: {name} {val:.2f}, distanza in ATR (soglia {m})")


def f_giorni_caldi(ind: pd.DataFrame, cfg: dict) -> dict:
    h = cfg["filters"]["hot_days"]
    chg = ind["chg_pct"].iloc[-h["lookback"]:]
    n = int((chg.abs() >= h["threshold_pct"] - 1e-9).sum())
    return _f(n >= h["min_count"], n, f"sessioni con |var| >= {h['threshold_pct']}% nelle ultime {h['lookback']} (minimo {h['min_count']})")


def evaluate_filters(ind: pd.DataFrame, cat: dict | None, levels: dict, cfg: dict,
                     fx_usd: float | None, fund: dict | None = None) -> dict:
    last = ind.iloc[-1]
    return {
        "prezzo": f_prezzo(float(last["Close"]), fx_usd, cfg),
        "gap": f_gap(cat, cfg),
        "float": f_float(fund, cfg),
        "notizia": f_notizia(cat, fund, cfg),
        "pattern": f_pattern(ind, cat, cfg),
        "volume": f_volume(cat, cfg),
        "spazio": f_spazio(levels, float(last["Close"]), float(last["atr"]), cat, cfg),
        "giorni_caldi": f_giorni_caldi(ind, cfg),
    }


def score_of(filters: dict, keys=None) -> int:
    keys = keys or FILTER_KEYS
    return sum(1 for k in keys if filters[k]["ok"] is True)
