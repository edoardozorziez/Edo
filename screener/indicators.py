"""Indicatori tecnici e giorno catalizzatore. Funzioni pure su DataFrame OHLCV
(colonne Open, High, Low, Close, Volume; indice = date; ultima riga = ultima barra chiusa)."""
from __future__ import annotations

import numpy as np
import pandas as pd

OHLCV = ["Open", "High", "Low", "Close", "Volume"]


def ema(s: pd.Series, span: int) -> pd.Series:
    return s.ewm(span=span, adjust=False).mean()


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n).mean()


def true_range(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    pc = close.shift(1)
    return pd.concat([high - low, (high - pc).abs(), (low - pc).abs()], axis=1).max(axis=1)


def wilder_atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    """ATR di Wilder: primo valore = media dei primi `period` TR, poi (prev*(p-1)+TR)/p."""
    tr = true_range(high, low, close).to_numpy(dtype=float)
    out = np.full(len(tr), np.nan)
    if len(tr) >= period:
        out[period - 1] = tr[:period].mean()
        for i in range(period, len(tr)):
            out[i] = (out[i - 1] * (period - 1) + tr[i]) / period
    return pd.Series(out, index=high.index)


def compute(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Aggiunge le colonne indicatore. RVOL = volume / media delle 20 sessioni PRECEDENTI."""
    ic = cfg["indicators"]
    d = df[OHLCV].astype(float).copy()
    d["ema13"] = ema(d["Close"], ic["ema_fast"])
    d["ema20"] = ema(d["Close"], ic["ema_slow"])
    d["sma100"] = sma(d["Close"], ic["sma_mid"])
    d["sma200"] = sma(d["Close"], ic["sma_long"])
    d["atr"] = wilder_atr(d["High"], d["Low"], d["Close"], ic["atr_period"])
    d["avgvol"] = d["Volume"].shift(1).rolling(ic["vol_avg_period"]).mean()
    d["rvol"] = d["Volume"] / d["avgvol"].where(d["avgvol"] > 0)
    pc = d["Close"].shift(1)
    d["gap_pct"] = (d["Open"] / pc - 1) * 100
    d["chg_pct"] = (d["Close"] / pc - 1) * 100
    rng = d["High"] - d["Low"]
    d["pos"] = ((d["Close"] - d["Low"]) / rng.where(rng > 0))
    return d


def key_levels(ind: pd.DataFrame, cfg: dict) -> dict:
    n = cfg["indicators"]["week52_bars"]
    last = ind.iloc[-1]
    return {
        "ema13": float(last["ema13"]), "ema20": float(last["ema20"]),
        "sma100": float(last["sma100"]), "sma200": float(last["sma200"]),
        "high52": float(ind["High"].iloc[-n:].max()), "low52": float(ind["Low"].iloc[-n:].min()),
    }


def nearest_barrier(levels: dict, ref: float, direction: str):
    """Resistenza (long) o supporto (short) piu' vicino a `ref`: fra max/min 52s, SMA100, SMA200.
    Ritorna (valore, nome) oppure (None, None)."""
    if direction == "long":
        c = [(levels[k], k) for k in ("high52", "sma100", "sma200") if _ok(levels[k]) and levels[k] > ref]
        return min(c) if c else (None, None)
    c = [(levels[k], k) for k in ("low52", "sma100", "sma200") if _ok(levels[k]) and levels[k] < ref]
    return max(c) if c else (None, None)


def _ok(x) -> bool:
    return x is not None and not (isinstance(x, float) and np.isnan(x))


def catalyst_mask(gap: np.ndarray, chg: np.ndarray, cfg: dict) -> np.ndarray:
    """Sedute che qualificano come catalizzatore: |gap%| o |var%| >= soglia (NaN -> False)."""
    thr = cfg["catalyst"]["threshold_pct"] - 1e-9   # tolleranza per l'arrotondamento in virgola mobile
    with np.errstate(invalid="ignore"):
        m = (np.abs(gap) >= thr) | (np.abs(chg) >= thr)
    return m & ~np.isnan(gap) & ~np.isnan(chg)


def find_catalyst(ind: pd.DataFrame, cfg: dict) -> dict | None:
    """Fra le ultime `lookback` sessioni: quelle con |gap%| o |var%| >= soglia; se piu' d'una vince
    |gap| maggiore (a parita' la piu' recente). Direzione = segno del gap se supera la soglia, altrimenti
    segno della variazione."""
    thr = cfg["catalyst"]["threshold_pct"] - 1e-9   # tolleranza per l'arrotondamento in virgola mobile
    n = len(ind)
    start = max(1, n - cfg["catalyst"]["lookback"])
    gap = ind["gap_pct"].to_numpy()
    chg = ind["chg_pct"].to_numpy()
    cand = [start + int(i) for i in np.flatnonzero(catalyst_mask(gap[start:n], chg[start:n], cfg))]
    if not cand:
        return None
    i = cand[0] if len(cand) == 1 else max(cand, key=lambda j: (abs(gap[j]), j))
    move = gap[i] if abs(gap[i]) >= thr else chg[i]
    rv = ind["rvol"].iloc[i]
    return {
        "pos": int(i),
        "date": pd.Timestamp(ind.index[i]).strftime("%Y-%m-%d"),
        "gap_pct": round(float(gap[i]), 2),
        "change_pct": round(float(chg[i]), 2),
        "rvol": None if np.isnan(rv) else round(float(rv), 2),
        "direction": "long" if move > 0 else "short",
        "days_ago": int(n - 1 - i),
    }


def round_tick(x: float, tick: float = 0.01) -> float:
    return round(round(x / tick) * tick, 6)
