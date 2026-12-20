import pandas as pd
import pytest

from screener.filters import (FILTER_KEYS, evaluate_filters, f_float, f_gap, f_giorni_caldi, f_notizia, f_pattern,
                              f_prezzo, f_spazio, f_volume, score_of)
from screener.indicators import compute, find_catalyst, key_levels
from conftest import set_bar


def cat(date="2025-01-31", rvol=3.0, gap=1.0, chg=5.5, direction="long", pos=0):
    return {"pos": pos, "date": date, "gap_pct": gap, "change_pct": chg, "rvol": rvol,
            "direction": direction, "days_ago": 0}


# 1 prezzo
@pytest.mark.parametrize("price,fx,ok", [(100, 1.0, True), (14.9, 1.0, False), (15, 1.0, True), (400, 1.0, True),
                                          (401, 1.0, False), (100, 1.08, True), (400, 1.08, False),
                                          (5000, 0.0067, True), (30, 0.0067, False)])
def test_prezzo(cfg, price, fx, ok):
    r = f_prezzo(price, fx, cfg)
    assert r["ok"] is ok
    assert r["value"] == pytest.approx(price * fx, abs=0.01)


def test_prezzo_nd_without_fx(cfg):
    assert f_prezzo(100, None, cfg)["ok"] is None


# 2 gap
def test_gap(cfg):
    assert f_gap(cat(), cfg)["ok"] is True
    r = f_gap(None, cfg)
    assert r["ok"] is False and r["value"] is None


# 3 float
@pytest.mark.parametrize("fl,ok", [(100e6, True), (60e6, True), (59.9e6, False), (400e6, True), (401e6, False)])
def test_float_range(cfg, fl, ok):
    assert f_float({"float_shares": fl, "shares_outstanding": 1e9}, cfg)["ok"] is ok


def test_float_fallback_outstanding_note(cfg):
    r = f_float({"float_shares": None, "shares_outstanding": 150e6}, cfg)
    assert r["ok"] is True and "da outstanding" in r["note"]


def test_float_nd(cfg):
    assert f_float(None, cfg)["ok"] is None
    assert f_float({"float_shares": None, "shares_outstanding": None}, cfg)["ok"] is None
    assert f_float({"float_shares": float("nan"), "shares_outstanding": 0}, cfg)["ok"] is None


# 4 notizia
def test_notizia_earnings_window(cfg):
    c = cat("2025-01-31")
    assert f_notizia(c, {"earnings_dates": ["2025-01-28"]}, cfg)["ok"] is True
    assert f_notizia(c, {"earnings_dates": ["2025-01-31"]}, cfg)["ok"] is True      # giorno stesso
    assert f_notizia(c, {"earnings_dates": ["2025-01-21"]}, cfg)["ok"] is True      # 10 giorni prima
    # 11 giorni prima: fuori finestra, RVOL>=2 -> n/d con nota
    r = f_notizia(c, {"earnings_dates": ["2025-01-20"]}, cfg)
    assert r["ok"] is None and "verifica notizia su Investing" in r["note"]
    # dopo il catalizzatore non conta
    assert f_notizia(c, {"earnings_dates": ["2025-02-01"]}, cfg)["ok"] is None


def test_notizia_low_rvol_is_false(cfg):
    r = f_notizia(cat(rvol=1.2), {"earnings_dates": []}, cfg)
    assert r["ok"] is False


def test_notizia_missing_data_is_nd(cfg):
    assert f_notizia(cat(), None, cfg)["ok"] is None
    assert f_notizia(cat(), {"earnings_dates": None}, cfg)["ok"] is None
    assert f_notizia(None, {"earnings_dates": []}, cfg)["ok"] is False


# 5 pattern
def _ind(rows):
    """rows: lista di (open, close, pos); indice = barre; catalizzatore alla prima riga."""
    return pd.DataFrame(rows, columns=["Open", "Close", "pos"])


def test_pattern_long_ok_and_retrace(cfg):
    c = cat(pos=0)
    ind = _ind([(100, 106, 0.9), (106, 105, 0.5), (105, 104, 0.5)])  # body 6, livello 103
    r = f_pattern(ind, c, cfg)
    assert r["ok"] is True and r["value"] == 0.9
    ind2 = _ind([(100, 106, 0.9), (106, 105, 0.5), (105, 102.9, 0.2)])
    assert f_pattern(ind2, c, cfg)["ok"] is False                     # ritraccia >50%
    ind3 = _ind([(100, 106, 0.65)])
    assert f_pattern(ind3, c, cfg)["ok"] is False                     # chiusura non nel terzo alto
    assert f_pattern(_ind([(100, 106, 0.66)]), c, cfg)["ok"] is True  # soglia inclusa


def test_pattern_short(cfg):
    c = cat(direction="short", gap=-1, chg=-5.5)
    ind = _ind([(106, 100, 0.1), (100, 101, 0.5), (101, 102, 0.5)])   # body 6, livello 103
    assert f_pattern(ind, c, cfg)["ok"] is True
    assert f_pattern(_ind([(106, 100, 0.1), (100, 103.1, 0.5)]), c, cfg)["ok"] is False
    assert f_pattern(_ind([(106, 100, 0.35)]), c, cfg)["ok"] is False
    assert f_pattern(_ind([(106, 100, 0.34)]), c, cfg)["ok"] is True


def test_pattern_nd_and_no_catalyst(cfg):
    assert f_pattern(_ind([(100, 100, float("nan"))]), cat(), cfg)["ok"] is None
    assert f_pattern(_ind([(100, 100, 0.5)]), None, cfg)["ok"] is False


# 6 volume
def test_volume(cfg):
    assert f_volume(cat(rvol=2.0), cfg)["ok"] is True
    assert f_volume(cat(rvol=1.99), cfg)["ok"] is False
    assert f_volume(cat(rvol=None), cfg)["ok"] is None
    assert f_volume(None, cfg)["ok"] is False


# 7 spazio
LV = {"high52": 120.0, "sma100": 108.0, "sma200": 95.0, "low52": 80.0}


def test_spazio_long(cfg):
    assert f_spazio(LV, 100, 3.9, cat(), cfg)["ok"] is True       # 8/3.9 = 2.05 >= 2
    assert f_spazio(LV, 100, 4.1, cat(), cfg)["ok"] is False
    r = f_spazio(LV, 125, 1.0, cat(), cfg)                         # nessuna resistenza sopra
    assert r["ok"] is True and "massimi" in r["note"]


def test_spazio_short(cfg):
    c = cat(direction="short")
    assert f_spazio(LV, 100, 2.4, c, cfg)["ok"] is True            # supporto sma200=95: 5/2.4=2.08
    assert f_spazio(LV, 100, 2.6, c, cfg)["ok"] is False
    assert f_spazio(LV, 70, 1.0, c, cfg)["ok"] is True             # nessun supporto sotto


def test_spazio_nd(cfg):
    assert f_spazio(LV, 100, float("nan"), cat(), cfg)["ok"] is None
    assert f_spazio(LV, 100, 1.0, None, cfg)["ok"] is None


# 8 giorni caldi
def test_giorni_caldi(cfg):
    chg = [0.1] * 20
    chg[3], chg[10], chg[19] = 3.0, -3.2, 4.0
    assert f_giorni_caldi(pd.DataFrame({"chg_pct": chg}), cfg)["ok"] is True
    chg[19] = 2.9
    r = f_giorni_caldi(pd.DataFrame({"chg_pct": chg}), cfg)
    assert r["ok"] is False and r["value"] == 2
    # fuori dalle ultime 20 sessioni non conta
    chg = [0.1] * 25
    chg[0], chg[1], chg[2], chg[24] = 5, 5, 5, 5
    assert f_giorni_caldi(pd.DataFrame({"chg_pct": chg}), cfg)["value"] == 1


# integrazione
def test_evaluate_filters_integration(catalyst_today, cfg):
    ind = compute(catalyst_today, cfg)
    c = find_catalyst(ind, cfg)
    lv = key_levels(ind, cfg)
    f = evaluate_filters(ind, c, lv, cfg, 1.0, None)
    assert set(f) == set(FILTER_KEYS) and len(f) == 8
    assert f["prezzo"]["ok"] is True and f["gap"]["ok"] is True and f["volume"]["ok"] is True
    assert f["pattern"]["ok"] is True
    assert f["float"]["ok"] is None and f["notizia"]["ok"] is None   # senza fondamentali
    assert f["spazio"]["ok"] is False                                 # high52 106 a 0.5 dal prezzo
    assert f["giorni_caldi"]["ok"] is False                           # solo 1 giorno caldo
    for v in f.values():
        assert set(v) == {"ok", "value", "note"} and v["ok"] in (True, False, None)
    assert score_of(f) == 4
    fund = {"float_shares": 100e6, "shares_outstanding": 120e6, "earnings_dates": ["2025-01-29"]}
    f2 = evaluate_filters(ind, c, lv, cfg, 1.0, fund)
    assert score_of(f2) == 6


def test_evaluate_filters_no_catalyst(flat, cfg):
    ind = compute(flat, cfg)
    f = evaluate_filters(ind, None, key_levels(ind, cfg), cfg, 1.0, None)
    assert f["gap"]["ok"] is False and f["pattern"]["ok"] is False and f["volume"]["ok"] is False
    assert f["spazio"]["ok"] is None
