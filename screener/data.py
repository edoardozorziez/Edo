"""Download dei dati (yfinance). Separato dal calcolo: qui c'e' tutto cio' che usa la rete."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout

import pandas as pd

from .indicators import OHLCV

FX_SYMBOLS = ["EURUSD=X", "JPY=X", "HKD=X", "CHF=X", "AUDUSD=X", "GBPUSD=X"]


def clean_ohlcv(df: pd.DataFrame | None) -> pd.DataFrame | None:
    """Tiene solo OHLCV (Close NON aggiustato), toglie righe senza prezzo e l'eventuale ultima barra
    non ancora formata (volume 0/NaN)."""
    if df is None or df.empty:
        return None
    if isinstance(df.columns, pd.MultiIndex):
        df = df.copy()
        df.columns = df.columns.get_level_values(-1) if "Close" in df.columns.get_level_values(-1) else df.columns.get_level_values(0)
    if not set(OHLCV).issubset(df.columns):
        return None
    d = df[OHLCV].copy()
    d = d.dropna(subset=["Open", "High", "Low", "Close"])
    if d.empty:
        return None
    if getattr(d.index, "tz", None) is not None:
        d.index = d.index.tz_localize(None)
    d.index = pd.DatetimeIndex(d.index).normalize()
    d = d[~d.index.duplicated(keep="last")].sort_index()
    if len(d) and (pd.isna(d["Volume"].iloc[-1]) or d["Volume"].iloc[-1] <= 0):
        d = d.iloc[:-1]
    d["Volume"] = d["Volume"].fillna(0)
    return d if len(d) else None


def split_download(raw: pd.DataFrame, tickers: list[str]) -> dict[str, pd.DataFrame]:
    """Separa il DataFrame di yf.download (group_by='ticker') in un frame per ticker."""
    out: dict[str, pd.DataFrame] = {}
    if raw is None or raw.empty:
        return out
    if isinstance(raw.columns, pd.MultiIndex):
        lv0 = set(raw.columns.get_level_values(0))
        lv1 = set(raw.columns.get_level_values(1))
        for t in tickers:
            sub = None
            if t in lv0:
                sub = raw[t]
            elif t in lv1:
                sub = raw.xs(t, axis=1, level=1)
            c = clean_ohlcv(sub) if sub is not None else None
            if c is not None:
                out[t] = c
    elif len(tickers) == 1:
        c = clean_ohlcv(raw)
        if c is not None:
            out[tickers[0]] = c
    return out


def download_ohlcv(tickers: list[str], cfg: dict, log=print, period: str | None = "2y",
                   start: str | None = None) -> tuple[dict[str, pd.DataFrame], list[str]]:
    """Scarica dati giornalieri a lotti (default 2 anni; con `start` da quella data). Ritorna (dati, errori)."""
    import yfinance as yf

    dc = cfg["data"]
    data: dict[str, pd.DataFrame] = {}
    errors: list[str] = []
    bs = dc["batch_size"]
    for b in range(0, len(tickers), bs):
        batch = tickers[b:b + bs]
        got = None
        for attempt in range(dc["retries"]):
            try:
                span = {"start": start} if start else {"period": period}
                raw = yf.download(batch, **span, interval="1d", auto_adjust=False, group_by="ticker",
                                  threads=True, progress=False, timeout=30)
                got = split_download(raw, batch)
                if got:
                    break
            except Exception as e:  # rete, rate limit, ecc.
                errors.append(f"batch {b // bs + 1} tentativo {attempt + 1}: {type(e).__name__}: {e}"[:200])
            time.sleep(dc["backoff_s"] * (attempt + 1))
        if got:
            data.update(got)
        else:
            errors.append(f"batch {b // bs + 1}: nessun dato ({len(batch)} ticker)")
        log(f"  scaricati {min(b + bs, len(tickers))}/{len(tickers)} (ok: {len(data)})")
    return data, errors


def filter_usable(data: dict[str, pd.DataFrame], cfg: dict) -> tuple[dict[str, pd.DataFrame], int]:
    """Scarta ticker con troppe poche barre o fermi (delistati). Ritorna (usabili, n_scartati)."""
    min_bars = cfg["data"]["min_bars"]
    if not data:
        return {}, 0
    newest = max(d.index[-1] for d in data.values())
    stale = pd.Timedelta(days=cfg["data"]["stale_days"])
    ok, skipped = {}, 0
    for t, d in data.items():
        if len(d) < min_bars or (newest - d.index[-1]) > stale:
            skipped += 1
        else:
            ok[t] = d
    return ok, skipped


def download_fx(log=print) -> dict[str, float]:
    """Ultimo prezzo dei cambi Yahoo; simboli mancanti omessi."""
    import yfinance as yf

    rates: dict[str, float] = {}
    for s in FX_SYMBOLS:
        for attempt in range(3):
            try:
                h = yf.Ticker(s).history(period="10d", interval="1d", auto_adjust=False)
                h = h.dropna(subset=["Close"])
                if len(h):
                    rates[s] = float(h["Close"].iloc[-1])
                    break
            except Exception as e:
                log(f"  fx {s}: {type(e).__name__}")
            time.sleep(2 * (attempt + 1))
    return rates


def _fetch_one(ticker: str, earnings_limit: int = 16) -> dict:
    import yfinance as yf

    t = yf.Ticker(ticker)
    out = {"float_shares": None, "shares_outstanding": None, "market_cap": None, "sector": None,
           "exchange": None, "name": None, "earnings_dates": None}
    try:
        info = t.info or {}
        out.update({"float_shares": info.get("floatShares"), "shares_outstanding": info.get("sharesOutstanding"),
                    "market_cap": info.get("marketCap"), "sector": info.get("sector"),
                    "exchange": info.get("exchange"), "name": info.get("longName") or info.get("shortName")})
    except Exception:
        pass
    dates: list[str] | None = None
    try:
        ed = t.get_earnings_dates(limit=earnings_limit)
        if ed is not None and len(ed):
            dates = sorted({pd.Timestamp(i).tz_localize(None).strftime("%Y-%m-%d") if pd.Timestamp(i).tzinfo
                            else pd.Timestamp(i).strftime("%Y-%m-%d") for i in ed.index})
    except Exception:
        pass
    if dates is None:
        try:
            cal = t.calendar
            ds = cal.get("Earnings Date") if isinstance(cal, dict) else None
            if ds:
                dates = sorted({pd.Timestamp(x).strftime("%Y-%m-%d") for x in ds})
        except Exception:
            pass
    out["earnings_dates"] = dates
    return out


def fetch_fundamentals(tickers: list[str], cfg: dict, log=print) -> dict[str, dict]:
    """Fondamentali solo per i pre-candidati; timeout per ticker. Ticker in errore => assenti (filtri n/d)."""
    dc = cfg["data"]
    res: dict[str, dict] = {}
    ex = ThreadPoolExecutor(max_workers=dc["fundamentals_workers"])
    futs = {t: ex.submit(_fetch_one, t) for t in tickers}
    for t, f in futs.items():
        try:
            res[t] = f.result(timeout=dc["fundamentals_timeout_s"])
        except (FutTimeout, Exception):
            log(f"  fondamentali non disponibili: {t}")
    ex.shutdown(wait=False, cancel_futures=True)
    return res


def drop_incomplete(data: dict[str, pd.DataFrame], last_complete) -> tuple[dict[str, pd.DataFrame], int]:
    """Toglie le barre successive a `last_complete` (seduta ancora in corso, es. scansione lanciata a mano
    durante il giorno). Restituisce i dati e quanti ticker avevano una barra parziale."""
    out, n = {}, 0
    cutoff = pd.Timestamp(last_complete)
    for t, df in data.items():
        if df is None or df.empty:
            out[t] = df
            continue
        idx = pd.DatetimeIndex(df.index)
        if idx.tz is not None:
            idx = idx.tz_localize(None)
        keep = idx.normalize() <= cutoff
        if not keep.all():
            n += 1
        out[t] = df[keep]
    return out, n
