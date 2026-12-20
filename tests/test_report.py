import json

import numpy as np
import pytest

from screener.demo import build_demo_payloads
from screener.indicators import compute
from screener.report import (analyze_technical, build_payload, build_result, fx_tables, grade_for, is_precandidate,
                             sanitize, tradingview_symbol, tradingview_url, validate_payload)
from conftest import find_seed

FULL_FUND = {"float_shares": 120e6, "shares_outstanding": 130e6, "sector": "Technology", "exchange": "NMS",
             "name": "Demo Inc", "earnings_dates": None}


def test_grade_mapping(cfg):
    assert [grade_for(s, cfg) for s in (8, 7, 6, 5)] == ["A+", "A", "A-", "B"]
    assert grade_for(4, cfg) is None and grade_for(0, cfg) is None


@pytest.mark.parametrize("ticker,exch,exp", [
    ("ENI.MI", None, "MIL:ENI"), ("SAP.DE", None, "XETR:SAP"), ("MC.PA", None, "EURONEXT:MC"),
    ("ASML.AS", None, "EURONEXT:ASML"), ("SAN.MC", None, "BME:SAN"), ("NESN.SW", None, "SIX:NESN"),
    ("7203.T", None, "TSE:7203"), ("0005.HK", None, "HKEX:5"), ("0700.HK", None, "HKEX:700"),
    ("9988.HK", None, "HKEX:9988"), ("BHP.AX", None, "ASX:BHP"),
    ("AAPL", "NMS", "NASDAQ:AAPL"), ("X", "NGM", "NASDAQ:X"), ("Y", "NCM", "NASDAQ:Y"),
    ("IBM", "NYQ", "NYSE:IBM"), ("SPY", "ASE", "AMEX:SPY"), ("BRK-B", "NYQ", "NYSE:BRK.B"),
    ("ZZZ", None, "ZZZ"), ("ZZZ", "XXX", "ZZZ"),
])
def test_tradingview_symbol(ticker, exch, exp):
    assert tradingview_symbol(ticker, exch) == exp


def test_tradingview_url():
    assert tradingview_url("MIL:ENI") == "https://www.tradingview.com/chart/?symbol=MIL:ENI"


def test_fx_tables():
    usd, eur = fx_tables({"EURUSD=X": 1.25, "JPY=X": 100.0, "HKD=X": 8.0, "CHF=X": 0.8, "AUDUSD=X": 0.5,
                          "GBPUSD=X": 1.5})
    assert usd["USD"] == 1.0 and usd["EUR"] == 1.25 and usd["AUD"] == 0.5 and usd["GBP"] == 1.5
    assert usd["JPY"] == pytest.approx(0.01) and usd["HKD"] == pytest.approx(0.125)
    assert usd["CHF"] == pytest.approx(1.25)
    assert eur["EUR"] == 1.0 and eur["USD"] == pytest.approx(0.8) and eur["JPY"] == pytest.approx(0.008)
    assert eur["AUD"] == pytest.approx(0.4)


def test_fx_tables_missing_rates():
    usd, eur = fx_tables({"EURUSD=X": 1.1})
    assert "JPY" not in usd and "JPY" not in eur
    assert fx_tables({}) == ({"USD": 1.0}, {})


def test_sanitize_nan_and_numpy():
    out = sanitize({"a": np.nan, "b": np.float64(1.5), "c": np.int64(3), "d": [np.inf, np.bool_(True)]})
    assert out == {"a": None, "b": 1.5, "c": 3, "d": [None, True]}
    json.dumps(out, allow_nan=False)


def test_build_result_drops_low_score_and_missing_setup(cfg):
    df, ind, tech, s = find_seed("retest", "long", cfg, "retest_13ema", wick=-0.6)
    meta = {"ticker": "AAA", "name": "Aaa", "index": "S&P 500", "currency": "USD"}
    # senza fondamentali il massimo e' 6 filtri: puo' comunque superare 5, ma con soglia 7 no
    cfg2 = json.loads(json.dumps(cfg)); cfg2["output"]["min_score"] = 7
    cfg2["output"]["grades"] = cfg["output"]["grades"]
    assert build_result(meta, ind, cfg2, 1.0, None, tech) is None
    # nessun setup -> None
    t2 = dict(tech, setups=[])
    assert build_result(meta, ind, cfg, 1.0, FULL_FUND, t2) is None


def test_build_result_fields_and_grade_consistency(cfg):
    for seed_kind in (("retest", "long", "retest_13ema", {"wick": -0.6}), ("breakout", "short", "rottura_massimo", {})):
        df, ind, tech, s = find_seed(seed_kind[0], seed_kind[1], cfg, seed_kind[2], **seed_kind[3])
        meta = {"ticker": "ENI.MI", "name": "Eni", "index": "FTSE MIB", "currency": "EUR"}
        fund = dict(FULL_FUND, earnings_dates=[ind.index[tech["cat"]["pos"]].strftime("%Y-%m-%d")], exchange=None)
        r = build_result(meta, ind, cfg, 1.08, fund, tech)
        if r is None:
            continue
        assert r["tradingview"] == "MIL:ENI"
        assert r["score"] == sum(1 for f in r["filters"].values() if f["ok"] is True)
        assert r["grade"] == grade_for(r["score"], cfg)
        assert r["atr_usd"] == pytest.approx(r["atr"] * 1.08, rel=1e-3)
        assert "pos" not in r["catalyst"]
        assert r["setups"] and r["levels"]["high52"] >= r["levels"]["low52"]


def test_extra_warnings_sector_and_atr(cfg):
    df, ind, tech, s = find_seed("breakout", "long", cfg, "rottura_massimo")
    meta = {"ticker": "AAA", "name": "A", "index": "x", "currency": "USD"}
    fund = dict(FULL_FUND, sector="Healthcare", earnings_dates=[ind.index[tech["cat"]["pos"]].strftime("%Y-%m-%d")])
    r = build_result(meta, ind, cfg, 1.0, fund, tech)
    assert r and any("diffidare" in w for w in r["warnings"])
    # cambio minuscolo -> ATR in USD sotto 0.48
    r2 = build_result(meta, ind, cfg, 0.001, fund, tech)
    assert r2 is None or any("ATR in USD" in w for w in r2["warnings"])
    assert r["cult"] is False
    big = ind.copy(); big["avgvol"] = 20e6
    r3 = build_result(meta, big, cfg, 1.0, fund, tech)
    assert r3 and r3["cult"] is True


def test_precandidate_requires_catalyst_setup_and_score(cfg):
    df, ind, tech, s = find_seed("breakout", "long", cfg, "rottura_massimo")
    assert is_precandidate(tech, cfg)
    assert not is_precandidate(dict(tech, tech_score=2), cfg)
    assert not is_precandidate(dict(tech, setups=[]), cfg)
    assert not is_precandidate(dict(tech, cat=None), cfg)


def test_demo_payload_schema_and_determinism(cfg):
    a = build_demo_payloads(cfg)
    b = build_demo_payloads(cfg)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert set(a) == {"asia", "europe", "us"}
    for region, p in a.items():
        assert validate_payload(p) == [], region
        assert p["region"] == region
        assert p["meta"]["results"] == len(p["results"]) > 5
        assert p["meta"]["skipped"] >= 1          # il titolo "rotto" senza dati
        assert p["meta"]["universe"] > p["meta"]["downloaded"] - 1
        scores = [r["score"] for r in p["results"]]
        assert scores == sorted(scores, reverse=True) and min(scores) >= 5
        for r in p["results"]:
            assert r["tradingview"].split(":")[0] in {"NASDAQ", "NYSE", "AMEX", "MIL", "XETR", "EURONEXT", "BME",
                                                     "SIX", "TSE", "HKEX", "ASX"} or ":" not in r["tradingview"]
        json.dumps(p, allow_nan=False)
    allr = [r for p in a.values() for r in p["results"]]
    assert {s["type"] for r in allr for s in r["setups"]} == {"retest_13ema", "rottura_massimo"}
    assert {s["direction"] for r in allr for s in r["setups"]} == {"long", "short"}
    assert {r["currency"] for r in allr} >= {"USD", "EUR", "JPY", "HKD"}
    assert any(f["ok"] is None for r in allr for f in r["filters"].values())   # casi n/d presenti


def test_validate_payload_detects_problems(cfg):
    p = build_demo_payloads(cfg)["us"]
    assert validate_payload(p) == []
    bad = json.loads(json.dumps(p))
    del bad["results"][0]["filters"]["float"]
    assert validate_payload(bad)
    bad = json.loads(json.dumps(p))
    bad["results"][0]["score"] += 1
    assert any("score" in e for e in validate_payload(bad))
    bad = json.loads(json.dumps(p)); bad["meta"]["results"] = 99
    assert validate_payload(bad)
    bad = json.loads(json.dumps(p)); del bad["fx_to_eur"]
    assert validate_payload(bad)


def test_build_payload_sorts_and_counts():
    r = lambda t, s: {"ticker": t, "score": s}
    p = build_payload("us", "2025-01-31", {"USD": 1.0}, {"USD": 0.9}, {"universe": 3}, [r("B", 6), r("A", 7), r("C", 6)],
                      "2025-01-31T21:00:00Z")
    assert [x["ticker"] for x in p["results"]] == ["A", "B", "C"]
    assert p["meta"]["results"] == 3 and p["generated_utc"] == "2025-01-31T21:00:00Z"
