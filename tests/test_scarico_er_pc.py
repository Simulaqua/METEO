# Prove di dati_pc.py, dati_emilia_romagna.py e recover.py su risposte finte, senza rete: i casi che le risposte
# registrate di test_scarico.py non hanno.
#   /usr/bin/python3 -m unittest tests.test_scarico_er_pc -v
import contextlib
import io
import os
import shutil
import tempfile
import unittest
from unittest import mock

import comune
import dati_pc


class ProtezioneCivileFvg(unittest.TestCase):
    """dati_pc.py, rete FVG: una stazione (Udine, id 558) con un sensore di temperatura."""

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        patcher = mock.patch.object(comune, 'BASE', self.folder)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.asked = []

    def api(self, measures):
        answers = {'/stations': {'stations': [{'id': 558, 'name': 'Udine S+M', 'alt': 91.0}]},
                   '/stations/558/sensors': {'sensors': [{'id': 7, 'code': 'T'}]},
                   '/measures/latest': {'measures': measures}}

        def get_json(url, *args, **kwargs):
            path = url[len(dati_pc.FVG_API):]
            self.asked.append(path)
            return answers[path]
        return mock.patch.object(comune, 'get_json', side_effect=get_json)

    @staticmethod
    def measure(dt, value):
        return {'station_name': 'Udine S+M', 'station_id': 558, 'sensor_id': 7, 'lat': 46.035204,
                'lon': 13.226687, 'dt': dt, 'value': value}

    def test_dt_in_utc(self):
        # il dt della fonte è UTC: la PC di Udine segna alle 07:00 il 9,4 che OSMER (UDI) segna alle 08:00 solari.
        # In ora solare è dt + 1 h, d'estate come d'inverno
        with self.api([self.measure('2026-11-18 07:00:00', 9.4), self.measure('2026-07-12 18:15:00', 25.1)]):
            _, readings, _ = dati_pc.download_fvg()['PC_FVG']
        self.assertEqual(readings['TEMP']['FVG558'], [('202611180800', 9.4), ('202607121915', 25.1)])

    def test_quota_dalle_stazioni(self):
        # la quota di /stations entra nell'anagrafica (serve alla pressione al livello del mare) e resta in cache con
        # la mappa dei sensori: il giro dopo chiede solo le misure
        for _ in range(2):
            with self.api([self.measure('2026-11-18 07:00:00', 9.4)]):
                stations, _, _ = dati_pc.download_fvg()['PC_FVG']
            self.assertEqual(stations['FVG558']['QUOTA'], 91.0)
        self.assertEqual(self.asked, ['/stations', '/stations/558/sensors', '/measures/latest', '/measures/latest'])

    def test_quota_con_la_cache_dei_soli_sensori(self):
        # una cache con i soli sensori si completa con le quote, senza richiedere i sensori di ogni stazione
        comune.save_json({'7': 'T'}, os.path.join(self.folder, 'PC_FVG', 'sensors_map.json'))
        with self.api([self.measure('2026-11-18 07:00:00', 9.4)]):
            stations, readings, _ = dati_pc.download_fvg()['PC_FVG']
        self.assertEqual(self.asked, ['/stations', '/measures/latest'])
        self.assertEqual(stations['FVG558']['QUOTA'], 91.0)
        self.assertEqual(readings['TEMP']['FVG558'], [('202611180800', 9.4)])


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
        # un idrometro senza letture nella finestra (muto da 7 ore) tiene il suo zero: senza, il sito mostrerebbe il
        # livello relativo in m invece della quota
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

    def run_po(self):
        """Un giro di download_po: le richieste dopo il token (senza i parametri) e le letture."""
        asked = []
        token = mock.Mock(content=b'{"access_token": "x"}')
        answers = {'/v3/locations': [{'i': 1, 'x': 11.0, 'y': 45.0, 'n': 'Uno'},
                                     {'i': 2, 'x': 11.5, 'y': 45.5, 'n': 'Due'}],
                   '/v3/elements': {'1': [{'measUnit': 'm', 'elementName': 'Water Level', 'elementId': 101}],
                                    '2': [{'measUnit': 'mm', 'elementName': 'Rain', 'elementId': 201}]},
                   '/v3/data/101': [['2026-11-04T10:00:00+01:00', 1.5]]}

        def get_json(url, *args, **kwargs):
            path, _, query = url[len(dati_pc.PO_BASE):].partition('?')
            asked.append(path)
            answer = answers[path]
            return answer[query.split('=')[1]] if path == '/v3/elements' else answer
        with mock.patch.object(dati_pc.requests, 'post', return_value=token), \
                mock.patch.object(comune, 'get_json', side_effect=get_json):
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


if __name__ == '__main__':
    unittest.main()
