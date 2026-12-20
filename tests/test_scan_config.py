import json

import scan
from screener.config import DEFAULTS, _merge, load_settings
from screener.report import validate_payload


def test_settings_yaml_matches_defaults_and_overrides(tmp_path):
    cfg = load_settings()
    assert cfg["catalyst"]["threshold_pct"] == 3.5 and cfg["filters"]["price_usd"] == [15, 400]
    assert cfg["output"]["grades"][8] == "A+"
    for section in DEFAULTS:                       # il YAML non deve introdurre/perdere sezioni
        assert section in cfg
    p = tmp_path / "s.yaml"
    p.write_text("catalyst:\n  threshold_pct: 5\nfilters:\n  price_usd: [10, 50]\n")
    c2 = load_settings(p)
    assert c2["catalyst"]["threshold_pct"] == 5 and c2["catalyst"]["lookback"] == 5
    assert c2["filters"]["price_usd"] == [10, 50] and c2["filters"]["float_m"] == [60, 400]


def test_merge_does_not_mutate():
    base = {"a": {"b": 1}}
    assert _merge(base, {"a": {"c": 2}}) == {"a": {"b": 1, "c": 2}} and base == {"a": {"b": 1}}


def test_offline_demo_writes_valid_json(tmp_path, cfg):
    path = scan.offline_demo(cfg, tmp_path)
    d = json.loads(path.read_text(encoding="utf-8"))
    assert d["demo"] is True and set(d["regions"]) == {"asia", "europe", "us"}
    for p in d["regions"].values():
        assert validate_payload(p) == []
