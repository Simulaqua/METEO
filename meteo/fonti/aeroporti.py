#!/usr/bin/env python3
# aeroporti.py - i bollettini METAR degli aeroporti e delle stazioni dell'Aeronautica nelle nostre
# regioni (AERO), dal servizio pubblico dell'aviazione americana (aviationweather.gov): anonimo, ogni
# 30 minuti (le basi militari e le cime ogni ora), 10-25 minuti dopo l'osservazione. Ogni giro legge le
# ultime 3 ore.
#   GET /api/data/metar?ids=LIPZ,...&hours=3&format=json
#   -> [{icaoId, obsTime (UTC, secondi), temp, dewp (°C interi), wdir (gradi o 'VRB'), wspd, wgst (nodi),
#        altim (QNH, hPa), visib (miglia, '6+'), cover, clouds: [{cover, base (piedi)}], wxString, rawOb}]
# La visibilita' si legge dal bollettino, in metri. Nuvolosita' e tipo di precipitazione vanno nelle scale
# di OSMER (FVG); il bollettino intero resta in METAR.
# Uso: python3 -m meteo.fonti.aeroporti [--debug]
import argparse
import datetime
import re

from meteo import comune

API_URL = 'https://aviationweather.gov/api/data/metar'
# nome, comune (dove e' certo) e provincia
AIRPORTS = {
    'LIPZ': ('Venezia Tessera', 'Venezia', 'VE'),
    'LIPH': ('Treviso', 'Treviso', 'TV'),
    'LIPS': ('Istrana', 'Istrana', 'TV'),
    'LIPU': ('Padova', 'Padova', 'PD'),
    'LIPX': ('Verona Villafranca', None, 'VR'),
    'LIMC': ('Milano Malpensa', None, 'VA'),
    'LIML': ('Milano Linate', None, 'MI'),
    'LIME': ('Bergamo Orio al Serio', 'Orio al Serio', 'BG'),
    'LIPO': ('Brescia Montichiari', 'Montichiari', 'BS'),
    'LIPL': ('Ghedi', 'Ghedi', 'BS'),
    'LIPE': ('Bologna', 'Bologna', 'BO'),
    'LIMP': ('Parma', 'Parma', 'PR'),
    'LIMS': ('Piacenza San Damiano', None, 'PC'),
    'LIPK': ('Forlì', 'Forlì', 'FC'),
    'LIPC': ('Cervia', 'Cervia', 'RA'),
    'LIPR': ('Rimini', 'Rimini', 'RN'),
    'LIVC': ('Monte Cimone', None, 'MO'),
    'LIMF': ('Torino Caselle', 'Caselle Torinese', 'TO'),
    'LIMA': ('Torino Aeritalia', None, 'TO'),
    'LIMK': ('Bric della Croce', None, 'TO'),
    'LIMN': ('Cameri', 'Cameri', 'NO'),
    'LIMZ': ('Cuneo Levaldigi', 'Savigliano', 'CN'),
    'LIMJ': ('Genova', 'Genova', 'GE'),
    'LIMG': ('Albenga', None, 'SV'),
    'LIQW': ('Sarzana Luni', 'Sarzana', 'SP'),
    'LIPQ': ('Trieste Ronchi dei Legionari', 'Ronchi dei Legionari', 'GO'),
    'LIPA': ('Aviano', 'Aviano', 'PN'),
    'LIPI': ('Rivolto', 'Codroipo', 'UD'),
    'LIPB': ('Bolzano', 'Bolzano', 'BZ'),
    'LIVP': ('Paganella', None, 'TN'),
}
UNITS = {'TEMP': '°C', 'TDEW': '°C', 'DVENTO': '°', 'VVENTO': 'm/s', 'VVENTOMAX': 'm/s', 'PRESS': 'hPa',
         'VISIB': 'm', 'BASENUBI': 'm', 'CLOUDINESS': None, 'PREC_TYPE': None, 'METAR': None}
KNOT = 0.514444
# scala OSMER: 1 sereno .. 5 coperto (VV = cielo invisibile)
CLOUDINESS = {'CAVOK': 1, 'CLR': 1, 'SKC': 1, 'NSC': 1, 'NCD': 1, 'FEW': 2, 'SCT': 3, 'BKN': 4, 'OVC': 5,
              'OVX': 5, 'VV': 5}
LIQUID = ('RA', 'DZ', 'UP')
SOLID = ('SN', 'SG', 'PL', 'GS', 'GR', 'IC')


def visibility(raw, visib):
    """In metri: dal bollettino (il primo gruppo di 4 cifre, 9999 = 10 km o piu'; CAVOK 10 km), se no dalle
    miglia di NOAA ('6+' = 10 km)."""
    for token in (raw or '').split()[2:]:
        if token == 'CAVOK':
            return 10000
        if re.fullmatch(r'\d{4}(NDV)?', token):
            return 10000 if token[:4] == '9999' else int(token[:4])
    if visib == '6+':
        return 10000
    miles = comune.to_float(visib)
    return None if miles is None else int(round(miles * 1609.344, -2))


def prec_type(wx):
    """Scala OSMER: 0 niente, 1 pioggia, 2 pioggia e neve, 3 neve o grandine. I fenomeni VC, nei dintorni,
    non contano."""
    liquid = solid = False
    for group in (wx or '').split():
        if group.startswith('VC'):
            continue
        g = group.lstrip('+-')
        codes = [g[i:i + 2] for i in range(0, len(g), 2)]
        liquid = liquid or any(c in LIQUID for c in codes)
        solid = solid or any(c in SOLID for c in codes)
    return 2 if liquid and solid else 3 if solid else 1 if liquid else 0


def cloudiness(cover):
    return CLOUDINESS.get(cover)


def cloud_base(clouds):
    """La base dello strato piu' basso, in metri."""
    bases = [c['base'] for c in clouds or [] if c.get('cover') in ('FEW', 'SCT', 'BKN', 'OVC')
             and comune.to_float(c.get('base')) is not None]
    return int(round(min(bases) * 0.3048, -1)) if bases else None


def parse(records):
    """Le stazioni {icao: {...}} e le letture {var: {icao: [(istante, valore)]}} dei nostri aeroporti."""
    stations, readings = {}, {}
    for r in records:
        icao = r.get('icaoId')
        if icao not in AIRPORTS or r.get('obsTime') is None:
            continue
        name, town, prov = AIRPORTS[icao]
        stations[icao] = {'NOME': name, 'COMUNE': town, 'PROVINCIA': prov,
                          'LAT': r.get('lat'), 'LON': r.get('lon'), 'QUOTA': r.get('elev')}
        moment = comune.utc_to_solar(datetime.datetime.utcfromtimestamp(r['obsTime']))
        speed = comune.to_float(r.get('wspd'))
        gust = comune.to_float(r.get('wgst'))
        direction = comune.to_float(r.get('wdir'))
        values = {
            'TEMP': comune.to_float(r.get('temp')),
            'TDEW': comune.to_float(r.get('dewp')),
            'DVENTO': direction if speed else None,             # calma o 'VRB': senza direzione
            'VVENTO': None if speed is None else round(speed * KNOT, 1),
            'VVENTOMAX': None if gust is None else round(gust * KNOT, 1),
            'PRESS': comune.to_float(r.get('altim')),
            'VISIB': visibility(r.get('rawOb'), r.get('visib')),
            'CLOUDINESS': cloudiness(r.get('cover')),
            'BASENUBI': cloud_base(r.get('clouds')),
            'PREC_TYPE': prec_type(r.get('wxString')),
            'METAR': r.get('rawOb'),
        }
        for var, value in values.items():
            if value is not None:
                readings.setdefault(var, {}).setdefault(icao, []).append((moment, value))
    return stations, readings


def main():
    ap = argparse.ArgumentParser(description='Bollettini METAR degli aeroporti (aviationweather.gov).')
    ap.add_argument('--debug', action='store_true')
    args = ap.parse_args()
    print('\n=== AERO (METAR) %s ===' % datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
    try:
        r = comune.get(API_URL, params={'ids': ','.join(sorted(AIRPORTS)), 'hours': 3, 'format': 'json'})
        r.raise_for_status()
        stations, readings = parse(r.json() if r.content.strip() else [])
        if args.debug:
            print('  aeroporti=%d letture=%s' % (len(stations), {v: sum(map(len, per.values()))
                                                                for v, per in readings.items()}))
        comune.write_parsed('AERO', stations, readings, UNITS)
    except Exception as e:
        print('[AERO] ERRORE: ' + str(e))


if __name__ == '__main__':
    main()
