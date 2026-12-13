#!/usr/bin/env python3
# meteonetwork.py - le stazioni amatoriali di MeteoNetwork (MNW) nelle nostre regioni, dal servizio
# nazionale ItaliaMeteo (MeteoHub): anonimo, licenza CC BY 4.0 (MeteoNetwork OdV), valori orari che arrivano
# 20-30 minuti dopo l'ora; senza login solo gli ultimi giorni. Ogni giro legge le ultime 6 ore.
#   GET /api/observations?q=reftime: >=AAAA-MM-GG hh:mm,<=...;product:B12101 or ...;license:CCBY_COMPLIANT
#       &networks=mnw&lonmin=..&latmin=..&lonmax=..&latmax=..
#   -> {data: [{stat: {lat, lon, details: [{var: 'B01019', val: 'vnt012'}]},
#               prod: [{var, lev, trange, val: [{val, ref (UTC), rel}]}]}]}
# Le stazioni hanno come nome solo un codice: sigla della regione e numero. Il nome del centro abitato e il
# comune vengono da OpenStreetMap (Nominatim, una richiesta al secondo), una volta per stazione, poche per
# giro; la quota del terreno dal modello SRTM 30 m (OpenTopoData, 100 punti per richiesta).
# Uso: python3 -m meteo.fonti.meteonetwork [--debug]
import argparse
import datetime
import os
import time

from meteo import comune

API_URL = 'https://meteohub.agenziaitaliameteo.it/api/observations'
NOMINATIM_URL = 'https://nominatim.openstreetmap.org/reverse'
ELEVATION_URL = 'https://api.opentopodata.org/v1/srtm30m'
BBOX = {'lonmin': 6.6, 'latmin': 43.7, 'lonmax': 14.0, 'latmax': 47.1}
# le sigle delle nostre regioni: Veneto, Emilia-Romagna, Lombardia, Piemonte, Friuli V.G., Liguria,
# Trentino-Alto Adige
PREFIXES = ('vnt', 'ero', 'lmb', 'pmn', 'fvg', 'lig', 'trn')
PRODUCTS = {'B12101': 'TEMP', 'B13003': 'UMID', 'B13011': 'PREC', 'B11001': 'DVENTO', 'B11002': 'VVENTO',
            'B14198': 'RADSOL'}
UNITS = {'TEMP': '°C', 'UMID': '%', 'PREC': 'mm', 'DVENTO': '°', 'VVENTO': 'm/s', 'RADSOL': 'W/m²'}
HOURS = 6
NAMES_PER_RUN = 40
PARSE_DIR = os.path.join(comune.region_dir('MNW'), 'data-parsed')


def query(now_utc):
    since = (now_utc - datetime.timedelta(hours=HOURS)).strftime('%Y-%m-%d %H:%M')
    q = 'reftime: >=%s,<=%s;product:%s;license:CCBY_COMPLIANT' % (
        since, now_utc.strftime('%Y-%m-%d %H:%M'), ' or '.join(PRODUCTS))
    return dict(q=q, networks='mnw', **BBOX)


def parse(answer):
    """Le stazioni delle nostre regioni {codice: {LAT, LON}} e le letture {var: {codice: [(istante,
    valore)]}}; i valori scartati dal controllo di ItaliaMeteo (rel 0) restano fuori."""
    stations, readings = {}, {}
    for item in answer.get('data') or []:
        stat = item.get('stat') or {}
        code = next((d.get('val') for d in stat.get('details') or [] if d.get('var') == 'B01019'), None)
        if not code or not code.startswith(PREFIXES):
            continue
        stations[code] = {'LAT': stat.get('lat'), 'LON': stat.get('lon')}
        for prod in item.get('prod') or []:
            var = PRODUCTS.get(prod.get('var'))
            accumulated = str(prod.get('trange', '')).startswith('1,')
            if not var or accumulated != (var == 'PREC'):
                continue
            for v in prod.get('val') or []:
                x = comune.to_float(v.get('val'))
                if x is None or v.get('rel') == 0:
                    continue
                if var == 'TEMP':
                    x = round(x - 273.15, 2)                    # kelvin
                moment = comune.utc_to_solar(datetime.datetime.strptime(v['ref'][:16], '%Y-%m-%dT%H:%M'))
                readings.setdefault(var, {}).setdefault(code, []).append((moment, x))
    return stations, readings


def place(town_answer, spot_answer):
    """(nome, comune, provincia) dalle due risposte di Nominatim: il comune (zoom 10: in Italia un oggetto di
    rango 16) e il centro abitato del punto (zoom 14), che per le frazioni non e' il comune."""
    town = town_answer.get('name') if town_answer.get('place_rank') == 16 else None
    address = spot_answer.get('address') or {}
    spot = next((address[k] for k in ('city', 'town', 'village', 'hamlet') if address.get(k)), None)
    iso = address.get('ISO3166-2-lvl6') or (town_answer.get('address') or {}).get('ISO3166-2-lvl6') or ''
    return spot or town, town, iso.rpartition('-')[2] or None                # 'IT-VE' -> 'VE'


def lookup(lat, lon, zoom):
    r = comune.get(NOMINATIM_URL, params={'format': 'jsonv2', 'lat': lat, 'lon': lon, 'zoom': zoom,
                                          'addressdetails': 1, 'accept-language': 'it'})
    r.raise_for_status()
    return r.json()


def name_stations(stations, registry, budget=NAMES_PER_RUN, find=lookup):
    """Copia in stations nome, comune e provincia gia' cercati (registry = stazioni.json; comune None =
    cercato senza esito); per le altre stazioni ne cerca al massimo budget, con una richiesta al secondo.
    Un nome gia' preso si distingue col codice. Ritorna quante stazioni ha cercato."""
    taken = {r.get('NOME') for r in registry.values()}
    named = 0
    for code in sorted(stations):
        meta, known = stations[code], registry.get(code) or {}
        if 'COMUNE' in known:
            meta.update({k: known.get(k) for k in ('NOME', 'COMUNE', 'PROVINCIA')})
            continue
        meta['NOME'] = code
        if named >= budget:
            continue
        try:
            answers = []
            for zoom in (10, 14):
                if named or answers:
                    time.sleep(1.1)                             # regole d'uso di Nominatim
                answers.append(find(meta['LAT'], meta['LON'], zoom))
        except Exception as e:
            print('WARN: nomi sospesi (%s)' % e)
            budget = 0
            continue
        named += 1
        name, town, prov = place(*answers)
        if name in taken:
            name = '%s (%s)' % (name, code)
        meta.update({'NOME': name or code, 'COMUNE': town, 'PROVINCIA': prov})
        taken.add(meta['NOME'])
    return named


def lookup_altitudes(points):
    r = comune.get(ELEVATION_URL, params={'locations': '|'.join('%.5f,%.5f' % p for p in points)})
    r.raise_for_status()
    return [x.get('elevation') for x in r.json().get('results') or []]


def add_altitudes(stations, registry, fetch=lookup_altitudes):
    """Copia le quote gia' cercate (None = senza esito); per le altre stazioni le chiede 100 alla volta, una
    richiesta al secondo. Ritorna quante stazioni ha cercato."""
    todo = []
    for code in sorted(stations):
        known = registry.get(code) or {}
        if 'QUOTA' in known:
            stations[code]['QUOTA'] = known['QUOTA']
        else:
            todo.append(code)
    done = 0
    for i in range(0, len(todo), 100):
        batch = todo[i:i + 100]
        try:
            if i:
                time.sleep(1.1)                                 # regole d'uso di OpenTopoData
            heights = fetch([(stations[c]['LAT'], stations[c]['LON']) for c in batch])
        except Exception as e:
            print('WARN: quote sospese (%s)' % e)
            break
        for code, h in zip(batch, heights):
            stations[code]['QUOTA'] = None if h is None else int(round(h))
            done += 1
    return done


def main():
    ap = argparse.ArgumentParser(description='Stazioni amatoriali MeteoNetwork (ItaliaMeteo).')
    ap.add_argument('--debug', action='store_true')
    args = ap.parse_args()
    print('\n=== MNW (MeteoNetwork) %s ===' % datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
    try:
        stations, readings = parse(comune.get_json(API_URL, params=query(datetime.datetime.utcnow())))
        registry = comune.load_json(os.path.join(PARSE_DIR, 'stazioni.json'))
        named = name_stations(stations, registry)
        heights = add_altitudes(stations, registry)
        if args.debug:
            counts = {v: sum(map(len, per.values())) for v, per in readings.items()}
            print('  stazioni=%d nomi=%d quote=%d letture=%s' % (len(stations), named, heights, counts))
        comune.write_parsed('MNW', stations, readings, UNITS)
    except Exception as e:
        print('[MNW] ERRORE: ' + str(e))


if __name__ == '__main__':
    main()
