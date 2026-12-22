import json
from datetime import date, datetime, timezone

import pandas as pd
import pytest

from screener import journal as J

NOW = datetime(2025, 3, 20, 23, 0, tzinfo=timezone.utc)


def payload(bar_date="2025-03-10", gen="2025-03-10T22:00:00Z", ticker="AAA"):
    setup = {"type": "retest_13ema", "direction": "long", "order_type": "LIMIT", "entry": 100.0, "stop": 98.0,
             "t1": 103.0, "t2": 104.0}
    return {"region": "us", "generated_utc": gen, "session_date": bar_date, "fx_to_eur": {"USD": 0.9},
            "results": [{"ticker": ticker, "name": "Aaa", "tradingview": "NYSE:AAA", "currency": "USD",
                         "price": 101.0, "bar_date": bar_date, "setups": [setup],
                         "profile": {"classe": "setup_completo", "conformita_corso": {"soddisfatti": 7},
                                     "pilastri": [{"id": "struttura", "stato": "forte"}]}}]}


def bars(rows, start="2025-03-10"):
    idx = pd.bdate_range(start, periods=len(rows))
    return pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=idx).assign(Volume=1e6)


SIG = (101, 101.5, 100.5, 101)                  # seduta del segnale: non deve contare


def test_add_signals_no_duplicates():
    j = J.empty_journal(NOW, 10)
    assert J.add_signals(j, payload(), 10) == 1
    assert J.add_signals(j, payload(), 10) == 0
    t = j["trades"][0]
    assert t["id"] == "us|2025-03-10|AAA|retest_13ema" and t["status"] == "in_attesa" and t["fx_eur"] == 0.9


def test_partial_session_signal_is_ignored():
    j = J.empty_journal(NOW, 10)
    assert J.add_signals(j, payload(gen="2025-03-10T15:00:00Z"), 10) == 0      # mercato USA aperto


@pytest.mark.parametrize("region,when,exp", [
    ("us", "2025-03-10T15:00", "2025-03-09"), ("us", "2025-03-10T21:30", "2025-03-10"),
    ("europe", "2025-01-10T17:15", "2025-01-10"), ("europe", "2025-07-10T15:00", "2025-07-09"),
    ("asia", "2025-01-10T08:30", "2025-01-10"), ("asia", "2025-01-10T06:00", "2025-01-09"),
])
def test_last_complete_date(region, when, exp):
    now = datetime.fromisoformat(when).replace(tzinfo=timezone.utc)
    assert J.last_complete_date(region, now) == date.fromisoformat(exp)


def test_lifecycle_waiting_open_closed_frozen():
    j = J.empty_journal(NOW, 10)
    J.add_signals(j, payload(), 10)
    t = j["trades"][0]
    J.update_region(j, "us", {"AAA": bars([SIG])}, NOW)
    assert t["status"] == "in_attesa"
    J.update_region(j, "us", {"AAA": bars([SIG, (101, 101, 99.5, 100.5)])}, NOW)
    assert t["status"] == "aperto" and t["fill"] == 100 and t["fill_date"] == "2025-03-11"
    full = [SIG, (101, 101, 99.5, 100.5), (101, 105, 100.5, 104)]
    J.update_region(j, "us", {"AAA": bars(full)}, NOW)
    assert t["status"] == "chiuso" and t["reason"] == "t2" and t["r"] == 1.75 and t["exit_date"] == "2025-03-12"
    J.update_region(j, "us", {"AAA": bars([SIG, (90, 90, 80, 85)])}, NOW)
    assert t["r"] == 1.75                                   # concluso: non si tocca piu'


def test_update_ignores_unfinished_bar():
    j = J.empty_journal(NOW, 10)
    J.add_signals(j, payload(), 10)
    during = datetime(2025, 3, 11, 15, 0, tzinfo=timezone.utc)
    J.update_region(j, "us", {"AAA": bars([SIG, (101, 102, 100.5, 101)])}, during)
    assert j["trades"][0]["status"] == "in_attesa"          # non "non eseguito" su una barra a meta'


def test_not_executed():
    j = J.empty_journal(NOW, 10)
    J.add_signals(j, payload(), 10)
    J.update_region(j, "us", {"AAA": bars([SIG, (101, 102, 100.5, 101)])}, NOW)
    assert j["trades"][0]["status"] == "non_eseguito" and J.open_tickers(j, "us") == {}


def test_split_rescales_levels():
    j = J.empty_journal(NOW, 10)
    J.add_signals(j, payload(), 10)
    half = [(50.5, 50.75, 50.25, 50.5), (50.5, 50.5, 49.75, 50.25)]        # frazionamento 2:1
    J.update_region(j, "us", {"AAA": bars(half)}, NOW)
    t = j["trades"][0]
    assert t["entry"] == 50 and t["stop"] == 49 and t["fill"] == 50 and t["status"] == "aperto"


def test_run_reuses_data_and_downloads_only_missing(tmp_path, cfg):
    (tmp_path / "us.json").write_text(json.dumps(payload()))
    calls = []

    def fake(tickers, cfg, log=None, start=None):
        calls.append((tickers, start))
        return {"AAA": bars([SIG, (101, 101, 99.5, 100.5)])}, []

    J.run("us", cfg, out_dir=tmp_path, now_utc=NOW, download=fake, log=lambda *_: None)
    assert calls == [(["AAA"], "2025-02-28")]
    d = json.loads((tmp_path / "journal.json").read_text())
    assert d["start"] == "2025-03-20" and d["trades"][0]["status"] == "aperto" and "us" in d["updated"]
    J.run("us", cfg, data={"AAA": bars([SIG, (101, 101, 99.5, 100.5)])}, out_dir=tmp_path, now_utc=NOW,
          download=fake, log=lambda *_: None)
    assert len(calls) == 1


def test_corrupted_journal_is_not_overwritten(tmp_path, cfg):
    (tmp_path / "journal.json").write_text("{rotto")
    with pytest.raises(ValueError):
        J.run("us", cfg, out_dir=tmp_path, now_utc=NOW, download=lambda *a, **k: ({}, []), log=lambda *_: None)
    assert (tmp_path / "journal.json").read_text() == "{rotto"
