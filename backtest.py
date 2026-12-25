#!/usr/bin/env python3
"""Backtest storico dello screener -> docs/data/backtest/<region>.json

  python backtest.py --region europe --anni 3
  python backtest.py --region all
  python backtest.py --region us --max-ticker 50     # prova veloce

Le sedute in cui non si sa se e' arrivato prima lo stop o il target si risolvono con le barre a 1 ora di Yahoo
(ultimi 730 giorni), scaricate solo per i titoli che ne hanno bisogno. `--no-intraday` salta questo passaggio.

Prezzi, cambi, barre orarie e fondamentali scaricati da Yahoo restano in .cache/ (non committata): un secondo lancio
nello stesso giorno non scarica di nuovo. `--refresh` ignora la cache.
"""
from __future__ import annotations

import argparse
import json
import os
import pickle
import sys
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from screener.backtest import build_output, candidate_days, fx_on, resolve_trades, signals_for
from screener.config import ROOT, load_settings
from screener.intraday import Fetcher

OUT_DIR = ROOT / "docs" / "data" / "backtest"
CACHE_DIR = ROOT / ".cache"
FUND_MAX_AGE_DAYS = 20


def log(msg):
    print(msg, flush=True)


# ------------------------------------------------------------------ download + cache
def cached_pickle(path: Path, refresh: bool, make):
    if path.exists() and not refresh:
        with open(path, "rb") as fh:
            return pickle.load(fh)          # file scritto da questo script
    obj = make()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as fh:
        pickle.dump(obj, fh)
    return obj


def load_prices(tickers, start: date, key: str, cfg, refresh):
    from screener.data import download_ohlcv

    def make():
        data, errors = download_ohlcv(tickers, cfg, log=log, start=start.isoformat())
        for e in errors[:10]:
            log(f"  avviso download: {e}")
        return data

    return cached_pickle(CACHE_DIR / f"prices_{key}.pkl", refresh, make)


def load_fx(start: date, refresh) -> dict[str, pd.Series]:
    """Serie storiche USD per 1 unita' di valuta."""
    from screener.data import FX_SYMBOLS

    def make():
        import yfinance as yf

        out = {}
        for s in FX_SYMBOLS:
            for attempt in range(4):
                try:
                    h = yf.Ticker(s).history(start=start.isoformat(), interval="1d", auto_adjust=False)
                    h = h.dropna(subset=["Close"])
                    if len(h):
                        ser = h["Close"].astype(float)
                        ser.index = pd.DatetimeIndex(ser.index).tz_localize(None).normalize()
                        out[s] = ser
                        break
                except Exception as e:
                    log(f"  fx {s}: {type(e).__name__}")
                time.sleep(3 * (attempt + 1))
        return out

    raw = cached_pickle(CACHE_DIR / f"fx_{start}_{date.today()}.pkl", refresh, make)
    fx = {"USD": pd.Series([1.0], index=pd.DatetimeIndex([start - timedelta(days=30)]))}
    for cur, sym, inverse in [("EUR", "EURUSD=X", False), ("AUD", "AUDUSD=X", False), ("GBP", "GBPUSD=X", False),
                              ("JPY", "JPY=X", True), ("HKD", "HKD=X", True), ("CHF", "CHF=X", True)]:
        if sym in raw:
            fx[cur] = 1.0 / raw[sym] if inverse else raw[sym]
    return fx


def load_fundamentals(tickers, cfg, refresh) -> dict[str, dict]:
    """Fondamentali con cache per ticker. Le risposte vuote (rate limit, errori) non vengono salvate."""
    from screener.data import _fetch_one

    folder = CACHE_DIR / "fund"
    folder.mkdir(parents=True, exist_ok=True)
    out: dict[str, dict] = {}
    todo = []
    for t in tickers:
        p = folder / f"{t}.json"
        if p.exists() and not refresh and time.time() - p.stat().st_mtime < FUND_MAX_AGE_DAYS * 86400:
            out[t] = json.loads(p.read_text(encoding="utf-8"))
        else:
            todo.append(t)

    def fetch(t):
        try:
            return t, _fetch_one(t, earnings_limit=40)
        except Exception:
            return t, None

    for attempt in range(3):
        if not todo:
            break
        if attempt:
            log(f"  fondamentali: {len(todo)} incompleti, nuovo tentativo fra {30 * attempt}s")
            time.sleep(30 * attempt)
        again = []
        with ThreadPoolExecutor(max_workers=cfg["data"]["fundamentals_workers"]) as ex:
            for i, (t, f) in enumerate(ex.map(fetch, todo), 1):
                if i % 100 == 0:
                    log(f"  fondamentali {i}/{len(todo)}")
                if not f or (f["exchange"] is None and f["earnings_dates"] is None):
                    again.append(t)
                    continue
                out[t] = f
                if f["exchange"] is not None and f["earnings_dates"] is not None:
                    (folder / f"{t}.json").write_text(json.dumps(f), encoding="utf-8")
                elif attempt == 0:          # earnings mancanti: un solo altro tentativo
                    again.append(t)
        todo = again
    return out


def resolve_intraday(trades: list[dict], data: dict, cfg: dict, workers: int = 4) -> dict:
    """Barre a 1 ora per i titoli con sedute ambigue recenti, poi si rigiocano quei soli trade."""
    fetcher = Fetcher(log=log)
    by_ticker: dict[str, list[dict]] = {}
    for t in trades:
        if t.get("sedute_ambigue"):
            by_ticker.setdefault(t["ticker"], []).append(t)
    cutoff = (fetcher.today - timedelta(days=740)).isoformat()     # segnali piu' vecchi: nessuna barra oraria
    need = sorted(k for k, v in by_ticker.items() if any(t["date"] >= cutoff for t in v))
    log(f"  barre a 1 ora per {len(need)} titoli con sedute ambigue")
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futures = ex.map(lambda k: fetcher.sessions(k, "1h", max(t["date"] for t in by_ticker[k])), need)
        for i, _ in enumerate(futures, 1):
            if i % 100 == 0:
                log(f"  barre a 1 ora {i}/{len(need)}")
    for ticker, group in by_ticker.items():
        resolve_trades(group, data[ticker], cfg, fetcher)
    return {"tickers_1h": len(need), "tickers_1h_failed": len(fetcher.failed)}


# ------------------------------------------------------------------ calcolo (processi paralleli)
def _fx_funcs(fx: dict[str, pd.Series], currency: str):
    cur, eur = fx.get(currency), fx.get("EUR")

    def usd(when):
        return fx_on(cur, when)

    def to_eur(when):
        a, b = fx_on(cur, when), fx_on(eur, when)
        return a / b if a and b else None

    return usd, to_eur


def _pass1(args):
    ticker, df, cfg, start, fx, currency = args
    try:
        return ticker, candidate_days(df, cfg, start, _fx_funcs(fx, currency)[0]), None
    except Exception as e:
        return ticker, [], f"{ticker}: {type(e).__name__}: {e}"


def _pass2(args):
    ticker, df, meta, cfg, days, fx, fund = args
    try:
        usd, eur = _fx_funcs(fx, meta["currency"])
        return signals_for(df, meta, cfg, days, usd, eur, fund), None
    except Exception as e:
        return [], f"{ticker}: {type(e).__name__}: {e}"


def run_region(region: str, cfg: dict, anni: int, max_ticker: int | None, refresh: bool, out_dir: Path,
               workers: int, intraday: bool = True) -> dict | None:
    from screener.universe import load_universe

    t0 = time.time()
    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=round(anni * 365.25))
    data_start = today - timedelta(days=round((anni + 2) * 365.25))     # 200+ sedute di riscaldamento
    uni = load_universe(region)
    if max_ticker:
        uni = uni.head(max_ticker)
    meta = {r.ticker: {**r._asdict(), "region": region, "currency": r.currency or "USD"}
            for r in uni.itertuples(index=False)}
    tickers = list(meta)
    log(f"[{region}] {len(tickers)} ticker; prezzi dal {data_start}...")
    data = load_prices(tickers, data_start, f"{region}_{data_start}_{len(tickers)}", cfg, refresh)
    fx = load_fx(data_start, refresh)
    if "EUR" not in fx:
        log(f"[{region}] cambi non disponibili: interrompo")
        return None
    # come nello scan, la barra di oggi a mercato aperto non va usata
    from screener.journal import last_complete_date

    limit = pd.Timestamp(last_complete_date(region, datetime.now(timezone.utc)))
    data = {t: d[d.index <= limit] for t, d in data.items() if t in meta}
    data = {t: d for t, d in data.items() if len(d) >= cfg["data"]["min_bars"]}
    if len(data) < 0.5 * len(tickers):
        log(f"[{region}] scaricati solo {len(data)}/{len(tickers)} titoli: non sovrascrivo il file")
        return None
    log(f"[{region}] {len(data)} serie usabili ({time.time() - t0:.0f}s). Passata 1: giorni candidati...")

    errors = []
    days: dict[str, list[int]] = {}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        jobs = [(t, d, cfg, start, fx, meta[t]["currency"]) for t, d in data.items()]
        for t, ds, err in ex.map(_pass1, jobs, chunksize=4):
            if err:
                errors.append(err)
            elif ds:
                days[t] = ds
    log(f"[{region}] {sum(map(len, days.values()))} giorni candidati su {len(days)} titoli "
        f"({time.time() - t0:.0f}s). Fondamentali...")
    funds = load_fundamentals(list(days), cfg, refresh)
    n_float = sum(1 for f in funds.values() if f.get("float_shares") or f.get("shares_outstanding"))
    n_earn = sum(1 for f in funds.values() if f.get("earnings_dates"))
    log(f"[{region}] fondamentali: float {n_float}/{len(days)}, earnings {n_earn}/{len(days)} "
        f"({time.time() - t0:.0f}s). Passata 2: segnali ed esecuzione...")

    if n_float < 0.7 * len(days):       # Yahoo ha limitato le richieste: i filtri float/notizia sarebbero falsati
        log(f"[{region}] fondamentali incompleti: non sovrascrivo il file")
        return None
    trades = []
    with ProcessPoolExecutor(max_workers=workers) as ex:
        jobs = [(t, data[t], meta[t], cfg, ds, fx, funds.get(t)) for t, ds in days.items()]
        for got, err in ex.map(_pass2, jobs, chunksize=4):
            trades.extend(got)
            if err:
                errors.append(err)
    for e in errors[:10]:
        log(f"  errore: {e}")
    extra = {}
    if intraday:
        log(f"[{region}] {len(trades)} segnali ({time.time() - t0:.0f}s). Passata 3: ordine dei prezzi...")
        try:
            extra = resolve_intraday(trades, data, cfg)
        except Exception as e:                # i trade restano con l'ipotesi prudente
            log(f"[{region}] risoluzione intraday interrotta: {type(e).__name__}: {e}")
    counts = {**extra, "universe": len(tickers), "usable": len(data), "candidate_tickers": len(days),
              "with_float": n_float, "with_earnings": n_earn, "errors": len(errors)}
    end = max(d.index[-1] for d in data.values()).strftime("%Y-%m-%d")
    out = build_output(region, trades, cfg, anni, start, end, counts, max_ticker)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{region}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    tmp.replace(path)
    s = out["stats"]["totale"]
    log(f"[{region}] scritto {path} ({path.stat().st_size / 1e6:.2f} MB, {time.time() - t0:.0f}s): "
        f"segnali {s['segnali']}, chiusi {s['chiusi']}, R medio {s['r_medio']}, vincenti {s['perc_vincenti']}")
    log(f"[{region}] ambiguita' (tutti): {out['stats']['intraday']}")
    log(f"[{region}] ambiguita' (long): {out['stats']['intraday_long']}")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--region", choices=["asia", "europe", "us", "all"], required=True)
    ap.add_argument("--anni", type=int, default=3)
    ap.add_argument("--max-ticker", type=int, help="solo i primi N titoli (prove veloci; non sovrascrive i dati pubblicati)")
    ap.add_argument("--refresh", action="store_true", help="ignora la cache")
    ap.add_argument("--out", help="cartella di uscita")
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 2)
    ap.add_argument("--config")
    ap.add_argument("--no-intraday", action="store_true", help="niente barre a 1 ora: sedute ambigue tutte prudenti")
    a = ap.parse_args(argv)
    cfg = load_settings(a.config)
    out_dir = Path(a.out) if a.out else (CACHE_DIR / "prova" if a.max_ticker else OUT_DIR)
    regions = ["asia", "europe", "us"] if a.region == "all" else [a.region]
    failures = 0
    for r in regions:
        try:
            if run_region(r, cfg, a.anni, a.max_ticker, a.refresh, out_dir, a.workers, not a.no_intraday) is None:
                failures += 1
        except Exception as e:
            failures += 1
            print(f"[{r}] ERRORE: {type(e).__name__}: {e}", file=sys.stderr)
    return 1 if failures == len(regions) else 0


if __name__ == "__main__":
    sys.exit(main())
