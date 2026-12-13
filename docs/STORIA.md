# Come e' fatto il sistema

Per chi arriva nuovo. Il README dice cosa c'e' nella cartella; qui c'e' come funziona e perche'. Gli appunti di lavoro
piu' dettagliati (piani, revisioni) restano nella storia di git.

## Cosa fa

Scarica ogni pochi minuti le misure di molte reti idro-meteo del Nord Italia (meteo, idrometri, qualita' dell'aria,
maree, laghi, invasi, radar), le archivia e le pubblica su una mappa web. Gira su un Raspberry Pi (cron); il sito e'
su GitHub Pages. Il Mac serve per sviluppare, provare e installare sul Pi.

## Le parti

Il codice e' il pacchetto Python `meteo/`; ogni programma si lancia con `python3 -m meteo.<parte>.<nome>`.

- **Scarico** (`meteo/fonti/`): un programma per fonte (veneto, trentino, altoadige, fvg, lombardia,
  emilia_romagna, liguria, pc, aria, mare, laghi, invasi, radar, meteonetwork, aeroporti). Ognuno scarica, estrae le
  misure e le accoda all'archivio della regione. `meteo/comune.py` ha gli attrezzi che tutti usano (richieste con
  ritentativi, percorsi, scrittura dei file).
- **Letture**: `meteo/quality.py` scarta in lettura i valori impossibili e le sentinelle (-999...).
  `meteo/derive.py` calcola al volo le grandezze derivate (non si archiviano mai).
- **Dall'archivio al sito** (`meteo/sito/`): `export_web.py` scrive i file del sito (ultimi 7 e 30 giorni,
  geojson, fotogrammi del cursore e, per le stazioni dell'aria, `pm10_anno.json` con le medie del PM10 dal 1
  gennaio); `status.py` lo stato del sito (`STATUS/status.json`).
- **Archivio lungo e manutenzione** (`meteo/archivio/`): `history.py` gli aggregati giornalieri di ogni grandezza di
  tutto l'archivio (lo "Storico", da cui la pagina calcola anche la Climatologia); `arpav_storico.py` ed
  `er_storico.py` copiano i giornalieri di ARPAV e ARPAE; `recover.py` riempie i buchi dopo un blackout;
  `check_updates.py` segnala stazioni nuove e variabili non mappate; `copia_fuori_casa.py` porta l'archivio su
  iCloud, passando dal Mac.
- **Gestione** (`gestione/`): `publish.sh` (ogni 10 minuti) esporta e pubblica, con l'aiuto di
  `meteo/sito/delta_names.py` per il push incrementale; `publish_history.sh` pubblica lo Storico una volta al giorno
  (07:20); `backup_usb.sh` fa il backup notturno su chiavetta (04:40, 30 versioni); `check_size.sh` mostra lo spazio
  usato; `deploy.sh` installa dal Mac; `crontab_regioni.txt` ha le righe del cron.
- **Configurazione** (`config/<REG>/`): i file fissi delle regioni, come gli zeri idrometrici. Se un programma ne
  scrive uno nella cartella dei dati, vale quello.
- **Pagina** (`web/`): `index.html` e' solo la struttura (mappa Leaflet, grafici uPlot) e l'elenco dei file; lo
  stile e' in `stile.css`; il programma e' diviso per argomento: `comune.js` (stato, variabili, nomi, ore, lettura
  dei dati e l'avvio), `mappa.js`, `ricerca.js` (barra in alto), `stazione.js` (scheda della stazione),
  `grafici.js`, `storico.js`, `stato.js` (dati fermi e Fonti), `aria.js`, `clima.js` e `radar.js` (radar). Legge i
  dati da GitHub.
- **Guardiani** (`gestione/avvisi/`): avvisi GitHub Actions (mail: "Warning - meteo off", backup, Storico,
  spazio) che leggono `status.json`; `gestione/watchdog_mac.sh` fa lo stesso dal Mac con una notifica, lanciato
  da launchd.

I dati non stanno nel progetto ma nella cartella accanto, `METEO-dati/` (o quella indicata da `METEO_DATI`):
archivio delle regioni, esportazioni del sito, Storico, radar, log e stato.

## Come passano i dati

1. Il cron lancia i programmi di `meteo/fonti/`. Ognuno accoda le misure in
   `<REG>/data-parsed/<VAR>/<VAR>-AAAAMMGG.json` (con dedup) e cancella i grezzi. I file piu' vecchi di 8 giorni
   vengono compressi (`.gz`), mai cancellati.
2. `publish.sh` lancia `export_web.py` e `status.py`, poi pubblica sul repository `Simulaqua/METEO` (via SSH, con
   una deploy key che non scade) quattro rami:
   - `data`: i dati del sito, letti dalla pagina via raw.githubusercontent.com. Il push e' incrementale: un
     repository locale persistente in `METEO-dati/site/.git` manda solo i file cambiati (poche centinaia di KB a
     giro).
   - `gh-pages`: la pagina e gli avvisi, solo quando cambiano.
   - `history`: lo Storico, ricreato ogni giorno.
   - `radar`: i fotogrammi del radar e la pioggia nel punto delle stazioni (`punti/<REG>.json`), scritti da
     `meteo/fonti/radar.py` ogni 5 minuti.
3. La pagina scarica i dati dal ramo `data` e disegna mappa e grafici.

Esiste anche un ramo `sources` con una copia del codice, aggiornata a mano.

## Regole del Raspberry

- Il codice sta in `/home/manuel/METEO`, i dati in `/home/manuel/METEO-dati`; si raggiunge con `ssh pitail`
  (Tailscale, funziona anche fuori casa). Python 3.7, niente `zoneinfo` (l'ora legale si calcola a mano), OpenSSH
  7.9, git 2.20.
- Il codice si installa solo con `gestione/deploy.sh`, in un minuto in cui il cron non parte (i minuti liberi si
  leggono in `gestione/crontab_regioni.txt`). `deploy.sh` usa rsync con `gestione/deploy_exclude.txt`: le cartelle
  che il Pi non usa (`tests/`, `docs/`) non si copiano, e i dati stanno altrove. Un file tolto dal Mac non sparisce
  dal Pi.
- Il crontab si cambia solo fra i marcatori `# >>> METEO` e `# <<< METEO`: `deploy.sh` sostituisce quel blocco e
  lascia tutte le altre righe. Mai `crontab <file>`: cancellerebbe le righe che non sono nostre.
- Mai toccare `old/` (sul Pi `~/METEO/old`) ne' il vecchio sistema ARPAV (`/home/manuel/dati/arpav`, i suoi dati,
  le sue righe di cron fuori dal blocco): e' un progetto personale a parte, resta com'e'. Nessun programma di
  METEO lo legge, nemmeno lo Storico o il backup: le sue misure del Veneto dal 6 maggio 2022 al 4 luglio 2026 sono
  state copiate una volta, il 1 dicembre 2026, in `METEO-dati/VEN/data-parsed/`.
- Non riscrivere in loco uno script che il cron sta eseguendo (bash lo legge mentre gira): usare un file
  temporaneo e `mv`, o intervenire a minuti liberi.

## Le prove

Girano solo sul Mac e proteggono le modifiche; sono in `tests/` (circa 45 MB di giri registrati).

- **Giri registrati degli scarichi** (`tests/registratore.py`, `tests/test_scarico.py`): ogni downloader gira
  sulle risposte vere registrate, senza rete, e deve scrivere gli stessi file.
- **Impronte delle uscite** (`tests/rete.py`, `tests/test_rete.py`): export e Storico su un campione
  dell'archivio, con orologio fermo e rete vietata; si confrontano gli sha1 dei file prodotti
  (`tests/fixtures/rete/impronte.txt`).
- **Scenari bash**: `publish.sh`, `publish_history.sh`, `backup_usb.sh` e `deploy.sh` girano in cartelle temporanee
  contro repository nudi locali, con strumenti finti in `tests/shims/`. Gli effetti attesi sono in
  `tests/fixtures/rete/bash.json`. Se cambia di proposito cio' che `deploy.sh` copia, si rigenera con
  `/usr/bin/python3 tests/rete.py attesi bash` (due volte: deve uscire uguale).
- **Prove nel browser** (`tests/web`, Chrome headless): pagina, radar, Storico, schede, link. Istruzioni in
  `tests/web/README.md`.

Tutte le prove Python:

```
/usr/bin/python3 -m unittest discover -s tests -t .
```

Servono circa 5 minuti. `test_dati_radar` ha una prova ("push_failure_retry") che a volte fallisce insieme alle
altre e passa da sola.

## Decisioni principali

- **Ora solare ovunque nell'archivio.** L'archivio e' sempre in UTC+1 fisso, tutto l'anno: niente ore doppie o
  mancanti a ottobre e marzo. Solo `export_web.py` converte in ora civile italiana, e il confine di ottobre
  (02:00) si calcola sull'ora solare. Gli scarichi che copiano dati di altri usano l'ora civile della fonte.
- **Il filtro di qualita' agisce in lettura.** Gli archivi conservano quello che la fonte ha detto; `quality.py`
  scarta sentinelle e valori impossibili quando si legge (export, Storico, ogni nuovo aggregato). Un
  -999 della Lombardia una volta aveva falsato le piogge a 24 e 48 ore.
- **Storico.** Si conta per giorno solare. Un giorno e' completo con almeno 20 ore con dato; un giorno senza dati e'
  `null`, mai 0.
  Ogni notte si ricalcolano i giorni nuovi e gli ultimi 8 (`recover.py` puo' ricucire fino a 7 giorni indietro).
  Le viste sono Giorni, Mesi, Anni, Tabella; negli Anni un colore per anno.
- **La stazione si apre in una finestra intera sotto la barra a schede.** Un pannello laterale e' stato provato
  (6 novembre 2026) e tolto lo stesso giorno su richiesta dell'utente: si vedeva troppo poco.
- **Il vento.** L'etichetta (NNE...) dice da dove viene il vento; la freccia accanto mostra dove va.
- **Nessuna chiave ne' token per nessuna fonte.** Solo fonti aperte e anonime. Se una fonte limita le richieste
  (la Lombardia risponde 429), lo scarico ritenta con pause e, se non basta, esce senza scrivere.
- **La pagina e' fatta di file semplici, senza build.** Sono script normali caricati in ordine (`radar.js`, poi
  `comune.js`, poi gli altri), per due ragioni: il Pi pubblica i file cosi' come sono, e le prove nel browser usano
  per nome le funzioni e le variabili della pagina (con i moduli non le vedrebbero). Ogni file collega i propri
  ascoltatori in una funzione sua e la pagina parte con `avvio`, in fondo a `comune.js`. Poiche' GitHub Pages tiene
  i file in cache 10 minuti, `publish.sh` scrive in `index.html` un `?v=` (le prime 8 cifre dello sha1 del file)
  dopo ogni nome: una pagina nuova chiede sempre file nuovi, e quelli non cambiati restano in cache.
- **Il radar nella scheda.** I fotogrammi pubblicati hanno solo le classi di colore; i valori veri li legge
  `meteo/fonti/radar.py` nel punto di ogni stazione con la pioggia, prima della classificazione (`punti/<REG>.json`, mm in
  ogni 5 minuti delle ultime 6 ore). La pagina li somma negli stessi intervalli delle barre del pluviometro.
  Le barre partono spente perche' distraevano: si accendono da "Altro" (voce "Radar") e la scelta resta sul
  dispositivo; spente, la pagina non scarica nemmeno i punti.
- **PM10, giorni oltre il limite.** Si contano dal nostro archivio (da luglio 2026) con la regola di ogni fonte:
  l'Emilia-Romagna segna alle 00:00 la media del giorno prima, la Lombardia quella del giorno, il Veneto aggiorna
  la media del giorno piu' volte (vale l'ultima), Trentino e Alto Adige danno le orarie (media con almeno 18).
- **Normale del periodo rimandata** (18 novembre 2026). Lo Storico e' troppo corto per una normale; E-OBS ha una
  licenza solo per ricerca e didattica non commerciali, ERA5-Land vuole un account Copernicus.
- **Colori della mappa confrontabili.** Ogni variabile si colora col suo riferimento, anche con "Tutte le regioni":
  ultimo valore per temperatura, umidita', vento, neve e radiazione (unita' uniformate: vento FVG da km/h,
  radiazione FVG da kJ/m² orari); pioggia e raffica massima da mezzanotte civile; polveri, ozono e NO2 di ieri
  (il giorno che hanno pubblicato tutte le fonti), con le classi europee; il livello idrometrico come variazione in
  3 ore, perche' ogni asta ha il suo zero. L'export li scrive in `rif` di `stations.geojson`, con `lag`: i minuti
  di ritardo di ogni variabile sull'ultima misura della stazione.
- **Nessuna misura nascosta in mappa.** Con "Tutte le regioni" si colora ogni variabile le cui stazioni hanno la
  stessa unita' (o una che si converte), non un elenco fisso: portata, temperatura dell'acqua, indice dell'aria e
  le altre prima restavano grigie. Portata, afflusso e deflusso in classi da 1 a 1000 m³/s; marea in cm con le
  soglie di Venezia (80, 110, 140); laghi e falda, che hanno uno zero per stazione, come variazione in 24 ore e in
  ritardo solo dopo un giorno. Restano senza colore direzioni e tipo di precipitazione, la pressione della stazione
  con tutte le regioni (dipende dalla quota) e le misure su intervalli diversi (soleggiamento: secondi in 10
  minuti in Alto Adige, minuti in mezz'ora in Liguria). Le unita' hanno una grafia sola in tutta la pagina: m³/s, non mc/s o m3/s. La marea fuori da
  -1.5…2.5 m si scarta: la foce del Tagliamento dava valori fino a 11 m in dieci minuti. In mappa la marea si
  confronta sullo zero di Punta della Salute, quello di Venezia: l'Emilia-Romagna misura dallo zero IGM 1942,
  23,56 cm piu' in alto (Comune di Venezia, riferimenti altimetrici), e si riporta; il Tagliamento (OGS) non
  dice da quale zero e resta vuoto.
- **Vuote oltre 3 ore.** Una stazione con l'ultima lettura della variabile piu' vecchia di 3 ore diventa un cerchio
  vuoto col bordo grigio (il grigio pieno si confondeva con la pioggia "0 mm") e resta fuori dalla scala. Lombardia e
  Piemonte pubblicano con 4-8 ore di ritardo e sono spesso vuote: scelta dell'utente, perche' il confronto sia
  onesto.
- **Etichette coi valori.** L'interruttore "Valori" nella plancia mette il numero sul colore al posto del puntino,
  solo dove le etichette non si toccano (prima le aggiornate, poi i valori piu' significativi); zoomando aumentano.
  Nel Cursore la raffica di ogni ora e' la massima dell'ora, cosi' la massima di oggi torna con la mappa.
- **Pressione gia' ridotta.** Veneto, Alto Adige, Liguria e le boe danno la pressione al livello del mare: la
  "pressione al livello mare" e' la stessa, e l'ET0 usa la pressione della quota. Fino al 19 novembre 2026 si
  riduceva una seconda volta (1196 hPa a 1470 m).
- **Cadenza giorno per giorno.** Le piogge 1-48 h e la pioggia di oggi contano le letture con la cadenza di ogni
  giorno: l'Alto Adige riscrive di notte i giorni passati a 5 minuti, mentre il dato in diretta arriva ogni 10, e
  prima le finestre brevi restavano vuote tutto il giorno. La cadenza di un giorno pero' non supera quella abituale
  della stazione (o i 10 minuti dell'Alto Adige): un giorno con letture perse resta vuoto, non sembra asciutto.
- **Pioggia della Liguria.** La serie oraria di OMIRL ha anche l'ora in corso, segnata con la sua fine e ancora
  parziale, e OMIRL completa le ore in ritardo; l'archivio teneva il primo valore visto. Dal 2 al 19 novembre
  2026 la Liguria ha avuto circa un terzo della pioggia vera (il 17/11 1207 mm sommati sulle stazioni contro
  3559). Ora l'ora in corso si salta e il valore della serie sostituisce quello salvato, solo per questa pioggia:
  le altre fonti tengono il primo. La serie copre due giorni e mezzo: dal 17 novembre l'archivio e' rifatto, i
  giorni prima restano bassi.
