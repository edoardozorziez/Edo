import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from screener.config import load_settings  # noqa: E402
from screener.indicators import compute  # noqa: E402
from screener.synthetic import flat_frame, scenario  # noqa: E402


@pytest.fixture(scope="session")
def cfg():
    return load_settings()


def set_bar(df: pd.DataFrame, i: int, o, h, l, c, v=None) -> pd.DataFrame:
    """Sovrascrive la barra in posizione i (anche negativa)."""
    df = df.copy()
    ix = df.index[i]
    df.loc[ix, ["Open", "High", "Low", "Close"]] = [o, h, l, c]
    if v is not None:
        df.loc[ix, "Volume"] = v
    return df


@pytest.fixture
def flat():
    return flat_frame(260, 100.0, 1_000_000, 0.01)


@pytest.fixture
def catalyst_today(flat):
    """Serie piatta (ATR=1) con catalizzatore long oggi: gap +1%, var +5.5%, RVOL 3, chiusura nel 90% del range."""
    return set_bar(flat, -1, 101.0, 106.0, 100.8, 105.5, 3_000_000)


def find_seed(kind, direction, cfg, setup_type, **kw):
    """Primo seed dello scenario sintetico che produce il setup atteso."""
    from screener.report import analyze_technical
    for seed in range(200):
        df = scenario(kind, direction, seed, **kw)
        t = analyze_technical(compute(df, cfg), cfg, 1.0)
        for s in t["setups"]:
            if s["type"] == setup_type:
                return df, compute(df, cfg), t, s
    raise AssertionError("nessun seed produce il setup")
