# Prove nel browser del radar (web/radar.js e agganci in mappa.js)

    python3 tests/web/setup.py            # crea METEO-dati/site/_radar_test/ (pagine di prova + fotogrammi finti)
    python3 tests/web/anteprima.py        # serve web/ e METEO-dati/site/ sulla porta 8772 (launch.json "site")
    tests/web/run.sh test.html            # radar.js da solo
    tests/web/run.sh "it_live.html?suite=radar"      # pagina vera con dati e radar veri
    tests/web/run.sh "it_local.html?suite=cursor"    # Cursore delle stazioni (riga JSON da confrontare)
    tests/web/run.sh "it_local.html?suite=hash"      # link condivisibili
    tests/web/run.sh "it_noradar.html?suite=resilience"   # pagina senza radar.js
    tests/web/run.sh "it_prod.html?suite=prodotti"   # menu dei prodotti (radar locale: SRI, VMI, TEMP)
    tests/web/run.sh "it_live.html?suite=dock"       # plancia del radar
    tests/web/run.sh "it_live.html?suite=buffer"     # caricamento del radar
    tests/web/run.sh "it_local.html?suite=oralegale" # ora legale nei grafici delle stazioni (ora doppia di ottobre)
    tests/web/run.sh "it_local.html?suite=search"    # barra in alto: ricerca, pillole, menu, ⋯
    tests/web/run.sh "it_local.html?suite=hover"     # scheda al passaggio (mouse) e foglio basso (tocco)
    tests/web/run.sh "w.html?w=375&h=812&src=it_local.html%3Fsuite%3Dhover"   # la stessa a 375 px
    tests/web/run.sh "w.html?w=667&h=375&src=it_local.html%3Fsuite%3Dhover"   # telefono in orizzontale (anche 812x375)
    tests/web/run.sh "it_prod.html?suite=hoverradar"  # scheda col radar locale (SRI coi puntini, VMI senza)
    tests/web/run.sh "it_live.html?suite=stazione"    # scheda: apertura, variabili, "+" e assi, Impilate, Altro, link, PNG
    tests/web/run.sh "it_live.html?suite=pulizia"     # niente scritte inutili: Fonti, tacche, fondo, Confronta, "Tutto", rosa, confronti per giorni, Storico, tabella
    tests/web/run.sh "it_local.html?suite=clima"      # Climatologia in "Altro": medie dei mesi completi (Valdagno), cursore, CSV, PNG, link
    tests/web/run.sh "it_live.html?suite=rifinitura"  # scheda: carattere, «i» della stazione, Esporta, linee, notte, assi del tempo, unità, nomi
    tests/web/run.sh "w.html?w=375&h=812&src=it_live.html%3Fsuite%3Drifinitura"   # telefono (anche 320x640): nome e azioni su una riga
    tests/web/run.sh "w.html?w=375&h=812&src=it_live.html%3Fsuite%3Dlayout"   # ingombri a 375 px
    tests/web/run.sh "it_local.html?suite=storico"    # Storico: pulsante, viste (Giorni, Mesi, Anni, Tabella), zoom dei Giorni (rotellina, trascinamento, doppio clic, due dita), colori degli anni, tabella con barre, riquadro al passaggio, "i", CSV, link H:VAR:VIEW
    tests/web/run.sh "w.html?w=375&h=812&src=it_local.html%3Fsuite%3Dstorico"   # lo stesso a 375 px (anche 320x640, 430x932, 1024x768)
    tests/web/run.sh "w.html?w=1024&h=768&src=it_live.html%3Fsuite%3Dschede"    # scheda: grafico entro 75 px, Confronta, Storico, Confronto schede
    tests/web/run.sh "w.html?w=375&h=812&src=it_live.html%3Fsuite%3Dschede"     # telefono (anche 320x640, 430x932): tutto a capo, niente fuori pagina
    python3 tests/web/setup.py --clean    # toglie METEO-dati/site/_radar_test/

Serve Chrome (headless). Le suite sono in it_tests.js; ogni pagina stampa "RISULTATO: n/n".
Le pagine caricano stile.css e i .js di web/ e i dati di METEO-dati/site/: anteprima.py li serve dalla stessa radice.
setup.py importa meteo.fonti.radar (numpy + Pillow): sul Mac usare /usr/bin/python3.

Storico: i file di tests/web/storico/ sono VERI, usciti da history.py sull'archivio vero il 2026-11-05 (index.json ridotto
alla sola regione VEN, cosi' una stazione di un'altra regione prova "regione non elencata"; VEN/79.json = Valdagno, pioggia e
temperatura dal 2024-10-23). setup.py li copia in site/_radar_test/_HIST e riscrive HIST_BASE delle pagine locali verso
quella cartella: site/_HIST (se c'e') non viene letta ne' toccata. Le stazioni vengono dai dati locali di
METEO-dati/site/<REG>/.
