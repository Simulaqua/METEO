"""Attrezzi condivisi dai programmi del Pi (Python 3.7, requests vecchia: niente API recenti)."""
import csv
import datetime
import gzip
import json
import math
import os
import sys
import time
import zlib

import requests

# Codice e dati in due cartelle sorelle (sul Pi METEO/SRC e METEO/DATI): un'installazione sostituisce il
# codice senza toccare i dati
CODE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.environ.get('METEO_DATI') or os.path.join(os.path.dirname(CODE), 'DATI')
USER_AGENT = 'Mozilla/5.0 (compatible; meteo.simulaqua.it)'


def region_dir(code):
    return os.path.join(DATA, code)


def aux_path(region, name, base=None):
    """Un file ausiliario di una regione (zeri idrometrici, coordinate): quello scritto da un programma nella
    cartella dei dati, se c'è, se no quello fisso di config/."""
    written = os.path.join(base or DATA, region, name)
    return written if os.path.exists(written) else os.path.join(CODE, 'config', region, name)


# --- Fonti nascoste: si scaricano e restano nell'archivio, ma non vanno sul sito né nei file pubblici.
# FVG (OSMER): le note legali vietano di ripubblicare i dati in tempo reale prima di 24 ore senza permesso.
# Per riaccenderla basta toglierla da qui e installare: al giro dopo tornano mappa e serie, nella notte lo
# Storico, compresi i giorni rimasti spenti.
HIDDEN_SOURCES = {'FVG'}
# Reti che mostrano anche le stazioni di un'altra fonte: finché quella è nascosta, delle stazioni in comune
# restano solo livelli, portate e maree, che misura la rete stessa.
COPIES_OF = {'PC_FVG': 'FVG'}
COPY_KEEPS = {'LIVIDRO', 'LIVLAGO', 'MAREA', 'PORTATA', 'PORTATAINF', 'PORTATASUP', 'VELACQUA',
              'VELACQUAINF', 'VELACQUASUP', 'TORBIDITA'}
SAME_PLACE_M = 300                 # la stessa stazione: entro 300 m, o con lo stesso nome entro 3 km
SAME_NAME_M = 3000


def hidden_copies(region, base=None):
    """I codici delle stazioni di region (dal suo stazioni.json: NOME, LAT, LON) che sono anche di una fonte
    nascosta (COPIES_OF; le sue da stazioni_coords.csv: scode,lat,lon,nome). Senza coordinate basta il nome.
    Senza l'elenco della fonte valgono come copie tutte: meglio una stazione in meno che i dati nascosti in
    pubblico."""
    source = COPIES_OF.get(region)
    if source not in HIDDEN_SOURCES:
        return set()
    base = base or DATA
    mine = load_json(os.path.join(base, region, 'data-parsed', 'stazioni.json'))
    theirs = source_places(aux_path(source, 'stazioni_coords.csv', base))
    if not theirs:
        print('WARN: stazioni di ' + source + ' illeggibili: di ' + region + ' restano solo le acque')
        return set(mine)
    copies = set()
    for scode, meta in mine.items():
        name = plain_name(meta.get('NOME'))
        lat, lon = to_float(meta.get('LAT')), to_float(meta.get('LON'))
        for their_name, their_lat, their_lon in theirs:
            if lat is None or lon is None:
                same = name == their_name
            else:
                far = distance_m(lat, lon, their_lat, their_lon)
                same = far <= SAME_PLACE_M or (name == their_name and far <= SAME_NAME_M)
            if same:
                copies.add(scode)
                break
    return copies


def source_places(path):
    """[(nome semplificato, lat, lon)] da un CSV scode,lat,lon,nome (righe con # e intestazione escluse)."""
    places = []
    if not os.path.exists(path):
        return places
    with open(path, encoding='utf-8') as fp:
        for row in csv.reader(line for line in fp if not line.startswith('#')):
            if len(row) < 4 or row[0] == 'scode':
                continue
            lat, lon = to_float(row[1]), to_float(row[2])
            if lat is not None and lon is not None:
                places.append((plain_name(row[3]), lat, lon))
    return places


def plain_name(name):
    """Il nome solo in lettere e cifre minuscole: «Grado-mare» e «Grado mare» sono lo stesso."""
    return ''.join(c for c in str(name or '').lower() if c.isalnum())


def distance_m(lat1, lon1, lat2, lon2):
    """Distanza in metri, piana: basta per qualche chilometro."""
    dx = (lon2 - lon1) * 111320 * math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot(dx, (lat2 - lat1) * 110540)


# --- File JSON

def load_json(path):
    """Legge anche i .json.gz. File mancante, vuoto o troncato: {} con un avviso, lo script non si ferma."""
    if not os.path.exists(path):
        return {}
    try:
        if path.endswith('.gz'):
            with gzip.open(path, 'rt', encoding='utf-8') as fp:
                text = fp.read()
        else:
            with open(path, encoding='utf-8') as fp:
                text = fp.read()
        if not text.strip():
            print('WARN: file JSON vuoto, ignorato: ' + path)
            return {}
        return json.loads(text)
    except (ValueError, OSError, EOFError, zlib.error) as error:     # Python 3.7: niente BadGzipFile
        print('WARN: file JSON illeggibile (' + str(error) + '), ignorato: ' + path)
        return {}


def day_files(parse_dir, var):
    """{'AAAAMMGG': percorso} dei file <var>-AAAAMMGG.json e .json.gz, in ordine di giorno (export e
    Storico dipendono dall'ordine). Se ci sono entrambi vince il .json."""
    if not os.path.isdir(parse_dir):
        return {}
    found = {}
    for name in sorted(os.listdir(parse_dir)):
        for suffix in ('.json', '.json.gz'):
            stem = name[:-len(suffix)]
            if name.endswith(suffix) and stem.startswith(var + '-') and len(stem) == len(var) + 9 \
                    and stem[-8:].isdigit():
                found.setdefault(stem[-8:], os.path.join(parse_dir, name))
                break
    return found


def value_key(region):
    """Il Veneto salva i valori sotto VM, tutte le altre regioni sotto VALORE."""
    return 'VM' if region == 'VEN' else 'VALORE'


def save_json(data, path, sort_keys=False, sync=True):
    """Scrittura atomica: .tmp, fsync, rename. Il pid nel nome del .tmp evita che due processi
    sullo stesso file (recover.py e uno scarico) si mescolino. sync=False per i file che il giro dopo
    riscrive comunque: dopo un blackout si rifanno, non serve aspettare il disco."""
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    tmp = '%s.%d.tmp' % (path, os.getpid())
    with open(tmp, 'w', encoding='utf-8') as fp:
        # dumps e non dump: solo dumps usa il codificatore in C, dieci volte più veloce (stesso testo)
        fp.write(json.dumps(data, ensure_ascii=False, separators=(',', ':'), sort_keys=sort_keys))
        if sync:
            fp.flush()
            os.fsync(fp.fileno())
    os.replace(tmp, path)


# --- Rete

def get(url, params=None, headers=None, timeout=60, verify=True):
    """GET che non solleva per lo stato HTTP. Errore di connessione: riprova una volta dopo 5 secondi.
    Dopo un timeout NON riprova (il giro durerebbe il doppio); ConnectTimeout conta come timeout."""
    if headers is None:
        headers = {'User-Agent': USER_AGENT}
    for attempt in (1, 2):
        try:
            return requests.get(url, params=params, headers=headers, timeout=timeout, verify=verify)
        except requests.ConnectionError as error:
            if attempt == 2 or isinstance(error, requests.Timeout):
                raise
            time.sleep(5)


def get_text(url, params=None, headers=None, timeout=60, verify=True):
    r = get(url, params=params, headers=headers, timeout=timeout, verify=verify)
    r.raise_for_status()
    return r.content.decode('utf-8', 'replace')


def get_json(url, params=None, headers=None, timeout=60, verify=True):
    return json.loads(get_text(url, params=params, headers=headers, timeout=timeout, verify=verify))


def save_url(url, path):
    """Salva in path il corpo di url, qualunque sia lo stato HTTP (i lettori scartano le pagine di errore),
    e lo restituisce. Un errore di rete ferma il giro."""
    try:
        r = get(url)
    except requests.RequestException as error:
        sys.exit('Error downloading ' + url + ': ' + str(error))
    with open(path, 'wb') as fp:
        fp.write(r.content)
    return r.content


# nessuna risposta dal server (fermo, appeso, rete assente)
NETWORK_ERRORS = (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError)


class Fetcher:
    """Scarica i file di stazione di un giro. Un file che non arriva dà una riga SKIP e il giro va avanti.
    Dopo MAX_ERRORS errori di rete di fila il server non risponde più: lo scarico si ferma, invece di
    aspettare il timeout di ogni stazione, e il giro fonde i file arrivati. Ogni risposta, anche un 404,
    azzera il conto."""
    MAX_ERRORS = 5

    def __init__(self, timeout=60):
        self.timeout = timeout
        self.errors = 0

    def fetch(self, url, path):
        """Salva in path il file di url e restituisce path; None se non arriva o se lo scarico è fermo."""
        if self.errors >= self.MAX_ERRORS:
            return None
        try:
            r = get(url, timeout=self.timeout)
            self.errors = 0
            r.raise_for_status()
        except NETWORK_ERRORS as error:
            self.errors += 1
            if self.errors < self.MAX_ERRORS:
                print('SKIP %s (%s)' % (os.path.basename(path), error))
            else:
                print('Error downloading %s: %s (%d errori di rete di fila: scarico fermato)'
                      % (url, error, self.errors))
            return None
        except requests.RequestException as error:
            print('SKIP %s (%s)' % (os.path.basename(path), error))
            return None
        with open(path, 'wb') as fp:
            fp.write(r.content)
        return path


# --- Tempo: i file dati usano l'ora solare (UTC+1 tutto l'anno)

def now_solar():
    return datetime.datetime.utcnow() + datetime.timedelta(hours=1)


def is_dst_civil(dt):
    """Ora civile: legale dalle 02:00 dell'ultima domenica di marzo alle 03:00 dell'ultima di ottobre."""
    y = dt.year
    last_sunday = lambda month: 31 - ((datetime.date(y, month, 31).weekday() + 1) % 7)
    return datetime.datetime(y, 3, last_sunday(3), 2) <= dt < datetime.datetime(y, 10, last_sunday(10), 3)


def is_dst_solar(dt):
    """Ora solare: legale dalle 02:00 dell'ultima domenica di marzo alle 02:00 dell'ultima di ottobre
    (le 03:00 civili)."""
    y = dt.year
    last_sunday = lambda month: 31 - ((datetime.date(y, month, 31).weekday() + 1) % 7)
    return datetime.datetime(y, 3, last_sunday(3), 2) <= dt < datetime.datetime(y, 10, last_sunday(10), 2)


def civil_to_solar(dt):
    if is_dst_civil(dt):
        dt = dt - datetime.timedelta(hours=1)
    return dt.strftime('%Y%m%d%H%M')


SOLAR = datetime.timezone(datetime.timedelta(hours=1))


def utc_to_solar(dt):
    """Istante UTC (datetime senza fuso) -> AAAAMMGGhhmm in ora solare."""
    return (dt + datetime.timedelta(hours=1)).strftime('%Y%m%d%H%M')


def aware_to_solar(dt):
    """Istante con fuso (datetime con tzinfo) -> AAAAMMGGhhmm in ora solare."""
    return dt.astimezone(SOLAR).strftime('%Y%m%d%H%M')


def to_float(v):
    try:
        f = float(v)
        return None if math.isnan(f) else f
    except (TypeError, ValueError):
        return None


def slug(name, empty='staz'):
    """Il nome come sigla: lettere e cifre, il resto un '_'; se non resta nulla, empty."""
    return ''.join(c if c.isalnum() else '_' for c in (name or '')).strip('_') or empty


# --- Fusione nei file giornalieri
def load_day(path):
    """Il file del giorno <VAR>-AAAAMMGG.json o, se il giorno è già compresso, il suo .json.gz: un .json
    scritto con le sole letture nuove vincerebbe in day_files e nasconderebbe il resto del giorno."""
    if not os.path.exists(path) and os.path.exists(path + '.gz'):
        path += '.gz'
    return load_json(path)


def merge_readings(parse_dir, var, readings, new_record, replace=False):
    """Fonde `readings` = {scode: [(istante, valore)]} nei file <var>-<AAAAMMGG>.json di parse_dir, per
    istante; i None si saltano e un istante già salvato tiene il suo valore (con `replace` prende il
    nuovo). `new_record(scode)` crea il record di una stazione assente. Si riscrivono solo i giorni
    cambiati. Ritorna le letture aggiunte."""
    by_day = {}
    for sc, pts in readings.items():
        for ist, val in pts:
            if val is not None:
                by_day.setdefault(ist[:8], {}).setdefault(sc, []).append((ist, val))
    added = 0
    for day, per in by_day.items():
        fn = os.path.join(parse_dir, var + '-' + day + '.json')
        bin_day = load_day(fn)
        changed = False
        for sc, pts in per.items():
            rec = bin_day.get(sc)
            if rec is None:
                rec = new_record(sc)
                bin_day[sc] = rec
            m = rec['MISURE']
            merged = dict(zip(m['ISTANTE'], m['VALORE']))
            before = len(merged)
            for ist, val in pts:
                if ist not in merged or (replace and merged[ist] != val):
                    merged[ist] = val
                    changed = True
            keys = sorted(merged.keys())
            m['ISTANTE'] = keys
            m['VALORE'] = [merged[k] for k in keys]
            added += len(merged) - before
        if changed:
            save_json(bin_day, fn)
    return added


class DailyArchive:
    """I file <VAR>-AAAAMMGG.json di uno scarico che a ogni giro ripete le ultime letture delle stazioni: una
    lettura entra solo se è più recente dell'ultima salvata della stazione. Ogni file si legge una volta
    (load_day) e si riscrive solo se ha ricevuto qualcosa."""

    def __init__(self, parse_dir):
        self.parse_dir = parse_dir
        self.files = {}
        self.changed = set()
        self.added = 0

    def append(self, var, code, moment, values, station, unit):
        """La lettura di code all'istante moment, values = {'VALORE': ..., altre colonne}; station e unit
        vanno nel record se il file del giorno non ha ancora la stazione."""
        path = os.path.join(self.parse_dir, var, var + '-' + moment[:8] + '.json')
        if path not in self.files:
            self.files[path] = load_day(path)
        archive = self.files[path]
        record = archive.get(code)
        if record is None:
            record = archive[code] = {'STAZIONE': station, 'UM': unit, 'MISURE': {'ISTANTE': []}}
            record['MISURE'].update((key, []) for key in values)
        measures = record['MISURE']
        if measures['ISTANTE'] and int(moment) <= int(measures['ISTANTE'][-1]):
            return
        measures['ISTANTE'].append(moment)
        for key, value in values.items():
            measures[key].append(value)
        self.changed.add(path)
        self.added += 1

    def save(self, debug=False):
        """Riscrive i file cambiati in ordine di variabile: se una scrittura si ferma (disco pieno), restano
        scritte le variabili precedenti."""
        for path in sorted(self.changed):
            save_json(self.files[path], path)
            if debug:
                print('  %s: %d stazioni' % (os.path.basename(path), len(self.files[path])))


def write_parsed(region_code, stations, readings, units, days=8, replace=()):
    """Fonde le letture in <regione>/data-parsed/<VAR>/<VAR>-<AAAAMMGG>.json, senza doppioni per istante.
    Le letture più vecchie di `days` giorni si scartano (days=None: si tengono). Per le variabili in
    `replace` il valore nuovo di un istante sostituisce quello salvato."""
    parse_dir = os.path.join(region_dir(region_code), 'data-parsed')
    stazioni_path = os.path.join(parse_dir, 'stazioni.json')
    station_list = load_json(stazioni_path)
    for sc, meta in stations.items():
        station_list[sc] = {'SCODE': sc, 'NOME': meta.get('NOME'),
                            'LAT': meta.get('LAT'), 'LON': meta.get('LON')}
        station_list[sc].update({k: meta[k] for k in ('QUOTA', 'COMUNE', 'PROVINCIA') if k in meta})
    floor = None
    if days is not None:
        floor = (now_solar() - datetime.timedelta(days=days)).strftime('%Y%m%d%H%M')
    added = 0
    for var, per_scode in readings.items():
        recent = per_scode
        if floor is not None:
            recent = {sc: [(ist, val) for ist, val in pts if ist >= floor] for sc, pts in per_scode.items()}
        new_record = lambda sc, var=var: {'STAZIONE': station_list.get(sc, {'SCODE': sc}),
                                          'UM': units.get(var),
                                          'MISURE': {'ISTANTE': [], 'VALORE': []}}
        added += merge_readings(os.path.join(parse_dir, var), var, recent, new_record, replace=var in replace)
    save_json(station_list, stazioni_path)
    print('[%s] stazioni: %d | nuove letture inserite: %d' % (region_code, len(stations), added))
    return added


# --- File grezzi dei regionali: nomi AAAAMMGG-HHMMSS-<resto>

def delete_downloaded(download_dir, subdirs, stamp, stale_min=None, debug=False):
    """Toglie i file grezzi del lotto `stamp`, solo dopo un parse riuscito. Con `stale_min` toglie anche
    gli orfani: file più vecchi di tanti minuti, lasciati da un giro ucciso prima della pulizia."""
    stale_cutoff = None if stale_min is None else time.time() - stale_min * 60
    removed = stale = 0
    prefix = stamp + '-'
    for subdir in subdirs:
        current_dir = os.path.join(download_dir, subdir)
        if not os.path.isdir(current_dir):
            continue
        for name in os.listdir(current_dir):
            full = os.path.join(current_dir, name)
            is_batch = name.startswith(prefix)
            is_stale = False
            if stale_cutoff is not None and not is_batch:
                try:
                    is_stale = os.path.isfile(full) and os.path.getmtime(full) < stale_cutoff
                except OSError:
                    is_stale = False
            if is_batch or is_stale:
                try:
                    os.remove(full)
                    removed += 1
                    if is_stale:
                        stale += 1
                except OSError as error:
                    if debug:
                        print('could not remove ' + name + ': ' + str(error))
    if stale_min is None:
        print('Raw downloaded files removed: ' + str(removed))
    else:
        print('Raw downloaded files removed: ' + str(removed)
              + ' (of which stale orphans: ' + str(stale) + ')')
    return removed
