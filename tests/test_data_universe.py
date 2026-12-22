import numpy as np
import pandas as pd
import pytest

from screener import universe as U
from screener.data import clean_ohlcv, filter_usable, split_download
from screener.pipeline import run_region
from screener.synthetic import flat_frame, scenario


# ---------------- data ----------------
def _multi(frames: dict, level0_ticker=True):
    parts = {t: f for t, f in frames.items()}
    df = pd.concat(parts, axis=1)  # colonne (ticker, campo)
    return df if level0_ticker else df.swaplevel(axis=1)


def test_split_download_multiindex_and_missing():
    a, b = flat_frame(30), flat_frame(30, 50)
    raw = _multi({"AAA": a, "BBB": b})
    # un ticker senza dati: colonne tutte NaN (come fa yfinance)
    raw[("CCC", "Open")] = np.nan
    for c in ("High", "Low", "Close", "Volume"):
        raw[("CCC", c)] = np.nan
    out = split_download(raw, ["AAA", "BBB", "CCC", "DDD"])
    assert set(out) == {"AAA", "BBB"}
    assert out["BBB"]["Close"].iloc[-1] == 50
    out2 = split_download(_multi({"AAA": a}, level0_ticker=False), ["AAA"])
    assert set(out2) == {"AAA"}


def test_split_download_single_flat_columns():
    out = split_download(flat_frame(30), ["ONLY"])
    assert set(out) == {"ONLY"}
    assert split_download(pd.DataFrame(), ["X"]) == {}


def test_clean_drops_unformed_last_bar_and_tz():
    d = flat_frame(30)
    d.loc[d.index[-1], "Volume"] = 0
    d.index = d.index.tz_localize("Europe/Rome")
    c = clean_ohlcv(d)
    assert len(c) == 29 and c.index.tz is None
    assert clean_ohlcv(None) is None
    assert clean_ohlcv(pd.DataFrame({"x": [1]})) is None


def test_filter_usable_short_and_stale(cfg):
    ok = flat_frame(260)
    short = flat_frame(219)
    stale = flat_frame(260, end="2025-01-10")
    usable, n = filter_usable({"OK": ok, "SHORT": short, "STALE": stale}, cfg)
    assert set(usable) == {"OK"} and n == 2
    assert filter_usable({}, cfg) == ({}, 0)
    assert "OK" in filter_usable({"OK": flat_frame(220)}, cfg)[0]       # 220 barre ammesse


# ---------------- pipeline ----------------
def test_run_region_skips_and_counts(cfg):
    uni = pd.DataFrame([
        {"ticker": "GOOD", "name": "Good", "index": "X", "currency": "USD"},
        {"ticker": "SHORT", "name": "Short hist", "index": "X", "currency": "USD"},
        {"ticker": "GONE", "name": "Delisted", "index": "X", "currency": "USD"},
        {"ticker": "NOISE", "name": "Noise", "index": "X", "currency": "USD"},
    ])
    good = scenario("breakout", "long", 3, p0=50)
    data = {"GOOD": good, "SHORT": flat_frame(100), "NOISE": scenario("noise", "long", 1)}
    calls = []

    def fetch(ts):
        calls.append(list(ts))
        return {t: {"float_shares": 100e6, "earnings_dates": [], "sector": None, "exchange": "NMS",
                    "name": None, "shares_outstanding": None} for t in ts}

    p = run_region("us", uni, data, {"USD": 1.0}, {"USD": 0.92}, fetch, cfg, generated_utc="2025-01-31T21:00:00Z",
                   log=lambda *_: None)
    m = p["meta"]
    assert m["universe"] == 4 and m["downloaded"] == 3 and m["skipped"] == 2
    assert calls == [["GOOD"]]                       # fondamentali solo per i pre-candidati
    assert m["prefiltered"] == 1
    assert p["session_date"] == good.index[-1].strftime("%Y-%m-%d")


def test_run_region_empty_data(cfg):
    uni = pd.DataFrame([{"ticker": "A", "name": "", "index": "X", "currency": "USD"}])
    p = run_region("us", uni, {}, {"USD": 1.0}, {}, lambda ts: {}, cfg, log=lambda *_: None)
    assert p["meta"]["skipped"] == 1 and p["results"] == [] and p["session_date"] == ""


def test_run_region_ticker_exception_is_isolated(cfg):
    uni = pd.DataFrame([{"ticker": "BAD", "name": "", "index": "X", "currency": "USD"},
                        {"ticker": "GOOD", "name": "", "index": "X", "currency": "USD"}])
    bad = flat_frame(260); bad["Close"] = np.nan  # clean_ohlcv non l'ha filtrato: simula anomalia
    data = {"BAD": bad, "GOOD": scenario("noise", "long", 1)}
    p = run_region("us", uni, data, {"USD": 1.0}, {}, lambda ts: {}, cfg, log=lambda *_: None)
    assert p["meta"]["universe"] == 2   # nessuna eccezione propagata


# ---------------- universe: normalizzazione ----------------
@pytest.mark.parametrize("raw,kind,suf,exp", [
    ("BRK.B", "us", "", "BRK-B"), ("BF.B", "us", "", "BF-B"), ("aapl", "us", "", "AAPL"), ("BRK.B[1]", "us", "", "BRK-B"),
    ("123", "us", "", None), ("", "us", "", None), (None, "us", "", None), (float("nan"), "us", "", None),
    ("ENI", "suffix", ".MI", "ENI.MI"), ("ENI.MI", "suffix", ".MI", "ENI.MI"), ("EPA: AC", "suffix", ".PA", "AC.PA"),
    ("1COV", "suffix", ".DE", "1COV.DE"), ("ABN AMRO", "suffix", ".AS", "ABNAMRO.AS"),
    ("5", "hk", ".HK", "0005.HK"), ("SEHK: 700", "hk", ".HK", "0700.HK"), ("00941", "hk", ".HK", "0941.HK"),
    ("9988", "hk", ".HK", "9988.HK"), ("abc", "hk", ".HK", None),
    ("7203", "jp", ".T", "7203.T"), ("TYO: 6758", "jp", ".T", "6758.T"), ("285A", "jp", ".T", "285A.T"),
    ("Toyota", "jp", ".T", None),
    ("BHP", "au", ".AX", "BHP.AX"), ("ASX: CBA", "au", ".AX", "CBA.AX"), ("BHP.AX", "au", ".AX", "BHP.AX"),
    ("TOOLONG", "au", ".AX", None),
])
def test_normalize_ticker(raw, kind, suf, exp):
    assert U.normalize_ticker(raw, kind, suf) == exp


def test_find_column_variants():
    assert U.find_column(["Company", "Symbol", "Sector"], U.SYMBOL_HINTS) == 1
    assert U.find_column(["Company", "Ticker symbol"], U.SYMBOL_HINTS) == 1
    assert U.find_column(["Name", "EPIC", "x"], U.SYMBOL_HINTS) == 1
    assert U.find_column(["Name", "Code"], U.SYMBOL_HINTS) == 1
    assert U.find_column(["Name", "Sector"], U.SYMBOL_HINTS) is None


def _spec(kind, suf, cur, index="IDX", region="europe"):
    return U.IndexSpec(region, index, "http://x", kind, suf, cur, 1, 1000)


def test_extract_constituents_picks_best_table_and_dedupes():
    t_noise = pd.DataFrame({"Year": [2020, 2021], "Event": ["a", "b"]})
    t_main = pd.DataFrame({"Company": ["Eni", "Enel", "Eni dup", "Bad"], "Ticker": ["ENI", "ENEL.MI", "ENI", "???"]})
    out = U.extract_constituents([t_noise, t_main], _spec("suffix", ".MI", "EUR", "FTSE MIB"))
    assert out["ticker"].tolist() == ["ENI.MI", "ENEL.MI"]
    assert out["name"].tolist()[0] == "Eni"
    assert set(out["index"]) == {"FTSE MIB"} and set(out["currency"]) == {"EUR"}
    assert list(out.columns) == U.COLUMNS


def test_extract_constituents_multiindex_columns_and_code_column():
    cols = pd.MultiIndex.from_tuples([("Constituent", "Name"), ("Constituent", "Code")])
    t = pd.DataFrame([["BHP Group", "BHP"], ["CSL", "CSL"]], columns=cols)
    out = U.extract_constituents([t], _spec("au", ".AX", "AUD", region="asia"))
    assert out["ticker"].tolist() == ["BHP.AX", "CSL.AX"]


def test_extract_constituents_no_symbol_column_scans_all():
    t = pd.DataFrame({"Sector": ["Auto", "Tech"], "Foo": ["Toyota Motor 7203", "Sony 6758"], "Bar": ["7203", "6758"]})
    out = U.extract_constituents([t], _spec("jp", ".T", "JPY", region="asia"))
    assert set(out["ticker"]) == {"7203.T", "6758.T"}


def test_extract_us_dot_to_dash():
    t = pd.DataFrame({"Symbol": ["AAPL", "BRK.B", "BF.B"], "Security": ["Apple", "Berkshire", "Brown-Forman"]})
    out = U.extract_constituents([t], _spec("us", "", "USD", "S&P 500", "us"))
    assert out["ticker"].tolist() == ["AAPL", "BRK-B", "BF-B"]


def test_build_region_fallback_on_failure_and_short(monkeypatch):
    existing = pd.DataFrame([
        {"ticker": "OLD1.MI", "name": "o", "index": "FTSE MIB", "currency": "EUR"},
        {"ticker": "OLD2.MI", "name": "o", "index": "FTSE MIB", "currency": "EUR"},
    ] + [{"ticker": f"KEEP{i}.DE", "name": "k", "index": "DAX", "currency": "EUR"} for i in range(5)])
    specs = [s for s in U.INDEX_SPECS if s.region == "europe"]
    good = pd.DataFrame({"Ticker": [f"T{i}" for i in range(36)]})

    def fetch(url):
        if "FTSE_MIB" in url:
            raise RuntimeError("rete giu'")
        if url.endswith("/DAX"):
            return [good.head(3)]            # troppo corto (< min_rows)
        return [good]

    out = U.build_region("europe", existing, fetch=fetch, log=lambda *_: None)
    t = set(out["ticker"])
    assert {"OLD1.MI", "OLD2.MI", "KEEP0.DE", "KEEP4.DE"} <= t               # righe esistenti mantenute
    assert "T0.PA" in t and "T0.MC" in t                       # indici scaricati correttamente
    assert out["ticker"].is_unique and len(specs) >= 7


def test_cross_index_duplicate_appears_once():
    df = pd.DataFrame([{"ticker": "MT.PA", "name": "", "index": "CAC 40", "currency": "EUR"},
                       {"ticker": "MT.PA", "name": "", "index": "AEX", "currency": "EUR"}])
    assert len(U.dedupe(df)) == 1


# ---------------- CSV del repo ----------------
@pytest.mark.parametrize("region,suffixes", [
    ("us", {""}), ("europe", {".MI", ".DE", ".PA", ".MC", ".AS", ".SW"}), ("asia", {".T", ".HK", ".AX"})])
def test_repo_csvs_wellformed(region, suffixes):
    df = U.load_universe(region)
    assert list(df.columns) == U.COLUMNS and len(df) > 30
    assert df["ticker"].is_unique
    for t in df["ticker"]:
        suf = "." + t.rsplit(".", 1)[1] if "." in t else ""
        assert suf in suffixes, t
    assert set(df["currency"]) <= {"USD", "EUR", "CHF", "JPY", "HKD", "AUD"}
    if region == "asia":
        hk = [t for t in df["ticker"] if t.endswith(".HK")]
        assert all(len(t.split(".")[0]) == 4 for t in hk)
    if region == "us":
        assert not any("." in t for t in df["ticker"])
    for idx in df["index"].unique():
        assert idx in {s.index for s in U.INDEX_SPECS}


def test_extract_constituents_rejects_oversized_tables():
    # es. pagina DAX: la tabella storica con decine di anni non deve vincere su quella dei 40 titoli
    spec = U.IndexSpec("europe", "DAX", "http://x", "suffix", ".DE", "EUR", 3, 5)
    history = pd.DataFrame({"Year": [str(y) for y in range(1950, 2000)]})
    comps = pd.DataFrame({"Company": ["Siemens", "SAP", "BASF", "Bayer"], "Ticker": ["SIE", "SAP", "BAS", "BAYN"]})
    out = U.extract_constituents([history, comps], spec)
    assert out["ticker"].tolist() == ["SIE.DE", "SAP.DE", "BAS.DE", "BAYN.DE"]


def test_drop_incomplete_removes_unfinished_session():
    from datetime import date
    from screener.data import drop_incomplete
    idx = pd.to_datetime(["2026-12-18", "2026-12-21", "2026-12-22"])
    df = pd.DataFrame({"Open": [1, 2, 3], "High": [1, 2, 3], "Low": [1, 2, 3], "Close": [1, 2, 3], "Volume": [1, 1, 1]},
                      index=idx)
    out, n = drop_incomplete({"A": df, "B": df.iloc[:2]}, date(2026, 12, 21))
    assert n == 1 and list(out["A"].index.strftime("%Y-%m-%d")) == ["2026-12-18", "2026-12-21"]
    assert len(out["B"]) == 2
