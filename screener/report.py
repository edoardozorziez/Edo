"""Score/grado, simbolo TradingView, costruzione del risultato e del JSON per la pagina."""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from .filters import FILTER_KEYS, TECH_KEYS, evaluate_filters, score_of
from .indicators import find_catalyst, key_levels
from .profile import PILASTRI, build_profile
from .setups import find_setups

CURRENCIES = ["USD", "EUR", "JPY", "HKD", "CHF", "AUD", "GBP"]

# Yahoo: suffisso -> prefisso TradingView
SUFFIX_TV = {".MI": "MIL", ".DE": "XETR", ".PA": "EURONEXT", ".AS": "EURONEXT", ".MC": "BME",
             ".SW": "SIX", ".T": "TSE", ".HK": "HKEX", ".AX": "ASX"}
# Yahoo: codice exchange (titoli USA senza suffisso) -> prefisso TradingView
EXCH_TV = {"NMS": "NASDAQ", "NGM": "NASDAQ", "NCM": "NASDAQ", "NYQ": "NYSE", "ASE": "AMEX"}

WARN_TEXT = {"sector": "settore {s}: il corso invita a diffidare (p.17)",
             "atr": "ATR in USD sotto {m} (soglia del corso)"}


def grade_for(score: int, cfg: dict) -> str | None:
    return cfg["output"]["grades"].get(int(score))


def tradingview_symbol(ticker: str, exchange: str | None = None) -> str:
    t = ticker.strip().upper()
    for suf, prefix in SUFFIX_TV.items():
        if t.endswith(suf):
            sym = t[: -len(suf)]
            if suf == ".HK":
                sym = sym.lstrip("0") or "0"
            return f"{prefix}:{sym}"
    sym = t.replace("-", ".")  # BRK-B -> BRK.B
    prefix = EXCH_TV.get((exchange or "").upper())
    return f"{prefix}:{sym}" if prefix else sym


def tradingview_url(symbol: str) -> str:
    return f"https://www.tradingview.com/chart/?symbol={symbol}"


def fx_tables(rates: dict[str, float]) -> tuple[dict, dict]:
    """rates: ultimo prezzo dei simboli Yahoo (EURUSD=X, JPY=X, ...). Ritorna (fx_to_usd, fx_to_eur):
    USD per 1 unita' di valuta e EUR per 1 unita' di valuta. Valute senza dato sono omesse."""
    direct = {"EUR": "EURUSD=X", "AUD": "AUDUSD=X", "GBP": "GBPUSD=X"}      # USD per unita'
    inverse = {"JPY": "JPY=X", "HKD": "HKD=X", "CHF": "CHF=X"}              # unita' per USD
    to_usd = {"USD": 1.0}
    for c, s in direct.items():
        v = rates.get(s)
        if v and v > 0:
            to_usd[c] = float(v)
    for c, s in inverse.items():
        v = rates.get(s)
        if v and v > 0:
            to_usd[c] = 1.0 / float(v)
    eur = to_usd.get("EUR")
    to_eur = {c: v / eur for c, v in to_usd.items()} if eur else {}
    return ({k: round(v, 6) for k, v in to_usd.items()}, {k: round(v, 6) for k, v in to_eur.items()})


def analyze_technical(ind: pd.DataFrame, cfg: dict, fx_usd: float | None, require_setup: bool = False) -> dict:
    """Parte che non richiede fondamentali: catalizzatore, livelli, filtri tecnici, setup, score tecnico.
    Con `require_setup` i filtri vengono calcolati solo se c'e' almeno un setup (il backtest li userebbe
    comunque solo in quel caso): altrimenti filters={} e tech_score=0."""
    cat = find_catalyst(ind, cfg)
    levels = key_levels(ind, cfg)
    setups = find_setups(ind, cat, levels, cfg)
    if require_setup and not setups:
        return {"cat": cat, "levels": levels, "filters": {}, "setups": setups, "tech_score": 0}
    filters = evaluate_filters(ind, cat, levels, cfg, fx_usd, None)
    return {"cat": cat, "levels": levels, "filters": filters, "setups": setups,
            "tech_score": score_of(filters, TECH_KEYS)}


def is_precandidate(tech: dict, cfg: dict) -> bool:
    return (tech["cat"] is not None and bool(tech["setups"])
            and tech["tech_score"] >= cfg["output"]["min_prefilter_score"])


def build_result(meta: dict, ind: pd.DataFrame, cfg: dict, fx_usd: float | None,
                 fund: dict | None, tech: dict | None = None, fx_eur: float | None = None) -> dict | None:
    """Risultato completo per un titolo; None se non supera score minimo / nessun setup."""
    tech = tech or analyze_technical(ind, cfg, fx_usd)
    cat, levels, setups = tech["cat"], tech["levels"], tech["setups"]
    filters = evaluate_filters(ind, cat, levels, cfg, fx_usd, fund)
    score = score_of(filters, FILTER_KEYS)
    if score < cfg["output"]["min_score"] or not setups:
        return None
    last = ind.iloc[-1]
    atr = float(last["atr"])
    atr_usd = atr * fx_usd if fx_usd else None
    avgvol = float(last["avgvol"]) if not np.isnan(last["avgvol"]) else None
    fund = fund or {}
    warnings = []
    ex = cfg["extras"]
    if atr_usd is not None and atr_usd < ex["atr_usd_min"]:
        warnings.append(WARN_TEXT["atr"].format(m=ex["atr_usd_min"]))
    sector = fund.get("sector")
    if sector and any(w in str(sector).lower() for w in ex["warn_sectors"]):
        warnings.append(WARN_TEXT["sector"].format(s=sector))
    cat_out = {k: v for k, v in cat.items() if k != "pos"}
    res = {
        "ticker": meta["ticker"],
        "name": fund.get("name") or meta.get("name") or meta["ticker"],
        "index": meta.get("index", ""),
        "currency": meta.get("currency", "USD"),
        "exchange": fund.get("exchange"),
        "sector": sector,
        "tradingview": tradingview_symbol(meta["ticker"], fund.get("exchange")),
        "bar_date": pd.Timestamp(ind.index[-1]).strftime("%Y-%m-%d"),   # seduta a cui si riferisce il segnale
        "price": round(float(last["Close"]), 4),
        "atr": round(atr, 4),
        "atr_usd": None if atr_usd is None else round(atr_usd, 4),
        "avg_volume": None if avgvol is None else int(avgvol),
        "rvol": None if np.isnan(last["rvol"]) else round(float(last["rvol"]), 2),
        "cult": bool(avgvol is not None and avgvol >= ex["cult_avg_volume"]),
        "warnings": warnings,
        "score": score,
        "grade": grade_for(score, cfg),
        "filters": filters,
        "catalyst": cat_out,
        "setups": setups,
        "levels": {k: round(v, 4) for k, v in levels.items()},
    }
    res["profile"] = build_profile(sanitize(res), fx_eur, cfg)
    return res


def sanitize(o):
    """Converte numpy/NaN in tipi JSON-safe (NaN/inf -> None)."""
    if isinstance(o, dict):
        return {str(k): sanitize(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [sanitize(v) for v in o]
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (float, np.floating)):
        f = float(o)
        return None if (math.isnan(f) or math.isinf(f)) else f
    if isinstance(o, (pd.Timestamp, datetime)):
        return o.isoformat()
    return o


def build_payload(region: str, session_date: str, fx_usd: dict, fx_eur: dict, meta: dict,
                  results: list[dict], generated_utc: str | None = None) -> dict:
    results = sorted(results, key=lambda r: (-r["score"], r["ticker"]))
    meta = dict(meta)
    meta["results"] = len(results)
    return sanitize({
        "region": region,
        "generated_utc": generated_utc or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "session_date": session_date,
        "fx_to_usd": fx_usd,
        "fx_to_eur": fx_eur,
        "meta": meta,
        "results": results,
    })


# --- validazione schema (usata dai test e come sanity check in scan.py) ---
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def validate_payload(p: dict) -> list[str]:
    errs: list[str] = []

    def need(d, keys, where):
        for k in keys:
            if k not in d:
                errs.append(f"{where}: manca '{k}'")

    need(p, ["region", "generated_utc", "session_date", "fx_to_usd", "fx_to_eur", "meta", "results"], "root")
    if errs:
        return errs
    if not _DATE.match(str(p["session_date"])):
        errs.append("session_date non YYYY-MM-DD")
    need(p["meta"], ["universe", "downloaded", "skipped", "prefiltered", "results", "errors"], "meta")
    if p["meta"].get("results") != len(p["results"]):
        errs.append("meta.results != len(results)")
    for r in p["results"]:
        w = r.get("ticker", "?")
        need(r, ["ticker", "name", "index", "currency", "exchange", "sector", "tradingview", "price", "atr",
                 "atr_usd", "avg_volume", "rvol", "cult", "warnings", "score", "grade", "filters", "catalyst",
                 "setups", "levels", "profile"], w)
        if errs:
            return errs
        need(r["filters"], FILTER_KEYS, w + ".filters")
        for k, f in r["filters"].items():
            need(f, ["ok", "value", "note"], f"{w}.filters.{k}")
            if f.get("ok") not in (True, False, None):
                errs.append(f"{w}.filters.{k}.ok non valido")
        need(r["catalyst"], ["date", "gap_pct", "change_pct", "rvol", "direction"], w + ".catalyst")
        need(r["levels"], ["ema13", "ema20", "sma100", "sma200", "high52", "low52"], w + ".levels")
        if not r["setups"]:
            errs.append(f"{w}: nessun setup")
        for s in r["setups"]:
            need(s, ["type", "direction", "order_type", "entry", "stop", "t1", "t2", "risk_per_share", "rr_t2",
                     "rr_realistico", "resistance", "warnings"], w + ".setup")
        need(r["profile"], ["classe", "classe_motivo", "conformita_corso", "pilastri", "punti_forza",
                            "punti_deboli"], w + ".profile")
        if errs:
            return errs
        if [x.get("id") for x in r["profile"]["pilastri"]] != list(PILASTRI):
            errs.append(f"{w}: pilastri incompleti")
        if r["score"] != sum(1 for f in r["filters"].values() if f["ok"] is True):
            errs.append(f"{w}: score incoerente")
    return errs
