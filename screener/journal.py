"""Diario della prova in tempo reale (paper trading): docs/data/journal.json.

Ogni segnale pubblicato dallo scan viene registrato; a ogni scan successivo della stessa regione i segnali
non conclusi vengono rieseguiti con lo stesso motore del backtest (screener/simulator.py) sulle sole sedute
successive al segnale e gia' concluse. Un trade chiuso o non eseguito non viene piu' toccato.

  python -m screener.journal --region europe      # aggiunge i segnali dell'ultimo scan e aggiorna i trade
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from .config import ROOT, load_settings
from .report import sanitize
from .simulator import simulate_frame

DATA_DIR = ROOT / "docs" / "data"
JOURNAL_NAME = "journal.json"
REGIONS = ("asia", "europe", "us")
OPEN_STATES = ("in_attesa", "aperto")
# ora locale dopo la quale la barra di oggi e' definitiva (per l'Asia comanda la chiusura di Hong Kong)
CLOSE = {"asia": ("Asia/Hong_Kong", time(16, 15)), "europe": ("Europe/Rome", time(17, 40)),
         "us": ("America/New_York", time(16, 10))}


def last_complete_date(region: str, now_utc: datetime) -> date:
    """Ultima data la cui barra giornaliera e' sicuramente chiusa all'istante `now_utc`."""
    tz, close = CLOSE[region]
    local = now_utc.astimezone(ZoneInfo(tz))
    return local.date() if local.time() >= close else local.date() - timedelta(days=1)


def _parse_utc(s: str | None) -> datetime | None:
    try:
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def empty_journal(now_utc: datetime, max_sedute: int) -> dict:
    return {"version": 1, "start": now_utc.strftime("%Y-%m-%d"), "max_sedute": max_sedute,
            "updated": {}, "trades": []}


def load_journal(path: Path, now_utc: datetime, max_sedute: int) -> dict:
    """File assente -> diario nuovo. File illeggibile -> errore (non va sovrascritta la storia)."""
    if not Path(path).exists():
        return empty_journal(now_utc, max_sedute)
    j = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(j, dict) or not isinstance(j.get("trades"), list):
        raise ValueError(f"{path}: formato del diario non valido")
    return j


def save_journal(path: Path, journal: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(sanitize(journal), ensure_ascii=False, indent=1, allow_nan=False), encoding="utf-8")
    tmp.replace(path)


def add_signals(journal: dict, payload: dict, max_sedute: int) -> int:
    """Aggiunge i segnali di un JSON di scansione. id = regione+data+ticker+setup, nessun doppione.
    I segnali calcolati su una seduta ancora in corso (scan lanciato a mercato aperto) vengono ignorati."""
    region = payload["region"]
    gen = _parse_utc(payload.get("generated_utc"))
    if gen is None:
        return 0
    complete = last_complete_date(region, gen).isoformat()
    seen = {t["id"] for t in journal["trades"]}
    added = 0
    for r in payload.get("results", []):
        day = r.get("bar_date") or payload.get("session_date")
        if not day or day > complete:
            continue
        prof = r.get("profile") or {}
        for s in r.get("setups", []):
            tid = f"{region}|{day}|{r['ticker']}|{s['type']}"
            if tid in seen:
                continue
            seen.add(tid)
            added += 1
            journal["trades"].append({
                "id": tid, "region": region, "date": day, "ticker": r["ticker"], "name": r.get("name"),
                "tradingview": r.get("tradingview"), "currency": r.get("currency"),
                "fx_eur": (payload.get("fx_to_eur") or {}).get(r.get("currency")),
                "setup": s["type"], "direction": s["direction"], "order_type": s["order_type"],
                "entry": s["entry"], "limit": s.get("limit"), "stop": s["stop"], "t1": s["t1"], "t2": s["t2"],
                "price": r.get("price"), "classe": prof.get("classe"),
                "pilastri": {p["id"]: p["stato"] for p in prof.get("pilastri", [])},
                "conformita": (prof.get("conformita_corso") or {}).get("soddisfatti"),
                "max_sedute": max_sedute,
                "status": "in_attesa", "reason": None, "note": None, "r": None, "sessions": 0,
                "fill": None, "x1": None, "x2": None, "t1_hit": False, "mfe": None, "mae": None,
                "fill_date": None, "exit_date": None,
            })
    return added


def open_tickers(journal: dict, region: str) -> dict[str, str]:
    """Ticker con trade non conclusi -> data del segnale piu' vecchio."""
    out: dict[str, str] = {}
    for t in journal["trades"]:
        if t["region"] == region and t["status"] in OPEN_STATES:
            out[t["ticker"]] = min(out.get(t["ticker"], t["date"]), t["date"])
    return out


def _split_factor(trade: dict, df: pd.DataFrame) -> float:
    """Yahoo riscrive la storia dopo un frazionamento: se la chiusura della seduta del segnale e' cambiata
    di oltre il 5%, i livelli salvati vanno riscalati."""
    price = trade.get("price")
    day = pd.Timestamp(trade["date"])
    if not price or day not in df.index:
        return 1.0
    f = float(df.loc[day, "Close"]) / float(price)
    return f if abs(f - 1) > 0.05 else 1.0


def update_trade(trade: dict, df: pd.DataFrame) -> None:
    """Riesegue da zero un trade non concluso sulle sedute successive al segnale presenti in df."""
    f = _split_factor(trade, df)
    if f != 1.0:
        for k in ("price", "entry", "limit", "stop", "t1", "t2"):
            if trade.get(k) is not None:
                trade[k] = round(trade[k] * f, 6)
        trade["note"] = "livelli riscalati per frazionamento"
    bars = df[df.index > pd.Timestamp(trade["date"])]
    res = simulate_frame(trade, bars, trade.get("max_sedute", 10))
    for k in ("status", "reason", "r", "sessions", "fill", "x1", "x2", "t1_hit", "mfe", "mae"):
        v = res[k]
        trade[k] = round(v, 4) if isinstance(v, float) else v
    if res["note"]:
        trade["note"] = res["note"]
    day = lambda i: None if i is None else bars.index[i].strftime("%Y-%m-%d")
    trade["fill_date"], trade["exit_date"] = day(res["fill_i"]), day(res["exit_i"])


def update_region(journal: dict, region: str, data: dict[str, pd.DataFrame], now_utc: datetime) -> int:
    limit = pd.Timestamp(last_complete_date(region, now_utc))
    n = 0
    for t in journal["trades"]:
        if t["region"] != region or t["status"] not in OPEN_STATES:
            continue
        df = data.get(t["ticker"])
        if df is None:
            continue
        update_trade(t, df[df.index <= limit])
        n += 1
    return n


def run(region: str, cfg: dict, data: dict[str, pd.DataFrame] | None = None, out_dir: Path = DATA_DIR,
        now_utc: datetime | None = None, download=None, log=print) -> dict:
    """Aggiunge i segnali di <out_dir>/<region>.json e aggiorna i trade aperti. `data`: barre gia' scaricate
    dallo scan; si scarica solo cio' che manca."""
    now_utc = now_utc or datetime.now(timezone.utc)
    max_sedute = cfg["simulator"]["max_sedute"]
    path = Path(out_dir) / JOURNAL_NAME
    journal = load_journal(path, now_utc, max_sedute)
    added = 0
    scan_file = Path(out_dir) / f"{region}.json"
    if scan_file.exists():
        added = add_signals(journal, json.loads(scan_file.read_text(encoding="utf-8")), max_sedute)
    need = open_tickers(journal, region)
    data = dict(data or {})
    missing = sorted(t for t in need if t not in data or data[t].index[0] > pd.Timestamp(need[t]))
    if missing:
        if download is None:
            from .data import download_ohlcv as download
        start = (date.fromisoformat(min(need[t] for t in missing)) - timedelta(days=10)).isoformat()
        got, errors = download(missing, cfg, log=log, start=start)
        data.update(got)
        for e in errors[:5]:
            log(f"  diario: {e}")
    updated = update_region(journal, region, data, now_utc)
    journal["updated"][region] = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    save_journal(path, journal)
    log(f"[{region}] diario: {added} nuovi segnali, {updated} trade aggiornati, {len(journal['trades'])} in tutto")
    return journal


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--region", choices=[*REGIONS, "all"], required=True)
    ap.add_argument("--config")
    a = ap.parse_args(argv)
    cfg = load_settings(a.config)
    rc = 0
    for r in (REGIONS if a.region == "all" else [a.region]):
        try:
            run(r, cfg)
        except Exception as e:
            print(f"[{r}] diario non aggiornato: {type(e).__name__}: {e}", file=sys.stderr)
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
