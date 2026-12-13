import gzip
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from meteo import comune
from meteo.fonti import mare
from meteo.archivio import er_storico
from meteo.archivio import history

UNITS = {'ER': mare.ER_LAND_UNITS, 'MAR_ER': mare.UNITS}


def record(net, utc, name, lon, lat, blocks):
    """Una riga dell'archivio ARPAE: anagrafica della stazione e misure (timerange, vars)."""
    head = {'vars': {'B01019': {'v': name}, 'B05001': {'v': lat / 1e5}, 'B06001': {'v': lon / 1e5}}}
    data = [head] + [{'timerange': tr, 'level': [1, None, None, None], 'vars': {code: {'v': v}}}
                     for tr, code, v in blocks]
    return {'network': net, 'lon': lon, 'lat': lat, 'date': utc, 'data': data}


class ErStoricoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def month_file(self, name, rows):
        p = os.path.join(self.tmp, name)
        with gzip.open(p, 'wt', encoding='utf-8') as f:
            for r in rows:
                f.write(json.dumps(r) + '\n')
        return p

    def test_shortest_step_and_kelvin_and_regions(self):
        rows = [
            record('agrmet', '2020-01-01T00:15:00Z', 'Carpi', 1088000, 4478000,
                   [([1, 0, 900], 'B13011', 1.0), ([254, 0, 0], 'B12101', 274.15)]),
            record('agrmet', '2020-01-01T01:00:00Z', 'Carpi', 1088000, 4478000,
                   [([1, 0, 900], 'B13011', 0.5), ([1, 0, 3600], 'B13011', 9.0),
                    ([254, 0, 0], 'B12101', 276.15), ([0, 0, 3600], 'B12101', 300.0)]),
            record('simnbo', '2020-01-01T00:00:00Z', 'Senza Codice', 1, 2, [([254, 0, 0], 'B13003', 80.0)]),
            record('rmap', '2020-01-01T00:00:00Z', 'Volontario', 3, 4, [([254, 0, 0], 'B13003', 50.0)]),
            record('boa', '2020-01-01T00:30:00Z', 'Boa Cesenatico', 5, 6, [([254, 0, 0], 'B22070', 1.2)])]
        acc = {}
        er_storico.read_month(self.month_file('m.json.gz', rows), {(1088000, 4478000): '123'}, acc)
        out = er_storico.flush(acc, '2020-01', UNITS)
        self.assertEqual(out[('ER', 'PREC')]['123'],
                         {'k': 'sum', 'u': 'mm', 'giorni': {'20200101': [1.5, 2]}})
        self.assertEqual(out[('ER', 'TEMP')]['123']['giorni'], {'20200101': [1.0, 3.0, 2.0, 2]})
        self.assertEqual(list(out[('ER', 'UMID')]), ['A_Senza_Codice'])
        self.assertEqual(out[('MAR_ER', 'ONDE')]['Boa_Cesenatico']['giorni'],
                         {'20200101': [1.2, 1.2, 1.2, 1]})
        self.assertEqual(acc, {})

    def test_zero_humidity_left_out(self):
        # UMID=0 e' un datalogger azzerato: il sito lo scarta, lo Storico pure
        rows = [record('agrmet', '2020-01-01T%02d:00:00Z' % h, 'Carpi', 1, 2, [([254, 0, 0], 'B13003', v)])
                for h, v in ((1, 0.0), (2, 80.0))]
        acc = {}
        er_storico.read_month(self.month_file('m.json.gz', rows), {(1, 2): '9'}, acc)
        out = er_storico.flush(acc, '2020-01', UNITS)
        self.assertEqual(out[('ER', 'UMID')]['9']['giorni'], {'20200101': [80.0, 80.0, 80.0, 1]})

    def test_first_hour_of_a_month_comes_from_the_month_before(self):
        dec = [record('agrmet', '2019-12-31T23:30:00Z', 'Carpi', 1, 2, [([1, 0, 900], 'B13011', 4.0)]),
               record('agrmet', '2019-12-31T12:00:00Z', 'Carpi', 1, 2, [([1, 0, 900], 'B13011', 1.0)])]
        jan = [record('agrmet', '2020-01-01T05:00:00Z', 'Carpi', 1, 2, [([1, 0, 900], 'B13011', 2.0)])]
        acc = {}
        er_storico.read_month(self.month_file('d.json.gz', dec), {(1, 2): '9'}, acc)
        out = er_storico.flush(acc, '2019-12', UNITS)
        self.assertEqual(out[('ER', 'PREC')]['9']['giorni'], {'20191231': [1.0, 1]})
        er_storico.read_month(self.month_file('j.json.gz', jan), {(1, 2): '9'}, acc)
        out = er_storico.flush(acc, '2020-01', UNITS)
        self.assertEqual(out[('ER', 'PREC')]['9']['giorni'], {'20200101': [6.0, 2]})   # 00:30 solari + 06:00

    def test_step_chosen_per_day(self):
        carpi = lambda utc, blocks: record('agrmet', utc, 'Carpi', 1, 2, blocks)
        rows = [carpi('2020-01-01T10:00:00Z', [([1, 0, 900], 'B13011', 1.0), ([1, 0, 3600], 'B13011', 5.0)]),
                carpi('2020-01-02T10:00:00Z', [([1, 0, 3600], 'B13011', 2.0)]),
                carpi('2020-01-31T23:15:00Z', [([1, 0, 300], 'B13011', 3.0)])]       # 1 febbraio solare
        acc = {}
        er_storico.read_month(self.month_file('m.json.gz', rows), {(1, 2): '9'}, acc)
        out = er_storico.flush(acc, '2020-01', UNITS)
        self.assertEqual(out[('ER', 'PREC')]['9']['giorni'], {'20200101': [1.0, 1], '20200102': [2.0, 1]})

    def test_daily_series_merge_into_history(self):
        er = os.path.join(self.tmp, 'er_storico')
        with mock.patch.object(er_storico, 'OUT', er):
            er_storico.write_month({('ER', 'TEMP'): {'123': {'k': 'band', 'u': '°C',
                                                               'giorni': {'20191230': [1.0, 3.0, 2.0, 24]}}}},
                                   '2019-12')
        base = os.path.join(self.tmp, 'base')
        parse = os.path.join(base, 'ER', 'data-parsed', 'TEMP')
        os.makedirs(parse)
        with open(os.path.join(parse, 'TEMP-20200101.json'), 'w') as f:
            json.dump({'123': {'UM': '°C', 'MISURE': {'ISTANTE': ['202001010000'], 'VALORE': [5.0]}}}, f)
        out, cache = os.path.join(self.tmp, 'out'), os.path.join(self.tmp, 'cache')
        with mock.patch.object(history, 'BASE', base), mock.patch.object(history, 'ER_DIR', er), \
                mock.patch.object(history, 'LIVE_FROM', {}):
            days, _, meta = history.process_region('ER', cache)
            history.write_region('ER', days, out, history.daily_series('ER', cache), meta)
        with open(os.path.join(out, 'ER', '123', 'TEMP.json'), encoding='utf-8') as f:
            t = json.load(f)
        self.assertEqual((t['d0'], t['m'], t['h']), ('20191230', [2.0, None, 5.0], [24, None, 1]))

    def test_zero_humidity_day_left_out_of_the_history(self):
        # giornalieri fatti prima della regola delle letture: con la minima a 0 il giorno non vale, senza
        # rifare er_storico/
        er = os.path.join(self.tmp, 'er_storico')
        humidity = {'20191230': [0.0, 90.0, 45.0, 24], '20191231': [30.0, 90.0, 60.0, 24]}
        with mock.patch.object(er_storico, 'OUT', er):
            er_storico.write_month({('ER', 'UMID'): {'123': {'k': 'band', 'u': '%', 'giorni': humidity}}},
                                   '2019-12')
        base = os.path.join(self.tmp, 'base')
        parse = os.path.join(base, 'ER', 'data-parsed', 'UMID')
        os.makedirs(parse)
        with open(os.path.join(parse, 'UMID-20200101.json'), 'w') as f:
            json.dump({'123': {'UM': '%', 'MISURE': {'ISTANTE': ['202001010000'], 'VALORE': [50.0]}}}, f)
        out, cache = os.path.join(self.tmp, 'out'), os.path.join(self.tmp, 'cache')
        with mock.patch.object(history, 'BASE', base), mock.patch.object(history, 'ER_DIR', er), \
                mock.patch.object(history, 'LIVE_FROM', {}):
            days, _, meta = history.process_region('ER', cache)
            history.write_region('ER', days, out, history.daily_series('ER', cache), meta)
        with open(os.path.join(out, 'ER', '123', 'UMID.json'), encoding='utf-8') as f:
            u = json.load(f)
        self.assertEqual((u['d0'], u['n'], u['m']), ('20191231', [30.0, 50.0], [60.0, 50.0]))

    def test_allerta_code_in_both_archives(self):
        # la stazione dell'allerta si riconosce dalle coordinate dell'anagrafica di ER (solo codici numerici):
        # stesso codice nello scarico in tempo reale (fonti/mare.py) e nei giornalieri ARPAE
        er_dir = os.path.join(self.tmp, 'ER', 'data-parsed')
        os.makedirs(er_dir)
        with open(os.path.join(er_dir, 'stazioni.json'), 'w', encoding='utf-8') as f:
            json.dump({'123': {'LAT': 44.78, 'LON': 10.88}, 'A_X': {'LAT': 44.0, 'LON': 11.0}}, f)
        humidity = [([254, 0, 0], 'B13003', 80.0)]
        rows = [record('agrmet', '2020-01-01T01:00:00Z', 'Carpi', 1088000, 4478000, humidity),
                record('simnbo', '2020-01-01T01:00:00Z', 'Altra', 1100000, 4400000, humidity)]
        src = self.month_file('m.json.gz', rows)
        out = os.path.join(self.tmp, 'out')
        fetch = lambda month, path: month == '2020-01' and shutil.copy(src, path) is not None
        with mock.patch.object(comune, 'region_dir', lambda region: os.path.join(self.tmp, region)), \
                mock.patch.object(er_storico, 'OUT', out), mock.patch.object(er_storico, 'download', fetch), \
                mock.patch('sys.argv', ['er_storico.py', '--da', '2020-01', '--a', '2020-01']), \
                mock.patch('sys.stdout'):
            er_storico.main()
            stations = mare.er_land(rows)[0]
        with gzip.open(os.path.join(out, 'ER', 'UMID', 'UMID-2020-01.json.gz'), 'rt', encoding='utf-8') as f:
            self.assertEqual(sorted(json.load(f)), ['123', 'A_Altra'])
        self.assertEqual(sorted(stations), ['A_Altra'])          # le stazioni dell'allerta hanno gia' la loro

    def test_download_waits_out_a_network_gap(self):
        ok = mock.Mock(status_code=200, content=b'x')
        with mock.patch.object(comune, 'get', side_effect=[IOError('dns'), IOError('dns'), ok]), \
                mock.patch.object(er_storico.time, 'sleep') as sleep:
            self.assertTrue(er_storico.download('2020-01', os.path.join(self.tmp, 'm')))
        self.assertEqual([c[0][0] for c in sleep.call_args_list], [60, 120])
        with mock.patch.object(comune, 'get', side_effect=IOError('dns')), \
                mock.patch.object(er_storico.time, 'sleep') as sleep:
            self.assertRaises(IOError, er_storico.download, '2020-01', os.path.join(self.tmp, 'm'))
        self.assertGreaterEqual(sum(c[0][0] for c in sleep.call_args_list), 1800)   # mezz'ora


if __name__ == '__main__':
    unittest.main()
