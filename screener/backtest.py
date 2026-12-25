"""Backtest storico: le regole dello scan (report/filters/setups/profile, nessuna copia) applicate a ogni
seduta passata usando solo i dati fino a quel giorno. Funzioni pure: la rete sta in ../backtest.py.

Due passate per titolo:
1. `candidate_days`: giorni in cui lo scan avrebbe chiesto i fondamentali (pre-candidati);
2. `signals_for`: risultato completo (come nello scan) ed esecuzione simulata sulle sedute successive.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd

from .indicators import catalyst_mask, compute
from .intraday import replay
from .profile import CLASSI, PILASTRI
from .report import analyze_technical, build_result, is_precandidate, sanitize
from .simulator import ESITI, NOTA_GAP, NOTA_PREZZO, STATI_TRADE
from .stats import full_stats

SETUPS = ("retest_13ema", "rottura_massimo")
DIRS = ("long", "short")
STATO_CODE = {"forte": "f", "discreto": "d", "debole": "x", "nd": "n"}
FIELDS = ["data", "ticker", "setup", "direzione", "classe", "pilastri", "conformita", "stato", "R", "esito",
          "sedute", "ingresso", "stop", "t1", "t2", "eseguito", "uscita1", "uscita2", "eur", "mfe", "mae",
          "uscita_dopo_giorni", "ambigua", "r_max", "r_giornaliero"]


def signal_days(ind: pd.DataFrame, cfg: dict, start: date, min_bars: int) -> list[int]:
    """Posizioni con un catalizzatore nelle ultime `lookback` sedute, dopo `start` e con storia sufficiente."""
    m = catalyst_mask(ind["gap_pct"].to_numpy(), ind["chg_pct"].to_numpy(), cfg)
    lb = cfg["catalyst"]["lookback"]
    recent = pd.Series(m.astype(float)).rolling(lb, min_periods=1).max().to_numpy() > 0
    first = max(min_bars - 1, int(ind.index.searchsorted(pd.Timestamp(start))))
    return [t for t in range(first, len(ind)) if recent[t]]


def fx_on(series: pd.Series | None, when) -> float | None:
    """Ultimo cambio noto alla data (mai futuro)."""
    if series is None or not len(series):
        return None
    i = series.index.searchsorted(when, side="right") - 1
    return None if i < 0 else float(series.iloc[i])


def candidate_days(df: pd.DataFrame, cfg: dict, start: date, fx_usd) -> list[int]:
    """fx_usd: funzione data -> USD per 1 unita' di valuta."""
    ind = compute(df, cfg)
    out = []
    for t in signal_days(ind, cfg, start, cfg["data"]["min_bars"]):
        day = ind.iloc[:t + 1]
        tech = analyze_technical(day, cfg, fx_usd(ind.index[t]), require_setup=True)
        if is_precandidate(tech, cfg):
            out.append(t)
    return out


def fund_as_of(fund: dict | None, when: date, cfg: dict) -> dict | None:
    """Fondamentali utilizzabili a una data passata. Float: solo il valore attuale (limite dichiarato).
    Earnings: se la serie storica non arriva a coprire la finestra della notizia -> None (filtro n/d)."""
    if not fund:
        return None
    dates = fund.get("earnings_dates")
    if dates:
        window = timedelta(days=cfg["filters"]["news_days_before"] + 7)    # +7: catalizzatore fino a 5 sedute prima
        covered = date.fromisoformat(min(dates)) <= when - window
        dates = [d for d in dates if d <= when.isoformat()] if covered else None   # mai date successive
    return {**fund, "earnings_dates": dates}


def signals_at(ind: pd.DataFrame, t: int, meta: dict, cfg: dict, fx_usd: float | None, fx_eur: float | None,
               fund: dict | None) -> dict | None:
    """Risultato dello scan come sarebbe stato alla chiusura della seduta t (solo ind.iloc[:t+1])."""
    day = ind.iloc[:t + 1]
    tech = analyze_technical(day, cfg, fx_usd, require_setup=True)
    if not is_precandidate(tech, cfg):
        return None
    return build_result(meta, day, cfg, fx_usd, fund_as_of(fund, ind.index[t].date(), cfg), tech, fx_eur)


RESULT_KEYS = ("status", "reason", "note", "r", "sessions", "fill", "x1", "x2", "mfe", "mae", "ambigua",
               "r_max", "r_giornaliero", "sedute_ambigue", "sedute_risolte")


def resolve_trades(trades: list[dict], df: pd.DataFrame, cfg: dict, fetcher) -> None:
    """Rigioca con le barre a 1 ora i soli trade di un titolo che hanno sedute ambigue (modifica sul posto)."""
    ms = cfg["simulator"]["max_sedute"]
    for t in trades:
        if not t.get("sedute_ambigue"):
            continue
        a = int(df.index.searchsorted(pd.Timestamp(t["date"]), side="right"))
        bars = df.iloc[a:a + ms]
        days = [d.strftime("%Y-%m-%d") for d in bars.index]
        res = replay(t, *(bars[k].to_numpy() for k in ("Open", "High", "Low", "Close")), max_sedute=ms, days=days,
                     intraday=fetcher.provider(t["ticker"], days, intervals=("1h",)))
        t.update({k: res[k] for k in RESULT_KEYS})
        t["exit_date"] = None if res["exit_i"] is None else days[res["exit_i"]]


def signals_for(df: pd.DataFrame, meta: dict, cfg: dict, days: list[int], fx_usd, fx_eur,
                fund: dict | None) -> list[dict]:
    """Trade simulati per un titolo. fx_usd / fx_eur: funzioni data -> cambio."""
    ind = compute(df, cfg)
    ms = cfg["simulator"]["max_sedute"]
    o, h, lo, c = (ind[k].to_numpy() for k in ("Open", "High", "Low", "Close"))
    out = []
    for t in days:
        when = ind.index[t]
        eur = fx_eur(when)
        r = signals_at(ind, t, meta, cfg, fx_usd(when), eur, fund)
        if not r:
            continue
        a, b = t + 1, t + 1 + ms
        for s in r["setups"]:
            res = replay(s, o[a:b], h[a:b], lo[a:b], c[a:b], ms)     # senza barre intraday: caso prudente
            exit_date = None if res["exit_i"] is None else ind.index[a + res["exit_i"]].strftime("%Y-%m-%d")
            prof = r["profile"]
            out.append({
                "ticker": meta["ticker"], "tradingview": r["tradingview"], "currency": r["currency"],
                "region": meta.get("region"), "date": when.strftime("%Y-%m-%d"), "exit_date": exit_date,
                "setup": s["type"], "direction": s["direction"], "classe": prof["classe"],
                "pilastri": {p["id"]: p["stato"] for p in prof["pilastri"]},
                "conformita": prof["conformita_corso"]["soddisfatti"],
                "entry": s["entry"], "stop": s["stop"], "t1": s["t1"], "t2": s["t2"], "fx_eur": eur,
                "order_type": s["order_type"], "limit": s.get("limit"),
                **{k: res[k] for k in RESULT_KEYS},
            })
    return out


# ------------------------------------------------------------ formato compatto su file
def _rnd(x, sig: int = 6):
    if x is None or not np.isfinite(x):
        return None
    v = float(f"{float(x):.{sig}g}")
    return int(v) if v == int(v) else v


def _r3(x):
    return None if x is None else _rnd(round(float(x), 3))


def _differs(value, r):
    """Le colonne r_max e r_giornaliero si scrivono solo quando diverse da R (file piu' piccolo)."""
    return None if value is None or r is None or _r3(value) == _r3(r) else _r3(value)


def encode_trades(trades: list[dict]) -> tuple[list, list]:
    """-> (tickers [[ticker, tradingview, valuta]], righe secondo FIELDS)."""
    tickers, index, rows = [], {}, []
    for t in sorted(trades, key=lambda x: (x["date"], x["ticker"], x["setup"])):
        if t["ticker"] not in index:
            index[t["ticker"]] = len(tickers)
            tickers.append([t["ticker"], t["tradingview"], t["currency"]])
        gap = None
        if t["exit_date"]:
            gap = (date.fromisoformat(t["exit_date"]) - date.fromisoformat(t["date"])).days
        note_gap = t["status"] == "non_eseguito" and t.get("note") == NOTA_GAP
        esito = 1 if note_gap else (0 if t["status"] == "non_eseguito" else
                                    None if t["reason"] is None else ESITI.index(t["reason"]))
        rows.append([
            t["date"], index[t["ticker"]], SETUPS.index(t["setup"]), DIRS.index(t["direction"]),
            CLASSI.index(t["classe"]), "".join(STATO_CODE[t["pilastri"][p]] for p in PILASTRI), t["conformita"],
            STATI_TRADE.index(t["status"]), _r3(t["r"]), esito, t["sessions"],
            _rnd(t["entry"]), _rnd(t["stop"]), _rnd(t["t1"]), _rnd(t["t2"]), _rnd(t["fill"]), _rnd(t["x1"]),
            _rnd(t["x2"]), _rnd(t["fx_eur"], 4), _r3(t["mfe"]), _r3(t["mae"]), gap, t.get("ambigua", 0),
            _differs(t.get("r_max"), t["r"]), _differs(t.get("r_giornaliero"), t["r"])])
    return tickers, rows


def decode_trades(payload: dict) -> list[dict]:
    """Inverso di encode_trades (usato dai test e per i controlli)."""
    inv = {v: k for k, v in STATO_CODE.items()}
    out = []
    for row in payload["trades"]:
        d = dict(zip(payload.get("fields", FIELDS), row))
        tk = payload["tickers"][d["ticker"]]
        status = STATI_TRADE[d["stato"]]
        out.append({
            "date": d["data"], "ticker": tk[0], "tradingview": tk[1], "currency": tk[2],
            "region": payload["region"], "setup": SETUPS[d["setup"]], "direction": DIRS[d["direzione"]],
            "classe": CLASSI[d["classe"]], "pilastri": {p: inv[c] for p, c in zip(PILASTRI, d["pilastri"])},
            "conformita": d["conformita"], "status": status, "r": d["R"], "sessions": d["sedute"],
            "reason": ESITI[d["esito"]] if status == "chiuso" else None,
            "note": (NOTA_GAP if d["esito"] == 1 else NOTA_PREZZO) if status == "non_eseguito" else None,
            "entry": d["ingresso"], "stop": d["stop"], "t1": d["t1"], "t2": d["t2"], "fill": d["eseguito"],
            "x1": d["uscita1"], "x2": d["uscita2"], "fx_eur": d["eur"], "mfe": d["mfe"], "mae": d["mae"],
            "exit_date": None if d["uscita_dopo_giorni"] is None else
            (date.fromisoformat(d["data"]) + timedelta(days=d["uscita_dopo_giorni"])).isoformat(),
            "ambigua": d.get("ambigua", 0),
            "r_max": d["R"] if d.get("r_max") is None else d["r_max"],
            "r_giornaliero": d["R"] if d.get("r_giornaliero") is None else d["r_giornaliero"],
        })
    return out


def build_output(region: str, trades: list[dict], cfg: dict, anni: int, start: date, end: str,
                 counts: dict, max_ticker: int | None = None, generated_utc: str | None = None) -> dict:
    tickers, rows = encode_trades(trades)
    return sanitize({
        "format": 1,
        "region": region,
        "generated_utc": generated_utc or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "params": {"anni": anni, "max_sedute": cfg["simulator"]["max_sedute"],
                   "min_score": cfg["output"]["min_score"], "max_ticker": max_ticker},
        "period": {"from": start.isoformat(), "to": end},
        "counts": {**counts, "signals": len(trades)},
        "stats": full_stats(trades),
        "fields": FIELDS,
        "tickers": tickers,
        "trades": rows,
    })
