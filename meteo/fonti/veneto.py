#!/usr/bin/env python3
# veneto.py - stazioni ARPAV del Veneto (VEN). Tre elenchi di stazioni (BASE_URL/stazioni.xml,
# stazioni_idro.xml, stazioni_neve.xml) e un XML per stazione (BASE_URL/<LINKSTAZ>) con un SENSORE per
# variabile (TYPE) e le misure degli ultimi due giorni circa, istanti in ora solare.
# Ogni giro aggiunge le misure nuove a VEN/data-parsed/<VAR>/<VAR>-AAAAMMGG.json e cancella i file scaricati.
# Il cron lo lancia ogni 30 minuti con -date t e alle 06:05 con -date y (misure in ritardo); recover.py con
# -date AAAA MM GG -c no per i giorni da ricucire.
# Uso: python3 -m meteo.fonti.veneto [-date t | y | AAAA MM GG] [-c yes|no] [--debug]
import argparse
import datetime
import os
import xml.etree.ElementTree as ET

from meteo import comune

BASE_URL = 'https://meteo.arpa.veneto.it/meteo/dati_meteo/xml'
DOWNLOAD_DIR = os.path.join(comune.region_dir('VEN'), 'data-downloaded')
PARSE_DIR = os.path.join(comune.region_dir('VEN'), 'data-parsed')
STATIONS_JSON = os.path.join(PARSE_DIR, 'stazioni.json')
# elenco di stazioni (è anche la cartella dei suoi file scaricati) -> file; variabile -> elenco delle stazioni
# che la misurano. Le variabili si chiamano come il TYPE dei sensori nei file delle stazioni.
STATION_LISTS = {'meteo': 'stazioni.xml', 'idro': 'stazioni_idro.xml', 'neve': 'stazioni_neve.xml'}
VARIABLES = {'TEMP': 'meteo', 'PREC': 'meteo', 'VVENTO': 'meteo', 'DVENTO': 'meteo', 'RADSOL': 'meteo',
             'UMID': 'meteo', 'VISIB': 'meteo', 'PRESS': 'meteo',
             'LIVIDRO': 'idro', 'PORTATA': 'idro', 'LIVNEVE': 'neve'}
# i campi che si tengono di un elenco, di una stazione e di un sensore
LIST_FIELDS = ('IDSTAZ', 'NOME', 'X', 'Y', 'QUOTA', 'TIPOSTAZ', 'COMUNE', 'PROVINCIA', 'LINKSTAZ')
STATION_FIELDS = ('IDSTAZ', 'NOME', 'X', 'Y', 'QUOTA', 'TIPOSTAZ', 'COMUNE', 'PROVINCIA', 'ATTIVAZIONE')
SENSOR_FIELDS = ('ID', 'PARAMNM', 'TYPE', 'UNITNM', 'UNITCODE', 'FREQ', 'GUARDIA1', 'GUARDIA2', 'GUARDIA3')
# una misura si pubblica una ventina di minuti dopo, qualcuna un'ora dopo: fino a quest'ora solare il giro di
# oggi fonde anche ieri, così l'ultima mezz'ora del giorno non aspetta il giro delle 06:05
LATE_HOURS = 2


def download():
    """Scarica gli elenchi e il file di ogni stazione in DOWNLOAD_DIR/<elenco>/; restituisce il prefisso del
    giro AAAAMMGG-HHMMSS. Le stazioni nuove si aggiungono a stazioni.json; quelle sparite restano."""
    # le cartelle subito: recover.py cerca i buchi in data-parsed
    for list_id in STATION_LISTS:
        os.makedirs(os.path.join(DOWNLOAD_DIR, list_id), exist_ok=True)
    os.makedirs(PARSE_DIR, exist_ok=True)
    stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    fetcher = comune.Fetcher(timeout=30)        # ~350 file e un giro ogni 30 minuti
    for list_id, list_file in STATION_LISTS.items():
        folder = os.path.join(DOWNLOAD_DIR, list_id)
        path = fetcher.fetch(BASE_URL + '/' + list_file,
                             os.path.join(folder, stamp + '-stazioni-' + list_file))
        if path is None:
            print('Lista stazioni non scaricata: salto ' + list_id)    # riprova al giro dopo
            continue
        root = ET.parse(path).getroot()
        update = datetime.datetime.strptime(root.find('ISTANTERUN').text, '%Y%m%d%H%M')
        new = {}
        for item in root.iter('STAZIONE'):
            new[item.find('IDSTAZ').text] = {field: item.find(field).text for field in LIST_FIELDS}
        print('%s: %d stazioni, aggiornamento %s' % (list_file, len(new), update.strftime('%d/%m/%Y %H:%M')))
        stations = comune.load_json(STATIONS_JSON)
        for code, station in new.items():
            stations.setdefault(code, station)
        comune.save_json(stations, STATIONS_JSON, sort_keys=True)
        for station in new.values():
            fetcher.fetch(BASE_URL + '/' + station['LINKSTAZ'],
                          os.path.join(folder, stamp + '-' + station['LINKSTAZ']))
    return stamp


def days_to_merge(date):
    """I giorni da archiviare, in ora solare come gli istanti ARPAV: oggi (e ieri fino alle LATE_HOURS), ieri,
    o AAAA MM GG."""
    now = comune.now_solar()
    today, yesterday = now.date(), now.date() - datetime.timedelta(days=1)
    if date[0] in ('today', 'Today', 'TODAY', 't', 'T'):
        return [yesterday, today] if now.hour < LATE_HOURS else [today]
    if date[0] in ('yesterday', 'Yesterday', 'YESTERDAY', 'y', 'Y'):
        return [yesterday]
    return [datetime.date(int(date[0]), int(date[1]), int(date[2]))]


def required_text(element, path):
    """Il testo dell'elemento path; ValueError se manca."""
    found = element.find(path)
    if found is None:
        raise ValueError('manca ' + path)
    return found.text


def read_station(root, var):
    """Da un file di stazione: aggiornamento (ISTANTERUN), dati della stazione e del sensore della variabile,
    misure [(ISTANTE, VM)]. ValueError se manca un elemento."""
    run = required_text(root, 'ISTANTERUN')
    info = {field: required_text(root, 'STAZIONE/' + field) for field in STATION_FIELDS}
    sensor, measures = {}, []
    for s in root.findall('STAZIONE/SENSORE'):
        if required_text(s, 'TYPE') != var:
            continue
        for field in SENSOR_FIELDS:
            element = s.find(field)
            if element is not None:
                sensor[field] = element.text
        for d in s.findall('DATI'):
            moment = d.get('ISTANTE')
            if moment is None:
                raise ValueError('manca DATI/@ISTANTE')
            measures.append((moment, required_text(d, 'VM')))
    return run, info, sensor, measures


def read_file(path, list_id):
    """IDSTAZ e {variabile: read_station} delle variabili di list_id che il file di stazione path misura.
    ET.ParseError o ValueError se il file non è quello atteso."""
    root = ET.parse(path).getroot()
    code = required_text(root, 'STAZIONE/IDSTAZ')
    types = {required_text(s, 'TYPE') for s in root.findall('STAZIONE/SENSORE')}
    measured = [var for var in VARIABLES if VARIABLES[var] == list_id and var in types]
    return code, {var: read_station(root, var) for var in measured}


def merge(saved, measures, begin, end, dst):
    """Mette nelle MISURE saved, in ordine di istante, le misure del giorno [begin, end] che non hanno e il
    valore al posto di uno non numerico: ARPAV a volte pubblica '>>' e il valore poco dopo. Un numero già
    salvato resta. Restituisce le letture aggiunte o cambiate."""
    rows = dict(zip(saved['ISTANTE'], zip(saved['ORALEGALE'], saved['VM'])))
    changed = 0
    for moment, value in measures:
        if not int(begin) <= int(moment) <= int(end):
            continue
        old = rows.get(moment)
        if old is None or (comune.to_float(old[1]) is None and comune.to_float(value) is not None):
            rows[moment] = (dst, value)
            changed += 1
    saved['ISTANTE'] = sorted(rows)
    saved['ORALEGALE'] = [rows[moment][0] for moment in saved['ISTANTE']]
    saved['VM'] = [rows[moment][1] for moment in saved['ISTANTE']]
    return changed


def store(archive, code, reading, begin, end, dst):
    """Mette nel record di code i dati di stazione e sensore di reading (read_station) e, se la stazione si è
    aggiornata (ISTANTERUN), le misure del giorno [begin, end]. Restituisce le letture aggiunte o cambiate."""
    run, info, sensor, measures = reading
    record = archive.get(code)
    if record is None:
        record = archive[code] = {'ISTANTERUN': None, 'ORALEGALE': None, 'STAZIONE': None, 'SENSORE': None,
                                  'MISURE': {'ISTANTE': [], 'ORALEGALE': [], 'VM': []}}
    last_run = record['ISTANTERUN']
    record.update(ISTANTERUN=run, STAZIONE=info, SENSORE=sensor, ORALEGALE=dst)
    if run == last_run:                         # stesso aggiornamento della stazione: niente di nuovo
        return 0
    return merge(record['MISURE'], measures, begin, end, dst)


def parse(stamp, date, debug=False):
    """Nel file di ogni giorno da archiviare (days_to_merge): dati di stazione e sensore del giro e, se la
    stazione si è aggiornata (ISTANTERUN), le sue misure del giorno (vedi store). Ogni file di stazione si
    legge una volta."""
    for var in VARIABLES:
        os.makedirs(os.path.join(PARSE_DIR, var), exist_ok=True)
    stations = comune.load_json(STATIONS_JSON)
    days = [day.strftime('%Y%m%d') for day in days_to_merge(date)]
    if debug:
        print('giorni: ' + ', '.join(days))
    # ORALEGALE nei file: 1 se il giro avviene con l'ora legale (solo un'informazione)
    dst = int(comune.is_dst_civil(datetime.datetime.now()))
    paths = {(var, day): os.path.join(PARSE_DIR, var, var + '-' + day + '.json')
             for var in VARIABLES for day in days}
    archives = {key: comune.load_day(path) for key, path in paths.items()}
    done = {var: set() for var in VARIABLES}    # lo stesso IDSTAZ in due file: vale il primo
    added = dict.fromkeys(days, 0)
    for station in stations.values():
        for list_id in STATION_LISTS:
            xml_path = os.path.join(DOWNLOAD_DIR, list_id, stamp + '-' + station['LINKSTAZ'])
            if not os.path.exists(xml_path):
                continue
            try:
                code, readings = read_file(xml_path, list_id)
            except (ET.ParseError, ValueError) as error:   # pagina di errore o file incompleto
                print('SKIP %s (%s)' % (os.path.basename(xml_path), error))
                continue
            for var, reading in sorted(readings.items()):
                if code in done[var]:
                    continue
                done[var].add(code)
                if debug:
                    print('  %s %s: aggiornamento %s' % (var, code, reading[0]))
                for day in days:
                    added[day] += store(archives[var, day], code, reading, day + '0000', day + '2359', dst)
    # in ordine alfabetico: se una scrittura si ferma (disco pieno), restano scritte le variabili precedenti
    for key in sorted(paths):
        comune.save_json(archives[key], paths[key])
    for day in days:
        print('[VEN] giorno %s | nuove letture inserite: %d' % (day, added[day]))


def main():
    ap = argparse.ArgumentParser(description='Stazioni ARPAV del Veneto: meteo, idrometri, neve.')
    ap.add_argument('-date', '--date', nargs='*', default=['today'],
                    help='giorno: today/t, yesterday/y o AAAA MM GG')
    ap.add_argument('-c', '--cleanup', default='yes', help='cancella i file scaricati dopo il parse (yes/no)')
    ap.add_argument('--debug', action='store_true')
    args = ap.parse_args()
    print('\n=== VENETO (ARPAV) %s ===' %
          datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
    stamp = download()
    parse(stamp, args.date, debug=args.debug)
    # solo dopo un parse riuscito; i file di un giro fallito li toglie un giro successivo quando hanno più di
    # 90 minuti (il cron parte ogni 30, un giro può durarne di più)
    if args.cleanup in ('yes', 'Yes', 'YES', 'y', 'Y'):
        comune.delete_downloaded(DOWNLOAD_DIR, list(STATION_LISTS), stamp, stale_min=90, debug=args.debug)


if __name__ == '__main__':
    main()
