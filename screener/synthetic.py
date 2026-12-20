"""Serie OHLCV sintetiche e deterministiche (test e --offline-demo). Nessuna rete."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .indicators import wilder_atr


def bdays(n: int, end: str = "2025-01-31") -> pd.DatetimeIndex:
    return pd.bdate_range(end=end, periods=n)


def flat_frame(n: int = 260, price: float = 100.0, vol: float = 1_000_000, rng_pct: float = 0.01,
               end: str = "2025-01-31") -> pd.DataFrame:
    """Serie piatta: tutte le barre identiche (range = rng_pct del prezzo)."""
    idx = bdays(n, end)
    h, l = price * (1 + rng_pct / 2), price * (1 - rng_pct / 2)
    return pd.DataFrame({"Open": price, "High": h, "Low": l, "Close": price, "Volume": float(vol)}, index=idx)


def _ohlc_from_close(rng, close: np.ndarray, p_start: float) -> pd.DataFrame:
    prev = np.concatenate([[p_start], close[:-1]])
    op = prev * (1 + rng.normal(0, 0.003, len(close)))
    hi = np.maximum(op, close) * (1 + np.abs(rng.normal(0, 0.005, len(close))))
    lo = np.minimum(op, close) * (1 - np.abs(rng.normal(0, 0.005, len(close))))
    return pd.DataFrame({"Open": op, "High": hi, "Low": lo, "Close": close})


def history(seed: int, n: int, p0: float, drift: float = 0.0012, vol: float = 0.014, base_volume: float = 2e6,
            hot_days: int = 3, tail_reserved: int = 6) -> pd.DataFrame:
    """Random walk con drift; `hot_days` sedute con |var| >= 3.3% nelle 20 precedenti alla coda."""
    rng = np.random.default_rng(seed)
    r = rng.normal(drift, vol, n)
    r = np.clip(r, -0.028, 0.028)
    if hot_days:
        pos = rng.choice(np.arange(n - 20 - tail_reserved, n - tail_reserved - 1), size=hot_days, replace=False)
        for p in pos:
            r[p] = rng.choice([-1, 1]) * rng.uniform(0.034, 0.042)
    close = p0 * np.exp(np.cumsum(r))
    df = _ohlc_from_close(rng, close, p0)
    df["Volume"] = base_volume * np.exp(rng.normal(0, 0.2, n))
    return df


def _bar(o, h, l, c, v):
    return {"Open": o, "High": h, "Low": l, "Close": c, "Volume": v}


def add_tail(hist: pd.DataFrame, kind: str, a_mult_wick: float = 0.1, days_after: int = 0) -> pd.DataFrame:
    """Aggiunge le ultime barre del copione (versione LONG).
    kind: retest | breakout | noise."""
    h = hist.copy()
    close = h["Close"]
    atr = float(wilder_atr(h["High"], h["Low"], h["Close"]).iloc[-1])
    p0 = float(close.iloc[-1])
    av = float(h["Volume"].iloc[-20:].mean())
    alpha = 2 / 14
    e = float(close.ewm(span=13, adjust=False).mean().iloc[-1])
    bars = []

    def push(o, hi, lo, c, v):
        nonlocal e
        bars.append(_bar(o, hi, lo, c, v))
        e = e + alpha * (c - e)

    if kind == "noise":
        c = p0 * 1.004
        push(p0, c * 1.004, p0 * 0.997, c, av)
        push(c, c * 1.003, c * 0.994, c * 0.998, av * 0.9)
    else:
        co = p0 * 1.004
        cc = p0 * 1.06
        push(co, cc * 1.002, co * 0.998, cc, av * 3.2)         # catalizzatore: corpo ampio, chiude in alto
        if kind == "retest":
            c1 = cc * 1.004
            push(cc * 1.001, c1 * 1.003, cc * 0.996, c1, av * 1.4)
            c2 = cc * 0.997
            push(c1 * 0.999, c1 * 1.002, c2 * 0.997, c2, av * 1.1)
            e_next = e + alpha * (c2 * 0.998 - e)
            low = e_next + a_mult_wick * atr
            c3 = c2 * 0.998
            push(c2, c2 * 1.002, low, c3, av * 0.9)
        elif kind == "breakout" and days_after:
            c1 = cc * 1.012
            push(cc * 1.003, c1 * 1.001, cc * 1.0, c1, av * 2.2)
    return pd.concat([h, pd.DataFrame(bars)], ignore_index=True)


def mirror(df: pd.DataFrame) -> pd.DataFrame:
    """Specchio logaritmico: i rialzi diventano ribassi (usato per i setup short)."""
    k = float(df["Close"].iloc[0]) ** 2
    m = df.copy()
    m["Open"], m["High"], m["Low"], m["Close"] = k / df["Open"], k / df["Low"], k / df["High"], k / df["Close"]
    return m


def scenario(kind: str, direction: str, seed: int, p0: float = 100.0, wick: float = 0.1,
             days_after: int = 0, n: int = 258, base_volume: float = 2e6) -> pd.DataFrame:
    hist = history(seed, n, p0, base_volume=base_volume)
    out = add_tail(hist, kind, a_mult_wick=wick, days_after=days_after)
    out.index = bdays(len(out))
    return mirror(out) if direction == "short" else out
