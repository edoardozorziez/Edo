import pytest

from screener.indicators import compute, find_catalyst, key_levels
from screener.setups import _targets, find_setups, setup_breakout, setup_retest
from conftest import find_seed, set_bar

LV_NONE = {"high52": 1e9, "sma100": 1e9, "sma200": 1e9, "low52": 0.0}


# ---------------- target e rr_realistico ----------------
def test_targets_long_no_resistance_in_range(cfg):
    t = _targets(100.0, 98.0, "long", dict(LV_NONE, high52=110.0), cfg)   # R=2, T1=103, T2=104
    assert (t["t1"], t["t2"], t["risk_per_share"]) == (103.0, 104.0, 2.0)
    assert t["rr_t2"] == 2.0 and t["rr_realistico"] == 2.0 and t["warnings"] == []
    assert t["resistance"] == 110.0


def test_targets_long_resistance_before_t2(cfg):
    t = _targets(100.0, 98.0, "long", dict(LV_NONE, high52=103.5), cfg)
    assert t["rr_realistico"] == 1.75
    assert "resistenza prima del target" in t["warnings"]
    assert not any("rr realistico" in w for w in t["warnings"])           # 1.75 >= 1.5


def test_targets_long_low_rr_keeps_setup_with_warning(cfg):
    t = _targets(100.0, 98.0, "long", dict(LV_NONE, high52=102.0), cfg)
    assert t["rr_realistico"] == 1.0
    assert "resistenza prima del target" in t["warnings"]
    assert any("rr realistico < 1.5" in w for w in t["warnings"])


def test_targets_resistance_exactly_at_t2_is_not_before(cfg):
    t = _targets(100.0, 98.0, "long", dict(LV_NONE, high52=104.0), cfg)
    assert t["rr_realistico"] == 2.0 and t["warnings"] == []


def test_targets_no_resistance_at_all(cfg):
    t = _targets(100.0, 98.0, "long", {"high52": 90.0, "sma100": 90.0, "sma200": 90.0, "low52": 50.0}, cfg)
    assert t["resistance"] is None and t["rr_realistico"] == 2.0


def test_targets_short_mirror(cfg):
    lv = {"low52": 96.5, "sma100": 1.0, "sma200": 1.0, "high52": 200.0}
    t = _targets(100.0, 102.0, "short", lv, cfg)       # R=2, T1=97, T2=96
    assert (t["t1"], t["t2"]) == (97.0, 96.0)
    assert t["rr_realistico"] == 1.75 and "supporto prima del target" in t["warnings"]


def test_targets_ignore_levels_behind_entry(cfg):
    # SMA100 sotto l'ingresso non e' una resistenza per un long
    t = _targets(100.0, 98.0, "long", {"high52": 150.0, "sma100": 99.0, "sma200": 90.0, "low52": 50.0}, cfg)
    assert t["resistance"] == 150.0


# ---------------- setup A: retest 13EMA ----------------
def test_retest_long_numbers(cfg):
    df, ind, tech, s = find_seed("retest", "long", cfg, "retest_13ema", wick=-0.6)
    d = ind.iloc[-1]
    atr = d["atr"]
    assert s["direction"] == "long" and s["short"] is False and s["order_type"] == "LIMIT"
    assert s["entry"] == round(d["ema13"], 2)
    exp_stop = round(float(ind["Low"].iloc[-3:].min()) - 0.1 * atr, 2)
    assert s["stop_clamped"] is False and s["stop"] == pytest.approx(exp_stop, abs=0.011)
    assert d["Low"] <= d["ema13"] + 0.25 * atr and d["Close"] >= d["ema13"]
    R = s["entry"] - s["stop"]
    assert R >= 0.5 * atr - 0.011
    assert s["t1"] == pytest.approx(round(s["entry"] + 1.5 * R, 2), abs=0.011)
    assert s["t2"] == pytest.approx(round(s["entry"] + 2 * R, 2), abs=0.011)
    assert s["rr_t2"] == pytest.approx(2.0, abs=0.02)
    assert s["valid"] == "solo sessione successiva"


def test_retest_long_stop_clamped_to_half_atr(cfg):
    df, ind, tech, s = find_seed("retest", "long", cfg, "retest_13ema", wick=0.1)
    atr = ind["atr"].iloc[-1]
    assert s["stop_clamped"] is True
    assert s["stop"] == pytest.approx(s["entry"] - 0.5 * atr, abs=0.011)
    assert s["risk_per_share"] == pytest.approx(0.5 * atr, abs=0.011)


def test_retest_short_numbers_and_clamp(cfg):
    df, ind, tech, s = find_seed("retest", "short", cfg, "retest_13ema", wick=-0.6)
    d, atr = ind.iloc[-1], ind["atr"].iloc[-1]
    assert s["direction"] == "short" and s["short"] is True
    assert s["entry"] == round(d["ema13"], 2)
    assert s["stop"] > s["entry"] and s["t1"] < s["entry"] and s["t2"] < s["t1"]
    assert d["Close"] < d["ema13"] < d["ema20"] and d["Close"] < d["sma200"]
    assert s["stop"] == pytest.approx(float(ind["High"].iloc[-3:].max()) + 0.1 * atr, abs=0.011)
    df, ind, tech, s = find_seed("retest", "short", cfg, "retest_13ema", wick=0.1)
    atr = ind["atr"].iloc[-1]
    assert s["stop_clamped"] is True and s["stop"] == pytest.approx(s["entry"] + 0.5 * atr, abs=0.011)


def test_retest_requires_trend(cfg):
    df, ind, tech, s = find_seed("retest", "long", cfg, "retest_13ema", wick=-0.6)
    # chiusura sotto EMA13: niente setup
    d = ind.iloc[-1]
    c = float(d["ema13"]) - 4.0
    bad = set_bar(df, -1, d["Open"], d["High"], c - 0.1, c)
    ind2 = compute(bad, cfg)
    cat = find_catalyst(ind2, cfg)
    assert setup_retest(ind2, cat, key_levels(ind2, cfg), cfg) is None


def test_retest_requires_first_contact(cfg):
    df, ind, tech, s = find_seed("retest", "long", cfg, "retest_13ema", wick=-0.6)
    cat = find_catalyst(ind, cfg)
    # un tocco precedente (ieri) alla EMA13 invalida il "primo contatto"
    y = ind.iloc[-2]
    bad = set_bar(df, -2, y["Open"], y["High"], float(y["ema13"]), y["Close"])
    ind2 = compute(bad, cfg)
    assert setup_retest(ind2, find_catalyst(ind2, cfg), key_levels(ind2, cfg), cfg) is None


def test_retest_not_when_catalyst_is_today(catalyst_today, cfg):
    ind = compute(catalyst_today, cfg)
    assert setup_retest(ind, find_catalyst(ind, cfg), key_levels(ind, cfg), cfg) is None


def test_retest_requires_touch(cfg):
    df, ind, tech, s = find_seed("retest", "long", cfg, "retest_13ema", wick=-0.6)
    d = ind.iloc[-1]
    atr = d["atr"]
    # il minimo di oggi resta troppo sopra la EMA13 (> 0.25 ATR): nessun retest
    bad = set_bar(df, -1, d["Open"], d["High"] + 5, d["ema13"] + 0.6 * atr, d["Close"])
    ind2 = compute(bad, cfg)
    assert setup_retest(ind2, find_catalyst(ind2, cfg), key_levels(ind2, cfg), cfg) is None


# ---------------- setup B: rottura massimo ----------------
def test_breakout_long_numbers(cfg):
    df, ind, tech, s = find_seed("breakout", "long", cfg, "rottura_massimo")
    d, atr = ind.iloc[-1], ind["atr"].iloc[-1]
    assert s["order_type"] == "STOP-LIMIT"
    assert s["entry"] == pytest.approx(round(d["High"] + 0.05 * atr, 2), abs=0.011)
    assert s["limit"] == pytest.approx(round(d["High"] + 0.15 * atr, 2), abs=0.011)
    assert d["pos"] >= 0.75 and d["rvol"] >= 1.5 and d["Close"] > d["ema13"]
    if not s["stop_clamped"]:
        assert s["stop"] == pytest.approx(round(d["Low"] - 0.05 * atr, 2), abs=0.011)
    assert s["risk_per_share"] <= 1.5 * atr + 0.011


def test_breakout_day_after_catalyst(cfg):
    df, ind, tech, s = find_seed("breakout", "long", cfg, "rottura_massimo", days_after=1)
    assert find_catalyst(ind, cfg)["days_ago"] == 1


def test_breakout_stop_clamped_to_1_5_atr(cfg):
    df, ind, tech, s = find_seed("breakout", "long", cfg, "rottura_massimo")
    d = ind.iloc[-1]
    atr0 = ind["atr"].iloc[-1]
    # chiusura = massimo, minimo molto piu' in basso: rischio naturale > 1.5 ATR
    bad = set_bar(df, -1, d["Open"], d["Close"], d["Close"] - 4 * atr0, d["Close"])
    ind2 = compute(bad, cfg)
    atr = ind2["atr"].iloc[-1]
    s2 = setup_breakout(ind2, find_catalyst(ind2, cfg), key_levels(ind2, cfg), cfg)
    assert s2["stop_clamped"] is True
    assert s2["stop"] == pytest.approx(s2["entry"] - 1.5 * atr, abs=0.011)


def test_breakout_short_numbers_and_clamp(cfg):
    df, ind, tech, s = find_seed("breakout", "short", cfg, "rottura_massimo")
    d, atr = ind.iloc[-1], ind["atr"].iloc[-1]
    assert s["direction"] == "short" and s["short"] is True
    assert s["entry"] == pytest.approx(round(d["Low"] - 0.05 * atr, 2), abs=0.011)
    assert s["limit"] < s["entry"] < s["stop"] and s["t2"] < s["t1"] < s["entry"]
    assert d["pos"] <= 0.25 and d["Close"] < d["ema13"]
    bad = set_bar(df, -1, d["Open"], d["Close"] + 4 * atr, d["Close"], d["Close"])
    ind2 = compute(bad, cfg)
    s2 = setup_breakout(ind2, find_catalyst(ind2, cfg), key_levels(ind2, cfg), cfg)
    assert s2["stop_clamped"] is True
    assert s2["stop"] == pytest.approx(s2["entry"] + 1.5 * ind2["atr"].iloc[-1], abs=0.011)


def test_breakout_needs_volume_and_close_position(cfg):
    df, ind, tech, s = find_seed("breakout", "long", cfg, "rottura_massimo")
    d = ind.iloc[-1]
    low_vol = set_bar(df, -1, d["Open"], d["High"], d["Low"], d["Close"], float(d["avgvol"]) * 1.4)
    i2 = compute(low_vol, cfg)
    assert setup_breakout(i2, find_catalyst(i2, cfg), key_levels(i2, cfg), cfg) is None
    mid_close = set_bar(df, -1, d["Open"], d["High"], d["Low"], d["Low"] + 0.6 * (d["High"] - d["Low"]))
    i3 = compute(mid_close, cfg)
    assert setup_breakout(i3, find_catalyst(i3, cfg), key_levels(i3, cfg), cfg) is None


def test_breakout_only_today_or_day_after(cfg):
    df, ind, tech, s = find_seed("breakout", "long", cfg, "rottura_massimo")
    # aggiungo 2 barre normali: il catalizzatore e' ora a 2 sessioni fa
    import pandas as pd
    extra = pd.DataFrame({"Open": [df["Close"].iloc[-1]] * 2, "High": [df["High"].iloc[-1]] * 2,
                          "Low": [df["Close"].iloc[-1] * 0.99] * 2, "Close": [df["Close"].iloc[-1]] * 2,
                          "Volume": [5e6] * 2},
                         index=pd.bdate_range(df.index[-1] + pd.offsets.BDay(1), periods=2))
    ext = pd.concat([df, extra])
    i2 = compute(ext, cfg)
    cat = find_catalyst(i2, cfg)
    assert cat["days_ago"] == 2
    assert setup_breakout(i2, cat, key_levels(i2, cfg), cfg) is None


def test_find_setups_none_without_catalyst(flat, cfg):
    ind = compute(flat, cfg)
    assert find_setups(ind, None, key_levels(ind, cfg), cfg) == []


def test_noise_has_no_setups(cfg):
    from screener.report import analyze_technical
    from screener.synthetic import scenario
    for seed in range(5):
        t = analyze_technical(compute(scenario("noise", "long", seed), cfg), cfg, 1.0)
        assert t["setups"] == []
