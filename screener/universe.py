"""Universo titoli: lettura CSV e parsing difensivo delle tabelle Wikipedia (rete solo in fetch_tables)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from .config import ROOT

UNIVERSE_DIR = ROOT / "config" / "universe"
COLUMNS = ["ticker", "name", "index", "currency"]
USER_AGENT = ("personal-stock-screener/1.0 (uso personale; liste indici aggiornate una volta a settimana) "
              "python-requests")
SYMBOL_HINTS = ["symbol", "ticker", "code", "epic", "constituent"]   # in ordine di preferenza
NAME_HINTS = ["security", "company", "name", "constituent"]


@dataclass(frozen=True)
class IndexSpec:
    region: str
    index: str
    url: str
    kind: str       # us | suffix | hk | jp | au
    suffix: str
    currency: str
    min_rows: int
    max_rows: int


def _w(page: str) -> str:
    return f"https://en.wikipedia.org/wiki/{page}"


INDEX_SPECS = [
    IndexSpec("us", "S&P 500", _w("List_of_S%26P_500_companies"), "us", "", "USD", 450, 520),
    IndexSpec("us", "S&P MidCap 400", _w("List_of_S%26P_400_companies"), "us", "", "USD", 350, 420),
    IndexSpec("us", "S&P SmallCap 600", _w("List_of_S%26P_600_companies"), "us", "", "USD", 500, 620),
    IndexSpec("europe", "FTSE MIB", _w("FTSE_MIB"), "suffix", ".MI", "EUR", 30, 45),
    IndexSpec("europe", "DAX", _w("DAX"), "suffix", ".DE", "EUR", 35, 45),
    IndexSpec("europe", "MDAX", _w("MDAX"), "suffix", ".DE", "EUR", 40, 55),
    IndexSpec("europe", "CAC 40", _w("CAC_40"), "suffix", ".PA", "EUR", 35, 45),
    IndexSpec("europe", "IBEX 35", _w("IBEX_35"), "suffix", ".MC", "EUR", 30, 40),
    IndexSpec("europe", "AEX", _w("AEX_index"), "suffix", ".AS", "EUR", 20, 32),
    IndexSpec("europe", "SMI", _w("Swiss_Market_Index"), "suffix", ".SW", "CHF", 18, 25),
    IndexSpec("asia", "Nikkei 225", _w("Nikkei_225"), "jp", ".T", "JPY", 180, 230),
    IndexSpec("asia", "Hang Seng", _w("Hang_Seng_Index"), "hk", ".HK", "HKD", 60, 100),
    IndexSpec("asia", "ASX 200", _w("S%26P/ASX_200"), "au", ".AX", "AUD", 150, 210),
]


# ----------------------------------------------------------------- lettura CSV
def load_universe(region: str, directory: Path | str | None = None) -> pd.DataFrame:
    p = Path(directory or UNIVERSE_DIR) / f"{region}.csv"
    df = pd.read_csv(p, dtype=str, keep_default_na=False)
    for c in COLUMNS:
        if c not in df.columns:
            df[c] = ""
    df["ticker"] = df["ticker"].str.strip()
    df = df[df["ticker"] != ""].drop_duplicates("ticker", keep="first").reset_index(drop=True)
    df["currency"] = df["currency"].replace("", "USD")
    return df[COLUMNS]


def dedupe(df: pd.DataFrame) -> pd.DataFrame:
    """Un ticker in piu' indici compare una volta sola (vince il primo)."""
    return df.drop_duplicates("ticker", keep="first").reset_index(drop=True)


# ------------------------------------------------------------ parsing Wikipedia
def fetch_tables(url: str) -> list[pd.DataFrame]:
    import requests
    from io import StringIO

    import time

    for attempt in range(4):
        time.sleep(1.5 + attempt * 5)          # Wikipedia limita le richieste ravvicinate (HTTP 429)
        r = requests.get(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "en"}, timeout=30)
        if r.status_code != 429:
            break
    r.raise_for_status()
    return pd.read_html(StringIO(r.text))


def _flat_cols(df: pd.DataFrame) -> list[str]:
    cols = []
    for c in df.columns:
        if isinstance(c, tuple):
            c = " ".join(str(x) for x in c if not str(x).startswith("Unnamed"))
        cols.append(str(c).strip())
    return cols


def find_column(cols: list[str], hints: list[str]) -> int | None:
    low = [c.lower() for c in cols]
    for h in hints:
        for i, c in enumerate(low):
            if c == h or c.startswith(h) or h in c:
                return i
    return None


def normalize_ticker(raw, spec_kind: str, suffix: str) -> str | None:
    """Normalizza un simbolo grezzo di Wikipedia in ticker Yahoo; None se non valido."""
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return None
    s = str(raw).strip().upper()
    s = re.sub(r"\[.*?\]", "", s)                 # note [1]
    if ":" in s:                                  # "EPA: AC" / "SEHK: 5"
        s = s.split(":")[-1]
    s = s.strip()
    if spec_kind == "us":
        s = s.replace(".", "-").replace(" ", "")
        return s if re.fullmatch(r"[A-Z]{1,5}(-[A-Z]{1,2})?", s) else None
    if spec_kind == "hk":
        m = re.search(r"\d{1,5}", s)
        return f"{int(m.group()):04d}.HK" if m else None
    if spec_kind == "jp":
        m = re.search(r"\b(\d{3}[0-9A-Z])\b", s)
        return f"{m.group(1)}.T" if m else None
    if spec_kind == "au":
        s = s.replace(".AX", "").strip()
        return f"{s}.AX" if re.fullmatch(r"[A-Z0-9]{3}", s) else None
    # suffix: europa. Un titolo quotato altrove (es. "AIR.PA" nel DAX) tiene il suo suffisso Yahoo.
    if re.fullmatch(r"[A-Z0-9][A-Z0-9&\-]{0,9}\.(PA|AS|DE|MI|MC|SW|BR|LS|HE|CO|ST|OL|L|VI|IR)", s):
        return s
    if s.endswith(suffix):
        s = s[: -len(suffix)]
    s = s.replace(" ", "")
    return f"{s}{suffix}" if re.fullmatch(r"[A-Z0-9][A-Z0-9&\-\.]{0,9}", s) else None


def extract_constituents(tables: list[pd.DataFrame], spec: IndexSpec) -> pd.DataFrame:
    """Sceglie fra le tabelle quella che produce piu' ticker validi (cercando colonne Symbol/Ticker/Code/EPIC,
    altrimenti scandendo tutte le colonne) e restituisce ticker,name,index,currency."""
    # candidati: (colonna trovata per intestazione?, righe). Si scartano le tabelle troppo lunghe
    # (es. storico annuale del DAX) e si preferisce la colonna con intestazione Symbol/Ticker/Code.
    candidates: list[tuple[bool, list[tuple[str, str]]]] = []
    for t in tables:
        if not isinstance(t, pd.DataFrame) or t.empty:
            continue
        cols = _flat_cols(t)
        t = t.copy()
        t.columns = cols
        sym_i = find_column(cols, SYMBOL_HINTS)
        name_i = find_column(cols, NAME_HINTS)
        hinted = sym_i is not None
        cand_idx = [sym_i] if hinted else list(range(len(cols)))
        for ci in cand_idx:
            rows = []
            for r in range(len(t)):
                tk = normalize_ticker(t.iat[r, ci], spec.kind, spec.suffix)
                if tk:
                    nm = ""
                    if name_i is not None and name_i != ci:
                        v = t.iat[r, name_i]
                        nm = "" if pd.isna(v) else re.sub(r"\[.*?\]", "", str(v)).strip()
                    rows.append((tk, nm))
            rows = list(dict.fromkeys(rows))
            if rows and len({tk for tk, _ in rows}) <= spec.max_rows:
                candidates.append((hinted, rows))
    best: list[tuple[str, str]] = []
    if candidates:
        best = max(candidates, key=lambda c: (c[0] and len(c[1]) >= spec.min_rows, len(c[1])))[1]
    df = pd.DataFrame(best, columns=["ticker", "name"])
    df["index"] = spec.index
    df["currency"] = spec.currency
    return dedupe(df)[COLUMNS]


def build_region(region: str, existing: pd.DataFrame | None, fetch=fetch_tables, log=print) -> pd.DataFrame:
    """Rigenera la lista di una regione; se un indice non si scarica o e' troppo corto, tiene le righe
    gia' presenti nel CSV per quell'indice (fallback)."""
    parts = []
    for spec in [s for s in INDEX_SPECS if s.region == region]:
        new = pd.DataFrame(columns=COLUMNS)
        try:
            new = extract_constituents(fetch(spec.url), spec)
        except Exception as e:
            log(f"  {spec.index}: errore {type(e).__name__}: {e}")
        if len(new) < spec.min_rows:
            old = existing[existing["index"] == spec.index] if existing is not None else pd.DataFrame(columns=COLUMNS)
            log(f"  {spec.index}: {len(new)} righe (< {spec.min_rows}) -> tengo le {len(old)} righe esistenti")
            if len(old) > len(new):
                new = old
        else:
            log(f"  {spec.index}: {len(new)} righe")
        parts.append(new)
    if not parts:
        return pd.DataFrame(columns=COLUMNS)
    return dedupe(pd.concat(parts, ignore_index=True))[COLUMNS]
