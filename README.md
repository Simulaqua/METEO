# Stazioni idro-meteo - Nord Italia

Scarico, archiviazione e visualizzazione dei dati di molte reti idro-meteo del Nord Italia (meteo, idrometri,
qualita' dell'aria, maree, laghi, invasi, radar). Una mappa web mostra le stazioni; cliccandone una si vede la serie
degli ultimi 7 giorni, e lo "Storico" riassume anni di pioggia e temperatura. Tutto gira su un Raspberry Pi, il
sito e' su GitHub Pages.

Per capire come e' fatto il sistema e perche': `docs/STORIA.md`.

## Cartelle
```
meteo/               il pacchetto Python: ogni programma si lancia con python3 -m meteo.<parte>.<nome>
  fonti/             un downloader per fonte: veneto, trentino, altoadige, fvg, lombardia, emilia_romagna, liguria,
                     pc (Protezione Civile + Piemonte), aria, mare, laghi, invasi, radar (radar DPC),
                     meteonetwork (stazioni amatoriali), aeroporti (bollettini METAR)
  archivio/          history.py: aggregati giornalieri di ogni grandezza di tutto l'archivio (Storico e
                     Climatologia); per il Veneto anche i giornalieri ARPAV dal 2010, per l'Emilia-Romagna quelli
                     ARPAE dal 2006
                     arpav_storico.py: giornalieri ARPAV del Veneto dal 2010 (il 26 e il 28 del mese)
                     er_storico.py: giornalieri ARPAE (Emilia-Romagna e mare) dal 2006 (il 5 del mese)
                     recover.py: riempie i buchi (dopo un blackout) scaricando lo storico dalle fonti; con --da
                     recupera anni interi (Alto Adige dal 2022, Lombardia da aprile 2026)
                     check_updates.py: segnala stazioni nuove e variabili non mappate
                     copia_fuori_casa.py: l'archivio in pacchi mensili, preparati sul Pi e portati su iCloud dal Mac
  sito/              export_web.py: dall'archivio ai file del sito (ultimi 7 o 30 giorni, geojson, unita',
                     fotogrammi per il cursore)
                     status.py: stato del sito (site/STATUS/status.json), banner "dati fermi" e avvisi
                     delta_names.py: aiuto di publish.sh per il push incrementale
  comune.py          attrezzi in comune (scarico, percorsi, archivio)
  quality.py         scarta in lettura i valori impossibili e le sentinelle (-999...); lo usano tutti i lettori
  derive.py          grandezze derivate e indici, calcolati al volo (mai archiviati)
config/<REG>/        file fissi delle regioni: zeri idrometrici (VEN, LOM, PC_PO), coordinate delle stazioni OSMER
                     (FVG); se un programma ne scrive uno nella cartella dei dati, vale quello
gestione/            publish.sh: export + pubblicazione su GitHub (vedi sotto)
                     publish_history.sh: pubblica lo Storico sul branch history (una volta al giorno)
                     backup_usb.sh: backup notturno su chiavetta USB (30 versioni, file uguali come hard link)
                     check_size.sh: spazio occupato sul Pi
                     deploy.sh: dal Mac al Pi, copia il codice (esclusioni in deploy_exclude.txt) e aggiorna il
                     crontab; crontab_regioni.txt: le righe di cron del Pi, fra i marcatori METEO
                     watchdog_mac.sh: il guardiano lato Mac
gestione/avvisi/     avvisi GitHub Actions (mail): dati fermi, backup, Storico, spazio
web/                 la pagina: index.html (struttura), stile.css, comune.js e un .js per argomento (mappa, ricerca,
                     stazione, grafici, storico, stato, aria, clima), radar.js
tests/               solo Mac: giri registrati delle fonti (~45 MB) e prove di ogni programma
docs/                documentazione, solo Mac: STORIA.md (come funziona e perche'), legenda_variabili.txt,
                     Zero_idrometri_ARPAV_2011-2025.pdf (fonte degli zeri idrometrici)
```
I dati non stanno nel progetto ma nella cartella accanto, `METEO-dati/` (o in quella di `METEO_DATI`): le cartelle
delle regioni (`VEN/`, `FVG/`, `PC_PO/`, ...) con `data-parsed/` e `data-downloaded/`, `site/` (l'export),
`history_out/` e `history_cache/` (Storico), `radar_out/`, `logs/` e `.tracking/`. I `logs/` sono nella cartella
della regione solo per sei downloader (VEN, FVG, TN, BZ, LOM, ER); gli altri scrivono in `logs/` della cartella
dei dati.

## Come funziona
- **Archivio**: i downloader di `meteo/fonti/` scaricano, estraggono le misure e le accodano in file JSON
  giornalieri per variabile (`data-parsed/<VAR>/<VAR>-AAAAMMGG.json`, con dedup), poi cancellano i grezzi.
  L'archivio e' sempre in ora solare (UTC+1 fisso); i file piu' vecchi di 8 giorni vengono compressi (`.gz`) ma
  non cancellati.
- **Sito**: `export_web.py` legge l'archivio e scrive i file per la pagina in ora civile italiana. La pagina legge i
  dati da GitHub e disegna mappa (Leaflet) e grafici (uPlot).
- **Radar**: `meteo/fonti/radar.py` (ogni 5 minuti) scarica 23 prodotti del radar DPC, li riproietta sulla mappa e
  salva le ultime 6 ore in PNG sul branch `radar`.

## Pubblicazione (branch del repository Simulaqua/METEO)
`gestione/publish.sh` gira dal cron ogni 10 minuti sul Pi e separa i dati dalla pagina:
- `data`: i dati del sito (e lo stato), letti dalla pagina via raw.githubusercontent.com. Il push e' incrementale
  (repository locale persistente in `METEO-dati/site/.git`, solo i file cambiati), cosi' pesa poche centinaia di KB
  a giro.
- `gh-pages`: la pagina (GitHub Pages: `index.html`, `stile.css` e i `.js` di `web/`) e gli avvisi, pushata solo
  quando cambia. L'`index.html` pubblicato differisce da quello del repo solo per `DATA_BASE` (l'indirizzo raw del
  branch `data`) e per il `?v=` (le prime 8 cifre dello sha1 del file) dopo il nome di ogni file.
- `history`: lo storico lungo, ricreato ogni giorno alle 07:20 da `gestione/publish_history.sh`.
- `radar`: i fotogrammi del radar, scritti da `meteo/fonti/radar.py`.

Il Pi pubblica via SSH con una deploy key (`~/.ssh/meteo_github`, non scade); l'indirizzo del repository (`REMOTE`) e'
in `publish.sh`.

## Requisiti ed esecuzione manuale
Dalla cartella del progetto; i dati vanno in `../METEO-dati/`.
```
python3 -m pip install -r requirements.txt                 # requests
python3 -m meteo.fonti.veneto                              # scarica + parsa una regione
python3 -m meteo.sito.export_web -r all --site-dir ../METEO-dati/site
python3 tests/web/anteprima.py 8770                        # apri http://localhost:8770
```

## Sul Raspberry
`gestione/deploy.sh [host]` (di solito `pitail`) copia il codice in `/home/manuel/METEO` e sostituisce solo il blocco
fra `# >>> METEO` e `# <<< METEO` del crontab: le altre righe del crontab restano come sono. I dati stanno in
`/home/manuel/METEO-dati` e non si toccano. Le raccolte e le pubblicazioni partono dal cron
(`gestione/crontab_regioni.txt`: `CODE` e `DATA` sono le due cartelle). Controllo veloce dello spazio:
`~/METEO/gestione/check_size.sh`.

## Prove (solo Mac)
```
/usr/bin/python3 -m unittest discover -s tests -t .
```
