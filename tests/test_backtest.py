import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

from screener.backtest import (build_output, candidate_days, decode_trades, fund_as_of, fx_on, signals_at,
                               signals_for)
from screener.indicators import compute
from screener.report import analyze_technical, build_result, sanitize
from screener.synthetic import scenario
from conftest import find_seed

FUND = {"float_shares": 120e6, "shares_outstanding": 130e6, "sector": "Technology", "exchange": "NMS",
        "name": "Demo Inc", "earnings_dates": None}
META = {"ticker": "DEMO", "name": "Demo", "index": "x", "currency": "USD", "region": "us"}
ONE = lambda when: 1.0


def extended(cfg, kind="retest", direction="long", setup="retest_13ema", after=15):
    """Scenario con il setup al giorno T, seguito da `after` sedute casuali."""
    df = find_seed(kind, direction, cfg, setup)[0]
    t = len(df) - 1
    rng = np.random.default_rng(7)
    last = float(df["Close"].iloc[-1])
    rows = []
    for _ in range(after):
        o = last * (1 + rng.normal(0, 0.01))
        c = o * (1 + rng.normal(0, 0.02))
        rows.append({"Open": o, "High": max(o, c) * 1.01, "Low": min(o, c) * 0.99, "Close": c, "Volume": 2e6})
        last = c
    idx = pd.bdate_range(df.index[-1] + pd.Timedelta(days=1), periods=after)
    return pd.concat([df, pd.DataFrame(rows, index=idx)]), t


@pytest.mark.parametrize("kind,direction,setup", [("retest", "long", "retest_13ema"),
                                                  ("breakout", "short", "rottura_massimo")])
def test_no_look_ahead(cfg, kind, direction, setup):
    full, t = extended(cfg, kind, direction, setup)
    ind_full = compute(full, cfg)
    for day in (t - 1, t, t + 3):
        cut = compute(full.iloc[:day + 1], cfg)
        pd.testing.assert_frame_equal(ind_full.iloc[:day + 1], cut)
        a = signals_at(ind_full, day, META, cfg, 1.0, 0.9, FUND)
        b = build_result(META, cut, cfg, 1.0, fund_as_of(FUND, cut.index[-1].date(), cfg), None, 0.9)
        tech = analyze_technical(cut, cfg, 1.0)
        if not tech["setups"]:
            assert a is None
        else:
            assert sanitize(a) == sanitize(b)
    assert signals_at(ind_full, t, META, cfg, 1.0, 0.9, FUND)["setups"]


def test_signals_for_simulates_following_bars(cfg):
    full, t = extended(cfg)
    days = candidate_days(full, cfg, date(2000, 1, 1), ONE)
    assert t in days
    trades = signals_for(full, META, cfg, days, ONE, ONE, FUND)
    day = full.index[t].strftime("%Y-%m-%d")
    mine = [x for x in trades if x["date"] == day and x["setup"] == "retest_13ema"]
    assert len(mine) == 1
    tr = mine[0]
    assert tr["status"] in ("chiuso", "non_eseguito")
    assert tr["classe"] and set(tr["pilastri"]) == {"catalizzatore", "struttura", "rischio_rendimento", "titolo"}
    # stesso segnale senza il futuro: stessi livelli, ordine ancora in attesa
    cut = full.iloc[:t + 1]
    again = [x for x in signals_for(cut, META, cfg, candidate_days(cut, cfg, date(2000, 1, 1), ONE), ONE, ONE, FUND)
             if x["date"] == day and x["setup"] == "retest_13ema"][0]
    assert again["status"] == "in_attesa"
    for k in ("entry", "stop", "t1", "t2", "classe", "pilastri", "conformita"):
        assert again[k] == tr[k]


def test_start_date_limits_signals(cfg):
    full, t = extended(cfg)
    start = full.index[t + 1].date()
    assert all(full.index[i].date() >= start for i in candidate_days(full, cfg, start, ONE))


def test_fx_on_never_uses_future():
    s = pd.Series([1.0, 2.0], index=pd.to_datetime(["2025-01-02", "2025-01-06"]))
    assert fx_on(s, pd.Timestamp("2025-01-05")) == 1.0
    assert fx_on(s, pd.Timestamp("2025-01-06")) == 2.0
    assert fx_on(s, pd.Timestamp("2025-01-01")) is None and fx_on(None, pd.Timestamp("2025-01-01")) is None


def test_fund_as_of(cfg):
    f = dict(FUND, earnings_dates=["2024-01-10", "2024-04-10", "2030-01-01"])
    assert fund_as_of(f, date(2024, 5, 1), cfg)["earnings_dates"] == ["2024-01-10", "2024-04-10"]
    assert fund_as_of(f, date(2023, 5, 1), cfg)["earnings_dates"] is None      # storia non coperta: n/d
    assert fund_as_of(f, date(2024, 1, 15), cfg)["earnings_dates"] is None
    assert fund_as_of(None, date(2024, 5, 1), cfg) is None


def test_output_roundtrip_and_stats(cfg):
    full, _ = extended(cfg)
    trades = signals_for(full, META, cfg, candidate_days(full, cfg, date(2000, 1, 1), ONE), ONE, ONE, FUND)
    out = build_output("us", trades, cfg, 3, date(2022, 1, 1), "2025-03-01", {"universe": 1})
    json.dumps(out, allow_nan=False)
    back = decode_trades(out)
    assert len(back) == len(trades) == out["counts"]["signals"] == out["stats"]["totale"]["segnali"]
    by = {(x["date"], x["setup"]): x for x in trades}
    for b in back:
        o = by[(b["date"], b["setup"])]
        for k in ("status", "classe", "direction", "pilastri", "exit_date", "conformita"):
            assert b[k] == o[k], k
        assert b["reason"] == o["reason"]
        if o["r"] is not None:
            assert b["r"] == pytest.approx(o["r"], abs=1e-3)
