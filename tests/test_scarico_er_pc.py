# Prove di dati_pc.py, dati_emilia_romagna.py e recover.py su risposte finte, senza rete: i casi che le
# risposte registrate di test_scarico.py non hanno.
#   /usr/bin/python3 -m unittest tests.test_scarico_er_pc -v
import contextlib
import datetime
import fcntl
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock

import requests

import comune
import dati_emilia_romagna as er
import dati_pc
import dati_veneto
import recover


class ProtezioneCivileFvg(unittest.TestCase):
    """dati_pc.py, rete FVG: una stazione (Udine, id 558) con un sensore di temperatura."""

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        patcher = mock.patch.object(comune, 'BASE', self.folder)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.asked = []

    def api(self, measures, alt=91.0, stations=None, broken=()):
        """L'API finta; i percorsi in broken falliscono come la rete."""
        if stations is None:
            stations = [{'id': 558, 'name': 'Udine S+M', 'alt': alt}]
        answers = {'/stations': {'stations': stations},
                   '/stations/558/sensors': {'sensors': [{'id': 7, 'code': 'T'}]},
                   '/measures/latest': {'measures': measures}}

        def get_json(url, *args, **kwargs):
            path = url[len(dati_pc.FVG_API):]
            self.asked.append(path)
            if path in broken:
                raise requests.ConnectionError(path)
            return answers[path]
        return mock.patch.object(comune, 'get_json', side_effect=get_json)

    @staticmethod
    def measure(dt, value):
        return {'station_name': 'Udine S+M', 'station_id': 558, 'sensor_id': 7, 'lat': 46.035204,
                'lon': 13.226687, 'dt': dt, 'value': value}

    def test_dt_in_utc(self):
        # il dt della fonte è UTC: la PC di Udine segna alle 07:00 il 9,4 che OSMER (UDI) segna alle 08:00
        # solari. In ora solare è dt + 1 h, d'estate come d'inverno
        measures = [self.measure('2026-11-18 07:00:00', 9.4), self.measure('2026-07-12 18:15:00', 25.1)]
        with self.api(measures):
            _, readings, _ = dati_pc.download_fvg()['PC_FVG']
        self.assertEqual(readings['TEMP']['FVG558'], [('202611180800', 9.4), ('202607121915', 25.1)])

    def test_quota_dalle_stazioni(self):
        # la quota di /stations entra nell'anagrafica (serve alla pressione al livello del mare) e resta in
        # cache con la mappa dei sensori: il giro dopo chiede solo le misure
        for _ in range(2):
            with self.api([self.measure('2026-11-18 07:00:00', 9.4)]):
                stations, _, _ = dati_pc.download_fvg()['PC_FVG']
            self.assertEqual(stations['FVG558']['QUOTA'], 91.0)
        self.assertEqual(self.asked,
                         ['/stations', '/stations/558/sensors', '/measures/latest', '/measures/latest'])

    def test_quota_zero_non_nota(self):
        # la fonte dà quota 0.0 alle stazioni di cui non la sa, anche al Passo della Mauria (1298 m): con
        # quota 0 la pressione al mare sarebbe quella della stazione
        with self.api([self.measure('2026-11-18 07:00:00', 9.4)], alt=0.0):
            stations, _, _ = dati_pc.download_fvg()['PC_FVG']
        self.assertNotIn('QUOTA', stations['FVG558'])

    def test_quota_con_la_cache_dei_soli_sensori(self):
        # una cache con i soli sensori si completa con le quote, senza richiedere i sensori di ogni stazione
        comune.save_json({'7': 'T'}, os.path.join(self.folder, 'PC_FVG', 'sensors_map.json'))
        with self.api([self.measure('2026-11-18 07:00:00', 9.4)]):
            stations, readings, _ = dati_pc.download_fvg()['PC_FVG']
        self.assertEqual(self.asked, ['/stations', '/measures/latest'])
        self.assertEqual(stations['FVG558']['QUOTA'], 91.0)
        self.assertEqual(readings['TEMP']['FVG558'], [('202611180800', 9.4)])

    def test_mappa_vuota_non_salvata(self):
        # /stations risponde ma i sensori no (la rete che cade, un 429): salvata, la mappa vuota fermerebbe
        # PC_FVG per sempre. Non si salva e il giro dopo la ricostruisce
        cache = os.path.join(self.folder, 'PC_FVG', 'sensors_map.json')
        latest = [self.measure('2026-11-18 07:00:00', 9.4)]
        with self.api(latest, broken={'/stations/558/sensors'}), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            _, readings, _ = dati_pc.download_fvg()['PC_FVG']
        self.assertEqual(readings, {})
        self.assertIn('[PC_FVG] ERRORE: ', output.getvalue())
        self.assertFalse(os.path.exists(cache))
        with self.api(latest):
            _, readings, _ = dati_pc.download_fvg()['PC_FVG']
        self.assertEqual(readings['TEMP']['FVG558'], [('202611180800', 9.4)])

    def test_stazioni_vuote_non_salvate(self):
        # lo stesso per un elenco delle stazioni vuoto: con la cache dei soli sensori le quote resterebbero
        # vuote per sempre
        cache = os.path.join(self.folder, 'PC_FVG', 'sensors_map.json')
        comune.save_json({'7': 'T'}, cache)
        latest = [self.measure('2026-11-18 07:00:00', 9.4)]
        with self.api(latest, stations=[]), contextlib.redirect_stdout(io.StringIO()) as output:
            stations, readings, _ = dati_pc.download_fvg()['PC_FVG']
        self.assertNotIn('QUOTA', stations['FVG558'])
        self.assertEqual(readings['TEMP']['FVG558'], [('202611180800', 9.4)])
        self.assertIn('[PC_FVG] ERRORE: ', output.getvalue())
        self.assertEqual(comune.load_json(cache), {'7': 'T'})
        with self.api(latest):
            stations, _, _ = dati_pc.download_fvg()['PC_FVG']
        self.assertEqual(stations['FVG558']['QUOTA'], 91.0)


class Piemonte(unittest.TestCase):
    """dati_pc.py, rete PIE: anagrafica e misure finte, uno scarico scrive PIE e PC_PIE."""

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        patcher = mock.patch.object(comune, 'BASE', self.folder)
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def station(code, river, zero):
        return {'station_code': code, 'name': 'STAZIONE ' + code, 'lat': 45.0, 'lng': 7.6,
                'river_name': river, 'municipality': 'COMUNE ' + code, 'hydrometric_zero': zero}

    def run_pie(self, registry, records):
        """Un giro di download_pie e scrittura; restituisce gli zeri idrometrici scritti in PIE e PC_PIE e le
        stazioni di PC_PIE."""
        answers = {'/pie_anag': registry, '/data_pie': {'data': records, 'total_pages': 1}}
        get_json = lambda url, *args, **kwargs: answers[url[len(dati_pc.PIE_BASE):]]
        with mock.patch.object(comune, 'get_json', side_effect=get_json), \
                contextlib.redirect_stdout(io.StringIO()):
            regions = dati_pc.download_pie()
            for code, (stations, readings, units) in regions.items():
                comune.write_parsed(code, stations, readings, units, days=None)
        zeros = [comune.load_json(os.path.join(self.folder, region, 'zero_idrometrici.json'))
                 for region in ('PIE', 'PC_PIE')]
        return zeros, regions['PC_PIE'][0]

    @staticmethod
    def level(code, value):
        return {'station_code': code, 'date': '2026-11-04T10:00:00+01:00', 'hydrometric_level': value}

    def test_zero_non_numerico(self):
        # uno zero idrometrico 'nan' non fa della stazione un idrometro: niente zero NaN nei file né in PC_PIE
        registry = [self.station('001', 'PO', 205.123), self.station('004', 'SESIA', 'nan')]
        (pie, pc_pie), po_stations = self.run_pie(registry, [self.level('001', 1.2), self.level('004', 0.8)])
        self.assertEqual(pie, {'PIE001': {'zero': 205.123}})
        self.assertEqual(pc_pie, {'PIE001': {'zero': 205.123}})
        self.assertEqual(sorted(po_stations), ['PIE001'])

    def test_zeri_di_tutti_gli_idrometri(self):
        # un idrometro senza letture nella finestra (muto da 7 ore) tiene il suo zero: senza, il sito
        # mostrerebbe il livello relativo in m invece della quota
        registry = [self.station('001', 'PO', 205.123), self.station('002', 'DORA', '210.5'),
                    self.station('003', '-', None)]
        records = [self.level('001', 1.2),
                   {'station_code': '003', 'date': '2026-11-04T10:00:00+01:00', 'air_temperature': 5.0}]
        (pie, pc_pie), _ = self.run_pie(registry, records)
        expected = {'PIE001': {'zero': 205.123}, 'PIE002': {'zero': 210.5}}
        self.assertEqual(pie, expected)
        self.assertEqual(pc_pie, expected)


class Aipo(unittest.TestCase):
    """dati_pc.py, rete PO: la stazione 1 ha un livello, la 2 solo la pioggia."""

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        patcher = mock.patch.object(comune, 'BASE', self.folder)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.elements = {'1': [{'measUnit': 'm', 'elementName': 'Water Level', 'elementId': 101}],
                         '2': [{'measUnit': 'mm', 'elementName': 'Rain', 'elementId': 201}]}

    def run_po(self, now=datetime.datetime(2026, 11, 4, 10, 37)):
        """Un giro di download_po all'ora solare now: le richieste dopo il token (senza i parametri) e le
        letture."""
        asked = []
        token = mock.Mock(content=b'{"access_token": "x"}')
        answers = {'/v3/locations': [{'i': 1, 'x': 11.0, 'y': 45.0, 'n': 'Uno'},
                                     {'i': 2, 'x': 11.5, 'y': 45.5, 'n': 'Due'}],
                   '/v3/data/101': [['2026-11-04T10:00:00+01:00', 1.5]],
                   '/v3/data/202': [['2026-11-05T01:00:00+01:00', 0.7]]}

        def get_json(url, *args, **kwargs):
            path, _, query = url[len(dati_pc.PO_BASE):].partition('?')
            asked.append(path)
            return self.elements[query.split('=')[1]] if path == '/v3/elements' else answers[path]
        with mock.patch.object(dati_pc.requests, 'post', return_value=token), \
                mock.patch.object(comune, 'get_json', side_effect=get_json), \
                mock.patch.object(comune, 'now_solar', return_value=now):
            readings = dati_pc.download_po()['PC_PO'][1]
        return asked, readings

    def test_stazioni_senza_livello_ricordate(self):
        # anche una stazione senza livello si ricorda in cache: il giro dopo non richiede i suoi elementi
        asked, readings = self.run_po()
        self.assertEqual(asked, ['/v3/locations', '/v3/elements', '/v3/data/101', '/v3/elements'])
        self.assertEqual(readings, {'LIVIDRO': {'PO1': [('202611041000', 1.5)]}})
        asked, readings = self.run_po()
        self.assertEqual(asked, ['/v3/locations', '/v3/data/101'])
        self.assertEqual(readings, {'LIVIDRO': {'PO1': [('202611041000', 1.5)]}})

    def test_senza_livello_richieste_ogni_giorno(self):
        # un idrometro aggiunto dopo, o una risposta vuota passeggera: le stazioni senza livello si richiedono
        # una volta al giorno
        self.run_po()
        asked, _ = self.run_po(datetime.datetime(2026, 11, 4, 22, 37))
        self.assertEqual(asked, ['/v3/locations', '/v3/data/101'])
        self.elements['2'].append({'measUnit': 'm', 'elementName': 'Water Level', 'elementId': 202})
        asked, readings = self.run_po(datetime.datetime(2026, 11, 5, 1, 37))
        self.assertEqual(asked, ['/v3/locations', '/v3/data/101', '/v3/elements', '/v3/data/202'])
        self.assertEqual(readings['LIVIDRO']['PO2'], [('202611050100', 0.7)])
        asked, _ = self.run_po(datetime.datetime(2026, 11, 5, 4, 37))
        self.assertEqual(asked, ['/v3/locations', '/v3/data/101', '/v3/data/202'])

    def test_cache_di_prima(self):
        # la cache di prima, la sola mappa stazione -> elementId, si legge e si riscrive con il giorno
        cache = os.path.join(self.folder, 'PC_PO', 'elements_map.json')
        comune.save_json({'1': 101}, cache)
        asked, readings = self.run_po()
        self.assertEqual(asked, ['/v3/locations', '/v3/data/101', '/v3/elements'])
        self.assertEqual(readings, {'LIVIDRO': {'PO1': [('202611041000', 1.5)]}})
        self.assertEqual(comune.load_json(cache), {'elementi': {'1': 101, '2': None}, 'giorno': '20261104'})


ER_REF = 1793869200000                  # 2026-11-05 09:00 UTC, 10:00 solari
QUARTER = 15 * 60 * 1000
MINUTE = 60 * 1000


def every(start, end, minutes):
    """Gli istanti AAAAMMGGhhmm da start a end compresi (stesso giorno), ogni minutes minuti."""
    first = int(start[8:10]) * 60 + int(start[10:])
    last = int(end[8:10]) * 60 + int(end[10:])
    return [start[:8] + '%02d%02d' % divmod(m, 60) for m in range(first, last + 1, minutes)]


def hours(start, end):
    """Gli istanti AAAAMMGGhhmm di ogni ora da start a end compresi."""
    moment, last = (datetime.datetime.strptime(s, '%Y%m%d%H%M') for s in (start, end))
    out = []
    while moment <= last:
        out.append(moment.strftime('%Y%m%d%H%M'))
        moment += datetime.timedelta(hours=1)
    return out


class Answer:
    """Risposta finta di dati_emilia_romagna.call: il corpo JSON di data."""

    def __init__(self, data):
        self.content = json.dumps(data).encode('utf-8')


class EmiliaRomagna(unittest.TestCase):
    """dati_emilia_romagna.py con l'API finta: il campione di riferimento è alle 09:07 UTC del 2026-11-05 e
    a ogni time l'API risponde con il valore della stazione 7 di un'ora prima (283.15 K, 10.0 °C)."""

    def er_run(self, archive, now_ms):
        """Un giro (download e parse) all'ora now_ms, con l'archivio TEMP del giorno archive = {codice:
        istanti} (valore 0.0): i time chiesti per i valori, l'uscita del giro e l'archivio TEMP dopo."""
        station = {'idstazione': '7', 'nomestaz': 'S. Pietro Capofiume', 'lat': '4465378', 'lon': '1162264',
                   'precedente': 'N'}
        asked = []

        def call(endpoint, params, timeout, debug=False):
            if endpoint == 'get-time-series':
                return Answer([{'t': ER_REF - 5 * MINUTE, 'v': 0.4}, {'t': ER_REF + 7 * MINUTE, 'v': 0.5}])
            asked.append(int(params['time']))
            return Answer([{'time': str(asked[-1] - 3600 * 1000)}, dict(station, value=283.15)])

        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        parse_dir = os.path.join(folder, 'data-parsed')
        day = os.path.join(parse_dir, 'TEMP', 'TEMP-20261105.json')
        comune.save_json({code: {'STAZIONE': {'SCODE': code}, 'UM': '°C',
                                 'MISURE': {'ISTANTE': moments, 'VALORE': [0.0] * len(moments)}}
                          for code, moments in archive.items()}, day)
        with mock.patch.object(er, 'call', call), \
                mock.patch.object(er, 'DOWNLOAD_DIR', os.path.join(folder, 'data-downloaded')), \
                mock.patch.object(er, 'PARSE_DIR', parse_dir), \
                mock.patch.object(er, 'STATIONS_JSON', os.path.join(parse_dir, 'stazioni.json')), \
                mock.patch('time.time', return_value=now_ms / 1000), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            er.parse(er.download())
        return asked, output.getvalue(), comune.load_json(day)

    def test_quarti_mancanti_solo_delle_stazioni_api(self):
        # le stazioni 'A_' che dati_mare.py scrive negli stessi file misurano ogni 5 minuti: il quarto delle
        # 08:30 che manca alla 7 (e alle altre stazioni dell'API) si chiede lo stesso
        archive = {'7': ['202611050745', '202611050800', '202611050815', '202611050845'],
                   'A_Bertinoro': every('202611050700', '202611050955', 5)}
        asked, _, day = self.er_run(archive, ER_REF + 30 * MINUTE)
        self.assertEqual(sorted(set(asked)), [ER_REF - 2 * QUARTER, ER_REF])
        self.assertEqual(day['7']['MISURE']['ISTANTE'], ['202611050745', '202611050800', '202611050815',
                                                         '202611050830', '202611050845', '202611050900'])
        self.assertEqual(day['A_Bertinoro']['MISURE']['ISTANTE'], archive['A_Bertinoro'])

    def test_riferimento_fermo(self):
        # il campione di riferimento ha di solito 25-30 minuti: se la stazione è ferma da più di 45 minuti
        # l'istante del giro è mezz'ora fa, al quarto d'ora, con un avviso. Più fresco, alcune stazioni non
        # sarebbero ancora arrivate e non si recupererebbero più
        now = ER_REF + 3 * 3600 * 1000 + 4 * MINUTE                            # 12:04 UTC
        asked, output, day = self.er_run({'7': ['202611051100', '202611051115']}, now)
        self.assertEqual(asked, [ER_REF + 150 * MINUTE] * 6)                   # 11:30 UTC
        self.assertIn("WARN: [ER] campione di riferimento fermo da 177 min: istante del giro = mezz'ora fa\n",
                      output)
        self.assertEqual(day['7']['MISURE']['ISTANTE'], ['202611051100', '202611051115', '202611051130'])

    def test_riferimento_recente(self):
        # con il campione di 43 minuti prima resta l'istante del giro, senza avvisi
        asked, output, _ = self.er_run({}, ER_REF + 50 * MINUTE)
        self.assertEqual(asked, [ER_REF] * 6)
        self.assertNotIn('WARN', output)


class Recover(unittest.TestCase):
    """recover.py in una cartella temporanea, con l'orologio fermo alle 14:00 solari del 2026-11-05; in ER una
    stazione dell'API (7) e una 'A_' di dati_mare.py."""

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        self.parse_dir = os.path.join(self.folder, 'ER', 'data-parsed')
        now = datetime.datetime(2026, 11, 5, 14, 0)
        for patcher in (mock.patch.object(comune, 'BASE', self.folder),
                        mock.patch.object(comune, 'now_solar', return_value=now),
                        mock.patch.object(er, 'PARSE_DIR', self.parse_dir)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_buchi_solo_delle_stazioni_api(self):
        # la 7 non ha niente fra le 07:45 e le 10:00; la 'A_', ogni 5 minuti, coprirebbe il buco
        archive = {'7': every('202611050000', '202611050745', 15) + every('202611051000', '202611051345', 15),
                   'A_Bertinoro': every('202611050000', '202611051355', 5)}
        comune.save_json({code: {'MISURE': {'ISTANTE': moments, 'VALORE': [1.0] * len(moments)}}
                          for code, moments in archive.items()},
                         os.path.join(self.parse_dir, 'TEMP', 'TEMP-20261105.json'))
        fetched = []

        def fetcher(mod, days, debug=False):
            fetched.append(days)
            return {}, {}, {}
        with contextlib.redirect_stdout(io.StringIO()) as output:
            recover.recover_snapshot_region('ER', fetcher, 7, False, False)
        self.assertIn('[ER] gate (3gg): buco massimo 135 min (> 45)', output.getvalue())
        self.assertEqual(fetched, [3])

    def test_storico_solo_delle_stazioni_api(self):
        # l'API non conosce le stazioni 'A_': lo storico si chiede solo per le altre
        comune.save_json({'7': {'SCODE': '7'}, 'A_Bertinoro': {'SCODE': 'A_Bertinoro'}},
                         os.path.join(self.parse_dir, 'stazioni.json'))
        asked = []

        def get_json(url, params=None, **kwargs):
            asked.append(params['stazione'])
            return [{'t': 1793869200000, 'v': 283.15}]
        with mock.patch.object(comune, 'get_json', side_effect=get_json):
            points, _, _ = recover.fetch_er(er, 1)
        self.assertEqual(asked, ['7'] * len(er.VARIABLES))
        self.assertEqual(points['TEMP'], {'7': [('202611051000', 10.0)]})

    def locked(self, region):
        """True se il blocco della regione è preso: lo chiede un'altra apertura del file, come fa flock."""
        with open(os.path.join(self.folder, region, '.lock'), 'a') as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            fcntl.flock(f, fcntl.LOCK_UN)
        return False

    def test_fusione_sotto_il_blocco(self):
        # il recupero scrive con il blocco della regione, lo stesso <REG>/.lock che il cron prende con flock
        # attorno agli scarichi: uno scarico e un recupero non salvano insieme lo stesso file del giorno
        os.makedirs(self.parse_dir)
        held = []

        def flush(*args):
            held.append(self.locked('ER'))
            return 0
        with mock.patch.object(recover, 'flush_points', flush), contextlib.redirect_stdout(io.StringIO()):
            recover.recover_snapshot_region('ER', lambda mod, days, debug=False: ({}, {}, {}), 7, True, False)
        self.assertEqual(held, [True])
        self.assertFalse(self.locked('ER'))

    def test_veneto_sotto_il_blocco(self):
        # anche i dati_veneto.py -date che il recupero rilancia giorno per giorno
        os.makedirs(os.path.join(self.folder, 'VEN'))
        held = []

        def run(*args, **kwargs):
            held.append(self.locked('VEN'))
        with mock.patch.object(dati_veneto, 'PARSE_DIR', os.path.join(self.folder, 'VEN', 'data-parsed')), \
                mock.patch.object(recover.subprocess, 'run', run), contextlib.redirect_stdout(io.StringIO()):
            recover.recover_ven(2, True)
        self.assertEqual(held, [True, True])
        self.assertFalse(self.locked('VEN'))

    def test_blocco_occupato(self):
        # uno scarico appeso che tiene il blocco non ferma il recupero: dopo LOCK_WAIT la regione si salta con
        # una riga nel log e si passa alle altre
        ven = os.path.join(self.folder, 'VEN')
        os.makedirs(ven)
        holder = open(os.path.join(ven, '.lock'), 'a')
        self.addCleanup(holder.close)
        fcntl.flock(holder, fcntl.LOCK_EX)
        # senza limite il blocco si libera dopo 3 s: la prova fallisce invece di restare appesa
        release = threading.Timer(3, fcntl.flock, (holder, fcntl.LOCK_UN))
        release.start()
        self.addCleanup(release.cancel)
        started, others = [], []
        other_region = lambda code, *args: others.append(code)
        with mock.patch.object(recover, 'LOCK_WAIT', 0.2), mock.patch.object(recover, 'LOCK_POLL', 0.05), \
                mock.patch.object(dati_veneto, 'PARSE_DIR', os.path.join(ven, 'data-parsed')), \
                mock.patch.object(recover.subprocess, 'run', lambda *args, **kwargs: started.append(args)), \
                mock.patch.object(recover, 'recover_snapshot_region', other_region), \
                mock.patch.object(recover, 'recover_windowed', other_region), \
                mock.patch.object(sys, 'argv', ['recover.py', '-r', 'all']), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            recover.main()
        self.assertEqual(started, [])
        self.assertIn("[VEN] ERRORE: VEN/.lock occupato da piu' di 0.2 s\n", output.getvalue())
        self.assertEqual(others, ['BZ', 'ER', 'LOM'] + list(recover.EXTRA))

    def windowed(self, code, archive, now):
        """Un giro del gate di code, con le soglie di EXTRA, sull'archivio PM10 archive (istanti) all'ora now:
        True se rilancia lo scarico."""
        parse_dir = os.path.join(self.folder, code, 'data-parsed')
        shutil.rmtree(parse_dir, ignore_errors=True)
        by_day = {}
        for moment in archive:
            by_day.setdefault(moment[:8], []).append(moment)
        for day, moments in by_day.items():
            comune.save_json({'S1': {'MISURE': {'ISTANTE': moments, 'VALORE': [1.0] * len(moments)}}},
                             os.path.join(parse_dir, 'PM10', 'PM10-' + day + '.json'))
        started = []
        with mock.patch.object(comune, 'now_solar', return_value=now), \
                mock.patch.object(recover.subprocess, 'run', lambda *args, **kwargs: started.append(args)), \
                contextlib.redirect_stdout(io.StringIO()):
            recover.recover_windowed(code, *recover.EXTRA[code], 7, False)
        return bool(started)

    def test_aria_trento_settimana(self):
        # AQ_TN pubblica nei giorni feriali il giorno prima: venerdì e sabato non arrivano mai e il lunedì
        # mattina l'ultimo valore è di giovedì. Né il buco del fine settimana né quella coda sono un guasto
        until_thursday = hours('202611020100', '202611060000')
        week = until_thursday + hours('202611080100', '202611110000')
        self.assertFalse(self.windowed('AQ_TN', week, datetime.datetime(2026, 11, 11, 12, 40)))
        self.assertFalse(self.windowed('AQ_TN', until_thursday, datetime.datetime(2026, 11, 9, 6, 40)))
        # il martedì senza il lunedì sì
        self.assertTrue(self.windowed('AQ_TN', until_thursday, datetime.datetime(2026, 11, 10, 6, 40)))

    def test_aria_emilia_ogni_giorno(self):
        # AQ_ER pubblica una volta al giorno il giorno prima: prima dell'aggiornamento l'ultimo valore ha più
        # di un giorno e mezzo e non è un guasto; dopo due giorni sì
        until_tuesday = hours('202611010100', '202611040000')
        self.assertFalse(self.windowed('AQ_ER', until_tuesday, datetime.datetime(2026, 11, 5, 12, 40)))
        self.assertTrue(self.windowed('AQ_ER', until_tuesday, datetime.datetime(2026, 11, 6, 6, 40)))


if __name__ == '__main__':
    unittest.main()
