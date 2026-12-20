#!/usr/bin/env python3
"""Rigenera config/universe/<region>.csv dalle composizioni degli indici su Wikipedia.
Se un indice non e' raggiungibile o la tabella cambia, le righe esistenti di quell'indice restano."""
from __future__ import annotations

import argparse
import sys

from screener.universe import COLUMNS, UNIVERSE_DIR, build_region, load_universe


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--region", choices=["asia", "europe", "us", "all"], default="all")
    a = ap.parse_args(argv)
    regions = ["asia", "europe", "us"] if a.region == "all" else [a.region]
    for r in regions:
        print(f"[{r}]")
        path = UNIVERSE_DIR / f"{r}.csv"
        try:
            existing = load_universe(r)
        except FileNotFoundError:
            existing = None
        df = build_region(r, existing)
        if df.empty:
            print(f"  nessun dato per {r}: CSV invariato")
            continue
        df.to_csv(path, index=False, columns=COLUMNS)
        print(f"  scritto {path} ({len(df)} titoli)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
