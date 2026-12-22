"""Caricamento delle impostazioni (config/settings.yaml) con default integrati."""
from __future__ import annotations

import copy
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETTINGS_PATH = ROOT / "config" / "settings.yaml"

DEFAULTS: dict = {
    "data": {"batch_size": 100, "min_bars": 220, "stale_days": 7, "retries": 3, "backoff_s": 3,
             "fundamentals_workers": 6, "fundamentals_timeout_s": 25},
    "indicators": {"ema_fast": 13, "ema_slow": 20, "sma_mid": 100, "sma_long": 200,
                   "atr_period": 14, "vol_avg_period": 20, "week52_bars": 252},
    "catalyst": {"lookback": 5, "threshold_pct": 3.5},
    "filters": {
        "price_usd": [15, 400], "float_m": [60, 400], "news_days_before": 10, "rvol_min": 2.0,
        "pattern_top": 0.66, "retrace_max": 0.5, "space_atr": 2.0,
        "hot_days": {"lookback": 20, "threshold_pct": 3.0, "min_count": 3},
    },
    "extras": {"atr_usd_min": 0.48, "cult_avg_volume": 10_000_000, "warn_sectors": ["healthcare", "energy"]},
    "setups": {
        "tick": 0.01,
        "retest_13ema": {"touch_atr": 0.25, "stop_lookback": 3, "stop_buffer_atr": 0.1, "min_risk_atr": 0.5},
        "rottura_massimo": {"close_pos_min": 0.75, "rvol_min": 1.5, "trigger_buffer_atr": 0.05,
                            "limit_buffer_atr": 0.1, "stop_buffer_atr": 0.05, "max_risk_atr": 1.5},
        "targets": {"t1_r": 1.5, "t2_r": 2.0, "rr_realistico_min": 1.5},
    },
    "profile": {
        "catalizzatore": {"forte_mov_pct": 5.0, "forte_rvol": 3.0, "debole_rvol": 1.5, "debole_giorni": 3},
        "rischio_rendimento": {"forte_rr": 2.0, "debole_rr": 1.5},
        "titolo": {"liquidita_min_eur": 1_000_000, "atr_pct_range": [1.0, 8.0]},
    },
    "simulator": {"max_sedute": 10},
    "output": {"min_score": 5, "min_prefilter_score": 3, "grades": {8: "A+", 7: "A", 6: "A-", 5: "B"}},
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_settings(path: Path | str | None = None) -> dict:
    """Default + override da YAML (se il file esiste e pyyaml e' installato)."""
    p = Path(path) if path else SETTINGS_PATH
    cfg = copy.deepcopy(DEFAULTS)
    if p.exists():
        import yaml  # import locale: i test sui calcoli non ne hanno bisogno

        with open(p, encoding="utf-8") as fh:
            cfg = _merge(cfg, yaml.safe_load(fh) or {})
    # le chiavi dei gradi possono arrivare come stringhe o interi
    cfg["output"]["grades"] = {int(k): str(v) for k, v in cfg["output"]["grades"].items()}
    return cfg
