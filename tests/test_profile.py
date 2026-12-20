"""Test del profilo per pilastri (screener/profile.py): ogni stato di ogni pilastro, casi n/d, classe, frasi."""
import copy
import json

import pytest

import scan
from screener import profile as P
from screener.demo import build_demo_payloads
from screener.report import validate_payload

FX = 0.9  # EUR per unita' di valuta


def flt(**over):
    base = {"prezzo": {"ok": True, "value": 120.0, "note": ""}, "gap": {"ok": True, "value": 5.5, "note": ""},
            "float": {"ok": True, "value": 150.0, "note": "milioni"},
            "notizia": {"ok": True, "value": "2025-01-28", "note": ""},
            "pattern": {"ok": True, "value": 0.9, "note": ""}, "volume": {"ok": True, "value": 3.2, "note": ""},
            "spazio": {"ok": True, "value": 4.0, "note": ""}, "giorni_caldi": {"ok": True, "value": 4, "note": ""}}
    for k, v in over.items():
        base[k] = dict(base[k], **v)
    return base


def setup(**over):
    s = {"type": "retest_13ema", "direction": "long", "order_type": "LIMIT", "entry": 100.0, "stop": 98.0,
         "t1": 103.0, "t2": 104.0, "risk_per_share": 2.0, "rr_t2": 2.0, "rr_realistico": 2.0, "resistance": None,
         "warnings": []}
    s.update(over)
    return s


def result(**over):
    r = {"ticker": "AAA", "price": 100.0, "atr": 2.0, "atr_usd": 2.0, "avg_volume": 500_000, "rvol": 1.0,
         "catalyst": {"date": "2025-01-30", "gap_pct": 5.5, "change_pct": 5.0, "rvol": 3.2, "direction": "long",
                      "days_ago": 1},
         "filters": flt(), "setups": [setup()],
         "levels": {"ema13": 99.0, "ema20": 98.0, "sma100": 90.0, "sma200": 85.0, "high52": 140.0, "low52": 70.0}}
    r.update(over)
    return r


def pil(r, cfg, pid, fx=FX):
    return next(p for p in P.build_profile(r, fx, cfg)["pilastri"] if p["id"] == pid)


# ---------------------------------------------------------------- formattazione
def test_italian_formatting():
    assert P.it(3.2) == "3,2" and P.it(1234.5, 1) == "1.234,5" and P.it(0, 0) == "0"
    assert P.it_sign(-2.04) == "-2,0" and P.it_sign(5.3, 1) == "+5,3"
    assert P.eur_text(850_000) == "850.000 €" and P.eur_text(1_300_000) == "1,3 milioni di €"


# ---------------------------------------------------------------- catalizzatore
def test_catalizzatore_forte(cfg):
    p = pil(result(), cfg, "catalizzatore")
    assert p["stato"] == "forte"
    assert "3,2 volte la media" in p["spiegazione"] and "interesse reale" in p["spiegazione"]
    assert "ieri" in p["valore_sintetico"] and "+5,5%" in p["valore_sintetico"]


def test_catalizzatore_discreto_senza_notizia_certa(cfg):
    r = result(filters=flt(notizia={"ok": None}))
    p = pil(r, cfg, "catalizzatore")
    assert p["stato"] == "discreto" and "Investing" in p["spiegazione"]


def test_catalizzatore_discreto_movimento_piccolo(cfg):
    r = result()
    r["catalyst"].update(gap_pct=4.0, change_pct=3.8)
    assert pil(r, cfg, "catalizzatore")["stato"] == "discreto"


def test_catalizzatore_debole_rvol_basso(cfg):
    r = result()
    r["catalyst"]["rvol"] = 1.2
    p = pil(r, cfg, "catalizzatore")
    assert p["stato"] == "debole" and "solo 1,2 volte" in p["spiegazione"]


def test_catalizzatore_debole_vecchio(cfg):
    r = result()
    r["catalyst"]["days_ago"] = 4
    p = pil(r, cfg, "catalizzatore")
    assert p["stato"] == "debole" and "4 sedute fa" in p["spiegazione"]
    r["catalyst"]["days_ago"] = 3          # al limite: non e' ancora "vecchio"
    assert pil(r, cfg, "catalizzatore")["stato"] == "forte"


def test_catalizzatore_nd_senza_rvol(cfg):
    r = result()
    r["catalyst"]["rvol"] = None
    assert pil(r, cfg, "catalizzatore")["stato"] == "nd"
    r["catalyst"]["days_ago"] = 5          # ma se e' vecchio resta debole
    assert pil(r, cfg, "catalizzatore")["stato"] == "debole"


def test_catalizzatore_short_parla_di_ribasso(cfg):
    r = result()
    r["catalyst"].update(gap_pct=-6.0, change_pct=-5.0, direction="short")
    p = pil(r, cfg, "catalizzatore")
    assert "ribasso" in p["spiegazione"] and "-6,0%" in p["valore_sintetico"]


def test_catalyst_move_picks_larger():
    assert P.catalyst_move({"gap_pct": 1.0, "change_pct": 4.0}) == 4.0
    assert P.catalyst_move({"gap_pct": -4.0, "change_pct": 1.0}) == -4.0
    assert P.catalyst_move({"gap_pct": None, "change_pct": 3.6}) == 3.6


# ---------------------------------------------------------------- struttura
def test_struttura_forte(cfg):
    p = pil(result(), cfg, "struttura")
    assert p["stato"] == "forte" and "in ordine da rialzo" in p["spiegazione"]
    assert "pattern ok" in p["valore_sintetico"] and "4 giorni caldi" in p["valore_sintetico"]


def test_struttura_discreto_trend_parziale(cfg):
    r = result(price=98.5)   # sotto EMA13 (99) ma sopra SMA200: trend non pulito
    assert pil(r, cfg, "struttura")["stato"] == "discreto"


def test_struttura_discreto_giorni_caldi_ko(cfg):
    r = result(filters=flt(giorni_caldi={"ok": False, "value": 1}))
    p = pil(r, cfg, "struttura")
    assert p["stato"] == "discreto" and "Solo 1 sedute" in p["spiegazione"]


def test_struttura_debole_pattern_chiusura(cfg):
    r = result(filters=flt(pattern={"ok": False, "value": 0.4}))
    p = pil(r, cfg, "struttura")
    assert p["stato"] == "debole" and "solo al 40%" in p["spiegazione"]


def test_struttura_debole_pattern_ritracciamento(cfg):
    r = result(filters=flt(pattern={"ok": False, "value": 0.9}))
    p = pil(r, cfg, "struttura")
    assert p["stato"] == "debole" and "restituito più del 50%" in p["spiegazione"]


def test_struttura_debole_contro_sma200(cfg):
    r = result()
    r["levels"]["sma200"] = 110.0
    p = pil(r, cfg, "struttura")
    assert p["stato"] == "debole" and "sotto la media a 200 sedute (110,00)" in p["spiegazione"]


def test_struttura_short_allineato_e_contro(cfg):
    r = result(price=90.0)
    r["catalyst"].update(direction="short")
    r["levels"].update(ema13=92.0, ema20=95.0, sma200=100.0)
    r["filters"] = flt(pattern={"ok": True, "value": 0.1})
    p = pil(r, cfg, "struttura")
    assert p["stato"] == "forte" and "ribasso" in p["spiegazione"] and "parte bassa" in p["spiegazione"]
    r["levels"]["sma200"] = 80.0
    p = pil(r, cfg, "struttura")
    assert p["stato"] == "debole" and "sopra la media a 200" in p["spiegazione"]


def test_struttura_nd_pattern(cfg):
    r = result(filters=flt(pattern={"ok": None, "value": None}))
    p = pil(r, cfg, "struttura")
    assert p["stato"] == "nd" and "pattern n/d" in p["valore_sintetico"]


def test_trend_alignment_nd_without_levels():
    assert P.trend_alignment({"price": 100.0, "levels": {}, "catalyst": {"direction": "long"}})[0] == "nd"


# ---------------------------------------------------------------- rischio/rendimento
def test_rr_forte(cfg):
    p = pil(result(), cfg, "rischio_rendimento")
    assert p["stato"] == "forte" and "Nessuna resistenza" in p["spiegazione"]
    assert "R:R 2,0" in p["valore_sintetico"] and "stop 1,0 ATR" in p["valore_sintetico"]
    assert "T2 +4,0%" in p["valore_sintetico"] and "stop -2,0%" in p["valore_sintetico"]


def test_rr_forte_con_resistenza_oltre_t2(cfg):
    r = result(setups=[setup(resistance=130.0)])
    p = pil(r, cfg, "rischio_rendimento")
    assert p["stato"] == "forte" and "oltre il T2" in p["spiegazione"]


def test_rr_discreto_resistenza_prima_ma_rr_ok(cfg):
    r = result(setups=[setup(resistance=103.5, rr_realistico=1.76,
                             warnings=["resistenza prima del target"])])
    p = pil(r, cfg, "rischio_rendimento")
    assert p["stato"] == "discreto"
    assert "La resistenza a 103,50 è prima del T2: il guadagno realistico è 1,8 volte il rischio" in p["spiegazione"]


def test_rr_debole_con_frase_del_corso(cfg):
    r = result(setups=[setup(resistance=102.75, rr_realistico=1.4, warnings=["resistenza prima del target",
                                                                              "rr realistico < 1.5"])])
    p = pil(r, cfg, "rischio_rendimento")
    assert p["stato"] == "debole"
    assert "La resistenza a 102,75 è prima del T2: il guadagno realistico è 1,4 volte il rischio" in p["spiegazione"]


def test_rr_usa_il_setup_migliore(cfg):
    a = setup(rr_realistico=1.2, warnings=["rr realistico < 1.5"])
    b = setup(type="rottura_massimo", rr_realistico=2.0)
    assert pil(result(setups=[a, b]), cfg, "rischio_rendimento")["stato"] == "forte"
    assert P.best_setup(result(setups=[a, b]))["type"] == "rottura_massimo"


def test_rr_short_usa_supporto(cfg):
    s = setup(direction="short", entry=100.0, stop=102.0, t1=97.0, t2=96.0, resistance=98.0, rr_realistico=1.0,
              warnings=["supporto prima del target", "rr realistico < 1.5"])
    r = result(setups=[s])
    r["catalyst"]["direction"] = "short"
    p = pil(r, cfg, "rischio_rendimento")
    assert p["stato"] == "debole" and "Il supporto a 98,00 è prima del T2" in p["spiegazione"]


def test_rr_stop_stretto_e_ampio(cfg):
    assert "Stop stretto" in pil(result(setups=[setup(risk_per_share=1.0)]), cfg, "rischio_rendimento")["spiegazione"]
    assert "Stop ampio" in pil(result(setups=[setup(risk_per_share=3.0)]), cfg, "rischio_rendimento")["spiegazione"]


def test_rr_nd_senza_setup(cfg):
    assert pil(result(setups=[]), cfg, "rischio_rendimento")["stato"] == "nd"
    assert pil(result(setups=[setup(rr_realistico=None)]), cfg, "rischio_rendimento")["stato"] == "nd"


# ---------------------------------------------------------------- titolo
def test_titolo_forte(cfg):
    p = pil(result(), cfg, "titolo")   # 500k * 100 * 0.9 = 45 M€/giorno
    assert p["stato"] == "forte" and "45,0 milioni di €" in p["spiegazione"]
    assert "float 150 M" in p["valore_sintetico"] and "ATR 2,0%" in p["valore_sintetico"]


def test_titolo_debole_liquidita(cfg):
    p = pil(result(avg_volume=5_000), cfg, "titolo")   # 450.000 €
    assert p["stato"] == "debole" and "450.000 €" in p["spiegazione"] and "poco liquido" in p["spiegazione"]


@pytest.mark.parametrize("val,frase", [(30.0, "poche azioni"), (900.0, "molte azioni")])
def test_titolo_debole_float(cfg, val, frase):
    p = pil(result(filters=flt(**{"float": {"ok": False, "value": val}})), cfg, "titolo")
    assert p["stato"] == "debole" and frase in p["spiegazione"]


def test_titolo_discreto_prezzo_fuori_range_o_atr(cfg):
    assert pil(result(filters=flt(prezzo={"ok": False, "value": 8.0})), cfg, "titolo")["stato"] == "discreto"
    assert pil(result(atr=0.5), cfg, "titolo")["stato"] == "discreto"      # ATR 0,5%
    assert pil(result(atr=12.0), cfg, "titolo")["stato"] == "discreto"     # ATR 12%


def test_titolo_discreto_float_nd(cfg):
    p = pil(result(filters=flt(**{"float": {"ok": None, "value": None}})), cfg, "titolo")
    assert p["stato"] == "discreto" and "float n/d" in p["valore_sintetico"]


def test_titolo_float_da_outstanding_indicato(cfg):
    p = pil(result(filters=flt(**{"float": {"ok": True, "value": 150.0, "note": "da outstanding; milioni"}})),
            cfg, "titolo")
    assert "stimato dalle azioni totali" in p["spiegazione"]


def test_titolo_nd_senza_liquidita(cfg):
    assert pil(result(), cfg, "titolo", fx=None)["stato"] == "nd"
    assert pil(result(avg_volume=None), cfg, "titolo")["stato"] == "nd"
    # ma un float fuori range resta debole anche senza liquidita'
    r = result(filters=flt(**{"float": {"ok": False, "value": 10.0}}))
    assert pil(r, cfg, "titolo", fx=None)["stato"] == "debole"


# ---------------------------------------------------------------- classe e profilo
def _p(*stati):
    return [{"id": f"p{i}", "titolo": f"P{i}", "stato": s} for i, s in enumerate(stati)]


def test_classify_thresholds():
    assert P.classify(_p("forte", "discreto", "nd", "forte")) == "setup_completo"
    assert P.classify(_p("forte", "debole", "discreto", "forte")) == "setup_con_riserve"
    assert P.classify(_p("debole", "debole", "forte", "forte")) == "solo_osservazione"
    assert P.classify(_p("debole", "debole", "debole", "nd")) == "solo_osservazione"


def test_profile_completo(cfg):
    pr = P.build_profile(result(), FX, cfg)
    assert pr["classe"] == "setup_completo"
    assert [p["id"] for p in pr["pilastri"]] == list(P.PILASTRI)
    assert pr["conformita_corso"] == {"soddisfatti": 8, "totale": 8, "nd": 0}
    assert "Nessun pilastro debole" in pr["classe_motivo"] and pr["punti_deboli"] == []
    assert len(pr["punti_forza"]) >= 4


def test_profile_con_riserve_nomina_il_pilastro(cfg):
    r = result(setups=[setup(resistance=102.75, rr_realistico=1.4, warnings=["resistenza prima del target"])])
    pr = P.build_profile(r, FX, cfg)
    assert pr["classe"] == "setup_con_riserve"
    assert "rischio/rendimento" in pr["classe_motivo"]
    assert any("prima del T2" in t for t in pr["punti_deboli"])


def test_profile_solo_osservazione_e_conformita_nd(cfg):
    r = result(avg_volume=1_000, filters=flt(notizia={"ok": None}, **{"float": {"ok": None, "value": None}}))
    r["catalyst"]["rvol"] = 1.0
    pr = P.build_profile(r, FX, cfg)
    assert pr["classe"] == "solo_osservazione" and "2 pilastri deboli" in pr["classe_motivo"]
    assert pr["conformita_corso"]["nd"] == 2 and pr["conformita_corso"]["soddisfatti"] == 6


def test_profile_nd_non_conta_come_debole(cfg):
    r = result()
    r["catalyst"]["rvol"] = None
    pr = P.build_profile(r, FX, cfg)
    assert next(p for p in pr["pilastri"] if p["id"] == "catalizzatore")["stato"] == "nd"
    assert pr["classe"] == "setup_completo" and "non è valutabile" in pr["classe_motivo"]


def test_thresholds_are_read_from_config(cfg):
    c2 = copy.deepcopy(cfg)
    c2["profile"]["catalizzatore"]["forte_rvol"] = 5.0
    assert pil(result(), c2, "catalizzatore")["stato"] == "discreto"
    c2["profile"]["titolo"]["liquidita_min_eur"] = 100_000_000
    assert pil(result(), c2, "titolo")["stato"] == "debole"


def test_profile_is_json_serializable_and_in_payload(cfg):
    pr = P.build_profile(result(), FX, cfg)
    json.dumps(pr, allow_nan=False)
    for p in build_demo_payloads(cfg).values():
        assert validate_payload(p) == []
        for r in p["results"]:
            assert r["profile"]["classe"] in P.CLASSI
            assert all(x["stato"] in P.STATI and x["spiegazione"] for x in r["profile"]["pilastri"])
            assert r["profile"]["conformita_corso"]["soddisfatti"] == r["score"]


def test_demo_has_variety_of_classes(cfg):
    classi = {r["profile"]["classe"] for p in build_demo_payloads(cfg).values() for r in p["results"]}
    assert len(classi) >= 2


def test_validate_requires_profile(cfg):
    p = build_demo_payloads(cfg)["us"]
    bad = json.loads(json.dumps(p))
    del bad["results"][0]["profile"]
    assert validate_payload(bad)
    bad = json.loads(json.dumps(p))
    bad["results"][0]["profile"]["pilastri"].pop()
    assert any("pilastri" in e for e in validate_payload(bad))


def test_scan_writes_settings_json(tmp_path, cfg):
    scan.offline_demo(cfg, tmp_path)
    s = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert s["catalyst"]["threshold_pct"] == 3.5 and s["profile"]["catalizzatore"]["forte_rvol"] == 3.0
    assert s["filters"]["price_usd"] == [15, 400] and s["setups"]["targets"]["t2_r"] == 2.0
