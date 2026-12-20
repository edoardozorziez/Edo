"""Profilo del titolo (v2): al posto del "voto" A+/A/A-/B, quattro pilastri valutati in modo indipendente
(catalizzatore, struttura, rischio/rendimento, titolo), una classe e frasi che spiegano il PERCHE'.
Il quinto pilastro, "costi", dipende dall'importo scelto e dalle commissioni: e' calcolato nella pagina (app.js).

Funzioni pure: input = risultato gia' costruito (dict) + cambio verso EUR + impostazioni. Nessuna rete."""
from __future__ import annotations

SETUP_LABEL = {"retest_13ema": "Retest 13EMA", "rottura_massimo": "Rottura massimo"}
STATI = ("forte", "discreto", "debole", "nd")
CLASSI = ("setup_completo", "setup_con_riserve", "solo_osservazione")
PILASTRI = ("catalizzatore", "struttura", "rischio_rendimento", "titolo")
TITOLI = {"catalizzatore": "Catalizzatore", "struttura": "Struttura", "rischio_rendimento": "Rischio/rendimento",
          "titolo": "Titolo"}


# ---------------------------------------------------------------- formattazione italiana
def it(x: float, d: int = 1) -> str:
    """Numero con virgola decimale e punto per le migliaia: 3,2 · 1.234,5."""
    s = f"{x:,.{d}f}"
    return s.replace(",", "\0").replace(".", ",").replace("\0", ".")


def it_sign(x: float, d: int = 1) -> str:
    return ("+" if x >= 0 else "-") + it(abs(x), d)


def eur_text(x: float) -> str:
    return f"{it(x / 1e6, 1)} milioni di €" if x >= 1e6 else f"{it(x, 0)} €"


def _sedute(n: int | None) -> str:
    if n is None:
        return "in una seduta recente"
    if n == 0:
        return "oggi"
    if n == 1:
        return "ieri"
    return f"{n} sedute fa"


def _num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and x == x and abs(x) != float("inf")


class _Facts:
    """Raccoglie le frasi di un pilastro con il loro tono: good / bad / neutral."""

    def __init__(self):
        self.items: list[tuple[str, str]] = []

    def add(self, tone: str, text: str):
        self.items.append((tone, text))

    def text(self) -> str:
        return " ".join(t for _, t in self.items)

    def of(self, tone: str) -> list[str]:
        return [t for k, t in self.items if k == tone]


def _pillar(pid: str, stato: str, valore: str, facts: _Facts) -> dict:
    assert stato in STATI
    return {"id": pid, "titolo": TITOLI[pid], "stato": stato, "valore_sintetico": valore,
            "spiegazione": facts.text()}


# ---------------------------------------------------------------- pilastro 1: catalizzatore
def catalyst_move(cat: dict) -> float:
    """Movimento % mostrato dal filtro 'gap': il maggiore fra gap e variazione (a parita' il gap)."""
    gap, chg = cat.get("gap_pct"), cat.get("change_pct")
    if not _num(gap):
        return chg if _num(chg) else 0.0
    if not _num(chg):
        return gap
    return gap if abs(gap) >= abs(chg) else chg


def pillar_catalizzatore(r: dict, cfg: dict) -> tuple[dict, _Facts]:
    p = cfg["profile"]["catalizzatore"]
    cat = r["catalyst"]
    news = (r.get("filters", {}).get("notizia") or {}).get("ok")
    mov, rv, days = catalyst_move(cat), cat.get("rvol"), cat.get("days_ago")
    long = cat.get("direction") == "long"
    f = _Facts()

    # movimento
    word = "rialzo" if long else "ribasso"
    if abs(mov) >= p["forte_mov_pct"]:
        f.add("good", f"Il movimento del catalizzatore è stato ampio ({it_sign(mov)}% in {word}): "
                      f"il mercato ha reagito con decisione.")
    else:
        f.add("neutral", f"Il movimento del catalizzatore è stato di {it_sign(mov)}% in {word}: "
                         f"sufficiente a qualificarlo, ma sotto il {it(p['forte_mov_pct'], 0)}% che lo renderebbe forte.")
    # volume
    if rv is None:
        f.add("neutral", "Il volume relativo del catalizzatore non è calcolabile: manca la media dei volumi.")
    elif rv >= p["forte_rvol"]:
        f.add("good", f"Il volume del giorno del catalizzatore era {it(rv)} volte la media: interesse reale sul titolo.")
    elif rv < p["debole_rvol"]:
        f.add("bad", f"Il volume del giorno del catalizzatore era solo {it(rv)} volte la media: "
                     f"pochi scambi, il movimento potrebbe non essere sostenuto.")
    else:
        f.add("neutral", f"Il volume del giorno del catalizzatore era {it(rv)} volte la media: "
                         f"interesse discreto, non eccezionale.")
    # notizia
    if news is True:
        f.add("good", "C'è un risultato trimestrale (earnings) vicino al catalizzatore: il movimento ha una causa nota.")
    elif news is None:
        f.add("neutral", "La notizia dietro il movimento non è verificata: controllala su Investing prima di decidere.")
    else:
        f.add("bad", "Non risulta una notizia (earnings) dietro il movimento: potrebbe essere un rialzo senza motivo, "
                     "più fragile.")
    # anzianita'
    old = days is not None and days > p["debole_giorni"]
    if old:
        f.add("bad", f"Il catalizzatore è di {days} sedute fa (oltre {p['debole_giorni']}): l'impulso si sta spegnendo.")
    else:
        f.add("neutral", f"Il catalizzatore è di {_sedute(days)}: impulso ancora fresco.")

    if rv is None:
        stato = "debole" if old else "nd"
    elif rv < p["debole_rvol"] or old:
        stato = "debole"
    elif abs(mov) >= p["forte_mov_pct"] and rv >= p["forte_rvol"] and news is True:
        stato = "forte"
    else:
        stato = "discreto"
    valore = f"{it_sign(mov)}% · volume {'n/d' if rv is None else it(rv) + '×'} · {_sedute(days)}"
    return _pillar("catalizzatore", stato, valore, f), f


# ---------------------------------------------------------------- pilastro 2: struttura
def trend_alignment(r: dict) -> tuple[str, dict]:
    """('allineato'|'parziale'|'contro_sma200'|'nd', dettagli) nella direzione del catalizzatore."""
    lv, px = r.get("levels") or {}, r.get("price")
    long = (r.get("catalyst") or {}).get("direction") == "long"
    e13, e20, s200 = lv.get("ema13"), lv.get("ema20"), lv.get("sma200")
    if not (_num(px) and _num(e13) and _num(e20)):
        return "nd", {}
    if _num(s200) and ((px < s200) if long else (px > s200)):
        return "contro_sma200", {"sma200": s200}
    if long:
        ok = px > e13 > e20 and _num(s200) and px > s200
    else:
        ok = px < e13 < e20 and _num(s200) and px < s200
    return ("allineato" if ok else "parziale"), {"sma200": s200}


def pillar_struttura(r: dict, cfg: dict) -> tuple[dict, _Facts]:
    flt = r.get("filters", {})
    pat, hot = flt.get("pattern") or {}, flt.get("giorni_caldi") or {}
    cat = r["catalyst"]
    long = cat.get("direction") == "long"
    top = cfg["filters"]["pattern_top"]
    retr = cfg["filters"]["retrace_max"]
    f = _Facts()

    pos = pat.get("value")
    if pat.get("ok") is True:
        pct = (pos if long else 1 - pos) * 100 if _num(pos) else None
        zona = "alta" if long else "bassa"
        who = "i compratori" if long else "i venditori"
        f.add("good", f"La candela del catalizzatore ha chiuso nella parte {zona} del suo range"
                      f"{'' if pct is None else f' ({it(pct, 0)}%)'} e il prezzo non ha restituito più del "
                      f"{it(retr * 100, 0)}% del movimento: {who} hanno mantenuto il controllo.")
    elif pat.get("ok") is False:
        close_ok = _num(pos) and ((pos >= top - 1e-9) if long else (pos <= round(1 - top, 9) + 1e-9))
        if not close_ok and _num(pos):
            pct = (pos if long else 1 - pos) * 100
            f.add("bad", f"La candela del catalizzatore ha chiuso solo al {it(pct, 0)}% del range dal lato giusto "
                         f"(serve almeno {it(top * 100, 0)}%): la forza non è stata mantenuta fino alla chiusura.")
        else:
            f.add("bad", f"Dopo il catalizzatore il prezzo ha restituito più del {it(retr * 100, 0)}% del movimento: "
                         f"l'impulso è stato in parte smentito.")
    else:
        f.add("neutral", "Il pattern della candela non è valutabile (candela senza range).")

    tr, det = trend_alignment(r)
    nome = "rialzo" if long else "ribasso"
    if tr == "allineato":
        f.add("good", f"Prezzo, EMA13, EMA20 e SMA200 sono in ordine da {nome}: il trend di fondo aiuta il trade.")
    elif tr == "contro_sma200":
        lato = "sotto" if long else "sopra"
        f.add("bad", f"Il prezzo è {lato} la media a 200 sedute ({it(det['sma200'], 2)}): "
                     f"si opera contro il trend di fondo.")
    elif tr == "parziale":
        f.add("neutral", "Le medie (EMA13, EMA20, SMA200) non sono tutte in ordine nella direzione del trade: "
                         "il trend è meno pulito.")
    else:
        f.add("neutral", "L'allineamento con le medie non è valutabile: dati insufficienti.")

    n = hot.get("value")
    h = cfg["filters"]["hot_days"]
    if hot.get("ok") is True and _num(n):
        f.add("good", f"{it(n, 0)} sedute su {h['lookback']} con variazione di almeno il {it(h['threshold_pct'], 0)}%: "
                      f"titolo abbastanza mosso, adatto allo swing.")
    elif hot.get("ok") is False and _num(n):
        f.add("neutral", f"Solo {it(n, 0)} sedute su {h['lookback']} con variazione di almeno {it(h['threshold_pct'], 0)}% "
                         f"(ne servono {h['min_count']}): titolo poco mosso, i target potrebbero richiedere tempo.")
    else:
        f.add("neutral", "Le sedute mosse degli ultimi 20 giorni non sono valutabili.")

    if pat.get("ok") is False or tr == "contro_sma200":
        stato = "debole"
    elif pat.get("ok") is True and tr == "allineato" and hot.get("ok") is True:
        stato = "forte"
    elif pat.get("ok") is None:
        stato = "nd"
    else:
        stato = "discreto"
    pat_t = {True: "pattern ok", False: "pattern no", None: "pattern n/d"}[pat.get("ok")]
    tr_t = {"allineato": "trend allineato", "parziale": "trend parziale", "contro_sma200": "contro SMA200",
            "nd": "trend n/d"}[tr]
    caldi = f"{it(n, 0)} giorni caldi" if _num(n) else "giorni caldi n/d"
    return _pillar("struttura", stato, f"{pat_t} · {tr_t} · {caldi}", f), f


# ---------------------------------------------------------------- pilastro 3: rischio/rendimento
def best_setup(r: dict) -> dict | None:
    setups = r.get("setups") or []
    return max(setups, key=lambda s: s["rr_realistico"] if _num(s.get("rr_realistico")) else -1, default=None)


def pillar_rr(r: dict, cfg: dict) -> tuple[dict, _Facts]:
    p = cfg["profile"]["rischio_rendimento"]
    s = best_setup(r)
    f = _Facts()
    if s is None or not _num(s.get("rr_realistico")):
        f.add("neutral", "Nessun setup con rischio e rendimento calcolabili.")
        return _pillar("rischio_rendimento", "nd", "n/d", f), f
    long = s.get("direction") == "long"
    rr, rr2 = s["rr_realistico"], s.get("rr_t2")
    entry, stop, t2, res = s["entry"], s["stop"], s["t2"], s.get("resistance")
    atr = r.get("atr")
    barrier_before = any("prima del target" in w for w in s.get("warnings", []))
    nome_lvl = "resistenza" if long else "supporto"
    art, art_cap = ("La", "la") if long else ("Il", "il")

    if barrier_before and res is not None:
        f.add("bad", f"{art} {nome_lvl} a {it(res, 2)} è prima del T2: il guadagno realistico è {it(rr)} volte il rischio "
                     f"(sul T2 sarebbe {it(rr2)}).")
    elif res is None:
        f.add("good", f"Nessuna {nome_lvl} tra l'ingresso e il target: spazio libero verso T2 "
                      f"({it(rr)} volte il rischio).")
    else:
        f.add("good" if rr >= p["forte_rr"] else "neutral",
              f"{art} {nome_lvl} più vicina ({it(res, 2)}) è oltre il T2: strada libera, guadagno realistico "
              f"{it(rr)} volte il rischio.")
    if rr < p["debole_rr"]:
        f.add("bad", f"Il rendimento realistico ({it(rr)} volte il rischio) è sotto {it(p['debole_rr'])}: "
                     f"per ogni euro rischiato se ne possono guadagnare meno di {it(p['debole_rr'])}.")
    elif rr >= p["forte_rr"] and not barrier_before:
        f.add("good", f"Rendimento realistico di {it(rr)} volte il rischio: a favore del trade.")

    risk = s.get("risk_per_share")
    pct_stop = abs(entry - stop) / entry * 100 if _num(entry) and entry else None
    pct_t2 = abs(t2 - entry) / entry * 100 if _num(entry) and entry else None
    if _num(risk) and _num(atr) and atr > 0:
        mult = risk / atr
        extra = (" Stop stretto: il rumore normale del titolo può bastare a fermarti." if mult < 0.75 else
                 " Stop ampio: ogni azione rischia di più, quindi a parità di euro comprerai meno azioni." if mult > 1.25
                 else "")
        f.add("neutral", f"Lo stop è a {it(mult)} ATR dall'ingresso.{extra}")
    if pct_stop is not None and pct_t2 is not None:
        f.add("neutral", f"Allo stop si perde circa il {it(pct_stop)}% del prezzo d'ingresso; al T2 si guadagna "
                         f"circa il {it(pct_t2)}%.")

    if rr < p["debole_rr"]:
        stato = "debole"
    elif rr >= p["forte_rr"] and not barrier_before:
        stato = "forte"
    else:
        stato = "discreto"
    mult_t = f"stop {it(risk / atr)} ATR" if _num(risk) and _num(atr) and atr > 0 else "stop n/d"
    perc = f" · T2 {it_sign(pct_t2)}% · stop {it_sign(-pct_stop)}%" if pct_stop is not None and pct_t2 is not None else ""
    return _pillar("rischio_rendimento", stato, f"R:R {it(rr)} · {mult_t}{perc}", f), f


# ---------------------------------------------------------------- pilastro 4: titolo
def daily_turnover_eur(r: dict, fx_eur: float | None) -> float | None:
    av, px = r.get("avg_volume"), r.get("price")
    if not (_num(av) and _num(px) and _num(fx_eur) and fx_eur > 0):
        return None
    return av * px * fx_eur


def pillar_titolo(r: dict, fx_eur: float | None, cfg: dict) -> tuple[dict, _Facts]:
    p = cfg["profile"]["titolo"]
    flt = r.get("filters", {})
    pr, fl = flt.get("prezzo") or {}, flt.get("float") or {}
    lo, hi = cfg["filters"]["price_usd"]
    flo, fhi = cfg["filters"]["float_m"]
    f = _Facts()

    if pr.get("ok") is True:
        f.add("good", f"Il prezzo ({it(pr['value'], 2)} USD) è nel range del corso ({lo}-{hi} USD).")
    elif pr.get("ok") is False:
        f.add("neutral", f"Il prezzo ({it(pr['value'], 2)} USD) è fuori dal range del corso ({lo}-{hi} USD): "
                         f"il corso lo considera meno adatto.")
    else:
        f.add("neutral", "Il prezzo in dollari non è valutabile: cambio non disponibile.")

    stima = " (stimato dalle azioni totali)" if "outstanding" in str(fl.get("note", "")) else ""
    if fl.get("ok") is True:
        f.add("good", f"Float di {it(fl['value'], 0)} milioni di azioni{stima}: nel range del corso ({flo}-{fhi} milioni).")
    elif fl.get("ok") is False:
        v = fl["value"]
        why = ("poche azioni in circolazione: il prezzo può muoversi in modo brusco e imprevedibile" if v < flo
               else "molte azioni in circolazione: il titolo fatica a muoversi in modo netto")
        f.add("bad", f"Float di {it(v, 0)} milioni di azioni{stima}, fuori dal range del corso "
                     f"({flo}-{fhi} milioni): {why}.")
    else:
        f.add("neutral", "Il float non è disponibile: non si può verificare questo requisito del corso.")

    liq = daily_turnover_eur(r, fx_eur)
    if liq is None:
        f.add("neutral", "La liquidità (controvalore medio giornaliero) non è calcolabile: mancano volumi o cambio.")
    elif liq < p["liquidita_min_eur"]:
        f.add("bad", f"Si scambiano in media {eur_text(liq)} al giorno, meno di {eur_text(p['liquidita_min_eur'])}: "
                     f"poco liquido, può essere difficile entrare e uscire al prezzo voluto.")
    else:
        f.add("good", f"Si scambiano in media {eur_text(liq)} al giorno: liquidità sufficiente per entrare e uscire.")

    atr, px = r.get("atr"), r.get("price")
    atr_pct = atr / px * 100 if _num(atr) and _num(px) and px else None
    a_lo, a_hi = p["atr_pct_range"]
    atr_ok = None
    if atr_pct is None:
        f.add("neutral", "L'ATR in percentuale del prezzo non è calcolabile.")
    elif atr_pct < a_lo:
        atr_ok = False
        f.add("neutral", f"L'ATR è solo il {it(atr_pct)}% del prezzo: il titolo oscilla poco, i target sono lontani.")
    elif atr_pct > a_hi:
        atr_ok = False
        f.add("neutral", f"L'ATR è il {it(atr_pct)}% del prezzo: oscillazioni molto ampie, gli stop saltano facilmente.")
    else:
        atr_ok = True
        f.add("neutral", f"L'ATR è il {it(atr_pct)}% del prezzo: oscillazioni giornaliere nella norma.")

    if (liq is not None and liq < p["liquidita_min_eur"]) or fl.get("ok") is False:
        stato = "debole"
    elif liq is None:
        stato = "nd"
    elif pr.get("ok") is True and fl.get("ok") is True and atr_ok is True:
        stato = "forte"
    else:
        stato = "discreto"
    pz = f"{it(pr['value'], 2)} USD" if _num(pr.get("value")) else "prezzo n/d"
    fv = f"float {it(fl['value'], 0)} M" if _num(fl.get("value")) else "float n/d"
    lq = f"{eur_text(liq)}/giorno" if liq is not None else "liquidità n/d"
    at = f"ATR {it(atr_pct)}%" if atr_pct is not None else "ATR n/d"
    return _pillar("titolo", stato, f"{pz} · {fv} · {lq} · {at}", f), f


# ---------------------------------------------------------------- classe e profilo
def classify(pilastri: list[dict]) -> str:
    deboli = sum(1 for x in pilastri if x["stato"] == "debole")
    return "setup_completo" if deboli == 0 else "setup_con_riserve" if deboli == 1 else "solo_osservazione"


def class_reason(pilastri: list[dict], classe: str) -> str:
    deboli = [x for x in pilastri if x["stato"] == "debole"]
    forti = [x for x in pilastri if x["stato"] == "forte"]
    nd = [x for x in pilastri if x["stato"] == "nd"]
    nd_txt = (f" {'Un pilastro non è valutabile' if len(nd) == 1 else str(len(nd)) + ' pilastri non sono valutabili'}"
              f" ({', '.join(x['titolo'].lower() for x in nd)}): verifica a mano.") if nd else ""
    if classe == "setup_completo":
        forti_t = (f"{len(forti)} pilastri su {len(pilastri)} sono forti" if len(forti) != 1
                   else f"1 pilastro su {len(pilastri)} è forte")
        return f"Nessun pilastro debole: {forti_t}, gli altri sono discreti.{nd_txt}"
    nomi = ", ".join(x["titolo"].lower() for x in deboli)
    if classe == "setup_con_riserve":
        return f"Un pilastro debole ({nomi}): il setup c'è ma con una riserva da pesare prima di decidere.{nd_txt}"
    return (f"{len(deboli)} pilastri deboli ({nomi}): troppe riserve insieme, meglio solo osservare il titolo "
            f"senza operare.{nd_txt}")


def build_profile(r: dict, fx_eur: float | None, cfg: dict) -> dict:
    """Profilo completo di un risultato (senza il pilastro 'costi', calcolato nella pagina)."""
    parts = [pillar_catalizzatore(r, cfg), pillar_struttura(r, cfg), pillar_rr(r, cfg),
             pillar_titolo(r, fx_eur, cfg)]
    pilastri = [p for p, _ in parts]
    classe = classify(pilastri)
    flt = r.get("filters", {})
    soddisfatti = sum(1 for x in flt.values() if x.get("ok") is True)
    nd = sum(1 for x in flt.values() if x.get("ok") is None)
    forza = [t for _, f in parts for t in f.of("good")]
    deboli = [t for _, f in parts for t in f.of("bad")]
    return {
        "classe": classe,
        "classe_motivo": class_reason(pilastri, classe),
        "conformita_corso": {"soddisfatti": soddisfatti, "totale": len(flt) or 8, "nd": nd},
        "pilastri": pilastri,
        "punti_forza": forza,
        "punti_deboli": deboli,
    }
