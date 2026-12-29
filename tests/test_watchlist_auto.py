"""Esito automatico delle schede (screener/watchlist_auto.py): solo dati inventati, nessuna rete."""
import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from screener import watchlist_auto as W
from screener.config import load_settings
from screener.intraday import Fetcher

NOW = datetime(2025, 3, 28, 23, 0, tzinfo=timezone.utc)
FEE = {"fixed": 2.0, "pct": 0.0, "min": 0.0}
SETTINGS = {"importo_tipico": 1000.0, "commissioni": {"us": FEE}, "soglia_costi": 10}
SIG = (101, 101.5, 100.5, 101)                 # seduta del segnale (2025-03-10)
TO_T2 = [SIG, (101, 101.5, 99.5, 100.5), (101, 103.5, 100.8, 103), (103, 104.5, 102.9, 104.2)]


def card(do=None, stato="pianificata", **plan):
    p = {"ingresso": 100.0, "stop": 98.0, "t1": 103.0, "t2": 104.0, "limite": None, "order_type": "LIMIT",
         "direzione": "long", "importo_eur": None, "data_piano": "2025-03-10"} | plan
    return {"id": "w1", "ticker": "AAA", "region": "us", "currency": "USD", "stato": stato, "plan": p, "do": do or {},
            "origine": {"scan_date": "2025-03-10", "fx_eur": 0.9, "snapshot": {"atr": 2.0, "price": 101.0}}}


def bars(rows, start="2025-03-10"):
    idx = pd.bdate_range(start, periods=len(rows))
    return pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=idx).assign(Volume=1e6)


def ev(rows, c=None, old=None, settings=SETTINGS, **kw):
    return W.evaluate(c or card(), old, {"AAA": bars(rows)}, settings, NOW, **kw)


def codes(out):
    return [d["codice"] for d in out["diagnosi"]]


def test_theoretical_order_and_money():
    out = ev(TO_T2)
    assert (out["modo"], out["status"], out["reason"]) == ("teorico", "chiuso", "t2")
    assert out["r"] == pytest.approx(1.75) and out["azioni"] == 11          # floor(1000 / (100*0.9))
    assert out["lordo_eur"] == pytest.approx(0.9 * (5 * 3 + 6 * 4))
    assert out["commissioni_eur"] == 6.0 and out["netto_eur"] == pytest.approx(out["lordo_eur"] - 6)
    assert [e["tipo"] for e in out["eventi"]] == ["ingresso", "t1", "t2"]
    assert codes(out) == ["t2_raggiunto"] and out["avvisi"] == []


def test_plan_amount_beats_config_and_missing_settings():
    assert ev(TO_T2, card(importo_eur=200.0))["azioni"] == 2
    empty = W.settings_from_config({"version": 1, "items": []})
    out = ev(TO_T2, settings=empty)
    assert out["r"] == pytest.approx(1.75) and out["netto_eur"] is None and "importo" in out["avvisi"][0]
    out = ev(TO_T2, card(importo_eur=1000.0), settings=empty)
    assert out["commissioni_eur"] == 0 and "lordo" in out["avvisi"][0]


def test_settings_from_config_item_or_top_level():
    item = {"id": "impostazioni", "importo_tipico": 500, "commissioni": {"us": FEE}}
    assert W.settings_from_config({"items": [item]})["importo_tipico"] == 500
    assert W.settings_from_config({"importo_tipico": 700, "items": []})["importo_tipico"] == 700


def test_real_mode_starts_from_real_entry():
    do = {"data_ingresso": "2025-03-12", "prezzo_ingresso": 101.0, "azioni": 4}
    rows = [SIG, (101, 101.5, 90, 100), (101, 101.4, 100.6, 101.2), (101.2, 104.5, 101, 104.2)]
    out = ev(rows, card(do, "in_corso"))           # il minimo a 90 e' prima dell'acquisto: non conta
    assert (out["modo"], out["status"], out["reason"], out["fill"]) == ("reale", "chiuso", "t2", 101.0)
    assert out["azioni"] == 4 and out["r"] == pytest.approx(0.5 * 2 / 2 + 0.5 * 3 / 2)
    assert out["eventi"][0]["data"] == "2025-03-12" and "prudente" in out["avvisi"][0]
    assert "reale_diverso" in codes(out)           # 1 punto su ATR 2 = 0,5 ATR


def test_real_entry_day_stop_is_prudent_and_close_counts():
    do = {"data_ingresso": "2025-03-11", "prezzo_ingresso": 100.0}
    out = ev([SIG, (101, 105, 97, 99)], card(do))
    assert (out["status"], out["reason"]) == ("chiuso", "stop") and "stop_prima_seduta" in codes(out)
    out = ev([SIG, (101, 105, 99, 100.5)], card(do))           # massimo forse prima dell'acquisto
    assert out["status"] == "aperto" and not out["t1_hit"]


class Fake(Fetcher):
    def __init__(self, days):
        self.today, self.days = NOW.date(), days

    def sessions(self, ticker, interval, day=None):
        return self.days if interval == "5m" else {}


def test_real_entry_time_uses_only_later_intraday_bars():
    tz = ZoneInfo("America/New_York")
    day = "2025-03-11"
    t0 = datetime.fromisoformat(day + "T09:30").replace(tzinfo=tz)
    rows = [(t0, 100.5, 101, 97, 100), (t0 + timedelta(hours=2), 100, 101, 99.8, 100.5)]
    do = {"data_ingresso": day, "prezzo_ingresso": 100.0, "ora_ingresso": "16:00"}   # 11:00 a New York
    out = ev([SIG, (100.5, 101, 97, 100.5)], card(do), fetcher=Fake({day: rows}))
    assert out["status"] == "aperto" and out["avvisi"] == []
    assert out["eventi"][0]["ora"] == "16:00"
    assert ev([SIG, (100.5, 101, 97, 100.5)], card(do | {"ora_ingresso": ""}))["reason"] == "stop"


def test_unconfirmed_copy_of_theory_stays_theoretical():
    do = {"data_ingresso": "2025-03-11", "prezzo_ingresso": 100.0,
          "auto": {"modo": "teorico", "data_ingresso": "2025-03-11", "prezzo_ingresso": 100.0}}
    assert W.order_from_card(card(do))[0]["modo"] == "teorico"
    assert W.order_from_card(card(do | {"prezzo_ingresso": 100.2}))[0]["modo"] == "reale"
    assert W.order_from_card(card(do | {"auto": do["auto"] | {"confermato": True}}))[0]["modo"] == "reale"


@pytest.mark.parametrize("rows,plan,code", [
    ([SIG, (102, 103, 101, 102)], {}, "non_raggiunto"),
    ([SIG, (103, 104, 102, 103)], {"order_type": "STOP-LIMIT", "ingresso": 101.0, "limite": 101.5, "t1": 103.0},
     "gap_oltre_limite"),
    ([SIG, (101, 101.5, 99.5, 100), (100, 100.5, 97.5, 98)], {}, "stop_prima_seduta"),
    ([SIG, (101, 101, 99.5, 100), (100, 102.5, 100, 102), (102, 102, 100.5, 101), (101, 101, 97, 98)], {},
     "favorevole_poi_stop"),
    ([SIG, (101, 101, 99.5, 100), (101, 103.2, 100.5, 103), (102, 102, 99, 99.5)], {}, "t1_poi_pareggio"),
    ([SIG, (101, 101, 99.5, 100), (101, 104.5, 100.5, 104)], {}, "t2_raggiunto"),
    ([SIG] + [(101, 101.5, 99.5, 101)] * 10, {}, "tempo_scaduto"),
    ([SIG, (99, 100, 98.5, 99.5)], {}, "ingresso_in_gap"),
])
def test_diagnosis(rows, plan, code):
    assert code in codes(ev(rows, card(**plan)))


def test_not_reached_distance():
    text = ev([SIG, (102, 103, 101, 102)])["diagnosi"][0]["testo"]
    assert "1,00%" in text and "0,50 ATR" in text


@pytest.mark.parametrize("c,word", [
    (card(stato="scartata"), "scartata"), (card(stop=None), "stop"), (card(t2=None), "T2"),
    (card(stop=101.0), "incoerenti"), (card(data_piano="") | {"origine": {}}, "data"),
    (card() | {"ticker": "../x"}, "ticker"),
])
def test_ignored_cards(c, word):
    out = ev(TO_T2, c)
    assert out["status"] == "ignorata" and word in out["motivo"]


def test_closed_outcome_is_frozen_until_the_card_changes():
    first = ev(TO_T2)
    rewritten = [SIG, (101, 101, 97, 97), (97, 98, 96, 97)]
    assert ev(rewritten, old=first) == first
    assert ev(rewritten, card(stop=97.5), old=first)["reason"] == "stop"


def test_frozen_money_completed_when_commissions_appear():
    none = {"importo_tipico": 1000.0, "commissioni": {}}
    first = ev(TO_T2, settings=none)
    again = ev(TO_T2, old=first)
    assert again["commissioni_eur"] == 6.0 and again["eventi"] == first["eventi"]
    assert ev(TO_T2, old=again, settings=SETTINGS | {"commissioni": {"us": {"fixed": 9}}}) == again


def test_missing_data_and_calendar_gap():
    out = W.evaluate(card(), None, {}, SETTINGS, NOW)
    assert out["status"] == "dati_mancanti"
    first = ev(TO_T2)
    assert W.evaluate(card(), first, {}, SETTINGS, NOW) == first
    cal = {"SPY": pd.bdate_range("2025-03-03", periods=20)}
    df = bars(TO_T2).drop(pd.Timestamp("2025-03-11"))
    out = W.evaluate(card(), None, {"AAA": df}, SETTINGS, NOW, calendars=cal)
    assert out["status"] == "dati_mancanti" and "2025-03-11" in out["note"]
    soon = W.evaluate(card(), None, {"AAA": df}, SETTINGS, datetime(2025, 3, 13, 23, tzinfo=timezone.utc),
                      calendars=cal)
    assert soon["status"] == "in_attesa"


def test_waiting_when_no_session_yet():
    assert ev([SIG])["status"] == "in_attesa"
    out = ev([SIG], card({"data_ingresso": "2025-03-11", "prezzo_ingresso": 100.0}))
    assert out["status"] == "aperto" and out["sessions"] == 0


def test_run_writes_only_automatico(tmp_path):
    watch = {"version": 1, "items": [card(), card() | {"id": "w2", "deleted": True},
                                     card(stato="scartata") | {"id": "w3"}]}
    (tmp_path / "watchlist.json").write_text(json.dumps(watch))
    (tmp_path / "config.json").write_text('{"version":1,"items":[]}')
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    doc = W.run(tmp_path, load_settings(), now_utc=NOW, data_dir=tmp_path, log=lambda *_: None,
                download=lambda t, cfg, **kw: ({"AAA": bars(TO_T2)} if "AAA" in t else {}, []))
    assert set(doc["items"]) == {"w1", "w3"} and doc["items"]["w1"]["status"] == "chiuso"
    assert json.loads((tmp_path / W.NOME_FILE).read_text()) == json.loads(json.dumps(doc))
    assert all((tmp_path / n).read_bytes() == b for n, b in before.items())
    with pytest.raises(RuntimeError):
        (tmp_path / W.NOME_FILE).unlink()
        W.run(tmp_path, load_settings(), now_utc=NOW, data_dir=tmp_path, download=lambda *a, **k: ({}, []))
