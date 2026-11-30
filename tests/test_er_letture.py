import gzip
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import comune
import er_letture
import er_storico
import history
from tests.test_er_storico import record

CARPI = {'SCODE': '123', 'NOME': 'Carpi', 'LAT': 44.78, 'LON': 10.88}


class ErLettureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for p in (mock.patch.object(comune, 'BASE', self.tmp),
                  mock.patch.object(er_storico, 'OUT', os.path.join(self.tmp, 'er_storico')),
                  mock.patch.object(er_letture, 'STATE_PATH', os.path.join(self.tmp, 'stato.json'))):
            p.start()
            self.addCleanup(p.stop)
        comune.save_json({'123': CARPI}, os.path.join(self.tmp, 'ER', 'data-parsed', 'stazioni.json'))
        self.months, self.asked = {}, []

    def download(self, month, path):
        self.asked.append(month)
        if month not in self.months:
            return False
        with gzip.open(path, 'wt', encoding='utf-8') as f:
            for r in self.months[month]:
                f.write(json.dumps(r) + '\n')
        return True

    def run_months(self, first, last):
        with mock.patch.object(er_storico, 'download', self.download):
            er_letture.run(first, last)

    def day(self, region, var, day):
        p = os.path.join(self.tmp, region, 'data-parsed', var, '%s-%s.json' % (var, day))
        return comune.load_json(p + '.gz') if os.path.exists(p + '.gz') else None

    def test_month_into_day_files(self):
        carpi = lambda utc, blocks: record('agrmet', utc, 'Carpi', 1088000, 4478000, blocks)
        self.months['2020-01'] = [
            carpi('2020-01-01T00:15:00Z', [([1, 0, 900], 'B13011', 1.0), ([254, 0, 0], 'B12101', 274.15)]),
            carpi('2020-01-01T00:15:00Z', [([254, 0, 0], 'B12101', 280.0)]),                  # doppione
            carpi('2020-01-01T01:00:00Z', [([1, 0, 900], 'B13011', 0.5), ([1, 0, 3600], 'B13011', 9.0),
                                           ([254, 0, 0], 'B12101', 276.15), ([0, 0, 3600], 'B12101', 300.0)]),
            record('simnbo', '2020-01-01T00:00:00Z', 'Senza Codice', 1, 2,
                   [([254, 0, 0], 'B13003', 80.0), ([254, 0, 0], 'B10004', 101300.0)]),
            record('rmap', '2020-01-01T00:00:00Z', 'Volontario', 3, 4, [([254, 0, 0], 'B10004', 99000.0)]),
            record('boa', '2020-01-01T00:30:00Z', 'Boa Cesenatico', 5, 6, [([254, 0, 0], 'B22070', 1.2)])]
        live = {'9': {'UM': '%', 'MISURE': {'ISTANTE': ['202001010000'], 'VALORE': [50.0]}}}
        comune.save_json(live, os.path.join(self.tmp, 'ER', 'data-parsed', 'UMID', 'UMID-20200101.json'))
        self.run_months('2020-01', '2020-01')
        self.assertEqual(self.day('ER', 'PREC', '20200101'), {'123': {
            'STAZIONE': CARPI, 'UM': 'mm',
            'MISURE': {'ISTANTE': ['202001010115', '202001010200'], 'VALORE': [1.0, 0.5]}}})
        self.assertEqual(self.day('ER', 'TEMP', '20200101')['123']['MISURE']['VALORE'], [1.0, 3.0])
        self.assertEqual(self.day('ER', 'PRESS', '20200101'), {'A_Senza_Codice': {
            'STAZIONE': {'SCODE': 'A_Senza_Codice', 'NOME': 'Senza Codice', 'LAT': 2e-05, 'LON': 1e-05},
            'UM': 'hPa', 'MISURE': {'ISTANTE': ['202001010100'], 'VALORE': [1013.0]}}})
        self.assertEqual(list(self.day('MAR_ER', 'ONDE', '20200101')), ['Boa_Cesenatico'])
        self.assertIsNone(self.day('ER', 'UMID', '20200101'))                     # c'era gia'
        self.assertEqual(comune.load_json(os.path.join(self.tmp, 'ER', 'data-parsed', 'UMID',
                                                       'UMID-20200101.json')), live)
        self.assertEqual(comune.load_json(er_letture.STATE_PATH), {'2020-01': 4})
        self.asked.clear()
        self.run_months('2020-01', '2020-01')
        self.assertEqual(self.asked, [])

    def test_first_hour_of_a_month_from_the_month_before(self):
        prec = lambda utc, v: record('agrmet', utc, 'Carpi', 1088000, 4478000, [([1, 0, 900], 'B13011', v)])
        self.months = {'2019-12': [prec('2019-12-31T12:00:00Z', 1.0), prec('2019-12-31T23:30:00Z', 4.0)],
                       '2020-01': [prec('2020-01-01T05:00:00Z', 2.0), prec('2020-01-31T23:45:00Z', 7.0)],
                       '2020-02': [prec('2020-02-01T03:00:00Z', 5.0)]}
        self.run_months('2020-01', '2020-02')
        self.assertEqual(self.asked, ['2019-12', '2020-01', '2020-02'])
        self.assertIsNone(self.day('ER', 'PREC', '20191231'))
        self.assertEqual(self.day('ER', 'PREC', '20200101')['123']['MISURE'],
                         {'ISTANTE': ['202001010030', '202001010600'], 'VALORE': [4.0, 2.0]})
        self.assertEqual(self.day('ER', 'PREC', '20200201')['123']['MISURE'],
                         {'ISTANTE': ['202002010045', '202002010400'], 'VALORE': [7.0, 5.0]})

    def test_missing_daily_values_from_the_readings(self):
        def readings(var, day, unit, per):
            data = {sc: {'STAZIONE': {'SCODE': sc}, 'UM': unit,
                         'MISURE': {'ISTANTE': [t for t, _ in xs], 'VALORE': [x for _, x in xs]}}
                    for sc, xs in per.items()}
            path = os.path.join(self.tmp, 'ER', 'data-parsed', var, '%s-%s.json.gz' % (var, day))
            er_letture.save_gz(data, path)
        readings('PREC', '20200101', 'mm', {'123': [('202001011000', 1.0)], 'A_X': [('202001011000', 2.0)]})
        readings('PREC', '20200102', 'mm', {'123': [('202001021000', 4.0)]})
        readings('PREC', '20200103', 'mm', {'123': [('202001031000', 8.0)]})      # dallo scarico in diretta
        readings('UMID', '20200101', '%', {'123': [('202001010100', 50.0), ('202001010200', 60.0)]})
        prec = os.path.join(er_storico.OUT, 'ER', 'PREC', 'PREC-2020-01.json.gz')
        umid = os.path.join(er_storico.OUT, 'ER', 'UMID', 'UMID-2020-01.json.gz')
        os.makedirs(os.path.dirname(prec))
        with gzip.open(prec, 'wt', encoding='utf-8') as f:
            json.dump({'123': {'k': 'sum', 'u': 'mm', 'giorni': {'20200101': [9.9, 24]}}}, f)
        with mock.patch.object(history, 'BASE', self.tmp), \
                mock.patch.object(history, 'LIVE_FROM', {'ER': '20200103', 'MAR_ER': '20200103'}):
            self.assertEqual(er_letture.fill_daily('2020-01', '2020-01'), 3)
            self.assertEqual(comune.load_json(prec), {
                '123': {'k': 'sum', 'u': 'mm', 'giorni': {'20200101': [9.9, 24], '20200102': [4.0, 1]}},
                'A_X': {'k': 'sum', 'u': 'mm', 'giorni': {'20200101': [2.0, 1]}}})
            self.assertEqual(comune.load_json(umid),
                             {'123': {'k': 'band', 'u': '%', 'giorni': {'20200101': [50.0, 60.0, 55.0, 2]}}})
            self.assertEqual(er_letture.fill_daily('2020-01', '2020-01'), 0)

    def test_month_end(self):
        self.assertEqual([er_letture.month_end(m) for m in ('2020-02', '2021-02', '2020-12')],
                         ['20200229', '20210228', '20201231'])
        self.assertEqual(er_letture.month_before('2020-01'), '2019-12')


if __name__ == '__main__':
    unittest.main()
