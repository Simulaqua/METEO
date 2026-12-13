#!/usr/bin/env python3

# recover.py - riempimento dei buchi (blackout) per le regioni che espongono uno storico.
# Da lanciare @reboot e poche volte al giorno.
#
# 1) Per ogni regione cerca buchi nell'archivio locale (data-parsed), nella finestra --days (7). Dopo un
#    blackout l'ultimo dato e' recente e il buco e' in mezzo: si guarda la continuita' della serie,
#    non l'ultimo timestamp.
# 2) Solo se c'e' un buco scarica dalla fonte lo storico della finestra e lo fonde nell'archivio,
#    anche con punti piu' vecchi dell'ultimo salvato.
#
# Cosa offre ogni fonte:
#   VEN  - dump giornaliero completo: si richiama lo script con -date <giorno> per ogni giorno.
#   BZ   - endpoint /timeseries (serie a 10 min): una chiamata per coppia stazione-sensore.
#   ER   - endpoint get-time-series (ultimi 2-3 giorni): una chiamata per stazione-variabile.
#   LOM  - Socrata storico: query a chunk temporali (<50000 righe/richiesta).
#   TN   - solo ieri e oggi: dopo un buco il primo giro riprende da dove si era fermato.
#   FVG  - solo l'ultima osservazione oraria: nessuno storico, buchi non recuperabili.
# Indirizzi, variabili e conversioni vengono dagli script di scarico, importati come moduli (salvo
# BZ_TIMESERIES_URL, che fonti/altoadige.py non chiede): un nome sparito ferma la regione con ERRORE.
#
# Uso:  python3 -m meteo.archivio.recover -r all                (tutte; salta dove non c'e' buco)
#       python3 -m meteo.archivio.recover -r LOM --days 2        (una regione, finestra 2 giorni)
#       python3 -m meteo.archivio.recover -r all --force         (ignora il gate: scarica comunque)
#       python3 -m meteo.archivio.recover -r BZ --force --debug  (in piu' l'avanzamento e i salti)
#       python3 -m meteo.archivio.recover -r BZ,LOM --da 2022-01-01 --a 2026-07-05   (a blocchi)

import argparse
import contextlib
import datetime
import fcntl
import gzip
import importlib
import os
import shutil
import subprocess
import sys
import time

from meteo import comune

# cadenza nominale (minuti) di ogni fonte: il gate la usa per decidere cos'e' un buco
CADENCE = {'VEN': 30, 'BZ': 10, 'LOM': 10, 'ER': 15}

# Giorni di storico che la fonte serve davvero: oltre, un buco e' irrecuperabile e non deve far partire
# scarichi inutili. ER: get-time-series da' 2-3 giorni; VEN: l'XML di una stazione copre circa 48 ore.
SOURCE_MAX_DAYS = {'ER': 3, 'VEN': 2}

REGION_MODULE = {'VEN': 'meteo.fonti.veneto', 'BZ': 'meteo.fonti.altoadige', 'LOM': 'meteo.fonti.lombardia',
                 'ER': 'meteo.fonti.emilia_romagna'}

# Aria (AQ_*) e idrometria (PC_*): i loro fetcher scaricano gia' una finestra di piu' giorni, basta
# rieseguirli. code -> (modulo, argomento -r, cadenza min, coda massima in ore). PC_FVG e' a snapshot: non
# recupera il passato, ma riprende la serie.
# La coda massima segue la pubblicazione della fonte. Le reti AQ orarie le riscarica gia' ogni ora il cron:
# il recupero serve solo dopo un fermo lungo. AQ_ER pubblica una volta al giorno il giorno prima. AQ_TN lo
# pubblica solo nei giorni feriali: il lunedi' mattina l'ultimo valore e' di giovedi', e venerdi' e sabato
# non arrivano mai (un buco di 49 ore ogni fine settimana, da cui la cadenza di un giorno).
EXTRA = {
    'AQ_VEN': ('meteo.fonti.aria', 'VEN', 60, 30),   'AQ_LOM': ('meteo.fonti.aria', 'LOM', 60, 30),
    'AQ_BZ':  ('meteo.fonti.aria', 'BZ', 60, 30),    'AQ_TN':  ('meteo.fonti.aria', 'TN', 1440, 84),
    'AQ_ER':  ('meteo.fonti.aria', 'ER', 60, 48),
    'PC_TN':  ('meteo.fonti.pc', 'TN', 60, 6),       'PC_FVG': ('meteo.fonti.pc', 'FVG', 30, 6),
}

# serie di un sensore di BZ: fonti/altoadige.py chiede solo l'ultima lettura
BZ_TIMESERIES_URL = 'https://geoservices.buergernetz.bz.it/services/meteo/v1/timeseries'

# --- Gate: cerca un buco nell'archivio recente, solo dai file gia' presenti (niente rete)
def collect_archive_istanti(parse_dir, variables, days, station=None):
    ''' Unione degli istanti (YYYYMMDDHHMM) nell'archivio, nella finestra [ora-days, ora]; con station solo
        delle stazioni per cui station(codice) e' vero. '''
    floor = (comune.now_solar() - datetime.timedelta(days=days)).strftime('%Y%m%d%H%M')
    seen = set()
    for var in variables:
        for day, path in comune.day_files(os.path.join(parse_dir, var), var).items():
            if day < floor[:8]:
                continue
            for code, rec in comune.load_json(path).items():
                if station is None or station(code):
                    seen.update(ist for ist in rec.get('MISURE', {}).get('ISTANTE', []) if ist >= floor)
    return sorted(seen)

def biggest_gap_minutes(istanti):
    ''' Massimo intervallo (minuti) tra istanti consecutivi dell'unione; 0 con meno di due istanti. '''
    moments = [datetime.datetime.strptime(s, '%Y%m%d%H%M') for s in istanti]
    return max([(b - a).total_seconds() / 60.0 for a, b in zip(moments, moments[1:])], default=0.0)

def has_hole(parse_dir, variables, days, cadence_min, station=None, max_tail_h=6):
    ''' True se l'unione degli istanti d'archivio ha un buco > 3x cadenza (blackout). Conta anche il
        buco in coda (ultimo campione -> adesso) oltre max_tail_h ore, una soglia piu' larga per non
        scattare sui ritardi normali delle fonti. station: vedi collect_archive_istanti. '''
    ist = collect_archive_istanti(parse_dir, variables, days, station)
    if not ist:
        return True, 'archivio vuoto nella finestra'
    gap = biggest_gap_minutes(ist)
    tail = (comune.now_solar() - datetime.datetime.strptime(ist[-1], '%Y%m%d%H%M')).total_seconds() / 60.0
    if tail > max_tail_h * 60:
        return True, f'buco in coda {tail:.0f} min (ultimo campione vecchio)'
    if gap > 3 * cadence_min:
        return True, f'buco massimo {gap:.0f} min (> {3*cadence_min})'
    return False, f'continuo (buco max {gap:.0f} min)'

# --- Merge dei punti {var: {scode: [(istante, value)]}} nei file giornalieri
def flush_points(parse_dir, points, station_records, um_map):
    ''' Inserisce i punti mancanti (un istante gia' salvato tiene il suo valore) e aggiunge a
        stazioni.json le stazioni di station_records che non ha. Ritorna i punti inseriti. '''
    stazioni_path = os.path.join(parse_dir, 'stazioni.json')
    station_list = comune.load_json(stazioni_path)
    known = set(station_list)
    for sc, record in station_records.items():
        station_list.setdefault(sc, record)
    added = 0
    for var, per_scode in points.items():
        # un'unita' vuota della fonte ('') si salva null
        new_record = lambda sc, var=var: {'STAZIONE': station_list.get(sc, {'SCODE': sc}),
                                          'UM': um_map.get((var, sc)) or None,
                                          'MISURE': {'ISTANTE': [], 'VALORE': []}}
        added += comune.merge_readings(os.path.join(parse_dir, var), var, per_scode, new_record)
    if not os.path.exists(stazioni_path) or any(sc not in known for sc in station_list):
        comune.save_json(station_list, stazioni_path)
    return added

# Il blocco della regione e' <REG>/.lock, lo stesso che il cron prende con flock attorno agli scarichi
# (flock(2) in entrambi). Si prende solo mentre si scrive: un recupero e uno scarico che salvano insieme lo
# stesso file del giorno perderebbero le letture di uno dei due. Tenuto piu' di LOCK_WAIT secondi e' uno
# scarico appeso: la regione si salta, le altre si recuperano lo stesso.
LOCK_WAIT = 600
LOCK_POLL = 5

@contextlib.contextmanager
def region_lock(region):
    folder = comune.region_dir(region)
    os.makedirs(folder, exist_ok=True)                  # con un archivio nuovo la cartella non c'e' ancora
    with open(os.path.join(folder, '.lock'), 'a') as f:
        deadline = time.monotonic() + LOCK_WAIT
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > deadline:
                    raise TimeoutError(f"{region}/.lock occupato da piu' di {LOCK_WAIT} s")
                time.sleep(LOCK_POLL)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)

# --- Fonti storiche per regione -> points, station_records, um_map
def bz_pairs(mod):
    ''' Coppie (stazione, sensore, variabile) attive di Bolzano e unita' per (variabile, stazione). '''
    type2var = {ty: v for v, ty in mod.VARIABLES.items()}
    pairs, um_map = [], {}
    for r in comune.get_json(mod.SENSORS_URL, timeout=90):
        sc, ty = r.get('SCODE'), r.get('TYPE')
        var = type2var.get(ty)
        if var and sc:
            pairs.append((sc, ty, var))
            um_map[(var, sc)] = r.get('UNIT')
    return pairs, um_map

def bz_series(mod, sc, ty, d_from, d_to, timeout=60):
    ''' Letture di un sensore fra due giorni AAAAMMGG compresi, in ora solare. '''
    data = comune.get_json(BZ_TIMESERIES_URL,
                           {'station_code': sc, 'sensor_code': ty, 'output_format': 'JSON',
                            'date_from': d_from, 'date_to': d_to}, timeout=timeout)
    pts = []
    for reading in data:
        ist = mod.solar_moment(reading.get('DATE'))
        if ist is not None:
            pts.append((ist, reading.get('VALUE')))
    return pts

def fetch_bz(mod, days, debug=False):
    ''' Bolzano: /timeseries per ogni coppia (stazione, sensore) attiva. DATE e' CET/CEST. '''
    now = comune.now_solar()
    d_from, d_to = (now - datetime.timedelta(days=days)).strftime('%Y%m%d'), now.strftime('%Y%m%d')
    pairs, um_map = bz_pairs(mod)
    points = {}
    for i, (sc, ty, var) in enumerate(pairs):
        try:
            pts = bz_series(mod, sc, ty, d_from, d_to)
        except Exception as e:
            if debug:
                print(f'  BZ {sc}/{ty} skip: {e}')
            continue
        if pts:
            points.setdefault(var, {})[sc] = pts
        if debug and i % 100 == 0:
            print(f'  BZ {i}/{len(pairs)} coppie...')
    return points, {}, um_map

def fetch_er(mod, days, debug=False):
    ''' Emilia-Romagna: get-time-series per ogni stazione dell'API x variabile. t e' in ms UTC. '''
    registry = comune.load_json(os.path.join(mod.PARSE_DIR, 'stazioni.json'))
    stations = [sc for sc in registry if mod.api_station(sc)]
    floor = (comune.now_solar() - datetime.timedelta(days=days)).strftime('%Y%m%d%H%M')
    points, um_map = {}, {}
    for i, sc in enumerate(stations):
        for var in sorted(mod.VARIABLES):          # l'ordine decide quello di scrittura nei file del giorno
            desc, unit = mod.VARIABLES[var]
            conv = mod.VALUE_CONV.get(var)
            um_map[(var, sc)] = unit
            try:
                ts = comune.get_json(mod.API_URL + 'get-time-series',
                                     {'stazione': sc, 'variabile': desc}, timeout=45)
            except Exception:
                continue
            pts = []
            for e in ts:
                if not (isinstance(e, dict) and 't' in e and e.get('v') is not None):
                    continue
                ist = mod.solar_moment(int(e['t']))
                if ist < floor:
                    continue
                val = e['v']
                if conv is not None:
                    try:
                        val = conv(float(val))
                    except (TypeError, ValueError):
                        continue
                pts.append((ist, val))
            if pts:
                points.setdefault(var, {})[sc] = pts
        if debug and i % 100 == 0:
            print(f'  ER {i}/{len(stations)} stazioni...')
    return points, {}, um_map

def lom_registry(mod):
    sensors = {a.get('idsensore'): a
               for a in comune.get_json(mod.REGISTRY_URL, {'$limit': '10000'}, timeout=90)}
    return sensors, {tipo: v for v, tipo in mod.VARIABLES.items()}

def lom_rows(mod, t0, t1):
    ''' Righe Socrata con data in (t0, t1]: al massimo 4 ore, per stare sotto le 50000 righe. '''
    where = "data > '%s' AND data <= '%s'" % (t0.strftime('%Y-%m-%dT%H:%M:%S'),
                                              t1.strftime('%Y-%m-%dT%H:%M:%S'))
    return comune.get_json(mod.DATA_URL, {'$where': where, '$order': 'data', '$limit': '50000'}, timeout=90)

def lom_add(mod, sensors, type2var, rows, points, station_records, um_map):
    for r in rows:
        a = sensors.get(r.get('idsensore'))
        var = type2var.get(a.get('tipologia')) if a else None
        if var is None or r.get('idoperatore') != mod.OPERATORS.get(var, '1'):
            continue
        val = r.get('valore')
        if val is None or val in mod.SKIP_VALUES or (var == 'DVENTO' and val in mod.SKIP_DIR_VALUES):
            continue
        ist, sc = mod.compact_moment(r.get('data')), a.get('idstazione')
        if ist is None or sc is None:
            continue
        if sc not in station_records:
            station_records[sc] = {'SCODE': sc, 'NOME': a.get('nomestazione'),
                                   'LAT': mod.coordinate(a.get('lat')),
                                   'LON': mod.coordinate(a.get('lng')),
                                   'QUOTA': a.get('quota'), 'PROVINCIA': a.get('provincia')}
        um_map[(var, sc)] = a.get('unit_dimisura')
        points.setdefault(var, {}).setdefault(sc, []).append((ist, val))

def fetch_lom(mod, days, debug=False):
    ''' Lombardia: Socrata storico a chunk di 4h (<50000 righe/richiesta). `data` e' ora solare. '''
    sensors, type2var = lom_registry(mod)
    # Finestra ancorata all'ultimo timestamp del dataset, non all'orologio: il portale pubblica in
    # ritardo e l'ora di sistema perderebbe i dati piu' recenti.
    latest = comune.get_json(mod.DATA_URL, {'$select': 'data', '$order': 'data DESC', '$limit': '1'},
                             timeout=90)
    if latest:
        now = datetime.datetime.strptime(latest[0]['data'][:19], '%Y-%m-%dT%H:%M:%S')
    else:
        now = comune.now_solar().replace(microsecond=0)
    points, station_records, um_map = {}, {}, {}
    t0 = now - datetime.timedelta(days=days)
    while t0 < now:
        t1 = min(t0 + datetime.timedelta(hours=4), now)
        try:
            rows = lom_rows(mod, t0, t1)
        except Exception as e:
            if debug:
                print(f'  LOM chunk {t0} skip: {e}')
            t0 = t1
            continue
        lom_add(mod, sensors, type2var, rows, points, station_records, um_map)
        if debug:
            print(f'  LOM chunk {t0:%m-%d %H:%M}->{t1:%H:%M}: {len(rows)} righe')
        t0 = t1
    return points, station_records, um_map

# --- Storico lungo (--da): a blocchi in ordine di tempo, ognuno scritto e subito compresso (aperti, gli
# anni recuperati riempirebbero il disco prima della compressione notturna, che aspetta 8 giorni). Il file
# di avanzamento fa ripartire un giro interrotto dal primo blocco mancante.
STATE_PATH = os.path.join(comune.DATA, '.tracking', 'recover_storico.json')
PAUSE = 0.5                                                    # secondi fra due richieste

def patient(fn, *args):
    ''' fn(*args) con qualche ritentativo, sempre piu' distanziati: le fonti limitano le richieste e di
        notte la rete del Pi cade per una decina di minuti. '''
    for wait in (60, 120, 300, 600, 900, None):
        try:
            out = fn(*args)
            time.sleep(PAUSE)
            return out
        except Exception as e:
            if wait is None:
                raise
            print(f'  riprovo fra {wait} s: {e}', flush=True)
            time.sleep(wait)

def compress_days(parse_dir, variables, days):
    ''' Comprime i file dei giorni dati; il .json appena fuso contiene gia' il .json.gz di prima. '''
    oldest = (comune.now_solar() - datetime.timedelta(days=8)).strftime('%Y%m%d')
    for var in variables:
        for day in days:
            fn = os.path.join(parse_dir, var, var + '-' + day + '.json')
            if day >= oldest or not os.path.exists(fn):
                continue
            with open(fn, 'rb') as a, gzip.open(fn + '.gz.tmp', 'wb') as b:
                shutil.copyfileobj(a, b)
            os.replace(fn + '.gz.tmp', fn + '.gz')
            os.remove(fn)

def day_list(d0, d1):
    return [(d0 + datetime.timedelta(days=k)).strftime('%Y%m%d') for k in range((d1 - d0).days + 1)]

def quarters(start, end):
    d0 = start
    while d0 <= end:
        nxt = datetime.date(d0.year + (d0.month + 2) // 12, (d0.month + 2) % 12 + 1, 1)
        yield d0, min(nxt - datetime.timedelta(days=1), end)
        d0 = nxt

def load_state():
    return comune.load_json(STATE_PATH) or {}

def mark_done(state, key, added):
    ''' Riletto prima di scriverlo: due giri lunghi insieme (BZ e LOM) aggiornano lo stesso file. '''
    state.update(load_state())
    state[key] = added
    comune.save_json(state, STATE_PATH)

def backfill_bz(mod, start, end, state):
    ''' Bolzano: per trimestre e variabile una chiamata per sensore, poi scrittura. '''
    pairs, um_map = bz_pairs(mod)
    by_var = {}
    for sc, ty, var in pairs:
        by_var.setdefault(var, []).append((sc, ty))
    for q0, q1 in quarters(start, end):
        key = 'BZ ' + q0.strftime('%Y%m%d')
        if key in state:
            continue
        added, days = 0, day_list(q0, q1)
        for var, sensors in sorted(by_var.items()):
            per = {}
            for sc, ty in sensors:
                try:
                    pts = patient(bz_series, mod, sc, ty, days[0], days[-1], 180)
                except Exception as e:
                    print(f'  BZ {sc}/{ty} {key}: saltato ({e})', flush=True)
                    continue
                if pts:
                    per[sc] = pts
            with region_lock('BZ'):
                added += flush_points(mod.PARSE_DIR, {var: per}, {}, um_map)
                compress_days(mod.PARSE_DIR, [var], days)
        mark_done(state, key, added)
        print(f'[BZ] {days[0]}..{days[-1]}: {added} letture', flush=True)

def backfill_lom(mod, start, end, state):
    ''' Lombardia: un giorno alla volta, in sei richieste di 4 ore. '''
    sensors, type2var = lom_registry(mod)
    for day in day_list(start, end):
        key = 'LOM ' + day
        if key in state:
            continue
        points, station_records, um_map = {}, {}, {}
        t = datetime.datetime.strptime(day, '%Y%m%d')
        for k in range(6):
            t0, t1 = t + datetime.timedelta(hours=4 * k), t + datetime.timedelta(hours=4 * (k + 1))
            rows = patient(lom_rows, mod, t0, t1)
            lom_add(mod, sensors, type2var, rows, points, station_records, um_map)
        with region_lock('LOM'):
            added = flush_points(mod.PARSE_DIR, points, station_records, um_map)
            compress_days(mod.PARSE_DIR, list(points), [day])
        mark_done(state, key, added)
        print(f'[LOM] {day}: {added} letture', flush=True)

# --- Recupero per regione
def recover_snapshot_region(region, fetcher, days, force, debug):
    ''' Regioni a snapshot (BZ/ER/LOM): gate sul buco, poi fetch storico + merge. '''
    mod = importlib.import_module(REGION_MODULE[region])
    eff_days = min(days, SOURCE_MAX_DAYS.get(region, days))   # non oltre quanto serve la fonte
    station = mod.api_station if region == 'ER' else None      # le 'A_' di fonti/mare.py coprirebbero i buchi
    hole, why = has_hole(mod.PARSE_DIR, sorted(mod.VARIABLES), eff_days, CADENCE[region], station)
    print(f'[{region}] gate ({eff_days}gg): {why}')
    if not hole and not force:
        print(f'[{region}] nessun buco: salto (usa --force per scaricare comunque).')
        return
    print(f'[{region}] scarico lo storico ({eff_days} giorni) dalla fonte...')
    points, station_records, um_map = fetcher(mod, eff_days, debug=debug)
    n_pts = sum(len(pts) for per_scode in points.values() for pts in per_scode.values())
    with region_lock(region):
        added = flush_points(mod.PARSE_DIR, points, station_records, um_map)
    print(f'[{region}] punti recuperati e inseriti: {added}  (scaricati {n_pts})')

def recover_ven(days, force):
    ''' Veneto: dump giornaliero completo; richiama lo script con -date per ogni giorno che la fonte ha
        ancora. '''
    mod = importlib.import_module(REGION_MODULE['VEN'])
    eff_days = min(days, SOURCE_MAX_DAYS['VEN'])
    hole, why = has_hole(mod.PARSE_DIR, sorted(mod.VARIABLES), eff_days, CADENCE['VEN'])
    print(f'[VEN] gate ({eff_days}gg): {why}')
    if not hole and not force:
        print('[VEN] nessun buco: salto.')
        return
    today = comune.now_solar().date()
    for k in range(1, eff_days + 1):                   # da ieri all'indietro (oggi lo fa il run normale)
        d = today - datetime.timedelta(days=k)
        print(f'[VEN] recupero giorno {d} ...')
        with region_lock('VEN'):
            subprocess.run([sys.executable, '-m', mod.__name__, '-date', str(d.year), str(d.month),
                            str(d.day), '-c', 'no'], cwd=comune.CODE, check=False)

def recover_windowed(code, module, regarg, cadence, max_tail_h, days, force):
    ''' Aria/PC: gate sul buco; se c'e', riesegue il fetcher a finestra, che ricuce da solo. '''
    parse_dir = os.path.join(comune.region_dir(code), 'data-parsed')
    if not os.path.isdir(parse_dir):
        print(f'[{code}] nessun archivio: salto.')
        return
    variables = [d for d in os.listdir(parse_dir) if os.path.isdir(os.path.join(parse_dir, d))]
    hole, why = has_hole(parse_dir, variables, days, cadence, max_tail_h=max_tail_h)
    print(f'[{code}] gate: {why}')
    if not hole and not force:
        print(f'[{code}] nessun buco: salto.')
        return
    print(f'[{code}] ri-eseguo {module} -r {regarg} per ricucire...')
    subprocess.run([sys.executable, '-m', module, '-r', regarg], cwd=comune.CODE, check=False)

def main():
    ap = argparse.ArgumentParser(description='Riempimento buchi (blackout) dallo storico delle fonti.')
    ap.add_argument('-r', '--region', default='all', help='all/VEN/BZ/ER/LOM/AQ_*/PC_*')
    ap.add_argument('--days', type=int, default=7, help='profondita\' massima del recupero (giorni)')
    ap.add_argument('--force', action='store_true', help='ignora il gate e scarica comunque')
    ap.add_argument('--debug', action='store_true')
    ap.add_argument('--da', help='storico lungo (BZ, LOM) dal giorno AAAA-MM-GG, a blocchi')
    ap.add_argument('--a', help='fino al giorno AAAA-MM-GG compreso (default: ieri)')
    args = ap.parse_args()

    if args.da:
        day = lambda s: datetime.datetime.strptime(s, '%Y-%m-%d').date()
        start = day(args.da)
        end = day(args.a) if args.a else comune.now_solar().date() - datetime.timedelta(days=1)
        state = load_state()
        for region in [r.upper() for r in args.region.split(',')]:
            backfill = {'BZ': backfill_bz, 'LOM': backfill_lom}.get(region)
            if backfill is None:
                print(f'[{region}] nessuno storico lungo: solo BZ e LOM.')
                continue
            backfill(importlib.import_module(REGION_MODULE[region]), start, end, state)
        return

    fetchers = {'BZ': fetch_bz, 'ER': fetch_er, 'LOM': fetch_lom}
    if args.region.lower() == 'all':
        order = ['VEN', 'BZ', 'ER', 'LOM'] + list(EXTRA)
    else:
        order = [args.region.upper()]

    for region in order:
        print('\n' + '=' * 70 + f'\n{region}\n' + '=' * 70)
        try:
            if region in EXTRA:
                module, regarg, cadence, max_tail_h = EXTRA[region]
                recover_windowed(region, module, regarg, cadence, max_tail_h, args.days, args.force)
            elif region == 'VEN':
                recover_ven(args.days, args.force)
            elif region in fetchers:
                recover_snapshot_region(region, fetchers[region], args.days, args.force, args.debug)
            elif region in ('TN', 'FVG'):
                print(f'[{region}] la fonte non espone storico multi-giorno: nessun recupero possibile.')
            else:
                print('Regione sconosciuta: ' + region)
        except Exception as e:
            print(f'[{region}] ERRORE: {e}')

if __name__ == '__main__':
    main()
