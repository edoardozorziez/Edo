"""Orchestrazione pura: universo + dati gia' scaricati -> payload JSON. Nessuna rete qui:
i fondamentali arrivano da una funzione iniettata (fetch_fund)."""
from __future__ import annotations

from typing import Callable

import pandas as pd

from .data import filter_usable
from .indicators import compute
from .report import analyze_technical, build_payload, build_result, is_precandidate


def run_region(region: str, universe: pd.DataFrame, data: dict[str, pd.DataFrame], fx_usd: dict, fx_eur: dict,
               fetch_fund: Callable[[list[str]], dict], cfg: dict, errors: list[str] | None = None,
               generated_utc: str | None = None, log=print) -> dict:
    errors = list(errors or [])
    usable, bad = filter_usable(data, cfg)
    meta_rows = {r.ticker: r._asdict() for r in universe.itertuples(index=False)}
    techs, inds = {}, {}
    broken = 0
    for t, df in usable.items():
        if t not in meta_rows:
            continue
        try:
            ind = compute(df, cfg)
            cur = meta_rows[t]["currency"] or "USD"
            tech = analyze_technical(ind, cfg, fx_usd.get(cur))
        except Exception as e:  # un ticker anomalo non deve fermare la scansione
            broken += 1
            errors.append(f"{t}: {type(e).__name__}: {e}"[:160])
            continue
        inds[t], techs[t] = ind, tech
    pre = [t for t, tech in techs.items() if is_precandidate(tech, cfg)]
    log(f"  pre-candidati: {len(pre)} su {len(techs)} analizzati")
    funds = fetch_fund(pre) if pre else {}
    results = []
    for t in pre:
        try:
            cur = meta_rows[t]["currency"] or "USD"
            r = build_result(meta_rows[t], inds[t], cfg, fx_usd.get(cur), funds.get(t), techs[t], fx_eur.get(cur))
        except Exception as e:
            errors.append(f"{t}: {type(e).__name__}: {e}"[:160])
            continue
        if r:
            results.append(r)
    analyzed = len(techs)
    meta = {"universe": len(universe), "downloaded": len(data), "skipped": len(universe) - analyzed,
            "prefiltered": len(pre), "results": len(results), "errors": errors[:25]}
    session = max((d.index[-1] for d in usable.values()), default=None)
    session_date = session.strftime("%Y-%m-%d") if session is not None else ""
    return build_payload(region, session_date, fx_usd, fx_eur, meta, results, generated_utc)
