"""Statistiche dei trade simulati. Funzioni pure. La pagina le ricalcola in docs/simstats.js (stesse definizioni).

Un trade e' un dict: status, r, date (segnale), exit_date, reason, sessions, piu' le chiavi delle ripartizioni
(setup, direction, classe, pilastri{}, conformita, region)."""
from __future__ import annotations

import numpy as np

from .profile import PILASTRI

BOOTSTRAP_N = 2000
SEED = 12345
CAMPIONE_MINIMO = 30


def bootstrap_ci(values, n_boot: int = BOOTSTRAP_N, seed: int = SEED, level: float = 0.95):
    """Intervallo di confidenza (percentile) della media. None con meno di 2 valori."""
    v = np.asarray(values, dtype=float)
    n = len(v)
    if n < 2:
        return None
    rng = np.random.default_rng(seed)
    means = np.empty(n_boot)
    chunk = max(1, 2_000_000 // n)
    for a in range(0, n_boot, chunk):
        b = min(n_boot, a + chunk)
        means[a:b] = v[rng.integers(0, n, size=(b - a, n))].mean(axis=1)
    q = (1 - level) / 2 * 100
    lo, hi = np.percentile(means, [q, 100 - q])
    return [float(lo), float(hi)]


def max_drawdown(values) -> float:
    """Massima discesa (in R, numero >= 0) della somma cumulata rispetto al massimo precedente (partendo da 0)."""
    peak = cum = worst = 0.0
    for x in values:
        cum += x
        peak = max(peak, cum)
        worst = max(worst, peak - cum)
    return worst


def losing_streak(values) -> int:
    best = cur = 0
    for x in values:
        cur = cur + 1 if x < 0 else 0
        best = max(best, cur)
    return best


def chronological(trades: list[dict]) -> list[dict]:
    """Trade chiusi in ordine di uscita (a parita', di segnale, ticker, setup)."""
    closed = [t for t in trades if t.get("status") == "chiuso" and t.get("r") is not None]
    return sorted(closed, key=lambda t: (t.get("exit_date") or "", t.get("date") or "", t.get("ticker") or "",
                                        t.get("setup") or ""))


def summarize(trades: list[dict], ci: bool = True) -> dict:
    closed = chronological(trades)
    r = [float(t["r"]) for t in closed]
    n = len(r)
    executed = sum(1 for t in trades if t.get("status") in ("aperto", "chiuso"))
    missed = sum(1 for t in trades if t.get("status") == "non_eseguito")
    gains, losses = sum(x for x in r if x > 0), -sum(x for x in r if x < 0)
    esiti = {k: sum(1 for t in closed if t.get("reason") == k) for k in ("stop", "pareggio", "t2", "tempo")}
    return {
        "segnali": len(trades),
        "eseguiti": executed,
        "non_eseguiti": missed,
        "in_attesa": sum(1 for t in trades if t.get("status") == "in_attesa"),
        "aperti": sum(1 for t in trades if t.get("status") == "aperto"),
        "chiusi": n,
        "tasso_esecuzione": executed / (executed + missed) if executed + missed else None,
        "perc_vincenti": sum(1 for x in r if x > 0) / n if n else None,
        "r_medio": sum(r) / n if n else None,
        "r_mediano": float(np.median(r)) if n else None,
        "r_totale": sum(r) if n else 0.0,
        "profit_factor": gains / losses if losses > 0 else None,
        "max_drawdown": max_drawdown(r),
        "serie_perdite": losing_streak(r),
        "sedute_medie": sum(t.get("sessions", 0) for t in closed) / n if n else None,
        "esiti": esiti,
        "ci95": bootstrap_ci(r) if ci else None,
        "campione_piccolo": n < CAMPIONE_MINIMO,
    }


def group_by(trades: list[dict], key) -> dict:
    out: dict = {}
    for t in trades:
        k = key(t)
        if k is not None:
            out.setdefault(str(k), []).append(t)
    return {k: summarize(v) for k, v in sorted(out.items())}


def breakdowns(trades: list[dict]) -> dict:
    keys = {
        "setup": lambda t: t.get("setup"),
        "direzione": lambda t: t.get("direction"),
        "classe": lambda t: t.get("classe"),
        "conformita": lambda t: t.get("conformita"),
        "regione": lambda t: t.get("region"),
        "anno": lambda t: (t.get("date") or "")[:4] or None,
    }
    for p in PILASTRI:
        keys["pilastro_" + p] = (lambda pid: lambda t: (t.get("pilastri") or {}).get(pid))(p)
    return {name: group_by(trades, fn) for name, fn in keys.items()}


def full_stats(trades: list[dict]) -> dict:
    return {"totale": summarize(trades), "ripartizioni": breakdowns(trades)}
