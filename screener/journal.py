"""Diario della prova in tempo reale (paper trading): docs/data/journal.json.

Ogni segnale pubblicato dallo scan viene registrato; a ogni scan successivo della stessa regione i segnali
non conclusi vengono rieseguiti con lo stesso motore del backtest (screener/simulator.py) sulle sole sedute
successive al segnale e gia' concluse. Un trade chiuso o non eseguito non viene piu' toccato.

Per ogni evento (ingresso, T1, T2, stop, uscita) si salvano data e, con le barre a 5 minuti, ora italiana; le
sedute in cui non si sa cosa sia successo prima si risolvono con le barre intraday (screener/intraday.py).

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
from .intraday import Fetcher, replay
from .report import sanitize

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
                "risoluzione": None, "ambigua": 0, "r_max": None, "r_giornaliero": None, "eventi": [],
            })
    return added


def _missing_times(t: dict) -> bool:
    return any(e.get("ora") is None and e.get("tipo") != "tempo" for e in t.get("eventi") or [])


def _needs_update(t: dict, today: date | None = None) -> bool:
    """Trade non conclusi; trade chiusi prima della v4 (senza eventi); con `today`, anche i chiusi recenti a cui
    manca ancora l'ora di un evento (le barre a 5 minuti restano scaricabili per circa 60 giorni)."""
    if t["status"] in OPEN_STATES:
        return True
    if t["status"] != "chiuso":
        return False
    if "eventi" not in t:
        return True
    return today is not None and _missing_times(t) and (today - date.fromisoformat(t["date"])).days <= 55


def open_tickers(journal: dict, region: str, today: date | None = None) -> dict[str, str]:
    """Ticker con trade da aggiornare -> data del segnale piu' vecchio."""
    out: dict[str, str] = {}
    for t in journal["trades"]:
        if t["region"] == region and _needs_update(t, today):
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


def update_trade(trade: dict, df: pd.DataFrame, fetcher: Fetcher | None = None) -> None:
    """Riesegue da zero un trade sulle sedute successive al segnale presenti in df. Con `fetcher` risolve le sedute
    ambigue e registra l'ora degli eventi (5 minuti; 1 ora come ripiego per le sole sedute ambigue)."""
    f = _split_factor(trade, df)
    if f != 1.0:
        for k in ("price", "entry", "limit", "stop", "t1", "t2"):
            if trade.get(k) is not None:
                trade[k] = round(trade[k] * f, 6)
        trade["note"] = "livelli riscalati per frazionamento"
    bars = df[df.index > pd.Timestamp(trade["date"])]
    days = [d.strftime("%Y-%m-%d") for d in bars.index]
    provider = fetcher.provider(trade["ticker"], days) if fetcher else None
    res = replay(trade, *(bars[k].to_numpy() for k in ("Open", "High", "Low", "Close")),
                 max_sedute=trade.get("max_sedute", 10), days=days, intraday=provider, orari=True)
    for k in ("status", "reason", "r", "sessions", "fill", "x1", "x2", "t1_hit", "mfe", "mae", "r_max",
              "r_giornaliero", "ambigua", "risoluzione", "eventi"):
        v = res[k]
        trade[k] = round(v, 4) if isinstance(v, float) else v
    if res["note"]:
        trade["note"] = res["note"]
    day = lambda i: None if i is None else days[i]
    trade["fill_date"], trade["exit_date"] = day(res["fill_i"]), day(res["exit_i"])


def _improves(old: dict, new: dict) -> bool:
    """Un trade gia' chiuso si tocca solo per aggiungere informazione (orari, ordine dei prezzi), mai per perderla."""
    if new["status"] != "chiuso" or new["fill_date"] != old.get("fill_date"):
        return False
    timed = lambda t: sum(1 for e in t.get("eventi") or [] if e.get("ora"))
    lost = old.get("risoluzione") != "prudente" and new["risoluzione"] == "prudente"
    return timed(new) > timed(old) and not lost


# indice di riferimento per il calendario di borsa di ogni mercato (per accorgersi delle barre mancanti)
BENCHMARK = {"": "SPY", ".MI": "FTSEMIB.MI", ".DE": "^GDAXI", ".PA": "^FCHI", ".MC": "^IBEX", ".AS": "^AEX",
             ".SW": "^SSMI", ".T": "^N225", ".HK": "^HSI", ".AX": "^AXJO"}
GIORNI_ATTESA_DATI = 5     # dopo quanti giorni una barra ancora mancante rende il trade non verificabile


def benchmark_for(ticker: str) -> str | None:
    suf = "." + ticker.rsplit(".", 1)[1] if "." in ticker else ""
    return BENCHMARK.get(suf)


def missing_sessions(trade: dict, df: pd.DataFrame, calendar: pd.DatetimeIndex | None,
                     limit: pd.Timestamp) -> list[str]:
    """Sedute di borsa (secondo il calendario dell'indice di riferimento) dopo il segnale e fino a `limit` che
    mancano nei dati del titolo, limitate alla finestra utile del trade (max_sedute + 1 sedute)."""
    if calendar is None or len(calendar) == 0:
        return []
    start = pd.Timestamp(trade["date"])
    cal = calendar[(calendar > start) & (calendar <= limit)][: trade.get("max_sedute", 10) + 1]
    have = set(pd.DatetimeIndex(df.index).normalize())
    return [d.strftime("%Y-%m-%d") for d in cal if d.normalize() not in have]


def update_region(journal: dict, region: str, data: dict[str, pd.DataFrame], now_utc: datetime,
                  fetcher: Fetcher | None = None, calendars: dict[str, pd.DatetimeIndex] | None = None) -> int:
    limit = pd.Timestamp(last_complete_date(region, now_utc))
    today = now_utc.date() if fetcher else None
    n = 0
    for t in journal["trades"]:
        if t["region"] != region:
            continue
        if t["status"] == "non_eseguito" and "eventi" not in t:      # diario precedente alla v4
            t.update(risoluzione="giornaliera", ambigua=0, r_max=None, r_giornaliero=None, eventi=[])
        if not _needs_update(t, today):
            continue
        df = data.get(t["ticker"])
        if df is None:
            continue
        frozen = t["status"] == "chiuso" and "eventi" in t
        if not frozen and calendars is not None:
            gaps = missing_sessions(t, df, calendars.get(benchmark_for(t["ticker"]) or ""), limit)
            if gaps:
                # senza la barra di una seduta non si sa cosa e' successo: non spostare l'ordine al giorno dopo
                late = (now_utc.date() - date.fromisoformat(gaps[0])).days > GIORNI_ATTESA_DATI
                t["note"] = f"mancano i dati del {gaps[0]}" + ("" if late else ": riprovo alla prossima scansione")
                if late and t["status"] == "in_attesa":
                    t["status"], t["reason"] = "dati_mancanti", "dati_mancanti"
                n += 1
                continue
        new = dict(t)
        update_trade(new, df[df.index <= limit], fetcher)
        if frozen and not _improves(t, new):
            continue
        if new["status"] != "chiuso" and t["status"] == "chiuso":    # storia incompleta: non riaprire
            continue
        t.update(new)
        n += 1
    return n


def run(region: str, cfg: dict, data: dict[str, pd.DataFrame] | None = None, out_dir: Path = DATA_DIR,
        now_utc: datetime | None = None, download=None, log=print, fetcher: Fetcher | None = None) -> dict:
    """Aggiunge i segnali di <out_dir>/<region>.json e aggiorna i trade aperti. `data`: barre gia' scaricate
    dallo scan; si scarica solo cio' che manca. `fetcher`: barre intraday (di default Yahoo, solo se non e' stato
    passato un `download` finto)."""
    now_utc = now_utc or datetime.now(timezone.utc)
    max_sedute = cfg["simulator"]["max_sedute"]
    path = Path(out_dir) / JOURNAL_NAME
    journal = load_journal(path, now_utc, max_sedute)
    added = 0
    scan_file = Path(out_dir) / f"{region}.json"
    if scan_file.exists():
        added = add_signals(journal, json.loads(scan_file.read_text(encoding="utf-8")), max_sedute)
    if fetcher is None and download is None:
        fetcher = Fetcher(today=now_utc.date(), log=log)
    need = open_tickers(journal, region, now_utc.date() if fetcher else None)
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
    calendars = None
    if need:
        benches = sorted({b for t in need if (b := benchmark_for(t))})
        try:
            if download is None:
                from .data import download_ohlcv as download
            start = (date.fromisoformat(min(need.values())) - timedelta(days=10)).isoformat()
            got, _ = download(benches, cfg, log=lambda *_: None, start=start)
            calendars = {b: pd.DatetimeIndex(got[b].index).normalize() for b in benches if b in got}
        except Exception as e:  # senza calendario si procede come prima
            log(f"  diario: calendario di borsa non disponibile ({type(e).__name__})")
    updated = update_region(journal, region, data, now_utc, fetcher, calendars)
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
