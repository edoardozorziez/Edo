"""Setup di ingresso giornalieri (long; short simmetrico). Funzioni pure."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .indicators import nearest_barrier, round_tick


def _targets(entry: float, stop: float, direction: str, levels: dict, cfg: dict) -> dict:
    tc = cfg["setups"]["targets"]
    tick = cfg["setups"]["tick"]
    sign = 1 if direction == "long" else -1
    risk = abs(entry - stop)
    t1 = round_tick(entry + sign * tc["t1_r"] * risk, tick)
    t2 = round_tick(entry + sign * tc["t2_r"] * risk, tick)
    res, _name = nearest_barrier(levels, entry, direction)
    warnings = []
    rr_t2 = round((abs(t2 - entry)) / risk, 2) if risk > 0 else None
    rr_real = rr_t2
    if res is not None and risk > 0:
        before_t2 = (res < t2) if direction == "long" else (res > t2)
        if before_t2:
            rr_real = round(abs(res - entry) / risk, 2)
            warnings.append("resistenza prima del target" if direction == "long" else "supporto prima del target")
    if rr_real is not None and rr_real < tc["rr_realistico_min"]:
        warnings.append(f"rr realistico < {tc['rr_realistico_min']}")
    return {"risk_per_share": round(risk, 4), "t1": t1, "t2": t2, "rr_t2": rr_t2, "rr_realistico": rr_real,
            "resistance": None if res is None else round(float(res), 2), "warnings": warnings}


def setup_retest(ind: pd.DataFrame, cat: dict, levels: dict, cfg: dict) -> dict | None:
    sc = cfg["setups"]["retest_13ema"]
    tick = cfg["setups"]["tick"]
    n = len(ind)
    ci = cat["pos"]
    if ci >= n - 1:  # il catalizzatore e' oggi: nessun "primo retest" possibile
        return None
    long = cat["direction"] == "long"
    d = ind.iloc[-1]
    atr = d["atr"]
    if np.isnan(atr) or atr <= 0 or np.isnan(d["sma200"]):
        return None
    touch = sc["touch_atr"] * atr
    if long:
        trend = d["Close"] > d["ema13"] > d["ema20"] and d["Close"] > d["sma200"]
        touched = d["Low"] <= d["ema13"] + touch and d["Close"] >= d["ema13"]
    else:
        trend = d["Close"] < d["ema13"] < d["ema20"] and d["Close"] < d["sma200"]
        touched = d["High"] >= d["ema13"] - touch and d["Close"] <= d["ema13"]
    if not (trend and touched):
        return None
    mid = ind.iloc[ci + 1:n - 1]  # fra il catalizzatore (escluso) e ieri
    if len(mid):
        t = sc["touch_atr"] * mid["atr"]
        prior = (mid["Low"] <= mid["ema13"] + t) if long else (mid["High"] >= mid["ema13"] - t)
        if bool(prior.any()):
            return None
    entry = round_tick(float(d["ema13"]), tick)
    last3 = ind.iloc[-sc["stop_lookback"]:]
    buf = sc["stop_buffer_atr"] * atr
    clamped = False
    if long:
        stop = float(last3["Low"].min()) - buf
        if entry - stop < sc["min_risk_atr"] * atr:
            stop, clamped = entry - sc["min_risk_atr"] * atr, True
    else:
        stop = float(last3["High"].max()) + buf
        if stop - entry < sc["min_risk_atr"] * atr:
            stop, clamped = entry + sc["min_risk_atr"] * atr, True
    stop = round_tick(stop, tick)
    out = {"type": "retest_13ema", "direction": cat["direction"], "short": not long, "order_type": "LIMIT",
           "entry": entry, "stop": stop, "stop_clamped": clamped, "valid": "solo sessione successiva"}
    out.update(_targets(entry, stop, cat["direction"], levels, cfg))
    return out


def setup_breakout(ind: pd.DataFrame, cat: dict, levels: dict, cfg: dict) -> dict | None:
    sc = cfg["setups"]["rottura_massimo"]
    tick = cfg["setups"]["tick"]
    n = len(ind)
    if cat["pos"] < n - 2:  # oggi deve essere il catalizzatore o il giorno dopo
        return None
    long = cat["direction"] == "long"
    d = ind.iloc[-1]
    atr = d["atr"]
    if np.isnan(atr) or atr <= 0 or np.isnan(d["pos"]) or np.isnan(d["rvol"]):
        return None
    if d["rvol"] < sc["rvol_min"]:
        return None
    if long:
        if not (d["pos"] >= sc["close_pos_min"] and d["Close"] > d["ema13"]):
            return None
        trigger = float(d["High"]) + sc["trigger_buffer_atr"] * atr
        limit = trigger + sc["limit_buffer_atr"] * atr
        stop = float(d["Low"]) - sc["stop_buffer_atr"] * atr
    else:
        if not (d["pos"] <= 1 - sc["close_pos_min"] and d["Close"] < d["ema13"]):
            return None
        trigger = float(d["Low"]) - sc["trigger_buffer_atr"] * atr
        limit = trigger - sc["limit_buffer_atr"] * atr
        stop = float(d["High"]) + sc["stop_buffer_atr"] * atr
    entry = round_tick(trigger, tick)
    clamped = False
    max_risk = sc["max_risk_atr"] * atr
    if abs(entry - stop) > max_risk:
        stop = entry - max_risk if long else entry + max_risk
        clamped = True
    stop = round_tick(stop, tick)
    out = {"type": "rottura_massimo", "direction": cat["direction"], "short": not long,
           "order_type": "STOP-LIMIT", "entry": entry, "limit": round_tick(limit, tick), "stop": stop,
           "stop_clamped": clamped, "valid": "solo sessione successiva"}
    out.update(_targets(entry, stop, cat["direction"], levels, cfg))
    return out


def find_setups(ind: pd.DataFrame, cat: dict | None, levels: dict, cfg: dict) -> list[dict]:
    if cat is None:
        return []
    res = []
    for fn in (setup_retest, setup_breakout):
        s = fn(ind, cat, levels, cfg)
        if s and s["risk_per_share"] and s["risk_per_share"] > 0:
            res.append(s)
    return res
