# Screener swing

Screener personale **serale su dati giornalieri** per operatività swing (qualche giorno). Adatta al timeframe
giornaliero i filtri di selezione e le regole di rischio del corso *"Da zero a Day Trader Professional"*.
Le regole di ingresso su giornaliero sono un adattamento, **non** sono nel corso.

- `scan.py` scarica i dati (yfinance), calcola indicatori, 8 filtri e setup, scrive `docs/data/<regione>.json`.
- `docs/` è un sito statico (HTML/CSS/JS, nessuna libreria esterna) che legge i JSON.
- GitHub Actions esegue lo scan lun–ven (Asia 08:30 UTC, Europa 17:15 UTC, USA 21:30 UTC) e committa i dati.

> Strumento di studio personale, non è una raccomandazione di investimento.

## Come le regole corrispondono al corso

| Filtro (checklist nella pagina) | Corso | Adattamento giornaliero |
|---|---|---|
| 1 Prezzo 15–400 USD | p.16 | prezzo di chiusura convertito in USD |
| 2 Gap/movimento | p.16 | giorno catalizzatore: \|gap\| o \|var\| ≥ 3,5% negli ultimi 5 giorni |
| 3 Float 60–400 M | p.16 | `floatShares` (fallback `sharesOutstanding`, con nota) |
| 4 Notizia | p.16 | earnings nei 10 giorni prima del catalizzatore; altrimenti "verifica su Investing" se RVOL ≥ 2 |
| 5 Pattern | p.17 | chiusura del catalizzatore nel terzo di range giusto + nessun ritracciamento > 50% del corpo |
| 6 Volume | p.17 | RVOL del catalizzatore ≥ 2 (media delle 20 sessioni **precedenti**) |
| 7 Spazio | p.17 | distanza dalla resistenza/supporto più vicino (max/min 52 sett., SMA100, SMA200) ≥ 2×ATR |
| 8 Giorni caldi | p.17 | ≥ 3 sedute su 20 con \|var\| ≥ 3% |

Score = filtri soddisfatti (0–8). Grado: 8 = A+, 7 = A, 6 = A-, 5 = B (default pagina: score ≥ 6).
Un filtro con dato mancante vale `n/d`: non conta come soddisfatto ma è mostrato come tale.
Extra mostrati (non nello score): ATR ≥ 0,48 USD, titolo "cult" (volume medio ≥ 10 M), avviso su healthcare/energy (p.17).

**Setup** (long; short simmetrico, da abilitare nella pagina): *Retest 13EMA* (ordine LIMIT sulla EMA13, p.71-104) e
*Rottura massimo* (STOP-LIMIT sopra il massimo di oggi, p.61). Target a 1,5R e 2R (p.114-119). L'ordine vale per la sola
sessione successiva. Specifica completa: [`SPEC.md`](SPEC.md).

## Attivare GitHub Pages

1. Pubblica il repository su GitHub.
2. **Settings → Pages → Build and deployment → Source: Deploy from a branch → Branch `main`, cartella `/docs`** → Save.
3. Il sito sarà su `https://<utente>.github.io/<repo>/`. Non serve alcun workflow di deploy.
4. In **Settings → Actions → General → Workflow permissions** scegli *Read and write permissions* (i workflow committano i dati).

La prima scansione parte da sola all'orario di cron, oppure subito con **Actions → scan → Run workflow** (scegli la regione o `all`).

## Uso manuale

```bash
pip install -r requirements.txt
python scan.py --region us            # asia | europe | us | all
python scan.py --offline-demo         # dati sintetici -> docs/data/demo.json, nessuna rete
python update_universe.py             # rigenera config/universe/*.csv da Wikipedia
pytest                                # test (dati sintetici, nessuna rete)
cd docs && python -m http.server      # poi apri http://localhost:8000/?demo=1
```

`?demo=1` nell'URL fa caricare `data/demo.json` (dati inventati) invece dei JSON reali.

## Impostazioni

- **Soglie dello scanner**: `config/settings.yaml` (prezzo, float, soglia catalizzatore, RVOL, multipli di ATR, stop, target,
  score minimo nel JSON…). Nessuna modifica al codice; `python scan.py --config altro.yaml` usa un file alternativo.
- **Capitale, rischio per trade, commissione, short, score minimo**: pannello *Impostazioni* della pagina (salvate nel browser).
  Azioni = floor(min(rischio € / rischio per azione €, capitale € / ingresso €)); commissione applicata a ingresso e uscita.

## Liste titoli

`config/universe/{us,europe,asia}.csv` (`ticker,name,index,currency`). I CSV nel repository sono un **fallback scritto a mano e
possono essere incompleti o datati**: vanno rigenerati dal workflow settimanale `universe.yml` (domenica) o lanciando
`update_universe.py`. Se un indice non è raggiungibile restano le righe già presenti. Ticker delistati o errati vengono
saltati e contati in `meta.skipped`.
