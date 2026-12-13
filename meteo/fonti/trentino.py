#!/usr/bin/env python3
# trentino.py - stazioni Meteotrentino del Trentino (TN). Un elenco delle stazioni e un XML per stazione
# con le misure a 15 minuti da ieri a oggi; tutti i tag sono nel namespace NS:
#   LIST_URL                 un <anagrafica> per stazione; sono attive quelle senza data di fine
#   STATION_URL + <CODICE>   una sezione per grandezza con un elemento per istante (<data>, valore, unità)
# Ogni giro aggiunge le misure nuove a TN/data-parsed/<VAR>/<VAR>-AAAAMMGG.json e cancella i file scaricati.
# Uso: python3 -m meteo.fonti.trentino [--debug]
import argparse
import datetime
import os
import xml.etree.ElementTree as ET

from meteo import comune

LIST_URL = 'http://dati.meteotrentino.it/service.asmx/listaStazioni'
STATION_URL = 'http://dati.meteotrentino.it/service.asmx/ultimiDatiStazione?codice='
NS = {'mt': 'http://www.meteotrentino.it/'}
DOWNLOAD_DIR = os.path.join(comune.region_dir('TN'), 'data-downloaded')
RAW_SUBDIR = 'dati'
PARSE_DIR = os.path.join(comune.region_dir('TN'), 'data-parsed')
STATIONS_JSON = os.path.join(PARSE_DIR, 'stazioni.json')
# i campi che si tengono di una stazione dell'elenco
LIST_FIELDS = ('codice', 'nome', 'nomebreve', 'quota', 'latitudine', 'longitudine',
               'est', 'north', 'inizio', 'fine')
# variabile -> sezione del file di una stazione, elemento con un istante, tag del valore, attributo dell'unità
VARIABLES = {
    'TEMP': ('temperature', 'temperatura_aria', 'temperatura', 'UM'),
    'PREC': ('precipitazioni', 'precipitazione', 'pioggia', 'UM'),
    'VVENTO': ('venti', 'vento_al_suolo', 'v', 'UM_VV'),           # velocità media
    'DVENTO': ('venti', 'vento_al_suolo', 'd', 'UM_DV'),
    'RADSOL': ('radiazione', 'radiazioneglobale', 'rsg', 'UM'),
    'UMID': ('umidita_relativa', 'umidita_relativa', 'rh', 'UM'),
}
# altri valori da tenere nel file di una variabile: variabile -> {nome nelle MISURE: tag}
EXTRA = {'VVENTO': {'VMAX': 'vmax'}}                               # la raffica


def child_text(element, tag):
    """Il testo del tag figlio; None se il tag manca o è vuoto."""
    child = element.find('mt:' + tag, NS)
    return None if child is None else child.text


def download():
    """Scarica l'elenco e il file di ogni stazione attiva in DOWNLOAD_DIR/dati/; restituisce il prefisso del
    giro AAAAMMGG-HHMMSS. L'elenco si fonde in stazioni.json: le stazioni uscite dall'elenco restano."""
    folder = os.path.join(DOWNLOAD_DIR, RAW_SUBDIR)
    os.makedirs(folder, exist_ok=True)
    os.makedirs(PARSE_DIR, exist_ok=True)
    stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    list_path = os.path.join(folder, stamp + '-listaStazioni.xml')
    comune.save_url(LIST_URL, list_path)
    listed = {}
    for item in ET.parse(list_path).getroot().findall('mt:anagrafica', NS):
        station = {field: child_text(item, field) for field in LIST_FIELDS}
        if station['codice'] is not None:
            listed[station['codice']] = station
    stations = dict(comune.load_json(STATIONS_JSON))
    stations.update(listed)
    comune.save_json(stations, STATIONS_JSON, sort_keys=True)
    active = [code for code, station in listed.items() if not (station['fine'] or '').strip()]
    print('Elenco: %d stazioni, %d attive' % (len(listed), len(active)))
    fetcher = comune.Fetcher()
    for code in active:
        fetcher.fetch(STATION_URL + code, os.path.join(folder, stamp + '-' + code + '.xml'))
    return stamp


def compact_moment(text):
    """'AAAA-MM-GGThh:mm:ss' -> AAAAMMGGhhmm; None se manca o non si legge."""
    try:
        return datetime.datetime.strptime(text, '%Y-%m-%dT%H:%M:%S').strftime('%Y%m%d%H%M')
    except (ValueError, TypeError):
        return None


def read_measures(root, var):
    """Unità e misure della variabile nella radice di un file di stazione: [(AAAAMMGGhhmm, {'VALORE': testo,
    <EXTRA>: testo})]. Gli elementi senza istante leggibile si saltano."""
    section, item, value_tag, unit_attr = VARIABLES[var]
    unit, measures = None, []
    for element in root.findall('mt:' + section + '/mt:' + item, NS):
        if unit is None:
            unit = element.get(unit_attr)
        moment = compact_moment(child_text(element, 'data'))
        if moment is None:
            continue
        values = {'VALORE': child_text(element, value_tag)}
        for label, tag in EXTRA.get(var, {}).items():
            values[label] = child_text(element, tag)
        measures.append((moment, values))
    return unit, measures


def parse(stamp, debug=False):
    """Le misure di ogni stazione vanno nel file del loro giorno, se successive all'ultima della stazione."""
    for var in VARIABLES:
        os.makedirs(os.path.join(PARSE_DIR, var), exist_ok=True)
    # da stazioni.json, non dall'elenco appena scaricato: nei file del giorno stazioni e campi seguono il suo
    # ordine (alfabetico)
    stations = comune.load_json(STATIONS_JSON)
    folder = os.path.join(DOWNLOAD_DIR, RAW_SUBDIR)
    # ogni file ripete le misure da ieri: entrano solo quelle dopo l'ultima salvata
    archive = comune.DailyArchive(PARSE_DIR)
    read = 0
    for code in stations:
        path = os.path.join(folder, stamp + '-' + code + '.xml')
        if not os.path.exists(path):
            continue
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError as error:      # una pagina di errore al posto del file: salta solo la stazione
            print('SKIP %s (%s)' % (os.path.basename(path), error))
            continue
        read += 1
        for var in VARIABLES:
            unit, measures = read_measures(root, var)
            for moment, values in measures:
                archive.append(var, code, moment, values, stations[code], unit)
    archive.save(debug)
    print('[TN] stazioni lette: %d | nuove letture inserite: %d' % (read, archive.added))


def main():
    ap = argparse.ArgumentParser(description='Stazioni Meteotrentino del Trentino.')
    ap.add_argument('--debug', action='store_true')
    args = ap.parse_args()
    print('\n=== TRENTINO (Meteotrentino) %s ===' %
          datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
    stamp = download()
    parse(stamp, debug=args.debug)
    # solo dopo un parse riuscito: i file di un giro fallito restano, li toglie la pulizia notturna
    comune.delete_downloaded(DOWNLOAD_DIR, [RAW_SUBDIR], stamp, debug=args.debug)


if __name__ == '__main__':
    main()
