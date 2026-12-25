"""Chi e' arrivato prima (screener/intraday.py): tutto con barre sintetiche, nessuna rete."""
import random
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from screener import intraday as I
from screener import journal as J
from screener.backtest import build_output, decode_trades, resolve_trades
from screener.simulator import simulate
from screener.stats import ambiguity

LIMIT = {"direction": "long", "order_type": "LIMIT", "entry": 100.0, "stop": 98.0, "t1": 103.0, "t2": 104.0}
STOPL = {"direction": "long", "order_type": "STOP-LIMIT", "entry": 100.0, "limit": 100.5, "stop": 98.0,
         "t1": 103.0, "t2": 104.0}
TZ = ZoneInfo("America/New_York")
DAYS = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2025-03-10", periods=20)]
ENTRY_DAY = (101, 101.5, 99.5, 100.5)        # LIMIT eseguito a 100, niente altro


def intraday_rows(day, bars, tz=TZ, start="09:30", minutes=5):
    t0 = datetime.fromisoformat(f"{day}T{start}").replace(tzinfo=tz)
    return [(t0 + timedelta(minutes=minutes * i), *b) for i, b in enumerate(bars)]


def daily(bars):
    return (bars[0][0], max(b[1] for b in bars), min(b[2] for b in bars), bars[-1][3])


def provider(per_session, interval="5m", calls=None):
    def get(i, ambiguous):
        if calls is not None:
            calls.append((i, ambiguous))
        if i not in per_session:
            return []
        return [(interval, intraday_rows(DAYS[i], per_session[i]))]

    return get


def run(setup, *bars, intraday=None, max_sedute=10, **kw):
    o, h, l, c = (list(x) for x in zip(*bars)) if bars else ([], [], [], [])
    return I.replay(setup, o, h, l, c, max_sedute, DAYS, intraday, **kw)


def kinds(r):
    return [e["tipo"] for e in r["eventi"]]


# ---------------------------------------------------------------- senza dubbi
def test_waiting_and_not_executed():
    assert run(LIMIT)["status"] == "in_attesa" and run(LIMIT)["risoluzione"] is None
    r = run(LIMIT, (101, 102, 100.5, 101))
    assert r["status"] == "non_eseguito" and r["risoluzione"] == "giornaliera" and r["eventi"] == []


def test_clean_stop_is_daily():
    r = run(LIMIT, ENTRY_DAY, (100, 101, 97, 99))
    assert r["risoluzione"] == "giornaliera" and r["r"] == r["r_max"] == pytest.approx(-1)
    assert kinds(r) == ["ingresso", "stop"]
    assert [e["seduta"] for e in r["eventi"]] == DAYS[:2] and all(e["ora"] is None for e in r["eventi"])


def test_time_exit():
    r = run(LIMIT, ENTRY_DAY, (101, 102, 100.5, 101), max_sedute=2)
    assert r["reason"] == "tempo" and r["r"] == pytest.approx(0.5) and kinds(r) == ["ingresso", "tempo"]


def test_gap_open_beyond_stop_is_not_ambiguous():
    r = run(LIMIT, ENTRY_DAY, (96, 105, 95, 104))            # apre sotto lo stop: fuori subito
    assert r["ambigua"] == I.AMB_NESSUNA and r["x2"] == 96 and r["r"] == pytest.approx(-2)


def test_gap_open_above_target_orders_t1_before_the_low():
    r = run(LIMIT, ENTRY_DAY, (103.5, 103.9, 97, 99))        # T1 in apertura, poi il crollo: pareggio
    assert r["ambigua"] == I.AMB_NESSUNA and r["reason"] == "pareggio" and r["r"] == pytest.approx(0.75)
    assert r["r_giornaliero"] == pytest.approx(-1)           # il motore v3 assumeva lo stop


def test_same_result_as_daily_engine_when_no_doubt():
    rng = random.Random(5)
    checked = 0
    for _ in range(4000):
        setup = dict(rng.choice([LIMIT, STOPL]))
        short = rng.random() < 0.5
        bars, last = [], 100.5
        for _ in range(rng.randint(1, 6)):
            o = last + rng.uniform(-1, 1)
            c = o + rng.uniform(-1.5, 1.5)
            bars.append((o, max(o, c) + rng.random(), min(o, c) - rng.random(), c))
            last = c
        if short:
            setup["direction"] = "short"
            for k in ("entry", "stop", "t1", "t2", "limit"):
                if k in setup:
                    setup[k] = 200 - setup[k]
            bars = [(200 - o, 200 - l, 200 - h, 200 - c) for o, h, l, c in bars]
        a = simulate(setup, *(list(x) for x in zip(*bars)))
        b = run(setup, *bars)
        assert (b["r_giornaliero"] is None) == (a["r"] is None)
        if a["status"] == "non_eseguito":
            assert b["status"] == "non_eseguito"
            continue
        if b["status"] == "chiuso":
            assert b["r"] <= b["r_max"] + 1e-9
        # il motore v3 differisce solo nei casi di gap oltre T1 o di dubbio: senza gap e senza dubbio coincide
        gap = any((o >= setup["t1"]) if not short else (o <= setup["t1"]) for o, *_ in bars)
        if not b["ambigua"] and not gap:
            checked += 1
            assert (a["status"], a["reason"]) == (b["status"], b["reason"]), (setup, bars)
            assert a["r"] == pytest.approx(b["r"]) if a["r"] is not None else b["r"] is None
    assert checked > 1000


# ---------------------------------------------------------------- stop e target nella stessa seduta
BOTH = (101, 103.5, 97.5, 101)


def test_both_same_day_without_intraday_is_prudent():
    r = run(LIMIT, ENTRY_DAY, BOTH)
    assert r["risoluzione"] == "prudente" and r["ambigua"] == I.AMB_DATI
    assert r["r"] == pytest.approx(-1) and r["r_max"] == pytest.approx(0.75)      # T1 e poi pareggio
    assert r["sedute_ambigue"] == 1 and r["sedute_risolte"] == 0


def test_t1_first_then_breakeven_continues_intraday():
    bars = [(101, 103.2, 100.8, 103), (103, 103.5, 101, 101.5), (101.5, 101.6, 97.5, 101)]
    r = run(LIMIT, ENTRY_DAY, daily(bars), intraday=provider({1: bars}))
    assert r["risoluzione"] == "intraday_5m" and r["ambigua"] == I.AMB_RISOLTA
    assert r["reason"] == "pareggio" and r["r"] == r["r_max"] == pytest.approx(0.75)
    assert kinds(r) == ["ingresso", "t1", "pareggio"]
    t1, be = r["eventi"][1], r["eventi"][2]
    assert (t1["ora_borsa"], be["ora_borsa"], be["prezzo"]) == ("09:30", "09:40", 100.0)


def test_stop_first():
    bars = [(101, 101.2, 97.5, 98), (98, 103.5, 98, 101)]
    r = run(LIMIT, ENTRY_DAY, daily(bars), intraday=provider({1: bars}))
    assert r["risoluzione"] == "intraday_5m" and r["reason"] == "stop" and r["r"] == pytest.approx(-1)
    assert kinds(r) == ["ingresso", "stop"] and r["eventi"][1]["ora_borsa"] == "09:30"


def test_both_in_one_intraday_bar_stays_prudent():
    bars = [(101, 101.2, 100.5, 101), (101, 103.5, 97.5, 101), (101, 101, 100.9, 101)]
    r = run(LIMIT, ENTRY_DAY, daily(bars), intraday=provider({1: bars}, "1h"))
    assert r["risoluzione"] == "prudente" and r["ambigua"] == I.AMB_BARRA
    assert r["r"] == pytest.approx(-1) and r["r_max"] == pytest.approx(0.75)
    assert r["eventi"][1]["ora_borsa"] == "09:35" and r["eventi"][1]["barra"] == "1h"   # ristretta a quella barra


def test_t1_then_t2_without_pullback():
    bars = [(101, 103.2, 100.8, 103), (103, 104.5, 102.5, 104), (104, 104, 99, 99.5)]
    r = run(LIMIT, ENTRY_DAY, daily(bars), intraday=provider({1: bars}))
    assert r["reason"] == "t2" and r["r"] == pytest.approx(1.75) and kinds(r) == ["ingresso", "t1", "t2"]


def test_resolved_session_keeps_the_position_open_for_later_sessions():
    bars = [(101, 101.2, 100.2, 101), (101, 103.2, 100.8, 103)]           # T1, resto aperto
    r = run(LIMIT, ENTRY_DAY, daily(bars), (103, 104.2, 102, 104), intraday=provider({1: bars}))
    assert r["reason"] == "t2" and r["risoluzione"] == "giornaliera"      # la seduta 2 non aveva dubbi


# ---------------------------------------------------------------- ingresso nella stessa seduta
def test_limit_entry_and_target_same_day():
    day = (101, 103.5, 99.5, 101)
    r = run(LIMIT, day)
    assert r["status"] == "aperto" and r["ambigua"] == I.AMB_DATI and not r["t1_hit"]
    assert r["r_giornaliero"] is None and simulate(LIMIT, [101], [103.5], [99.5], [101])["t1_hit"]
    before = [(101, 103.5, 100.8, 103), (102, 102.5, 99.5, 101)]          # massimo PRIMA dell'ingresso
    r = run(LIMIT, daily(before), intraday=provider({0: before}))
    assert r["risoluzione"] == "intraday_5m" and not r["t1_hit"] and kinds(r) == ["ingresso"]
    assert r["eventi"][0]["ora_borsa"] == "09:35"
    after = [(101, 101, 99.5, 100.5), (100.5, 103.5, 100.4, 101)]
    r = run(LIMIT, daily(after), intraday=provider({0: after}))
    assert r["t1_hit"] and kinds(r) == ["ingresso", "t1"]


def test_stop_limit_entry_and_stop_same_day():
    day = (99, 101, 97.9, 100.5)
    r = run(STOPL, day)
    assert r["ambigua"] == I.AMB_DATI and r["r"] == pytest.approx(-1) and r["r_max"] is not None
    low_first = [(99, 99.2, 97.9, 99), (99, 101, 99, 100.5)]              # il minimo viene prima dell'ingresso
    r = run(STOPL, daily(low_first), intraday=provider({0: low_first}))
    assert r["status"] == "aperto" and r["risoluzione"] == "intraday_5m" and r["fill"] == 100
    high_first = [(99, 101, 99, 100), (100, 100.5, 97.9, 100.5)]
    r = run(STOPL, daily(high_first), intraday=provider({0: high_first}))
    assert r["reason"] == "stop" and r["r"] == pytest.approx(-1) and kinds(r) == ["ingresso", "stop"]


def test_limit_entry_and_stop_same_day_is_certain():
    r = run(LIMIT, (101, 101.5, 97, 99))             # per arrivare allo stop si passa dall'ingresso
    assert r["ambigua"] == I.AMB_NESSUNA and r["reason"] == "stop"


def test_short_mirror():
    s = {"direction": "short", "order_type": "LIMIT", "entry": 100.0, "stop": 102.0, "t1": 97.0, "t2": 96.0}
    flip = lambda bs: [(200 - o, 200 - l, 200 - h, 200 - c) for o, h, l, c in bs]
    bars = [(101, 103.2, 100.8, 103), (103, 103.5, 101, 101.5), (101.5, 101.6, 97.5, 101)]
    r = run(s, flip([ENTRY_DAY])[0], daily(flip(bars)), intraday=provider({1: flip(bars)}))
    assert r["reason"] == "pareggio" and r["r"] == pytest.approx(0.75) and r["x1"] == pytest.approx(97)


# ---------------------------------------------------------------- dati intraday mancanti o incoerenti
def test_incoherent_intraday_is_ignored():
    wrong = [(101, 102, 100.5, 101)]                 # non tocca ne' stop ne' T1
    r = run(LIMIT, ENTRY_DAY, BOTH, intraday=provider({1: wrong}))
    assert r["ambigua"] == I.AMB_DATI and r["risoluzione"] == "prudente" and r["r"] == pytest.approx(-1)


def test_too_old_session():
    r = run(LIMIT, ENTRY_DAY, BOTH, intraday=lambda i, a: None)
    assert r["ambigua"] == I.AMB_VECCHIA and r["r"] == pytest.approx(-1)


def test_second_interval_used_when_first_is_incoherent():
    good = [(101, 101.2, 97.5, 98), (98, 103.5, 98, 101)]

    def get(i, amb):
        return [("5m", intraday_rows(DAYS[i], [(101, 101, 101, 101)])), ("1h", intraday_rows(DAYS[i], good))]

    r = run(LIMIT, ENTRY_DAY, daily(good), intraday=get)
    assert r["risoluzione"] == "intraday_1h"


def test_times_only_when_asked():
    calls = []
    bars = [(101, 101.2, 100.5, 101), (101, 101, 97, 98)]
    prov = provider({0: [ENTRY_DAY], 1: bars}, calls=calls)
    run(LIMIT, ENTRY_DAY, daily(bars), intraday=prov)
    assert calls == []
    r = run(LIMIT, ENTRY_DAY, daily(bars), intraday=prov, orari=True)
    assert calls == [(0, False), (1, False)] and r["risoluzione"] == "giornaliera"
    assert [(e["tipo"], e["ora_borsa"]) for e in r["eventi"]] == [("ingresso", "09:30"), ("stop", "09:35")]


# ---------------------------------------------------------------- fusi orari
@pytest.mark.parametrize("tz,day,local,italy,italian_date", [
    ("America/New_York", "2025-01-15", "09:30", "15:30", "2025-01-15"),
    ("America/New_York", "2025-03-12", "09:30", "14:30", "2025-03-12"),   # USA gia' in ora legale, Italia no
    ("America/New_York", "2025-07-15", "15:55", "21:55", "2025-07-15"),
    ("Europe/Berlin", "2025-07-15", "09:00", "09:00", "2025-07-15"),
    ("Asia/Tokyo", "2025-01-15", "09:00", "01:00", "2025-01-15"),
    ("Australia/Sydney", "2025-05-15", "10:00", "02:00", "2025-05-15"),
    ("Australia/Sydney", "2025-10-07", "10:00", "01:00", "2025-10-07"),
])
def test_italian_time(tz, day, local, italy, italian_date):
    ts = datetime.fromisoformat(f"{day}T{local}").replace(tzinfo=ZoneInfo(tz))
    e = I.event_out("stop", 1.0, day, ts, "5m")
    assert (e["ora"], e["data"], e["ora_borsa"], e["seduta"]) == (italy, italian_date, local, day)


def test_event_without_time_uses_session_date():
    e = I.event_out("tempo", 1.234567, "2025-01-15", None, None)
    assert e["data"] == "2025-01-15" and e["ora"] is None and e["prezzo"] == 1.2346


# ---------------------------------------------------------------- scaricamento (finto) e cache
def frame(day="2025-03-10", tz="America/New_York"):
    idx = pd.date_range(f"{day} 09:30", periods=3, freq="5min", tz=tz)
    return pd.DataFrame({"Open": [1, 2, None], "High": [2, 3, None], "Low": [1, 2, None], "Close": [2, 3, None]},
                        index=idx)


def test_fetcher_caches_on_disk(tmp_path):
    calls = []

    def dl(t, iv, today):
        calls.append((t, iv))
        return frame()

    f = I.Fetcher(tmp_path, dl, today=date(2025, 3, 20), pause_s=0)
    rows = f.sessions("AAA", "5m", "2025-03-10")["2025-03-10"]
    assert len(rows) == 2 and rows[0][0].hour == 9 and rows[0][0].utcoffset() == timedelta(hours=-4)
    f.sessions("AAA", "5m")
    I.Fetcher(tmp_path, dl, today=date(2025, 3, 20)).sessions("AAA", "5m")
    assert calls == [("AAA", "5m")] and (tmp_path / "5m" / "AAA.pkl").exists()


def test_fetcher_failure_falls_back_to_prudent(tmp_path):
    def boom(*a):
        raise ConnectionError("rete assente")

    f = I.Fetcher(tmp_path, boom, today=date(2025, 3, 20), pause_s=0, log=lambda *_: None)
    r = run(LIMIT, ENTRY_DAY, BOTH, intraday=f.provider("AAA", DAYS))
    assert r["risoluzione"] == "prudente" and r["r"] == pytest.approx(-1) and ("AAA", "5m") in f.failed


def test_fetcher_windows(tmp_path):
    seen = []

    def dl(t, iv, today):
        seen.append(iv)
        return frame()

    f = I.Fetcher(tmp_path, dl, today=date(2025, 6, 1), pause_s=0, retries=1)
    get = f.provider("AAA", ["2025-03-10", "2022-01-03"])
    assert [iv for iv, _ in get(0, True)] == ["1h"]          # 5 minuti non piu' disponibili
    assert get(1, True) is None and seen == ["1h"]


# ---------------------------------------------------------------- diario e backtest
NOW = datetime.fromisoformat("2025-03-20T23:00:00+00:00")


def journal_with_signal():
    j = J.empty_journal(NOW, 10)
    j["trades"].append(dict(LIMIT, id="x", region="us", date="2025-03-07", ticker="AAA", price=101.0,
                            status="in_attesa", note=None, max_sedute=10, eventi=[]))
    return j


def bars_df(rows):
    return pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"],
                        index=pd.bdate_range("2025-03-10", periods=len(rows)))


class FakeFetcher:
    def __init__(self, rows):
        self.rows = rows

    def provider(self, ticker, days, intervals=("5m", "1h"), scale=1.0):
        return provider(self.rows)


INTRA = [(101, 101.2, 97.5, 98), (98, 103.5, 98, 101)]


def test_journal_records_times_and_resolution():
    j = journal_with_signal()
    df = bars_df([ENTRY_DAY, daily(INTRA)])
    J.update_region(j, "us", {"AAA": df}, NOW, FakeFetcher({0: [ENTRY_DAY], 1: INTRA}))
    t = j["trades"][0]
    assert t["status"] == "chiuso" and t["risoluzione"] == "intraday_5m" and t["ambigua"] == 1
    assert [(e["tipo"], e["data"], e["ora"]) for e in t["eventi"]] == \
        [("ingresso", "2025-03-10", "14:30"), ("stop", "2025-03-11", "14:30")]


def test_journal_adds_times_later_but_never_loses_them():
    j = journal_with_signal()
    df = bars_df([ENTRY_DAY, daily(INTRA)])
    J.update_region(j, "us", {"AAA": df}, NOW, FakeFetcher({}))       # Yahoo intraday non risponde
    t = j["trades"][0]
    assert t["status"] == "chiuso" and t["risoluzione"] == "prudente" and t["eventi"][0]["ora"] is None
    assert J.open_tickers(j, "us", NOW.date()) == {"AAA": "2025-03-07"} and J.open_tickers(j, "us") == {}
    J.update_region(j, "us", {"AAA": df}, NOW, FakeFetcher({0: [ENTRY_DAY], 1: INTRA}))
    assert t["risoluzione"] == "intraday_5m" and t["eventi"][1]["ora"] == "14:30"
    J.update_region(j, "us", {"AAA": df}, NOW, FakeFetcher({}))
    assert t["risoluzione"] == "intraday_5m" and t["eventi"][1]["ora"] == "14:30"


def test_journal_upgrades_old_format():
    j = journal_with_signal()
    t = j["trades"][0]
    del t["eventi"]
    t.update(status="non_eseguito")
    J.update_region(j, "us", {}, NOW)
    assert t["eventi"] == [] and t["risoluzione"] == "giornaliera"


def test_backtest_resolution_stats_and_roundtrip(cfg):
    df = bars_df([(101, 102, 100.5, 101), ENTRY_DAY, daily(INTRA)])
    res = I.replay(LIMIT, *(df.iloc[1:][k].to_numpy() for k in df.columns))
    trade = {**LIMIT, **res, "ticker": "AAA", "tradingview": "NYSE:AAA", "currency": "USD", "date": "2025-03-10",
             "exit_date": DAYS[2], "setup": "retest_13ema", "classe": "setup_completo", "conformita": 7,
             "fx_eur": 0.9,
             "pilastri": {p: "forte" for p in ("catalizzatore", "struttura", "rischio_rendimento", "titolo")}}
    before = ambiguity([trade])
    assert before["ambigue"] == 1 and before["non_risolte"] == 1
    assert before["r_non_risolte_prudente"] == pytest.approx(-1)
    assert before["r_non_risolte_ottimista"] == pytest.approx(0.75)
    out = build_output("us", [trade], cfg, 3, date(2025, 1, 1), "2025-03-12", {})
    back = decode_trades(out)[0]
    assert back["ambigua"] == I.AMB_DATI and back["r"] == -1 and back["r_max"] == 0.75

    class F:
        def provider(self, ticker, days, intervals):
            assert intervals == ("1h",) and days == DAYS[1:3]
            return lambda i, amb: [("1h", intraday_rows(days[i], INTRA, minutes=60))]

    resolve_trades([trade], df, cfg, F())
    assert trade["ambigua"] == I.AMB_RISOLTA and trade["r"] == pytest.approx(-1) == trade["r_max"]
    assert ambiguity([trade])["risolte"] == 1
