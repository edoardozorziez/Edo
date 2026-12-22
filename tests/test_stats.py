import pytest

from screener.stats import (bootstrap_ci, breakdowns, losing_streak, max_drawdown, summarize)


def T(r, i=0, status="chiuso", reason="stop", **kw):
    d = f"2025-01-{i + 1:02d}"
    return {"status": status, "r": r, "date": d, "exit_date": d, "reason": reason, "sessions": 2,
            "setup": "retest_13ema", "direction": "long", "classe": "setup_completo",
            "pilastri": {"catalizzatore": "forte"}, "conformita": 6, "region": "us", **kw}


def test_expectancy_profit_factor_and_rates():
    ts = [T(1.75, 0, reason="t2"), T(-1, 1), T(0.75, 2, reason="pareggio"), T(-1, 3),
          T(None, 4, status="non_eseguito", reason=None), T(None, 5, status="aperto", reason=None),
          T(None, 6, status="in_attesa", reason=None)]
    s = summarize(ts)
    assert (s["segnali"], s["eseguiti"], s["non_eseguiti"], s["chiusi"], s["aperti"], s["in_attesa"]) == (7, 5, 1, 4, 1, 1)
    assert s["tasso_esecuzione"] == pytest.approx(5 / 6)
    assert s["perc_vincenti"] == 0.5
    assert s["r_medio"] == pytest.approx(0.125) and s["r_mediano"] == pytest.approx(-0.125)
    assert s["profit_factor"] == pytest.approx(2.5 / 2)
    assert s["esiti"] == {"stop": 2, "pareggio": 1, "t2": 1, "tempo": 0}
    assert s["campione_piccolo"] is True


def test_drawdown_and_losing_streak():
    r = [1, -1, -1, 2, -1, -1, -1, 0.5]
    assert max_drawdown(r) == pytest.approx(3)
    assert max_drawdown([-1, -1]) == 2 and max_drawdown([]) == 0
    assert losing_streak(r) == 3 and losing_streak([0, 0]) == 0


def test_chronological_by_exit_date():
    a, b, c = T(2, 2), T(-1, 0), T(-1, 1)
    assert summarize([a, b, c])["max_drawdown"] == 2


def test_bootstrap_is_deterministic_and_brackets_mean():
    v = [1.5, -1, -1, 0.75, 2, -1, 1, -1, 0.3, -0.2] * 5
    a, b = bootstrap_ci(v), bootstrap_ci(v)
    assert a == b and a[0] < sum(v) / len(v) < a[1]
    assert bootstrap_ci([1]) is None
    assert bootstrap_ci([0.5] * 40) == [0.5, 0.5]


def test_small_sample_flag_and_empty():
    assert summarize([T(1, i % 28) for i in range(30)])["campione_piccolo"] is False
    assert summarize([T(1, i % 28) for i in range(29)])["campione_piccolo"] is True
    e = summarize([])
    assert e["r_medio"] is None and e["profit_factor"] is None and e["ci95"] is None and e["tasso_esecuzione"] is None


def test_breakdowns():
    b = breakdowns([T(1, 0), T(-1, 1, classe="solo_osservazione", pilastri={"catalizzatore": "debole"})])
    assert b["classe"]["setup_completo"]["r_medio"] == 1
    assert b["classe"]["solo_osservazione"]["r_medio"] == -1
    assert set(b["pilastro_catalizzatore"]) == {"forte", "debole"}
    assert set(b["anno"]) == {"2025"} and set(b["conformita"]) == {"6"}
