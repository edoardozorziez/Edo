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

---

# v3 – Simulatore: dare credito alla strategia (dic 2026)

Due strumenti complementari, stesso motore di esecuzione (`screener/simulator.py`, funzioni pure, testate):
1. **Backtest storico** – applica OGGI le stesse regole (stessi `filters.py`, `setups.py`, `profile.py`, nessuna copia
   della logica) a ogni seduta degli ultimi anni, giorno per giorno, usando solo i dati disponibili fino a quel giorno.
2. **Prova in tempo reale (paper trading)** – ogni segnale pubblicato dallo scan viene registrato in un diario e,
   seduta dopo seduta, il motore registra cosa sarebbe successo. Nessun dato futuro può influenzarlo: è la prova più onesta.

## Motore di esecuzione su barre giornaliere (long; short simmetrico)
Il segnale nasce alla chiusura del giorno S; l'ordine vale solo per la seduta S+1 (come nella pagina).
- **LIMIT** (retest 13EMA): eseguito se Low(S+1) ≤ ingresso; prezzo = min(ingresso, Open(S+1)).
- **STOP-LIMIT** (rottura massimo): attivato se High(S+1) ≥ trigger; se Open(S+1) > limite → NON eseguito
  ("gap oltre il limite"); altrimenti prezzo = max(trigger, Open(S+1)) se ≤ limite.
- Non eseguito → esito "non eseguito" (conta nel tasso di esecuzione, non nei risultati).
- Dopo l'ingresso, ogni seduta (incluso il giorno di ingresso):
  - se Open oltre lo stop → uscita all'Open (gap);
  - se nella stessa barra sono toccati sia lo stop sia un target → si assume PRIMA LO STOP (ipotesi prudente);
  - T1 toccato → esce metà posizione a T1, stop della metà restante spostato al prezzo di ingresso (pareggio);
  - T2 toccato → esce il resto a T2;
  - dopo `max_sedute` (default 10, config `simulator.max_sedute`) → uscita alla chiusura ("tempo scaduto").
  Nel giorno di ingresso con LIMIT, T1/T2 contano solo se l'Open non li aveva già superati (prudente).
- Risultato in **R** (multipli del rischio iniziale, indipendente dal capitale) per la posizione intera:
  R = 0,5·R_metà1 + 0,5·R_metà2. Più: sedute di detenzione, motivo uscita, MFE/MAE in R.
- Simulazione in € (solo nella pagina, con money.js): importo per trade + commissioni per regione dalle impostazioni
  (3 ordini se T1 è toccato: ingresso, metà a T1, resto).

## Backtest storico (`backtest.py --region … --anni 3`)
- Dati: 5 anni di OHLCV (servono 200+ barre di riscaldamento), stesse liste titoli attuali.
- Per efficienza: indicatori calcolati una volta sulla serie intera (sono causali); per ogni giorno con un
  catalizzatore negli ultimi 5 si chiamano filtri/setup/profilo su `ind.iloc[:t+1]`. Verifica con un test che il
  risultato del giorno t sia identico a quello ottenuto troncando i dati grezzi a t (nessuna informazione futura).
- Float: solo il valore attuale (limite dichiarato). Notizia: date earnings storiche da yfinance se disponibili
  (cache su disco in `.cache/`, non committata), altrimenti n/d.
- Cambi: serie storiche dei cambi per il prezzo in USD del giorno.
- Si simulano tutti i segnali con conformità ≥ 5/8 (come lo scan), senza limiti di capitale né di numero di posizioni,
  così ogni segnale è valutato in modo indipendente.
- Output `docs/data/backtest/<region>.json`: parametri, periodo, conteggi, lista trade compatta (data, ticker, setup,
  direzione, classe, stati pilastri, conformità, R, esito, sedute, ingresso/stop/T1/T2/prezzi uscita) e statistiche.
- Workflow `.github/workflows/backtest.yml` solo manuale (workflow_dispatch: regione, anni) + mensile il 1° del mese.

## Statistiche (calcolate in Python e ricalcolabili nella pagina coi filtri)
numero segnali, tasso di esecuzione, % vincenti (R>0), R medio (aspettativa), R mediano, profit factor,
massimo drawdown in R (sequenza cronologica), serie peggiore di perdite, sedute medie, distribuzione esiti
(stop, pareggio dopo T1, T2, tempo scaduto). Ripartizioni per: setup, direzione, **classe** (setup_completo /
con_riserve / solo_osservazione), stato di ciascun pilastro, conformità al corso, regione, anno.
Intervallo di confidenza 95% dell'R medio (bootstrap, 2000 ricampionamenti, seme fisso) e un avviso
"campione troppo piccolo per conclusioni" sotto 30 trade. Messaggio chiave da evidenziare: la classe è predittiva?
(R medio per classe affiancato).

## Diario della prova in tempo reale
- `docs/data/journal.json`: ogni scan aggiunge i suoi segnali (id = regione+data+ticker+setup, niente doppioni)
  con stato "in attesa"; a ogni scan della stessa regione i segnali aperti vengono aggiornati con le nuove barre
  tramite lo stesso motore. Stati: in_attesa, non_eseguito, aperto, chiuso. Data di inizio diario visibile.
- Lo step va nel workflow `scan.yml` dopo lo scan (stessa regione); i dati servono già scaricati dallo scan
  (riusare, non riscaricare tutto: per i ticker del diario scaricare solo il necessario).

## Pagina `docs/simulatore.html` (link "Simulatore" nell'header di tutte le pagine)
Due schede: **Backtest storico** e **Prova in tempo reale**. Per ciascuna:
- riquadro "In sintesi" in parole semplici: "Su N trade eseguiti, il X% è andato in guadagno; in media ogni trade
  ha reso Y R (cioè Y volte il rischio). Con 1.000 € per trade e le tue commissioni: Z € in media."
- curva dei risultati cumulati in R nel tempo (SVG inline, accessibile, niente librerie), con drawdown;
- tabella "La classificazione funziona?" con R medio, % vincenti e numero trade per classe e per stato di ogni pilastro;
- filtri: regione, setup, direzione, classe, periodo; le statistiche si ricalcolano;
- simulazione €: importo per trade (default importo_tipico) e commissioni dalle impostazioni condivise;
- elenco trade (ultimi 200 o filtrati) con esito e link alla scheda TradingView.
- box "Come leggere questi numeri e i limiti del backtest": liste titoli attuali (bias di sopravvivenza),
  float attuale, ipotesi prudente stop-prima-del-target, barre giornaliere, nessuna slippage oltre a quanto
  modellato, risultati passati non garantiscono quelli futuri.
Guida: nuova sezione "Il simulatore" (metodo, ipotesi, come leggere i numeri) + voci di glossario (R, aspettativa,
profit factor, drawdown, bias di sopravvivenza, intervallo di confidenza).

## Formato dei file del simulatore (implementazione)

### docs/data/backtest/<region>.json  (compatto, JSON senza spazi)
```
{ "format":1, "region", "generated_utc", "params":{anni,max_sedute,min_score,max_ticker}, "period":{from,to},
  "counts":{universe,usable,candidate_tickers,with_float,with_earnings,errors,signals},
  "stats":{"totale":{…},"ripartizioni":{setup,direzione,classe,conformita,regione,anno,pilastro_*}},
  "fields":[nomi delle colonne], "tickers":[[ticker,simbolo_tradingview,valuta]], "trades":[[…], …] }
```
Colonne di `trades` (ordine in `fields`): data del segnale; indice in `tickers`; setup (0 retest, 1 rottura);
direzione (0 long, 1 short); classe (0 completo, 1 con riserve, 2 osservazione); pilastri (4 lettere f/d/x/n per
catalizzatore, struttura, rischio/rendimento, titolo: forte/discreto/debole/nd); filtri soddisfatti su 8; stato
(0 in attesa, 1 non eseguito, 2 aperto, 3 chiuso); R; esito (chiuso: 0 stop, 1 pareggio, 2 T2, 3 tempo; non
eseguito: 0 prezzo non raggiunto, 1 gap oltre il limite); sedute; ingresso; stop; T1; T2; prezzo eseguito;
uscita delle due metà (diverse solo se T1 raggiunto); EUR per 1 unità di valuta alla data del segnale; MFE e MAE
in R; giorni di calendario fra segnale e uscita.

### docs/data/journal.json
`{ "version":1, "start", "max_sedute", "updated":{regione: istante}, "trades":[ {id:"regione|data|ticker|setup",
region, date, ticker, name, tradingview, currency, fx_eur, setup, direction, order_type, entry, limit, stop, t1, t2,
price, classe, pilastri{}, conformita, status, reason, note, r, sessions, fill, x1, x2, t1_hit, mfe, mae,
fill_date, exit_date} ] }`

### Scelte di dettaglio del motore
- R è sempre in multipli del rischio pianificato |ingresso − stop|, anche con esecuzione migliore o peggiore.
- Pareggio = prezzo realmente eseguito, attivo dalla seduta successiva a T1. Target superati in gap: pagati al target.
- LIMIT: se l'apertura del giorno d'ingresso aveva già superato T1, quel giorno non conta nessun target.
- STOP-LIMIT: l'apertura oltre lo stop prima dell'attivazione non conta; il minimo oltre lo stop sì.
- Euro (pagina): azioni = floor(importo / ingresso€); a T1 ne esce la metà per difetto.
- Diario: ignorati i segnali e le barre di una seduta ancora in corso; dopo un frazionamento i livelli sono riscalati.
- Intervallo di confidenza nella pagina: bootstrap fino a 1000 trade, oltre approssimazione normale (stesso risultato, molto più veloce sul telefono).
- Lo scan aggiunge a ogni risultato `bar_date` (seduta del titolo a cui si riferisce il segnale).

---

# v4 – Watchlist e archivio LEAN, orari reali degli eventi, notizie importate (dic 2026)

## A. Chi è arrivato prima: stop o target? (risoluzione intraday)
Problema: con barre giornaliere, se nella stessa seduta sono toccati sia lo stop sia un target (o ingresso e stop),
non si sa l'ordine. Oggi si assume "prima lo stop". Soluzione: usare barre intraday di Yahoo quando disponibili.
- Disponibilità Yahoo: 5 minuti per gli ultimi 60 giorni, 1 ora per gli ultimi 730 giorni.
- `screener/intraday.py` (funzioni pure + fetch separato): data una seduta ambigua, riproduce le barre intraday in
  ordine cronologico con le stesse regole del motore; restituisce gli eventi con data e ORA (fuso dell'exchange e
  anche ora italiana). Se anche una barra intraday è ambigua (stop e target nella stessa barra) → resta l'ipotesi
  prudente, ma ristretta a quella barra.
- Il motore registra per ogni operazione `risoluzione`: "giornaliera" (nessuna ambiguità), "intraday_5m",
  "intraday_1h", "prudente" (dati intraday non disponibili o barra ambigua), e per ogni evento (ingresso, T1, T2,
  stop, uscita) `data` e, quando nota, `ora`.
- Diario (prova in tempo reale): a ogni scan, per le sedute ambigue dei trade aperti si scaricano i 5 minuti di quel
  ticker e giorno. Sempre (non solo se ambigua) si salva l'ora dell'esecuzione e delle uscite quando i 5 minuti sono
  disponibili, così il diario mostra data e ora di ogni evento.
- Backtest: le sedute ambigue degli ultimi 730 giorni si risolvono con le barre a 1 ora (cache in .cache/), quelle più
  vecchie restano prudenti. Nuove statistiche: numero e % di trade con sedute ambigue, quante risolte, e una
  **forbice**: R medio con ipotesi prudente vs ipotesi ottimista sulle sole ambigue non risolte (limite inferiore e
  superiore del risultato vero). Mostrare tutto nella pagina simulatore e spiegarlo nella guida.

## B. Archivio delle scansioni (pubblico, automatico)
- Lo scan copia il proprio output in `docs/data/archive/<YYYY-MM-DD>/<region>.json` (data della seduta) e aggiorna
  `docs/data/archive/index.json`. Conservazione: tutto (i file sono piccoli; se l'archivio supera 200 MB avvisare
  nel log).
- `docs/data/recent_prices/<region>.json`: ultime 30 barre giornaliere OHLC (arrotondate a 4 cifre significative)
  di tutti i ticker apparsi in una scansione negli ultimi 90 giorni + date. Serve alla pagina watchlist per il
  monitoraggio delle operazioni reali.
- Pagina principale: selettore "Archivio" per rivedere le schede di una data passata.

## C. Watchlist e archivio operazioni (dati PRIVATI)
Il sito è pubblico: le note dell'utente stanno nel repository PRIVATO `edoardozorziez/Edo---Diario-Trade`.
- Accesso: la pagina usa la GitHub REST API (Contents API, `https://api.github.com/repos/{owner}/{repo}/contents/…`)
  con un **fine-grained personal access token** limitato a quel solo repository, permesso "Contents: Read and write".
  Il token si inserisce una volta per dispositivo nelle impostazioni (campo password), salvato solo in localStorage,
  mai inviato altrove; pulsante "Disconnetti" lo cancella. Owner e repo precompilati ma modificabili.
- File nel repo privato (JSON leggibili, indentati): `watchlist.json` (elementi), `miglioramenti.json` (kaizen),
  `notizie.json` (notizie importate), `config.json` (preferenze). Scrittura: GET per lo `sha` → PUT; su 409/422
  rileggere, fondere per id (vince `updated_at` più recente per elemento) e riprovare. Cache locale + coda delle
  modifiche non ancora salvate (funziona offline, sincronizza dopo), indicatore "salvato / da sincronizzare / errore".
- Modulo JS puro e testato (`docs/store.js`): merge, serializzazione, coda; il client GitHub separato e mockabile.

### Elemento della watchlist (scheda operazione, ciclo PDCA)
```
{ id, created_at, updated_at, ticker, name, region, tradingview, currency,
  stato: "osservazione"|"pianificata"|"in_corso"|"chiusa"|"analizzata"|"scartata",
  origine: { scan_date, region, snapshot: <copia integrale della scheda di scansione al momento dell'aggiunta> },
  plan:  { perche, checklist: {notizia_verificata, grafico_visto, importo_deciso, ordini_preparati}, setup,
           ingresso, stop, t1, t2, importo_eur, note },
  do:    { data_ingresso, ora_ingresso, prezzo_ingresso, azioni, commissioni_eur, ordini_usati, note },
  check: { data_uscita, prezzi_uscita: [ {data, ora, prezzo, azioni, motivo} ], risultato_eur, risultato_r,
           regole_rispettate: { ingresso_al_livello, stop_rispettato, uscita_a_t1, nessuna_modifica_emotiva }, note },
  act:   { errori: [ "selezione"|"tempi"|"esecuzione"|"gestione"|"emotivita"|"dati_strumento" ],
           cinque_perche: [5 stringhe], lezione, miglioramento_id },
  scarto: { motivo, data } , log: [ {ts, testo} ] }
```
- Dalla scheda di scansione: pulsante "Aggiungi alla watchlist" (copia snapshot e livelli nel plan).
- Pagina `docs/watchlist.html`: elenco per stato (schede comprimibili), filtro e ricerca; editor della scheda con le 4
  sezioni Pianifica / Esegui / Verifica / Agisci, campi guidati (menu, caselle) e testi liberi; R e € calcolati dai
  dati inseriti (money.js, commissioni dalle impostazioni o reali); diario cronologico della scheda.
- **Monitoraggio** (per stato pianificata/in_corso): usando `recent_prices` confronta i livelli con massimi/minimi
  delle sedute dopo la data del piano/ingresso e produce **"Azioni da fare"** in cima alla pagina, es.
  "ENTG: il minimo del 23/12 ha toccato l'ingresso: ordine probabilmente eseguito, inserisci stop e target",
  "T1 toccato il 24/12: sposta lo stop a pareggio sulla metà restante", "stop e T1 nella stessa seduta: controlla
  sul broker cosa è successo", "ordine scaduto senza esecuzione". Sono promemoria; i dati veri sono quelli del broker.
- **Registro miglioramenti** (`miglioramenti.json`): {id, data, origine (id schede), problema, causa (5 perché),
  proposta, verifica (come testarla: backtest/diario), stato: proposta|in_prova|adottata|scartata, esito}.
- **Cruscotto LEAN**: % piani rispettati, R medio e € reali, distribuzione esiti, **Pareto degli errori**
  (barre ordinate + cumulata), tempo medio fra segnale e analisi, numero schede in attesa di analisi
  (chiuse ma non analizzate: evidenziarle, l'analisi è obbligatoria per chiudere il ciclo).
- Esportazione/backup: scarica tutto in un file JSON e reimporta.

## D. Notizie esportate da Investing (opzionale)
Attivabile da impostazioni ("Uso notizie esportate da Investing Pro", default spento; spento = nessuna traccia
nell'interfaccia). Import di un file CSV (o XLSX→ chiedere CSV) con **mappatura colonne** scelta dall'utente
(data, titolo, ticker o nome società, fonte, link, testo), mappatura ricordata in `config.json`. Parser CSV robusto
(virgolette, `;` o `,`, date italiane e ISO). Le notizie vanno in `notizie.json` (deduplica per data+titolo).
Abbinamento a schede di scansione e watchlist per ticker (o nome normalizzato) e data vicina al catalizzatore
(±3 giorni): nella scheda compare "Notizie importate (n)" con elenco e, nel filtro "notizia", la dicitura
"verificata con notizia importata". Nessun dato di Investing viene pubblicato nel sito pubblico.

## E. Guida
Nuove sezioni: "Watchlist e metodo LEAN (PDCA, 5 perché, Pareto, kaizen)", "Come collegare il diario privato
(creare il token passo passo)", "Stop o target: come si capisce chi è arrivato prima", "Importare notizie da Investing".

---

# v5 – Esito automatico delle schede della watchlist (dic 2026)

Richiesta dell'utente: le schede passate alla watchlist devono essere seguite e analizzate in automatico alla chiusura
(guadagno o stop) per accumulare dati, senza compilazione manuale; l'utente interviene solo per confermare/correggere
con i dati reali del broker e per l'analisi LEAN. Deve anche poter verificare facilmente che i dati vengono salvati.

## Architettura
- Il codice resta nel repo PUBBLICO (nessun dato privato): `watchlist_auto.py` + `screener/watchlist_auto.py`
  (funzioni pure, testate) che riusano `screener/intraday.py`/`replay` (stesso motore del diario).
- Nel repo PRIVATO `edoardozorziez/Edo---Diario-Trade` un workflow `.github/workflows/aggiorna.yml`:
  cron lun–ven 09:45, 17:45, 22:45 UTC (dopo le tre scansioni) + workflow_dispatch; checkout del repo privato e del
  repo pubblico `edoardozorziez/Edo` (pubblico: nessun token) in `screener-src/`; Python 3.12; pip install
  requirements; `python screener-src/watchlist_auto.py --diario .`; commit SOLO di `automatico.json` con retry
  `git pull --rebase` (permissions: contents: write; concurrency group). Mai modificare `watchlist.json` dal workflow
  (lo scrive solo il browser: così non ci sono conflitti).
- `automatico.json` = { version, updated_utc, items: { <id scheda>: <esito> } }.

## Esito automatico per scheda
Livelli: dal `plan` della scheda (ingresso, limite, stop, t1, t2, tipo ordine, direzione, data di validità =
`plan.valido_dal` o `origine.scan_date`); importo = `plan.importo_eur` o `config.json → importo_tipico`;
commissioni = `config.json → commissioni[region]` (vedi sotto); se mancano → esito in R e € lordi con avviso.
- Se la scheda ha `do.prezzo_ingresso` e `do.data_ingresso` (operazione reale) → il monitoraggio parte da lì
  (ingresso reale), con stop/T1/T2 del piano: `modo: "reale"`; altrimenti `modo: "teorico"` (ordine del piano valido una
  seduta, come il diario).
- Stesso motore del diario: risoluzione intraday (5 minuti ≤60 giorni, 1 ora ≤730), eventi con data e ora italiana,
  stati in_attesa / non_eseguito / aperto / chiuso / dati_mancanti, R, € netti, MFE/MAE, sedute.
- Schede in stato "scartata" o senza livelli → ignorate (motivo nell'esito). Esiti chiusi non si ricalcolano (solo per
  aggiungere orari), come il diario.
- **Diagnosi automatica** (lista di {codice, testo}), regole semplici e spiegate:
  `non_raggiunto` (il prezzo non è arrivato all'ingresso: distanza minima in % e in ATR), `gap_oltre_limite`,
  `stop_prima_seduta` (stop nella seduta d'ingresso o la successiva: possibile falsa rottura),
  `favorevole_poi_stop` (MFE ≥ 1R prima dello stop), `t1_poi_pareggio`, `t2_raggiunto`, `tempo_scaduto` (con R finale),
  `ingresso_in_gap` (eseguito all'apertura a prezzo migliore/peggiore), `reale_diverso` (in modo reale: ingresso reale
  diverso dal piano di oltre 0,25 ATR → slittamento in R). Ogni diagnosi è un **esito del metodo**, distinto dagli
  **errori personali** che l'utente indica nella sezione Agisci.

## Pagina watchlist
- Ogni scheda mostra in Esegui/Verifica un riquadro **"Esito automatico"** (modo teorico/reale, stato, eventi con data
  e ora, R, €, diagnosi, data dell'ultimo aggiornamento). Pulsante **"Usa questi dati"**: copia nei campi vuoti
  (mai sovrascrivere quelli compilati dall'utente) con la nota "da automatico".
- Stato della scheda: quando l'esito automatico è chiuso, la scheda passa da sola a "chiusa" (se era osservazione/
  pianificata/in_corso) ed entra nella lista **"Da analizzare"** in cima; la sezione Agisci resta all'utente.
  Le schede "osservazione" chiuse in teorico restano utili: "cosa sarebbe successo".
- Cruscotto: nuove viste "Esiti automatici" (vincenti, R medio teorico e reale, € netti) e **Pareto delle diagnosi**,
  accanto al Pareto degli errori personali.
- **Verifica del salvataggio**: l'indicatore mostra "Ultimo salvataggio: <data ora> — vedi su GitHub" con link alla
  cronologia del file (`https://github.com/<owner>/<repo>/commits/main/watchlist.json`) e "Ultimo aggiornamento
  automatico: <data ora>" da `automatico.json` con link alle esecuzioni del workflow
  (`https://github.com/<owner>/<repo>/actions`).
- Le impostazioni condivise (importo_tipico, commissioni per regione, soglia_costi) vengono salvate anche in
  `config.json` del repo privato (così il workflow le usa e PC/telefono le condividono); localStorage resta cache.

## Guida
Aggiornare la sezione watchlist: differenza fra **diario automatico** (tutti i segnali di tutte le scansioni, pubblico,
teorico) e **watchlist** (le schede scelte, privato: esito automatico teorico/reale + analisi personale); cosa fa il
workflow del repo privato e come verificarlo (Actions, cronologia dei file).
