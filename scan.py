#!/usr/bin/env python3
"""Scansione serale: scarica i dati, calcola filtri e setup, scrive docs/data/<region>.json.

  python scan.py --region us
  python scan.py --region all
  python scan.py --offline-demo        # dati sintetici -> docs/data/demo.json (nessuna rete)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from screener.config import ROOT, load_settings

OUT_DIR = ROOT / "docs" / "data"


def write_json(path: Path, payload: dict) -> None:
    from screener.report import sanitize

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(sanitize(payload), ensure_ascii=False, indent=1, allow_nan=False), encoding="utf-8")
    tmp.replace(path)


def write_settings(cfg: dict, out_dir: Path = OUT_DIR) -> Path:
    """Soglie effettive (config/settings.yaml + default): la guida le legge da qui."""
    path = out_dir / "settings.json"
    write_json(path, cfg)
    return path


def scan_region(region: str, cfg: dict, out_dir: Path = OUT_DIR, journal: bool = True) -> dict:
    from screener.data import download_fx, download_ohlcv, fetch_fundamentals
    from screener.pipeline import run_region
    from screener.report import fx_tables, validate_payload
    from screener.universe import load_universe

    write_settings(cfg, out_dir)
    print(f"[{region}] universo...")
    uni = load_universe(region)
    print(f"[{region}] {len(uni)} ticker; download prezzi...")
    data, errors = download_ohlcv(uni["ticker"].tolist(), cfg)
    from datetime import datetime, timezone
    from screener.data import drop_incomplete
    from screener.journal import last_complete_date
    data, partial = drop_incomplete(data, last_complete_date(region, datetime.now(timezone.utc)))
    if partial:
        print(f"[{region}] seduta ancora aperta: ignorata la barra di oggi per {partial} ticker")
    rates = download_fx()
    fx_usd, fx_eur = fx_tables(rates)
    if "EUR" not in fx_usd:
        errors.append("cambio EURUSD non disponibile: importi in euro non affidabili")
    payload = run_region(region, uni, data, fx_usd, fx_eur, lambda ts: fetch_fundamentals(ts, cfg), cfg, errors)
    problems = validate_payload(payload)
    if problems:
        payload["meta"]["errors"] = (payload["meta"]["errors"] + problems)[:25]
    # se non e' arrivato nulla (rete assente) non sovrascrivere l'ultimo JSON buono
    if not data:
        print(f"[{region}] nessun dato scaricato: JSON esistente NON sovrascritto", file=sys.stderr)
        return payload
    write_json(out_dir / f"{region}.json", payload)
    try:        # archivio e prezzi recenti: un errore qui non deve far fallire la scansione
        from screener.archive import update_archive
        from screener.report import sanitize

        update_archive(sanitize(payload), data, out_dir)
    except Exception as e:
        print(f"[{region}] archivio non aggiornato: {type(e).__name__}: {e}", file=sys.stderr)
    m = payload["meta"]
    print(f"[{region}] scritto {region}.json: universo {m['universe']}, scaricati {m['downloaded']}, "
          f"scartati {m['skipped']}, pre-candidati {m['prefiltered']}, risultati {m['results']}")
    if journal:
        from screener.journal import run as update_journal

        try:        # il diario non deve mai far fallire la scansione
            update_journal(region, cfg, data=data, out_dir=out_dir)
        except Exception as e:
            print(f"[{region}] diario non aggiornato: {type(e).__name__}: {e}", file=sys.stderr)
    return payload


def offline_demo(cfg: dict, out_dir: Path = OUT_DIR) -> Path:
    from screener.demo import build_demo_payloads
    from screener.report import validate_payload

    write_settings(cfg, out_dir)
    payloads = build_demo_payloads(cfg)
    for r, p in payloads.items():
        errs = validate_payload(p)
        assert not errs, errs
        print(f"[demo/{r}] risultati: {p['meta']['results']} (universo {p['meta']['universe']}, "
              f"scartati {p['meta']['skipped']}, pre-candidati {p['meta']['prefiltered']})")
    path = out_dir / "demo.json"
    write_json(path, {"demo": True, "regions": payloads})
    print(f"scritto {path}")
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--region", choices=["asia", "europe", "us", "all"])
    ap.add_argument("--offline-demo", action="store_true", help="genera docs/data/demo.json con dati sintetici")
    ap.add_argument("--no-journal", action="store_true", help="non aggiornare il diario della prova in tempo reale")
    ap.add_argument("--config", help="percorso di un settings.yaml alternativo")
    a = ap.parse_args(argv)
    cfg = load_settings(a.config)
    if a.offline_demo:
        offline_demo(cfg)
        return 0
    if not a.region:
        ap.error("serve --region {asia,europe,us,all} oppure --offline-demo")
    regions = ["asia", "europe", "us"] if a.region == "all" else [a.region]
    failures = 0
    for r in regions:
        try:
            p = scan_region(r, cfg, journal=not a.no_journal)
            if not p["meta"]["downloaded"]:
                failures += 1
        except Exception as e:
            failures += 1
            print(f"[{r}] ERRORE: {type(e).__name__}: {e}", file=sys.stderr)
    return 1 if failures == len(regions) else 0


if __name__ == "__main__":
    sys.exit(main())
