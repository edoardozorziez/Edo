"""Archivio delle scansioni (docs/data/archive/) e prezzi recenti (docs/data/recent_prices/).

Sono file PUBBLICI: contengono solo dati di mercato e risultati dello scan. Le note dell'utente stanno nel
repository privato e non passano mai di qui.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from .report import sanitize

ARCHIVE_DIR = "archive"
PRICES_DIR = "recent_prices"
PRICE_BARS = 30                 # barre giornaliere pubblicate per ticker
KEEP_DAYS = 90                  # ticker apparsi in una scansione negli ultimi N giorni
SIZE_WARN_BYTES = 200 * 1024 * 1024
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _write(path: Path, payload: dict, indent: int | None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(sanitize(payload), ensure_ascii=False, indent=indent,
                              separators=None if indent else (",", ":"), allow_nan=False), encoding="utf-8")
    tmp.replace(path)


def load_index(out_dir: Path) -> dict:
    """File assente -> indice vuoto. File illeggibile -> errore (non va perso l'elenco)."""
    path = Path(out_dir) / ARCHIVE_DIR / "index.json"
    if not path.exists():
        return {"version": 1, "dates": {}}
    idx = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(idx, dict) or not isinstance(idx.get("dates"), dict):
        raise ValueError(f"{path}: formato dell'indice non valido")
    return idx


def archive_size(out_dir: Path) -> int:
    root = Path(out_dir) / ARCHIVE_DIR
    return sum(p.stat().st_size for p in root.rglob("*.json")) if root.exists() else 0


def archive_scan(payload: dict, out_dir: Path, log=print) -> Path | None:
    """Copia il JSON di scansione in archive/<data seduta>/<regione>.json e aggiorna l'indice."""
    day, region = str(payload.get("session_date") or ""), payload["region"]
    if not _DATE.match(day):
        return None
    out_dir = Path(out_dir)
    index = load_index(out_dir)
    path = out_dir / ARCHIVE_DIR / day / f"{region}.json"
    _write(path, payload, indent=None)
    index["dates"].setdefault(day, {})[region] = {
        "generated_utc": payload.get("generated_utc"),
        "results": len(payload.get("results", [])),
        "tickers": {r["ticker"]: r.get("currency") for r in payload.get("results", [])},
    }
    index["dates"] = dict(sorted(index["dates"].items()))
    _write(out_dir / ARCHIVE_DIR / "index.json", index, indent=1)
    size = archive_size(out_dir)
    if size > SIZE_WARN_BYTES:
        log(f"ATTENZIONE: l'archivio delle scansioni occupa {size / 1048576:.0f} MB (oltre 200 MB)")
    return path


def round4(x) -> float | None:
    """4 cifre significative (i file restano piccoli; la pagina tiene conto dell'arrotondamento)."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v or v in (float("inf"), float("-inf")):
        return None
    return float(f"{v:.4g}")


def recent_tickers(index: dict, region: str, ref_day: str) -> dict[str, str]:
    """ticker -> valuta per le scansioni degli ultimi KEEP_DAYS giorni rispetto a `ref_day`."""
    cutoff = (date.fromisoformat(ref_day) - timedelta(days=KEEP_DAYS)).isoformat()
    out: dict[str, str] = {}
    for day, regions in sorted(index.get("dates", {}).items()):
        if day >= cutoff and region in regions:
            out.update(regions[region].get("tickers", {}))
    return out


def bars_of(df: pd.DataFrame) -> list[list]:
    out = []
    for ts, row in df.tail(PRICE_BARS).iterrows():
        vals = [round4(row[c]) for c in ("Open", "High", "Low", "Close")]
        if None not in vals:
            out.append([pd.Timestamp(ts).strftime("%Y-%m-%d"), *vals])
    return out


def write_recent_prices(region: str, data: dict[str, pd.DataFrame], out_dir: Path,
                        ref_day: str, generated_utc: str) -> Path | None:
    """recent_prices/<regione>.json. Un ticker senza dati in questa scansione conserva le barre precedenti."""
    if not _DATE.match(ref_day or ""):
        return None
    out_dir = Path(out_dir)
    path = out_dir / PRICES_DIR / f"{region}.json"
    previous = {}
    if path.exists():
        try:
            previous = json.loads(path.read_text(encoding="utf-8")).get("tickers", {})
        except (ValueError, AttributeError):
            previous = {}
    tickers = {}
    for t, cur in sorted(recent_tickers(load_index(out_dir), region, ref_day).items()):
        df = data.get(t)
        bars = bars_of(df) if df is not None and len(df) else []
        if not bars:
            bars = (previous.get(t) or {}).get("bars", [])
        if bars:
            tickers[t] = {"currency": cur, "bars": bars}
    _write(path, {"version": 1, "region": region, "generated_utc": generated_utc,
                  "fields": ["date", "open", "high", "low", "close"], "tickers": tickers}, indent=None)
    return path


def update_archive(payload: dict, data: dict[str, pd.DataFrame], out_dir: Path, log=print) -> None:
    archive_scan(payload, out_dir, log=log)
    write_recent_prices(payload["region"], data, out_dir, str(payload.get("session_date") or ""),
                        payload.get("generated_utc"))
