#!/usr/bin/env python3
# invasi.py - invasi artificiali (dighe) con API anonima, ognuno come regione a sé (INV_<sigla>).
# INV_ER = Romagna Acque: un JSON con la diga di RIDRACOLI (timestamp direttaDt+direttaOra in ora civile,
# aggiornato ogni 30-60 min) e la traversa del CONCA (senza timestamp proprio: usa quello generale).
# Livelli in m (Ridracoli = quota s.l.m.), volumi in Mm³. Una lettura per giro: il merge per istante evita
# i doppioni. Sul coronamento di Ridracoli anche il meteo orario della diga (le misure «D» della pagina di
# Romagna Acque, con data e ora proprie): la pioggia arriva cumulata da mezzanotte e si archivia la caduta
# dalla lettura precedente, che resta in INV_ER/pioggia_diga.json. Le altre tre serie (S, C, L) restano
# fuori: sono altri posti, senza nome né posizione.
# Uso: python3 -m meteo.fonti.invasi [-r ER|all] [--debug]
import argparse
import datetime
import os

from meteo import comune

DATA_URL = 'https://www.romagnacque.it/datidiretta/index2.php'
RAIN_STATE = os.path.join(comune.region_dir('INV_ER'), 'pioggia_diga.json')


def rain_since_last(total, day, moment):
    """Pioggia dalla lettura precedente, data la cumulata del giorno; None alla prima lettura o se l'ora è già
    stata letta. Una cumulata più bassa della precedente vuol dire che è ripartita da zero."""
    last = comune.load_json(RAIN_STATE)
    comune.save_json({'giorno': day, 'istante': moment, 'cumulata': total}, RAIN_STATE)
    if not last or last.get('istante') == moment:
        return None
    previous = last.get('cumulata') if last.get('giorno') == day else 0.0
    return total - previous if previous is not None and total >= previous else total


def download(debug=False):
    """Stazioni, letture (variabile -> {sigla -> [(istante, valore), ...]}) e unità di misura."""
    d = comune.get_json(DATA_URL)
    try:
        dt = datetime.datetime.strptime(str(d.get('direttaDt')) + ' ' + str(d.get('direttaOra')),
                                        '%d/%m/%Y %H:%M')
    except (ValueError, TypeError):
        raise RuntimeError('timestamp direttaDt/direttaOra assente o illeggibile')
    moment = comune.civil_to_solar(dt)
    stations, readings, units = {}, {}, {}

    def put(code, var, unit, value, at=None):
        value = comune.to_float(value)
        if value is None:
            return
        readings.setdefault(var, {}).setdefault(code, []).append((at or moment, round(value, 3)))
        units[var] = unit

    # Ridracoli: il livello è la quota assoluta s.l.m.; la posizione è il coronamento (OpenStreetMap)
    stations['RIDRACOLI'] = {'NOME': 'Diga di Ridracoli', 'LAT': 43.87328, 'LON': 11.83642}
    put('RIDRACOLI', 'LIVLAGO', 'm', d.get('livelloInvaso'))
    volume = comune.to_float(d.get('volumeInvaso'))
    put('RIDRACOLI', 'VOLINVASO', 'Mm³', volume / 1e6 if volume is not None else None)
    put('RIDRACOLI', 'AFFLUSSO', 'm³/s', d.get('apporto'))
    put('RIDRACOLI', 'DEFLUSSO', 'm³/s', d.get('deflusso'))
    put('RIDRACOLI', 'TEMPACQUA', '°C', d.get('temperaturaAcqua'))
    meteo = d.get('idrometeoRidraccoli') or {}
    try:
        when = datetime.datetime.strptime('%s %s' % (meteo.get('dt'), meteo.get('ora')), '%d/%m/%Y %H:%M')
    except (ValueError, TypeError):
        when = None
    if when:
        at = comune.civil_to_solar(when)
        put('RIDRACOLI', 'TEMP', '°C', meteo.get('DtemperaturaAria'), at)
        put('RIDRACOLI', 'UMID', '%', meteo.get('Dumidita'), at)
        wind = comune.to_float(meteo.get('DvelocitaVento'))
        put('RIDRACOLI', 'VVENTO', 'm/s', wind / 3.6 if wind is not None else None, at)
        put('RIDRACOLI', 'PRESS', 'hPa', meteo.get('DpressioneAtmosferica'), at)
        total = comune.to_float(meteo.get('DpioggiaGiornaliera'))
        if total is not None:
            put('RIDRACOLI', 'PREC', 'mm', rain_since_last(total, when.strftime('%Y%m%d'), at), at)
    # Conca: coordinate approssimative
    conca = d.get('concaDati') or {}
    if conca:
        stations['CONCA'] = {'NOME': 'Invaso del Conca', 'LAT': 43.9400, 'LON': 12.6720}
        put('CONCA', 'LIVLAGO', 'm', conca.get('livello'))
        volume = comune.to_float(conca.get('volume'))
        put('CONCA', 'VOLINVASO', 'Mm³', volume / 1e6 if volume is not None else None)
        put('CONCA', 'AFFLUSSO', 'm³/s', conca.get('apporto'))
        put('CONCA', 'DEFLUSSO', 'm³/s', conca.get('portataus'))
    with_data = {code for per_station in readings.values() for code in per_station}
    stations = {code: meta for code, meta in stations.items() if code in with_data}
    if debug:
        for var, per_station in sorted(readings.items()):
            for code, points in per_station.items():
                print('  %-10s %-9s %s' % (code, var, points[-1]))
    return stations, readings, units


SOURCES = {'ER': ('INV_ER', download)}


def main():
    ap = argparse.ArgumentParser(description='Invasi artificiali (dighe) con API pubblica anonima.')
    ap.add_argument('-r', '--region', default='all', help='ER/all')
    ap.add_argument('--debug', action='store_true')
    args = ap.parse_args()
    print('\n=== INVASI (Romagna Acque) %s ===' %
          datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
    regions = list(SOURCES) if args.region.lower() == 'all' else [args.region.upper()]
    for reg in regions:
        if reg not in SOURCES:
            print('Gestore invasi non disponibile: ' + reg)
            continue
        code, fetch = SOURCES[reg]
        try:
            stations, readings, units = fetch(debug=args.debug)
            comune.write_parsed(code, stations, readings, units)
        except Exception as e:
            print('[%s] ERRORE: %s' % (reg, e))


if __name__ == '__main__':
    main()
