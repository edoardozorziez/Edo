import json

import pandas as pd
import pytest

from screener import archive


def frame(n=40, start="2026-10-01", base=100.0):
    idx = pd.bdate_range(start, periods=n)
    return pd.DataFrame({"Open": base, "High": base + 1.23456, "Low": base - 1.23456,
                         "Close": [base + i * 0.001 for i in range(n)], "Volume": 1000.0}, index=idx)


def payload(day, tickers=("AAA",), region="us"):
    return {"region": region, "session_date": day, "generated_utc": day + "T21:30:00Z",
            "results": [{"ticker": t, "currency": "USD", "name": "Società " + t} for t in tickers]}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_archive_copia_e_indice(tmp_path):
    archive.archive_scan(payload("2026-12-23"), tmp_path)
    archive.archive_scan(payload("2026-12-22", ("BBB",)), tmp_path)
    archive.archive_scan(payload("2026-12-23", ("CCC",), "europe"), tmp_path)
    assert read(tmp_path / "archive/2026-12-23/us.json")["results"][0]["name"] == "Società AAA"
    idx = read(tmp_path / "archive/index.json")
    assert list(idx["dates"]) == ["2026-12-22", "2026-12-23"]
    assert set(idx["dates"]["2026-12-23"]) == {"us", "europe"}
    assert idx["dates"]["2026-12-23"]["us"]["tickers"] == {"AAA": "USD"}
    assert idx["dates"]["2026-12-23"]["us"]["results"] == 1


def test_archive_ignora_scan_senza_data(tmp_path):
    assert archive.archive_scan(payload(""), tmp_path) is None
    assert not (tmp_path / "archive").exists()


def test_indice_corrotto_non_viene_sovrascritto(tmp_path):
    p = tmp_path / "archive/index.json"
    p.parent.mkdir(parents=True)
    p.write_text("{rotto")
    with pytest.raises(ValueError):
        archive.archive_scan(payload("2026-12-23"), tmp_path)
    assert p.read_text() == "{rotto"


def test_avviso_oltre_200_mb(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "SIZE_WARN_BYTES", 10)
    lines = []
    archive.archive_scan(payload("2026-12-23"), tmp_path, log=lines.append)
    assert lines and "200 MB" in lines[0]


@pytest.mark.parametrize("x,exp", [(152.754, 152.8), (5231.6, 5232.0), (0.0123456, 0.01235), (34.59, 34.59),
                                   (float("nan"), None), (None, None)])
def test_round4(x, exp):
    assert archive.round4(x) == exp


def test_recent_prices_30_barre_90_giorni(tmp_path):
    archive.archive_scan(payload("2026-08-01", ("OLD",)), tmp_path)      # piu' di 90 giorni prima
    archive.archive_scan(payload("2026-11-01", ("AAA",)), tmp_path)
    data = {"AAA": frame(), "OLD": frame(), "MAI": frame()}
    archive.update_archive(payload("2026-12-23", ("BBB",)), {**data, "BBB": frame(10)}, tmp_path)
    out = read(tmp_path / "recent_prices/us.json")
    assert set(out["tickers"]) == {"AAA", "BBB"}
    bars = out["tickers"]["AAA"]["bars"]
    assert len(bars) == 30 and len(out["tickers"]["BBB"]["bars"]) == 10
    assert bars[0][0] == frame().index[10].strftime("%Y-%m-%d")
    assert bars[0][1:4] == [100.0, 101.2, 98.77]


def test_recent_prices_conserva_le_barre_se_mancano_i_dati(tmp_path):
    archive.update_archive(payload("2026-12-22"), {"AAA": frame()}, tmp_path)
    archive.update_archive(payload("2026-12-23", ()), {}, tmp_path)
    assert len(read(tmp_path / "recent_prices/us.json")["tickers"]["AAA"]["bars"]) == 30


def test_scan_region_scrive_archivio(tmp_path, cfg, monkeypatch):
    import scan
    import screener.data
    import screener.pipeline
    import screener.universe

    monkeypatch.setattr(screener.universe, "load_universe", lambda r: pd.DataFrame({"ticker": ["AAA"]}))
    monkeypatch.setattr(screener.data, "download_ohlcv", lambda t, c: ({"AAA": frame()}, []))
    monkeypatch.setattr(screener.data, "download_fx", lambda: {"EURUSD=X": 1.1})
    monkeypatch.setattr(screener.pipeline, "run_region",
                        lambda *a, **k: dict(payload("2026-11-25"), meta={"universe": 1, "downloaded": 1,
                                             "skipped": 0, "prefiltered": 0, "results": 1, "errors": []}))
    monkeypatch.setattr("screener.report.validate_payload", lambda p: [])
    scan.scan_region("us", cfg, out_dir=tmp_path, journal=False)
    assert (tmp_path / "archive/2026-11-25/us.json").exists()
    assert "AAA" in read(tmp_path / "recent_prices/us.json")["tickers"]
