"""Universo sintetico deterministico per `scan.py --offline-demo` (nessuna rete)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .indicators import compute
from .pipeline import run_region
from .report import analyze_technical, fx_tables
from .synthetic import scenario

DEMO_RATES = {"EURUSD=X": 1.08, "JPY=X": 150.0, "HKD=X": 7.8, "CHF=X": 0.88, "AUDUSD=X": 0.65, "GBPUSD=X": 1.27}
DEMO_GENERATED = "2025-01-31T21:45:00Z"

# (suffisso, valuta, indice, [prezzo min, max], codice exchange per i titoli USA)
REGIONS = {
    "us": [("", "USD", "S&P 500", (25, 320)), ("", "USD", "S&P MidCap 400", (18, 150)),
           ("", "USD", "S&P SmallCap 600", (12, 60))],
    "europe": [(".MI", "EUR", "FTSE MIB", (8, 60)), (".DE", "EUR", "DAX", (30, 280)),
               (".PA", "EUR", "CAC 40", (25, 200)), (".SW", "CHF", "SMI", (40, 220)),
               (".MC", "EUR", "IBEX 35", (6, 40)), (".AS", "EUR", "AEX", (20, 150))],
    "asia": [(".T", "JPY", "Nikkei 225", (2500, 9500)), (".HK", "HKD", "Hang Seng", (60, 320)),
             (".AX", "AUD", "ASX 200", (15, 90))],
}
# (tipo, direzione, parametri, setup atteso)
SCENARIOS = [
    ("retest", "long", {"wick": 0.1}, "retest_13ema"),
    ("breakout", "long", {}, "rottura_massimo"),
    ("retest", "long", {"wick": -0.6}, "retest_13ema"),
    ("breakout", "long", {"days_after": 1}, "rottura_massimo"),
    ("retest", "short", {"wick": 0.1}, "retest_13ema"),
    ("breakout", "short", {}, "rottura_massimo"),
    ("noise", "long", {}, None),
    ("breakout", "long", {}, "rottura_massimo"),
    ("retest", "long", {"wick": -0.6}, "retest_13ema"),
    ("breakout", "short", {"days_after": 1}, "rottura_massimo"),
    ("retest", "short", {"wick": -0.6}, "retest_13ema"),
    ("noise", "short", {}, None),
]
NAMES = ["Alfa", "Borea", "Cirro", "Delta", "Egeo", "Faro", "Gemma", "Hydra", "Iride", "Jonio", "Kora", "Lira",
         "Meta", "Nova", "Onda", "Prisma", "Quarzo", "Rotta", "Sirio", "Tevere", "Umbra", "Vela", "Zefiro", "Aria"]
SECTORS = ["Technology", "Industrials", "Consumer Cyclical", "Financial Services", "Healthcare", "Energy",
           "Communication Services", "Basic Materials"]
US_EXCH = ["NMS", "NYQ", "NMS", "NGM", "NYQ", "ASE"]


def _tick(i: int, suffix: str) -> str:
    a, b = divmod(i, 26)
    letters = chr(65 + (i * 7 + 3) % 26) + chr(65 + (i * 11 + 5) % 26) + chr(65 + (i * 5 + a) % 26) + chr(65 + b % 26)
    if suffix == ".T":
        return f"{1301 + i * 37}.T"
    if suffix == ".HK":
        return f"{(i * 53 + 7):04d}.HK"
    if suffix == ".AX":
        return letters[:3] + ".AX"
    return letters + suffix


def build_demo_region(region: str, cfg: dict, n_per_index: int = 5):
    rng = np.random.default_rng({"us": 11, "europe": 22, "asia": 33}[region])
    rows, data, fund = [], {}, {}
    k = 0
    for suffix, cur, index, (pmin, pmax) in REGIONS[region]:
        for j in range(n_per_index):
            kind, direction, kw, expect = SCENARIOS[(k + (3 if region == "europe" else 0)) % len(SCENARIOS)]
            t = _tick(k + {"us": 0, "europe": 40, "asia": 80}[region], suffix)
            p0 = float(np.round(rng.uniform(pmin, pmax), 2))
            df = None
            for seed in range(1000 * (k + 1), 1000 * (k + 1) + 60):  # primo seed che produce il setup atteso
                cand = scenario(kind, direction, seed, p0=p0, **kw)
                tech = analyze_technical(compute(cand, cfg), cfg, 1.0)
                types = {s["type"] for s in tech["setups"]}
                if (expect is None and not types) or (expect in types):
                    df = cand
                    break
            if df is None:
                df = cand
            name = f"Demo {NAMES[k % len(NAMES)]} {index.split()[0]}"
            rows.append({"ticker": t, "name": name, "index": index, "currency": cur})
            data[t] = df
            cat_date = df.index[-1] - pd.offsets.BDay(3 if kind == "retest" else 1 if kw.get("days_after") else 0)
            fl = float(np.round(rng.uniform(40, 450), 1)) * 1e6
            fund[t] = {
                "float_shares": None if k % 9 == 4 else fl,
                "shares_outstanding": fl * 1.2,
                "market_cap": fl * p0 * 1.5,
                "sector": SECTORS[(k * 3) % len(SECTORS)],
                "exchange": US_EXCH[k % len(US_EXCH)] if region == "us" else None,
                "name": None,
                "earnings_dates": None if k % 7 == 3 else ([(cat_date - pd.offsets.BDay(2)).strftime("%Y-%m-%d")]
                                                           if k % 3 != 1 else []),
            }
            k += 1
    # titolo "rotto": poche barre, per esercitare il conteggio degli scartati
    rows.append({"ticker": "BROKEN" + (REGIONS[region][0][0] or ""), "name": "Demo senza dati", "index": "n/a",
                 "currency": REGIONS[region][0][1]})
    return pd.DataFrame(rows), data, fund


def build_demo_payloads(cfg: dict) -> dict:
    fx_usd, fx_eur = fx_tables(DEMO_RATES)
    out = {}
    for region in ("asia", "europe", "us"):
        uni, data, fund = build_demo_region(region, cfg)
        out[region] = run_region(region, uni, data, fx_usd, fx_eur, lambda ts, f=fund: {t: f[t] for t in ts if t in f},
                                 cfg, generated_utc=DEMO_GENERATED, log=lambda *_: None)
    return out
