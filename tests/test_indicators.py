import numpy as np
import pandas as pd
import pytest

from screener.indicators import (compute, ema, find_catalyst, key_levels, nearest_barrier, round_tick,
                                 true_range, wilder_atr)
from screener.synthetic import flat_frame
from conftest import set_bar


def test_ema_matches_manual_recursion():
    s = pd.Series([10, 11, 12, 11, 13, 15, 14.0])
    a = 2 / (13 + 1)
    exp = [10.0]
    for x in s.iloc[1:]:
        exp.append(exp[-1] + a * (x - exp[-1]))
    assert np.allclose(ema(s, 13).to_numpy(), exp)


def test_true_range_uses_previous_close():
    h = pd.Series([10.0, 15.0]); l = pd.Series([9.0, 14.0]); c = pd.Series([9.5, 14.5])
    tr = true_range(h, l, c)
    assert tr.iloc[0] == 1.0
    assert tr.iloc[1] == pytest.approx(5.5)  # |15-9.5|


def test_wilder_atr_manual():
    rng = np.random.default_rng(1)
    c = 100 + rng.normal(0, 1, 40).cumsum()
    h, l = pd.Series(c + 1.0), pd.Series(c - 1.0)
    c = pd.Series(c)
    tr = true_range(h, l, c).to_numpy()
    exp = np.full(40, np.nan)
    exp[13] = tr[:14].mean()
    for i in range(14, 40):
        exp[i] = (exp[i - 1] * 13 + tr[i]) / 14
    got = wilder_atr(h, l, c, 14).to_numpy()
    assert np.isnan(got[:13]).all()
    assert np.allclose(got[13:], exp[13:])


def test_atr_flat_is_range(flat):
    ind = compute(flat, {"indicators": {"ema_fast": 13, "ema_slow": 20, "sma_mid": 100, "sma_long": 200,
                                        "atr_period": 14, "vol_avg_period": 20, "week52_bars": 252}})
    assert ind["atr"].iloc[-1] == pytest.approx(1.0)
    assert ind["ema13"].iloc[-1] == pytest.approx(100.0)
    assert ind["sma200"].iloc[-1] == pytest.approx(100.0)


def test_rvol_uses_previous_20_sessions_not_today(flat, cfg):
    d = set_bar(flat, -1, 100, 101, 99, 100, 3_000_000)
    ind = compute(d, cfg)
    assert ind["avgvol"].iloc[-1] == pytest.approx(1_000_000)   # esclude oggi
    assert ind["rvol"].iloc[-1] == pytest.approx(3.0)           # (con oggi incluso sarebbe 2.73)
    # le barre precedenti non sono contaminate
    assert ind["rvol"].iloc[-2] == pytest.approx(1.0)
    # la media 20 e' sulle 20 barre prima di oggi
    d2 = flat.copy(); d2.iloc[-21:-1, d2.columns.get_loc("Volume")] = 2_000_000.0
    d2.iloc[-22, d2.columns.get_loc("Volume")] = 9_000_000.0  # fuori finestra
    assert compute(d2, cfg)["avgvol"].iloc[-1] == pytest.approx(2_000_000)


def test_gap_change_pos(catalyst_today, cfg):
    ind = compute(catalyst_today, cfg)
    last = ind.iloc[-1]
    assert last["gap_pct"] == pytest.approx(1.0)
    assert last["chg_pct"] == pytest.approx(5.5)
    assert last["pos"] == pytest.approx((105.5 - 100.8) / (106 - 100.8))


def test_pos_nan_when_no_range(cfg):
    d = flat_frame(260, 100, rng_pct=0.0)
    assert np.isnan(compute(d, cfg)["pos"].iloc[-1])


def test_key_levels_52w_window(cfg):
    flat = flat_frame(400, 100.0, 1_000_000, 0.01)
    d = set_bar(flat, -300, 100, 500, 90, 100)   # fuori dalle 252 barre
    d = set_bar(d, -100, 100, 130, 100, 100)     # dentro
    d = set_bar(d, -50, 100, 100.5, 60, 100)
    lv = key_levels(compute(d, cfg), cfg)
    assert lv["high52"] == 130 and lv["low52"] == 60
    assert lv["ema13"] == pytest.approx(100, abs=1e-6)


def test_nearest_barrier_long_and_short():
    lv = {"high52": 120.0, "sma100": 108.0, "sma200": 95.0, "low52": 80.0}
    assert nearest_barrier(lv, 100, "long") == (108.0, "sma100")
    assert nearest_barrier(lv, 100, "short") == (95.0, "sma200")
    assert nearest_barrier(lv, 125, "long") == (None, None)
    assert nearest_barrier(lv, 70, "short") == (None, None)
    lv2 = dict(lv, sma100=float("nan"))
    assert nearest_barrier(lv2, 100, "long") == (120.0, "high52")


# ---- catalizzatore ----
def test_no_catalyst_in_flat(flat, cfg):
    assert find_catalyst(compute(flat, cfg), cfg) is None


def test_catalyst_today_long(catalyst_today, cfg):
    c = find_catalyst(compute(catalyst_today, cfg), cfg)
    assert c["direction"] == "long" and c["days_ago"] == 0
    assert c["change_pct"] == pytest.approx(5.5) and c["gap_pct"] == pytest.approx(1.0)
    assert c["rvol"] == pytest.approx(3.0)
    assert c["date"] == catalyst_today.index[-1].strftime("%Y-%m-%d")


def test_catalyst_by_gap_only_short(flat, cfg):
    d = set_bar(flat, -2, 96.0, 96.5, 95.5, 96.2, 2_000_000)  # gap -4%, var -3.8%
    c = find_catalyst(compute(d, cfg), cfg)
    assert c["direction"] == "short" and c["days_ago"] == 1


def test_catalyst_gap_sign_wins_over_var_sign(flat, cfg):
    # gap -4% ma chiude +0.5%? var < soglia: direzione dal gap
    d = set_bar(flat, -1, 96.0, 100.6, 95.9, 100.5, 2_000_000)
    c = find_catalyst(compute(d, cfg), cfg)
    assert c["direction"] == "short"


def test_catalyst_multiple_picks_largest_gap(flat, cfg):
    d = set_bar(flat, -4, 104.0, 105.0, 103.8, 104.5, 2e6)    # gap +4
    d = set_bar(d, -3, 104.6, 105.0, 104.0, 104.8, 1e6)
    d = set_bar(d, -2, 104.8, 105.0, 104.0, 104.8, 1e6)
    d = set_bar(d, -1, 104.8, 109.0, 104.8, 108.9, 1e6)       # var +3.9 gap 0
    c = find_catalyst(compute(d, cfg), cfg)
    assert c["days_ago"] == 3  # il gap piu' grande, non il piu' recente


def test_catalyst_outside_lookback_ignored(flat, cfg):
    d = set_bar(flat, -6, 100, 106, 100, 105.5, 3e6)
    d = set_bar(d, -5, 105.5, 106, 105, 105.5, 1e6)
    for i in (-4, -3, -2, -1):
        d = set_bar(d, i, 105.5, 106, 105, 105.5, 1e6)
    assert find_catalyst(compute(d, cfg), cfg) is None
    # a 5 barre fa (ultima delle 5) e' ancora valido
    d = set_bar(flat, -5, 100, 106, 100, 105.5, 3e6)
    for i in (-4, -3, -2, -1):
        d = set_bar(d, i, 105.5, 106, 105, 105.5, 1e6)
    assert find_catalyst(compute(d, cfg), cfg)["days_ago"] == 4


def test_catalyst_threshold_boundary(flat, cfg):
    d = set_bar(flat, -1, 100, 103.6, 100, 103.4, 1e6)   # +3.4% < 3.5
    assert find_catalyst(compute(d, cfg), cfg) is None
    d = set_bar(flat, -1, 100, 103.6, 100, 103.5, 1e6)
    assert find_catalyst(compute(d, cfg), cfg) is not None


def test_round_tick():
    assert round_tick(10.004) == 10.0
    assert round_tick(10.006) == 10.01
    assert round_tick(7.123, 0.05) == 7.1
