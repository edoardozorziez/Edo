# Screener swing – specifica (v1)

Adattamento personale del corso "Da zero a Day Trader Professional" (filtri di selezione + regole di rischio)
a uno screener **serale su dati giornalieri**, per operatività swing di qualche giorno.
Le regole di ingresso su timeframe giornaliero sono un adattamento, NON sono nel corso.

## Architettura
- `screener/` – pacchetto Python 3.11+ (pandas, numpy, yfinance, lxml, requests). Nessun servizio a pagamento.
- `scan.py --region {asia,europe,us}` – scarica i dati, calcola, scrive `docs/data/<region>.json`.
- `update_universe.py` – rigenera le liste titoli (`config/universe/*.csv`) da Wikipedia; fallback: CSV già nel repo.
- `docs/` – sito statico (GitHub Pages): `index.html`, `app.js`, `style.css`, legge `data/*.json`.
- `.github/workflows/scan.yml` – cron lun–ven: asia 08:30 UTC, europe 17:15 UTC, us 21:30 UTC (+ `workflow_dispatch`
  con input region); esegue lo scan e fa commit di `docs/data/`. `universe.yml` settimanale (domenica).
- `config/settings.yaml` (o .json) – tutte le soglie qui sotto, modificabili senza toccare il codice.
- `tests/` – pytest con dati SINTETICI (nessuna rete): indicatori, filtri, setup, score, serializzazione.

## Universo (config/universe/<region>.csv: ticker,name,index,currency)
- us: S&P 500, S&P MidCap 400, S&P SmallCap 600 (ticker Yahoo: "." -> "-", es. BRK-B).
- europe: FTSE MIB (.MI), DAX + MDAX (.DE), CAC 40 (.PA), IBEX 35 (.MC), AEX (.AS), SMI (.SW).
- asia: Nikkei 225 (.T), Hang Seng (.HK, 4 cifre con zeri), ASX 200 (.AX).
- Un ticker in più indici compare una volta sola.

## Dati
- OHLCV giornaliero 2 anni con `yf.download` a lotti (~100 ticker), `auto_adjust=False`, retry con backoff;
  ticker senza dati o con < 220 barre -> scartati e contati in `meta.skipped`.
- Cambi verso USD (EURUSD=X, JPY=X, HKD=X, CHF=X, AUDUSD=X, GBPUSD=X) e verso EUR per la pagina.
- Fondamentali SOLO per i pre-candidati (score tecnico ≥ 3): `Ticker.info` (floatShares, sharesOutstanding,
  marketCap, sector, exchange, longName) e date earnings (`get_earnings_dates` o `calendar`), con timeout/try.
  Dato mancante => filtro = `null` (n/d), conta come non soddisfatto ma viene mostrato come "n/d".

## Indicatori (sull'ultima barra chiusa = "oggi")
EMA13, EMA20 (close, adjust=False), SMA100, SMA200, ATR14 (Wilder), media volume 20 sessioni PRECEDENTI,
RVOL = volume / media20, gap% = open/prev_close−1, var% = close/prev_close−1, max/min 52 settimane (252 barre),
posizione chiusura nel range = (close−low)/(high−low).

"Giorno catalizzatore" = la sessione più recente fra le ultime 5 con |gap%| ≥ 3.5 oppure |var%| ≥ 3.5
(se più d'una, quella con |gap| maggiore). La direzione del catalizzatore (segno) definisce long/short.

## Gli 8 filtri (corso p.16-17) adattati — ognuno: {ok: true|false|null, value, note}
1. **Prezzo** in USD-equivalente tra 15 e 400.
2. **Gap/movimento** – esiste un giorno catalizzatore negli ultimi 5 (soglia 3.5%).
3. **Float** tra 60M e 400M (floatShares; fallback sharesOutstanding con nota "da outstanding").
4. **Notizia** – earnings nei 10 giorni di calendario prima del catalizzatore o il giorno stesso; altrimenti
   ok=null con nota "verifica notizia su Investing" se RVOL catalizzatore ≥ 2, altrimenti false.
5. **Pattern** (sostituisce pattern pre-market) – candela del catalizzatore chiude nel terzo di range nella
   direzione del movimento (≥ 0.66 long, ≤ 0.34 short) E dopo il catalizzatore il prezzo non ha ritracciato oltre
   il 50% del corpo del catalizzatore.
6. **Volume** (sostituisce volume pre-market) – RVOL del catalizzatore ≥ 2.
7. **Spazio sul giornaliero** – distanza dalla resistenza più vicina (long: min tra max 52s, SMA100, SMA200 che
   stanno SOPRA la chiusura; short: supporti simmetrici sotto) ≥ 2×ATR. Nessuna resistenza sopra = ok (massimi).
8. **Giorni caldi** – almeno 3 sessioni sulle ultime 20 con |var%| ≥ 3.
Extra (non nello score, mostrati): ATR in USD ≥ 0.48 (corso), titolo "cult" se volume medio ≥ 10M,
settore healthcare/energy => avviso "il corso invita a diffidare" (p.17), non escluso.

Score = numero di filtri ok=true (0–8). Grado: 8 = A+, 7 = A, 6 = A-, 5 = B (mostrato solo su richiesta).
Nel JSON vanno i titoli con score ≥ 5 E almeno un setup valido.

## Setup di ingresso (giornaliero) – long; short simmetrico (flag `short: true`)
**A. Retest 13EMA** (adattamento di "continuazione del trend al primo retest della 13EMA", p.71-104)
- trend: close > EMA13 > EMA20 e close > SMA200 (short: close < EMA13 < EMA20 e close < SMA200);
- oggi il minimo è ≤ EMA13 + 0.25×ATR e la chiusura è ≥ EMA13 (primo contatto dal catalizzatore: nessuna sessione
  fra catalizzatore e ieri con minimo ≤ EMA13 + 0.25×ATR);
- ingresso: ordine LIMIT a EMA13 di oggi (arrotondato al tick 0.01);
- stop: minimo delle ultime 3 sessioni − 0.1×ATR; se rischio < 0.5×ATR, stop = ingresso − 0.5×ATR.
**B. Rottura massimo** (rottura del massimo della seduta precedente, come la rottura del massimo pre-market p.61)
- oggi è il catalizzatore o il giorno dopo; chiusura nel 25% alto del range; RVOL ≥ 1.5; close > EMA13;
- ingresso: ordine STOP-LIMIT a massimo di oggi + 0.05×ATR (limite = trigger + 0.1×ATR);
- stop: minimo di oggi − 0.05×ATR; se rischio > 1.5×ATR, stop = ingresso − 1.5×ATR.
**Target (entrambi, corso p.114-119):** R = ingresso − stop; T1 = ingresso + 1.5R (a T1: vendi 1/2, stop a
pareggio), T2 = ingresso + 2R. `rr_realistico` = (resistenza più vicina − ingresso)/R se la resistenza sta sotto T2,
con avviso "resistenza prima del target". Setup con rr_realistico < 1.5 restano nel JSON con avviso.
Validità: l'ordine vale per la sola sessione successiva (annulla se non eseguito).

## Formato docs/data/<region>.json
```
{ "region":"us", "generated_utc":"…", "session_date":"YYYY-MM-DD", "fx_to_usd":{…}, "fx_to_eur":{…},
  "meta":{"universe":N,"downloaded":N,"skipped":N,"prefiltered":N,"results":N,"errors":[…]},
  "results":[{ "ticker","name","index","currency","exchange","sector","tradingview":"MIL:ENI",
     "price","atr","atr_usd","avg_volume","rvol","cult":bool,"warnings":[…],
     "score":7,"grade":"A","filters":{"prezzo":{ok,value,note},…8},
     "catalyst":{"date","gap_pct","change_pct","rvol","direction":"long"},
     "setups":[{"type":"retest_13ema"|"rottura_massimo","direction","order_type","entry","stop","t1","t2",
               "risk_per_share","rr_t2":2.0,"rr_realistico","resistance","warnings":[…]}],
     "levels":{"ema13","ema20","sma100","sma200","high52","low52"} }] }
```
Simbolo TradingView: mappa suffisso/exchange Yahoo → prefisso (NMS/NGM/NCM→NASDAQ, NYQ→NYSE, ASE→AMEX,
.MI→MIL, .DE→XETR, .PA→EURONEXT, .AS→EURONEXT, .MC→BME, .SW→SIX, .T→TSE, .HK→HKEX (senza zeri iniziali), .AX→ASX).
Link: `https://www.tradingview.com/chart/?symbol=<PREFIX>:<SYM>`.

## Pagina web (docs/) – italiano, mobile-first, nessuna libreria esterna
- Carica asia/europe/us.json (ignora quelli mancanti), mostra data e ora di ogni scansione e i conteggi meta.
- Impostazioni salvate in localStorage: capitale € (default 1500), rischio max per trade € (default 20),
  commissione per ordine € (default 5, applicata ingresso+uscita), mostra short (default no), score minimo (default 6).
- Filtri: regione, setup, direzione, grado; ordinamento per score, rr_realistico, RVOL.
- Card per titolo: nome, ticker, grado, prezzo, setup con ingresso/stop/T1/T2 nella valuta del titolo e in €;
  **calcolo posizione**: azioni = floor(min(rischio€ / rischio per azione€, capitale€ / ingresso€));
  rischio effettivo €, guadagno a T1/T2 in € al netto commissioni, R:R netto; avviso se azioni = 0 o se
  le commissioni superano il 20% del guadagno a T2 ("con questo capitale il trade non conviene").
  Nessun titolo viene nascosto per il capitale: l'avviso informa, la decisione è dell'utente.
- Dettaglio espandibile: checklist degli 8 filtri (✓ / ✗ / n/d con nota), catalizzatore, livelli, avvisi,
  link TradingView e Investing (ricerca: `https://www.investing.com/search/?q=<ticker>`).
- Piè di pagina: "Strumento di studio personale, non è una raccomandazione di investimento."

---

# v2 – modifiche richieste dall'utente (dic 2026)

## 1. Niente "voto": profilo del titolo per pilastri + lettura spiegata
Il grado A+/A/A-/B sparisce dall'interfaccia. Al suo posto `profile` nel JSON (calcolato in Python, `screener/profile.py`):
```
"profile": {
  "classe": "setup_completo" | "setup_con_riserve" | "solo_osservazione",
  "classe_motivo": "frase che spiega la classe",
  "conformita_corso": {"soddisfatti": 7, "totale": 8, "nd": 1},
  "pilastri": [ {"id","titolo","stato":"forte"|"discreto"|"debole"|"nd","valore_sintetico","spiegazione"} ],
  "punti_forza": ["frase", …], "punti_deboli": ["frase", …]
}
```
Pilastri (soglie in `config/settings.yaml` → `profile:`):
- **catalizzatore** – gap/variazione %, RVOL del catalizzatore, notizia/earnings, giorni trascorsi.
  forte: |mov| ≥ 5% e RVOL ≥ 3 e notizia ok; debole: RVOL < 1.5 o catalizzatore > 3 giorni fa; altrimenti discreto.
- **struttura** – pattern della candela, allineamento close/EMA13/EMA20/SMA200 nella direzione, giorni caldi.
  forte: pattern ok + trend allineato + giorni caldi ok; debole: pattern ko o contro SMA200; altrimenti discreto.
- **rischio_rendimento** – rr_realistico del miglior setup, stop in multipli di ATR, % al T2 e % allo stop,
  resistenza prima del target. forte: rr_realistico ≥ 2 senza resistenza prima del target; debole: < 1.5.
- **titolo** – prezzo nel range del corso, float, volume medio (liquidità: controvalore medio giornaliero in €),
  ATR % del prezzo. debole: controvalore medio < 1M € o float fuori range; forte: tutto nei range.
- **costi** – NON in Python: calcolato nella pagina in base all'importo scelto (vedi §2).
Classe: setup_completo = nessun pilastro debole; setup_con_riserve = 1 debole; solo_osservazione = 2+ deboli.
Ogni frase deve dire PERCHÉ in linguaggio semplice e con i numeri, es. "Il volume del giorno del gap era 3,2 volte la
media: interesse reale sul titolo" / "La resistenza a 152,75 è prima del T2: il guadagno realistico è 1,4 volte il rischio".
Ordinamento nella pagina: classe, poi numero di pilastri forti, poi rr_realistico. Filtro per classe.
Restano nel JSON score/grade per compatibilità ma la pagina non li mostra come voto.

## 2. Il capitale non è un vincolo: simulatore d'importo
Rimuovere "capitale" e "rischio max per trade" come limiti. Impostazioni (localStorage):
- `importo_tipico` € (default 1000) – solo valore iniziale del simulatore;
- commissioni PER REGIONE (us, europe, asia): fissa €/ordine (default 0 = da compilare, con avviso
  "imposta le commissioni del tuo broker"), percentuale % sul controvalore (default 0), minimo €/ordine (default 0);
  commissione ordine = max(minimo, fissa + % × controvalore);
- `soglia_costi` % (default 10): quota massima del guadagno lordo a T2 che si accetta di lasciare in commissioni.
Ogni card mostra, indipendenti dall'importo: movimento % a T1/T2, perdita % allo stop, R:R lordo e realistico.
Simulatore nella card: campo "Importo da investire €" (precompilato con importo_tipico, modificabile per card) →
azioni = floor(importo / ingresso€); controvalore effettivo; perdita allo stop €; guadagno netto T1 e T2 €;
commissioni €; R:R netto = guadagno netto T2 / (perdita stop + commissioni).
Tabella scenari fissa: 1.000 / 2.500 / 5.000 / 10.000 / 25.000 € con azioni, perdita allo stop, guadagno netto T2, R:R netto.
**Importo minimo di convenienza**: il minimo importo per cui commissioni andata+ritorno ≤ soglia_costi × guadagno
lordo a T2 (calcolo numerico su azioni intere, gestendo fissa+%+minimo; se la % da sola supera la soglia → "mai
conveniente con queste commissioni"). Pilastro **costi**: forte se l'importo scelto ≥ 2× minimo, discreto se ≥ minimo,
debole se sotto, con spiegazione ("Con 1.000 € le commissioni si mangiano il 34% del guadagno; servono almeno 2.900 €").
Nessuna frase del tipo "non conviene con questo capitale": si spiega, decide l'utente. Se azioni = 0: "l'importo
non basta per comprare 1 azione (prezzo 1 azione = X €)".

## 3. Guida: legenda della strategia + manuale d'uso
Nuova pagina `docs/guida.html` (stesso stile, link fisso "Guida" nell'header della pagina principale e ritorno),
in italiano semplice, con indice cliccabile e ancore. Contenuto:
1. Cos'è lo strumento e cosa NON è (non dà consigli, non esegue ordini).
2. Da dove viene la strategia: il corso è day trading intraday USA; cosa è stato preso (filtri di selezione, regole
   di rischio, 13EMA) e cosa è stato adattato al giornaliero, con le pagine del corso (p.16-17 filtri, p.61 ORB,
   p.71-104 continuazione trend, p.114-119 stop/target/sizing). Tabella "Corso → Screener".
3. Gli 8 filtri: per ognuno definizione, soglia attuale, perché conta, come è stato adattato.
4. I due setup (Retest 13EMA, Rottura massimo): quando scattano, ingresso, tipo di ordine, stop, T1/T2, validità
   una sola seduta, gestione (a T1 metà posizione e stop a pareggio). Con un piccolo schema SVG inline per ciascuno.
5. Come leggere una scheda: classe, pilastri e stati, punti di forza/deboli, simulatore, scenari, importo minimo.
6. Routine operativa consigliata: sera dopo la scansione → leggere le schede → aprire TradingView → verificare la
   notizia su Investing → decidere importo → inserire l'ordine per la seduta dopo → annotare nel diario.
   Prima di usare soldi veri: 6–8 settimane di prova (come dice il corso).
7. Orari delle scansioni (ora italiana, inverno/estate) e cosa fare se una scansione manca.
8. Impostazioni: commissioni (dove trovarle nel foglio costi del broker), importo tipico, soglia costi.
9. Glossario: ATR, EMA, SMA, RVOL, gap, float, catalizzatore, R, R:R, T1/T2, stop, ordine limit, stop-limit,
   resistenza/supporto, long/short, massimo 52 settimane.
10. Limiti noti (notizie da verificare a mano, tick JP/HK, dati Yahoo con possibili ritardi/errori, adattamento non
   testato storicamente).
Le SOGLIE numeriche nella guida non vanno scritte a mano: lo scan scrive `docs/data/settings.json` (le soglie
effettive di config/settings.yaml) e la guida le inserisce negli elementi con `data-soglia="chiave.percorso"`.
Nella pagina principale ogni etichetta tecnica (nome filtro, pilastro, setup, R:R, ATR, RVOL…) ha un piccolo link "?"
alla voce della guida.
