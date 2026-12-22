"""Motore di esecuzione: un test per ogni regola di SPEC "Motore di esecuzione"."""
import pytest

from screener.simulator import simulate

LIMIT = {"direction": "long", "order_type": "LIMIT", "entry": 100.0, "stop": 98.0, "t1": 103.0, "t2": 104.0}
STOPL = {"direction": "long", "order_type": "STOP-LIMIT", "entry": 100.0, "limit": 100.5, "stop": 98.0,
         "t1": 103.0, "t2": 104.0}


def run(setup, *bars, max_sedute=10):
    o, h, l, c = (list(x) for x in zip(*bars)) if bars else ([], [], [], [])
    return simulate(setup, o, h, l, c, max_sedute)


def mirror(setup):
    s = dict(setup, direction="short")
    for k in ("entry", "stop", "t1", "t2", "limit"):
        if k in s:
            s[k] = 200 - s[k]
    return s


def flip(bar):
    o, h, l, c = bar
    return (200 - o, 200 - l, 200 - h, 200 - c)


def test_no_bars_waiting():
    assert run(LIMIT)["status"] == "in_attesa"


# ---- LIMIT
def test_limit_filled_at_entry():
    r = run(LIMIT, (101, 101.5, 99.5, 101))
    assert r["status"] == "aperto" and r["fill"] == 100 and r["r"] is None


def test_limit_filled_at_open_when_lower():
    assert run(LIMIT, (99, 100.5, 98.5, 100))["fill"] == 99


def test_limit_not_filled():
    r = run(LIMIT, (101, 105, 100.01, 104))
    assert r["status"] == "non_eseguito" and r["note"] == "prezzo non raggiunto"


def test_order_valid_one_session_only():
    assert run(LIMIT, (101, 102, 100.5, 101), (100, 100, 99, 99))["status"] == "non_eseguito"


# ---- STOP-LIMIT
def test_stop_limit_filled_at_trigger():
    assert run(STOPL, (99, 101, 98.5, 100.5))["fill"] == 100


def test_stop_limit_filled_at_open_within_limit():
    assert run(STOPL, (100.3, 101, 100.1, 100.8))["fill"] == 100.3


def test_stop_limit_not_triggered():
    assert run(STOPL, (99, 99.9, 98.5, 99))["status"] == "non_eseguito"


def test_stop_limit_gap_beyond_limit():
    r = run(STOPL, (100.6, 102, 99, 101))       # anche se poi torna sotto il limite: non eseguito
    assert r["status"] == "non_eseguito" and r["note"] == "gap oltre il limite"


def test_stop_limit_entry_day_open_below_stop_is_not_an_exit():
    r = run(STOPL, (97.5, 101, 98.2, 100.5))    # apertura sotto lo stop prima dell'ingresso
    assert r["status"] == "aperto" and r["fill"] == 100


def test_stop_limit_entry_day_low_below_stop_is_a_stop():
    r = run(STOPL, (99, 101, 97.9, 100.5))
    assert r["reason"] == "stop" and r["r"] == pytest.approx(-1)


# ---- uscite
def test_stop():
    r = run(LIMIT, (101, 101, 99.5, 100.5), (100, 101, 97, 99))
    assert r["reason"] == "stop" and r["x1"] == r["x2"] == 98 and r["r"] == pytest.approx(-1)
    assert r["sessions"] == 2 and not r["t1_hit"]


def test_gap_through_stop_exits_at_open():
    r = run(LIMIT, (101, 101, 99.5, 100.5), (96, 97, 95, 96))
    assert r["x2"] == 96 and r["r"] == pytest.approx(-2)


def test_limit_entry_day_open_below_stop():
    r = run(LIMIT, (97, 99, 96, 98.5))          # eseguito in apertura gia' oltre lo stop: esce subito
    assert r["fill"] == 97 and r["x2"] == 97 and r["r"] == 0 and r["reason"] == "stop"


def test_stop_and_target_same_bar_is_stop():
    r = run(LIMIT, (101, 101, 99.5, 100.5), (101, 105, 97.5, 104))
    assert r["reason"] == "stop" and r["r"] == pytest.approx(-1) and not r["t1_hit"]


def test_t1_half_then_breakeven():
    r = run(LIMIT, (101, 101, 99.5, 100.5), (101, 103.2, 100.5, 102), (101, 101.5, 99.9, 100))
    assert r["t1_hit"] and r["x1"] == 103 and r["x2"] == 100 and r["reason"] == "pareggio"
    assert r["r"] == pytest.approx(0.5 * 1.5 + 0)


def test_breakeven_gap_exits_at_open():
    r = run(LIMIT, (101, 101, 99.5, 100.5), (101, 103.2, 100.5, 102), (99, 99.5, 98.5, 99))
    assert r["reason"] == "pareggio" and r["r"] == pytest.approx(0.75 - 0.25)


def test_breakeven_uses_real_fill_price():
    r = run(LIMIT, (99, 101, 98.5, 100), (100, 103, 99.5, 102), (101, 101, 98.9, 99))
    assert r["fill"] == 99 and r["x2"] == 99
    assert r["r"] == pytest.approx(0.5 * (103 - 99) / 2)    # R sul rischio pianificato (2)


def test_t2():
    r = run(LIMIT, (101, 101, 99.5, 100.5), (101, 103.5, 100.5, 103), (103, 104.5, 102, 104))
    assert r["reason"] == "t2" and r["r"] == pytest.approx(0.5 * 1.5 + 0.5 * 2) and r["sessions"] == 3


def test_t1_and_t2_same_bar_and_gap_above_target_paid_at_target():
    r = run(LIMIT, (101, 101, 99.5, 100.5), (106, 107, 105, 106))
    assert (r["x1"], r["x2"], r["reason"]) == (103, 104, "t2")


def test_time_exit_after_max_sedute():
    bars = [(101, 101.5, 99.5, 101)] + [(101, 102, 100.5, 101)] * 3 + [(101, 110, 100.5, 109)]
    r = run(LIMIT, *bars, max_sedute=4)
    assert r["reason"] == "tempo" and r["sessions"] == 4 and r["x2"] == 101 and r["r"] == pytest.approx(0.5)


def test_time_exit_after_t1_mixes_prices():
    r = run(LIMIT, (101, 101, 99.5, 101), (101, 103.1, 100.5, 102), (102, 102.5, 101, 102), max_sedute=3)
    assert r["reason"] == "tempo" and r["r"] == pytest.approx(0.5 * 1.5 + 0.5 * 1.0)


# ---- regola del giorno d'ingresso con LIMIT
def test_limit_entry_day_target_ignored_if_open_already_above_it():
    r = run(LIMIT, (103.5, 105, 99.5, 101))
    assert r["status"] == "aperto" and not r["t1_hit"]


def test_limit_entry_day_target_counts_otherwise():
    r = run(LIMIT, (101, 104.5, 99.5, 104))
    assert r["reason"] == "t2" and r["sessions"] == 1


def test_stop_limit_entry_day_target_counts():
    r = run(STOPL, (99, 103.5, 98.5, 103))
    assert r["t1_hit"] and r["status"] == "aperto"


# ---- short a specchio
@pytest.mark.parametrize("setup,bars", [
    (LIMIT, [(101, 101, 99.5, 100.5), (101, 103.5, 100.5, 103), (103, 104.5, 102, 104)]),
    (LIMIT, [(99, 100.5, 98.5, 100), (96, 97, 95, 96)]),
    (LIMIT, [(101, 105, 100.5, 104)]),
    (STOPL, [(100.3, 101, 100.1, 100.8), (101, 103.2, 100.5, 102), (101, 101.5, 99.9, 100)]),
    (STOPL, [(100.6, 102, 99, 101)]),
])
def test_short_is_exact_mirror(setup, bars):
    a = run(setup, *bars)
    b = run(mirror(setup), *[flip(x) for x in bars])
    for k in ("status", "reason", "note", "sessions", "t1_hit"):
        assert a[k] == b[k], k
    for k in ("r", "mfe", "mae"):
        assert a[k] == (None if b[k] is None else pytest.approx(b[k])), k
    for k in ("fill", "x1", "x2"):
        assert a[k] == (None if b[k] is None else pytest.approx(200 - b[k])), k


def test_mfe_mae_in_r():
    r = run(LIMIT, (101, 101, 99, 100), (100, 102, 99, 101), (101, 101, 97, 98))
    assert r["mfe"] == pytest.approx(1.0) and r["mae"] == pytest.approx(-1.0)


def test_invalid_risk_raises():
    with pytest.raises(ValueError):
        run(dict(LIMIT, stop=101), (101, 102, 99, 100))
