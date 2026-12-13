import contextlib
import datetime
import gzip
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from meteo import comune
from meteo.archivio import history


def ts_list(day, hours, minutes=(0,)):
    return [day + '%02d%02d' % (h, m) for h in hours for m in minutes]


def write_day(parse_dir, var, day, stations, vkey, gz=False, unit=None):
    """stations = {scode: (istanti, valori)}; stesso formato dell'archivio."""
    d = os.path.join(parse_dir, var)
    os.makedirs(d, exist_ok=True)
    data = {s: {'UM': unit, 'MISURE': {'ISTANTE': i, vkey: v}} for s, (i, v) in stations.items()}
    p = os.path.join(d, '%s-%s.json' % (var, day))
    if gz:
        with gzip.open(p + '.gz', 'wt', encoding='utf-8') as f:
            json.dump(data, f)
    else:
        with open(p, 'w', encoding='utf-8') as f:
            json.dump(data, f)


class HistoryBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.base = os.path.join(self.tmp, 'base')
        self.out = os.path.join(self.tmp, 'out')
        self.cache = os.path.join(self.tmp, 'cache')
        os.makedirs(self.base)
        p = mock.patch.object(history, 'BASE', self.base)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def parse(self, region):
        return os.path.join(self.base, region, 'data-parsed')

    def run_region(self, region, full=False, today=None):
        days, n, meta = history.process_region(region, self.cache, full=full, today=today)
        history.write_region(region, days, self.out, meta=meta)
        return days, n

    def station(self, region, scode):
        with open(os.path.join(self.out, region, scode + '.json'), encoding='utf-8') as f:
            return json.load(f)

    def has_v1(self, region, scode):
        return os.path.exists(os.path.join(self.out, region, scode + '.json'))

    def v2(self, region, scode, var):
        with open(os.path.join(self.out, region, scode, var + '.json'), encoding='utf-8') as f:
            return json.load(f)


class AggregatesTest(HistoryBase):
    def test_prec_sum_and_hours(self):
        # 3 ore con dato, 2 istanti nell'ora 02: la somma e' su tutti, le ore sono distinte
        ist = ['202001010000', '202001010100', '202001010210', '202001010250']
        write_day(self.parse('LOM'), 'PREC', '20200101', {'A': (ist, [0.2, 1.0, 0.4, 0.4])}, 'VALORE')
        days, _ = self.run_region('LOM')
        self.assertEqual(days['20200101']['A']['PREC'], [2.0, 3])
        s = self.station('LOM', 'A')
        self.assertEqual((s['v'], s['d0'], s['p'], s['hp']), (1, '20200101', [2.0], [3]))
        self.assertNotIn('tn', s)

    def test_temp_min_max_mean_of_hourly_means(self):
        # ora 00: due letture (10, 20) -> media oraria 15; ora 01: 5. Media del giorno = 10, non (10+20+5)/3
        ist = ['202001010010', '202001010040', '202001010100']
        write_day(self.parse('LOM'), 'TEMP', '20200101', {'A': (ist, [10.0, 20.0, 5.0])}, 'VALORE')
        days, _ = self.run_region('LOM')
        self.assertEqual(days['20200101']['A']['TEMP'], [5.0, 20.0, 10.0, 2])

    def test_quality_rejects(self):
        p = self.parse('LOM')
        ist = ts_list('20200101', [0, 1, 2, 3])
        write_day(p, 'PREC', '20200101', {'A': (ist, [-999, 1.0, 2000.0, 0.5])}, 'VALORE')
        write_day(p, 'TEMP', '20200101', {'A': (ist, [-999, 12.0, 80.0, 'x'])}, 'VALORE')
        days, _ = self.run_region('LOM')
        r = days['20200101']['A']
        self.assertEqual(r['PREC'], [1.5, 2])
        self.assertEqual(r['TEMP'], [12.0, 12.0, 12.0, 1])

    def test_prec_day_over_limit_is_dropped(self):
        # 3 x 600 mm: ogni valore e' plausibile ma la somma giornaliera no
        write_day(self.parse('LOM'), 'PREC', '20200101',
                  {'A': (ts_list('20200101', [0, 1, 2]), [600.0, 600.0, 600.0])}, 'VALORE')
        self.assertEqual(history.aggregate_file('LOM', 'PREC', os.path.join(self.parse('LOM'), 'PREC', 'PREC-20200101.json')),
                         ({}, {}))

    def test_zero_glitch_temp_and_umid(self):
        p = self.parse('LOM')
        ist = ts_list('20200101', [0, 1])
        write_day(p, 'TEMP', '20200101', {'A': (ist, [0.0, 0.0])}, 'VALORE')
        write_day(p, 'UMID', '20200101', {'A': (ist, [0.0, 55.0])}, 'VALORE')
        days, _ = self.run_region('LOM')
        # alle 00 TEMP=0 & UMID=0: guasto; alle 01 TEMP=0 con UMID reale: dato vero. UMID=0 non conta mai,
        # come sul sito
        r = days['20200101']['A']
        self.assertEqual(r['TEMP'], [0.0, 0.0, 0.0, 1])
        self.assertEqual(r['UMID'], [55.0, 55.0, 55.0, 1])

    def test_cloudiness_zero_is_missing(self):
        # OSMER scrive 0 quando la nuvolosita' manca: la scala va da 1 (sereno) a 5 (coperto)
        write_day(self.parse('FVG'), 'CLOUDINESS', '20200101',
                  {'A': (ts_list('20200101', [0, 1, 2, 3]), ['0', '0', '3', '5'])}, 'VALORE')
        self.run_region('FVG')
        c = self.v2('FVG', 'A', 'CLOUDINESS')
        self.assertEqual((c['n'], c['x'], c['m'], c['h']), ([3.0], [5.0], [4.0], [2]))

    def test_outputs_without_fsync_cache_with(self):
        # i file dello Storico si riscrivono ogni notte: non si aspetta il disco; per la cache si'
        write_day(self.parse('LOM'), 'TEMP', '20200101', {'A': (ts_list('20200101', [0, 1]), [1.0, 2.0])},
                  'VALORE')
        with mock.patch.object(os, 'fsync') as fsync:
            days, _, meta = history.process_region('LOM', self.cache)
            cache = fsync.call_count
            history.write_region('LOM', days, self.out, meta=meta)
        self.assertEqual((cache > 0, fsync.call_count), (True, cache))
        self.assertEqual(self.v2('LOM', 'A', 'TEMP')['m'], [1.5])

    def test_station_day_without_data_is_null(self):
        p = self.parse('LOM')
        write_day(p, 'PREC', '20200101', {'A': (ts_list('20200101', [0]), [1.0])}, 'VALORE')
        write_day(p, 'PREC', '20200102', {'B': (ts_list('20200102', [0]), [0.0])}, 'VALORE')
        write_day(p, 'PREC', '20200103', {'A': (ts_list('20200103', [0]), [-999])}, 'VALORE')
        write_day(p, 'PREC', '20200104', {'A': (ts_list('20200104', [0]), [2.0])}, 'VALORE')
        self.run_region('LOM')
        a = self.station('LOM', 'A')
        self.assertEqual(a['p'], [1.0, None, None, 2.0])        # non 0: null
        self.assertEqual(a['hp'], [1, None, None, 1])
        b = self.station('LOM', 'B')
        self.assertEqual((b['d0'], b['p']), ('20200102', [0.0, None, None]))   # pioggia 0 e' un dato

    def test_file_with_instants_of_other_days(self):
        # il giorno e' quello dell'ISTANTE, non quello del nome del file
        write_day(self.parse('LOM'), 'PREC', '20200101',
                  {'A': (['202001010000', '202001020000'], [1.0, 3.0])}, 'VALORE')
        agg, _ = history.aggregate_file('LOM', 'PREC', os.path.join(self.parse('LOM'), 'PREC', 'PREC-20200101.json'))
        self.assertEqual(agg['A'], {'20200101': [1.0, 1], '20200102': [3.0, 1]})

    def test_solar_day_bounds_dst_days(self):
        # 26/10/2025 (fine ora legale) e 30/03/2025: l'archivio e' in ora solare, 24 ore per giorno
        p = self.parse('LOM')
        for day in ('20251026', '20250330'):
            write_day(p, 'PREC', day, {'A': (ts_list(day, range(24)), [0.1] * 24)}, 'VALORE')
        days, _ = self.run_region('LOM')
        for day in ('20251026', '20250330'):
            self.assertEqual(days[day]['A']['PREC'], [2.4, 24])

    def test_gz_and_json_both_read_json_preferred(self):
        p = self.parse('LOM')
        write_day(p, 'PREC', '20200101', {'A': (ts_list('20200101', [0]), [9.0])}, 'VALORE', gz=True)
        self.assertTrue(comune.day_files(os.path.join(p, 'PREC'), 'PREC')['20200101'].endswith('.json.gz'))
        write_day(p, 'PREC', '20200101', {'A': (ts_list('20200101', [0]), [1.0])}, 'VALORE')
        self.assertTrue(comune.day_files(os.path.join(p, 'PREC'), 'PREC')['20200101'].endswith('.json'))
        days, _ = self.run_region('LOM')
        self.assertEqual(days['20200101']['A']['PREC'][0], 1.0)

    def test_corrupt_file_is_skipped(self):
        p = self.parse('LOM')
        write_day(p, 'PREC', '20200101', {'A': (ts_list('20200101', [0]), [1.0])}, 'VALORE')
        with open(os.path.join(p, 'PREC', 'PREC-20200102.json'), 'w') as f:
            f.write('{rotto')
        days, _ = self.run_region('LOM')
        self.assertEqual(list(days), ['20200101'])


class LevelsAndDischargeTest(HistoryBase):
    def test_level_min_max_mean_of_hourly_means(self):
        # ora 00: 1.234 e 1.236 -> media oraria 1.235; ora 01: 1.5. Due decimali (il centimetro)
        ist = ['202001010010', '202001010040', '202001010100']
        write_day(self.parse('LOM'), 'LIVIDRO', '20200101', {'A': (ist, [1.234, 1.236, 1.5])}, 'VALORE')
        days, _ = self.run_region('LOM')
        self.assertEqual(days['20200101']['A']['LIVIDRO'], [1.23, 1.5, 1.37, 2])
        s = self.v2('LOM', 'A', 'LIVIDRO')
        self.assertEqual((s['n'], s['x'], s['m'], s['h']), ([1.23], [1.5], [1.37], [2]))
        self.assertFalse(self.has_v1('LOM', 'A'))            # la versione 1 e' solo per la Climatologia

    def test_discharge_three_decimals_and_negative(self):
        # tre decimali per i torrenti quasi asciutti; alla foce la marea fa risalire l'acqua: negativa e' vera
        ist = ts_list('20200101', [0, 1])
        write_day(self.parse('PC_FVG'), 'PORTATA', '20200101',
                  {'A': (ist, [0.0121, 0.0141]), 'B': (ist, [-5.9, 39.7])}, 'VALORE')
        days, _ = self.run_region('PC_FVG')
        self.assertEqual(days['20200101']['A']['PORTATA'], [0.012, 0.014, 0.013, 2])
        self.assertEqual(days['20200101']['B']['PORTATA'], [-5.9, 39.7, 16.9, 2])
        self.assertEqual(self.v2('PC_FVG', 'B', 'PORTATA')['n'], [-5.9])

    def test_lake_level(self):
        garda = {'Garda': (ts_list('20200101', [0]), [0.6])}
        write_day(self.parse('LAGHI'), 'LIVLAGO', '20200101', garda, 'VALORE', unit='m')
        self.run_region('LAGHI')
        self.assertEqual(self.v2('LAGHI', 'Garda', 'LIVLAGO'),
                         {'v': 2, 'd0': '20200101', 'k': 'band', 'u': 'm', 'n': [0.6], 'x': [0.6], 'm': [0.6],
                          'h': [1]})
        self.assertFalse(self.has_v1('LAGHI', 'Garda'))

    def test_region_with_only_levels_is_found(self):
        write_day(self.parse('PC_PO'), 'LIVIDRO', '20200101', {'A': (ts_list('20200101', [0]), [2.0])}, 'VALORE')
        self.assertEqual(history.discover_regions(), ['PC_PO'])

    def test_veneto_levels(self):
        ven = self.parse('VEN')
        write_day(ven, 'LIVIDRO', '20220506', {'A': (ts_list('20220506', [0, 1]), [0.5, 0.7])}, 'VM')
        write_day(ven, 'LIVIDRO', '20220508', {'A': (ts_list('20220508', [0]), [0.9])}, 'VM')
        self.run_region('VEN')
        s = self.v2('VEN', 'A', 'LIVIDRO')
        self.assertEqual((s['d0'], s['m'], s['h']), ('20220506', [0.6, None, 0.9], [2, None, 1]))

    def test_er_readings_before_the_live_download_skipped(self):
        for day in ('20200101', history.LIVE_FROM['ER']):
            write_day(self.parse('ER'), 'TEMP', day, {'1': (ts_list(day, [0]), [5.0])}, 'VALORE')
        days, _ = self.run_region('ER')
        self.assertEqual(list(days), [history.LIVE_FROM['ER']])


class DiscoverTest(HistoryBase):
    def test_discover_skips_lowercase_and_empty(self):
        write_day(self.parse('LOM'), 'PREC', '20200101', {'A': (ts_list('20200101', [0]), [1.0])}, 'VALORE')
        write_day(os.path.join(self.base, 'old', 'data-parsed'), 'PREC', '20200101',
                  {'A': (ts_list('20200101', [0]), [1.0])}, 'VALORE')
        os.makedirs(os.path.join(self.base, 'PIE', 'data-parsed', 'UMID'))     # ogni variabile conta
        os.makedirs(os.path.join(self.base, 'ER', 'data-parsed', 'PREC_TYPE'))  # i codici no
        os.makedirs(os.path.join(self.base, 'tests'))
        self.assertEqual(history.discover_regions(), ['LOM', 'PIE'])


class CacheAndOutputTest(HistoryBase):
    def tree(self):
        out = {}
        for root, _, files in os.walk(self.out):
            for fn in files:
                with open(os.path.join(root, fn), encoding='utf-8') as f:
                    out[os.path.relpath(os.path.join(root, fn), self.out)] = f.read()
        return out

    def test_cache_run_equals_full_run(self):
        p = self.parse('LOM')
        for d in ('20200101', '20200102'):
            write_day(p, 'PREC', d, {'A': (ts_list(d, [0, 1]), [1.0, 2.0])}, 'VALORE')
            write_day(p, 'TEMP', d, {'A': (ts_list(d, [0, 1]), [4.0, 8.0])}, 'VALORE')
        self.run_region('LOM')
        write_day(p, 'PREC', '20200103', {'A': (ts_list('20200103', [5]), [1.0])}, 'VALORE')
        _, n = self.run_region('LOM')
        self.assertEqual(n, 1)                                  # solo il giorno nuovo
        cached = self.tree()
        shutil.rmtree(self.out)
        self.run_region('LOM', full=True)
        self.assertEqual(cached, self.tree())

    def test_old_day_not_recomputed_but_recent_is(self):
        p = self.parse('LOM')
        today = (datetime.datetime.utcnow() + datetime.timedelta(hours=1)).strftime('%Y%m%d')
        write_day(p, 'PREC', '20200101', {'A': (ts_list('20200101', [0]), [1.0])}, 'VALORE')
        write_day(p, 'PREC', today, {'A': (ts_list(today, [0]), [1.0])}, 'VALORE')
        self.run_region('LOM')
        write_day(p, 'PREC', '20200101', {'A': (ts_list('20200101', [0]), [7.0])}, 'VALORE')
        write_day(p, 'PREC', today, {'A': (ts_list(today, [0]), [7.0])}, 'VALORE')
        days, n = self.run_region('LOM')
        self.assertEqual(n, 1)
        self.assertEqual(days['20200101']['A']['PREC'][0], 1.0)     # vecchio: dalla cache
        self.assertEqual(days[today]['A']['PREC'][0], 7.0)          # recente: rielaborato

    def test_finestra_otto_giorni(self):
        p = self.parse('LOM')
        for d in ('20261028', '20261027'):                      # G-8 e G-9
            write_day(p, 'PREC', d, {'A': (ts_list(d, [0]), [1.0])}, 'VALORE')
        self.run_region('LOM', today='20261105')
        for d in ('20261028', '20261027'):
            write_day(p, 'PREC', d, {'A': (ts_list(d, [0]), [7.0])}, 'VALORE')
        days, n = self.run_region('LOM', today='20261105')
        self.assertEqual(n, 1)
        self.assertEqual(days['20261028']['A']['PREC'][0], 7.0)     # G-8: rielaborato
        self.assertEqual(days['20261027']['A']['PREC'][0], 1.0)     # G-9: dalla cache

    def test_bad_cache_version_is_ignored(self):
        write_day(self.parse('LOM'), 'PREC', '20200101', {'A': (ts_list('20200101', [0]), [1.0])}, 'VALORE')
        os.makedirs(self.cache)
        with open(os.path.join(self.cache, 'LOM.json'), 'w') as f:
            json.dump({'v': 99, 'days': {'20190101': {'Z': [1, 1, None, None, None, 0]}}}, f)
        days, _ = self.run_region('LOM')
        self.assertEqual(list(days), ['20200101'])

    def test_vanished_station_file_removed(self):
        write_day(self.parse('LOM'), 'PREC', '20200101', {'A': (ts_list('20200101', [0]), [1.0])}, 'VALORE')
        os.makedirs(os.path.join(self.out, 'LOM'))
        for fn in ('Z.json', 'x.json.tmp'):
            open(os.path.join(self.out, 'LOM', fn), 'w').close()
        self.run_region('LOM')
        self.assertEqual(sorted(os.listdir(os.path.join(self.out, 'LOM'))), ['A', 'A.json', 'vars.json'])

    def test_main_writes_index(self):
        write_day(self.parse('LOM'), 'PREC', '20200101', {'A': (ts_list('20200101', [0]), [1.0])}, 'VALORE')
        write_day(self.parse('LOM'), 'PREC', '20200103', {'B': (ts_list('20200103', [0]), [1.0])}, 'VALORE')
        write_day(self.parse('PIE'), 'TEMP', '20200102', {'C': (ts_list('20200102', [0]), [3.0])}, 'VALORE')
        argv = ['history.py', '--out', self.out, '--cache', self.cache]
        with mock.patch.object(sys, 'argv', argv), contextlib.redirect_stdout(io.StringIO()):
            history.main()
        with open(os.path.join(self.out, 'index.json'), encoding='utf-8') as f:
            idx = json.load(f)
        self.assertEqual(set(idx), {'v', 'updated', 'regions'})
        self.assertEqual(idx['v'], 1)
        self.assertRegex(idx['updated'], r'^\d{4}-\d\d-\d\dT\d\d:\d\d$')
        self.assertEqual(idx['regions'], {'LOM': {'stations': 2, 'from': '20200101', 'to': '20200103'},
                                          'PIE': {'stations': 1, 'from': '20200102', 'to': '20200102'}})
        c = self.station('PIE', 'C')
        self.assertEqual(c, {'v': 1, 'd0': '20200102', 'tn': [3.0], 'tx': [3.0], 'tm': [3.0], 'ht': [1]})


class AllVariablesTest(HistoryBase):
    """Ogni grandezza dell'archivio: tipo secondo variabile e unita', un file per stazione e variabile."""

    def test_sums_in_hours_and_energy(self):
        p = self.parse('BZ')
        sec = ts_list('20200101', [10], range(0, 60, 10))                   # 6 x 600 s = un'ora di sole
        write_day(p, 'SOLEGG', '20200101', {'A': (sec, [600.0] * 6)}, 'VALORE', unit='s')
        write_day(p, 'RADSOL', '20200101', {'A': (ts_list('20200101', [10, 11]), [1000.0, 2000.0])}, 'VALORE',
                  unit='KJ/m^2')
        write_day(p, 'RADRIFL', '20200101', {'A': (ts_list('20200101', range(24)), [100.0] * 24)}, 'VALORE',
                  unit='W/mq')
        self.run_region('BZ')
        self.assertEqual(self.v2('BZ', 'A', 'SOLEGG'), {'v': 2, 'd0': '20200101', 'k': 'sum', 'u': 'h',
                                                         's': [1.0], 'h': [1]})
        rad = self.v2('BZ', 'A', 'RADSOL')
        self.assertEqual((rad['s'], rad['u']), ([3.0], 'MJ/m²'))
        self.assertEqual(self.v2('BZ', 'A', 'RADRIFL')['s'], [8.64])            # 100 W/m2 tutto il giorno

    def test_percent_wetness_is_a_band_and_direction_prevails(self):
        p = self.parse('LIG')
        write_day(p, 'BAGNATURA', '20200101', {'A': (ts_list('20200101', [0, 1]), [20.0, 40.0])}, 'VALORE',
                  unit='%')
        write_day(p, 'DVENTO', '20200101', {'A': (ts_list('20200101', [0, 1, 2]), [10.0, 350.0, 200.0])},
                  'VALORE', unit='gradi')
        self.run_region('LIG')
        b = self.v2('LIG', 'A', 'BAGNATURA')
        self.assertEqual((b['k'], b['u'], b['n'], b['x'], b['m'], b['h']),
                         ('band', '%', [20.0], [40.0], [30.0], [2]))
        self.assertEqual(self.v2('LIG', 'A', 'DVENTO'), {'v': 2, 'd0': '20200101', 'k': 'dir', 'u': '°',
                                                          'd': [0], 'h': [3]})

    def test_vars_index_codes_skipped_and_odd_folders_ignored(self):
        p = self.parse('FVG')
        write_day(p, 'UMID', '20200101', {'A': (ts_list('20200101', [0]), [80.0])}, 'VALORE', unit='%')
        write_day(p, 'PREC_TYPE', '20200101', {'A': (ts_list('20200101', [0]), [1.0])}, 'VALORE')
        write_day(p, 'TEMPACQUA 2', '20200101', {'A': (ts_list('20200101', [0]), [9.0])}, 'VALORE')
        self.run_region('FVG')
        with open(os.path.join(self.out, 'FVG', 'vars.json'), encoding='utf-8') as f:
            self.assertEqual(json.load(f), {'A': ['UMID']})
        self.assertFalse(os.path.exists(os.path.join(self.out, 'FVG', 'A.json')))   # nessuna delle cinque v1

    def test_each_variable_starts_on_its_first_day(self):
        p = self.parse('LOM')
        write_day(p, 'TEMP', '20200101', {'A': (ts_list('20200101', [0]), [3.0])}, 'VALORE', unit='°C')
        write_day(p, 'UMID', '20200103', {'A': (ts_list('20200103', [0]), [70.0])}, 'VALORE', unit='%')
        self.run_region('LOM')
        self.assertEqual((self.v2('LOM', 'A', 'TEMP')['d0'], self.v2('LOM', 'A', 'TEMP')['m']),
                         ('20200101', [3.0, None, None]))
        umid = self.v2('LOM', 'A', 'UMID')
        self.assertEqual((umid['d0'], umid['m']), ('20200103', [70.0]))


class ArpavDailyTest(HistoryBase):
    """Giornalieri ARPAV dal 2010 (arpav_storico.py) uniti allo storico del Veneto."""

    def setUp(self):
        super().setUp()
        self.arpav = os.path.join(self.tmp, 'arpav')
        p = mock.patch.object(history, 'ARPAV_DIR', self.arpav)
        p.start()
        self.addCleanup(p.stop)

    def write_arpav(self, var, year, sensors):
        """sensors = {codseq: (codice, {'AAAA-MM-GG': valore})}, come li salva arpav_storico.py."""
        d = os.path.join(self.arpav, var)
        os.makedirs(d, exist_ok=True)
        st = {cs: {'codice': code, 'giorni': g} for cs, (code, g) in sensors.items()}
        data = {'anno': year, 'stazioni': st}
        with gzip.open(os.path.join(d, '%s-%d.json.gz' % (var, year)), 'wt', encoding='utf-8') as f:
            json.dump(data, f)

    def run_ven(self):
        days, _, meta = history.process_region('VEN', self.cache)
        history.write_region('VEN', days, self.out, history.arpav_series(self.cache), meta)

    def test_arpav_before_archive_and_wins_on_overlap(self):
        self.write_arpav('LIVIDRO', 2019, {'300005668': (270, {
            '2019-12-30': {'MINIMO': -7.5, 'MEDIO': -7.4, 'MASSIMO': -7.3},
            '2019-12-31': {'MINIMO': -7.2, 'MEDIO': -7.1, 'MASSIMO': -7.0}})})
        self.write_arpav('PREC', 2019, {'300000313': (270, {'2019-12-30': 4.2, '2019-12-31': '-999'})})
        full_day = (ts_list('20191231', range(24)), [-6.0] * 24)
        two_hours = (ts_list('20200101', [0, 1]), [-6.5, -6.3])
        write_day(self.parse('VEN'), 'LIVIDRO', '20191231', {'270': full_day}, 'VM')
        write_day(self.parse('VEN'), 'LIVIDRO', '20200101', {'270': two_hours}, 'VM')
        self.run_ven()
        level = self.v2('VEN', '270', 'LIVIDRO')
        self.assertEqual(level['d0'], '20191230')
        self.assertEqual(level['n'], [-7.5, -7.2, -6.5])           # il 31 vale ARPAV, anche con 24 ore nostre
        self.assertEqual(level['m'], [-7.4, -7.1, -6.4])
        self.assertEqual(level['h'], [24, 24, 2])
        s = self.station('VEN', '270')                                # la pioggia -999 non c'e'
        self.assertEqual((s['d0'], s['p'], s['hp']), ('20191230', [4.2, None, None], [24, None, None]))
        self.assertNotIn('ln', s)

    def test_sensor_with_more_days_wins(self):
        self.write_arpav('PORTATA', 2019, {
            'a': (270, {'2019-12-31': {'MINIMO': 1, 'MEDIO': 2, 'MASSIMO': 3}}),
            'b': (270, {'2019-12-30': {'MINIMO': 10, 'MEDIO': 20, 'MASSIMO': 30},
                        '2019-12-31': {'MINIMO': 11, 'MEDIO': 21, 'MASSIMO': 31}})})
        write_day(self.parse('VEN'), 'PORTATA', '20200101', {'270': (ts_list('20200101', [0]), [5.0])}, 'VM')
        self.run_ven()
        q = self.v2('VEN', '270', 'PORTATA')
        self.assertEqual((q['d0'], q['m'], q['h']), ('20191230', [20.0, 21.0, 5.0], [24, 24, 1]))

    def test_rebuilt_only_when_files_change(self):
        self.write_arpav('TEMP', 2019, {'x': (270, {'2019-12-31': {'MINIMO': 1, 'MEDIO': 2, 'MASSIMO': 3}})})
        out = history.arpav_series(self.cache)
        f = os.path.join(out, 'TEMP', '270.json')
        self.assertEqual(comune.load_json(f),
                         {'d0': '20191231', 'k': 'band', 'u': '°C', 'a': [[1.0, 3.0, 2.0, 24]]})
        os.remove(f)
        history.arpav_series(self.cache)
        self.assertFalse(os.path.exists(f))                           # niente di nuovo: non rifa'
        self.write_arpav('TEMP', 2020, {'x': (270, {'2020-01-02': {'MINIMO': 4, 'MEDIO': 5, 'MASSIMO': 6}})})
        history.arpav_series(self.cache)
        self.assertEqual(comune.load_json(f)['a'], [[1.0, 3.0, 2.0, 24], None, [4.0, 6.0, 5.0, 24]])

    def test_no_arpav_files(self):
        self.assertIsNone(history.arpav_series(self.cache))

    def test_zero_humidity_day_is_missing(self):
        # minima a 0: letture azzerate dentro il giornaliero, minima e media false. Il giorno non vale; il
        # 31 resta quello dell'archivio, dove la regola toglie gli zeri lettura per lettura
        self.write_arpav('UMID', 2019, {'x': (270, {'2019-12-29': {'MINIMO': 40, 'MASSIMO': 90},
                                                     '2019-12-30': {'MINIMO': 0, 'MASSIMO': 95},
                                                     '2019-12-31': {'MINIMO': 0, 'MASSIMO': 97}})})
        readings = (ts_list('20191231', [10, 11, 12]), [0.0, 60.0, 70.0])
        write_day(self.parse('VEN'), 'UMID', '20191231', {'270': readings}, 'VM')
        self.run_ven()
        u = self.v2('VEN', '270', 'UMID')
        self.assertEqual((u['d0'], u['n'], u['x'], u['h']),
                         ('20191229', [40.0, None, 60.0], [90.0, None, 70.0], [24, None, 2]))

    def test_one_value_variables_and_gusts(self):
        day = {'2019-12-31': None}
        for src, val in (('VVENTO', 2.5), ('RAFF', {'MASSIMO': 11.2, 'ORAMINUTI': '15:40'}),
                         ('UMID', {'MINIMO': 38, 'MASSIMO': 100}),
                         ('DVENTO', {'GRADI': 225.0, 'SETTORE': 'SO'}),
                         ('RADSOL', '24.130')):
            day['2019-12-31'] = val
            self.write_arpav(src, 2019, {'x' + src: (270, dict(day))})
        write_day(self.parse('VEN'), 'PREC', '20200101', {'270': (ts_list('20200101', [0]), [0.0])}, 'VM')
        self.run_ven()
        v = lambda var: json.load(open(os.path.join(self.out, 'VEN', '270', var + '.json'), encoding='utf-8'))
        self.assertEqual((v('VVENTO')['n'], v('VVENTO')['x'], v('VVENTO')['m']), ([None, None], [None, None],
                                                                                  [2.5, None]))
        self.assertEqual((v('VVENTOMAX')['x'], v('VVENTOMAX')['u']), ([11.2, None], 'm/s'))   # raffica ARPAV
        self.assertEqual((v('UMID')['n'], v('UMID')['x'], v('UMID')['m']), ([38.0, None], [100.0, None],
                                                                            [None, None]))
        self.assertEqual((v('DVENTO')['k'], v('DVENTO')['d']), ('dir', [225, None]))
        self.assertEqual((v('RADSOL')['k'], v('RADSOL')['u'], v('RADSOL')['s']),
                         ('sum', 'MJ/m²', [24.13, None]))
        with open(os.path.join(self.out, 'VEN', 'vars.json'), encoding='utf-8') as f:
            self.assertEqual(json.load(f),
                             {'270': ['DVENTO', 'PREC', 'RADSOL', 'UMID', 'VVENTO', 'VVENTOMAX']})


class HiddenSourcesTest(HistoryBase):
    """OSMER (FVG) nascosta: lo Storico la tiene in cache ma non la pubblica; della Protezione Civile FVG, sulle
    stesse stazioni, restano le acque. Riaccesa, torna tutto dalla cache."""

    def setUp(self):
        super().setUp()
        d = '20200101'
        write_day(self.parse('FVG'), 'TEMP', d, {'A1': (ts_list(d, [0, 1]), [4.0, 8.0])}, 'VALORE')
        write_day(self.parse('PC_FVG'), 'TEMP', d, {'P1': (ts_list(d, [0, 1]), [4.0, 8.0]),
                                                    'P2': (ts_list(d, [0, 1]), [3.0, 5.0])}, 'VALORE')
        write_day(self.parse('PC_FVG'), 'LIVIDRO', d, {'P1': (ts_list(d, [0, 1]), [1.0, 1.2])}, 'VALORE',
                  unit='m')
        comune.save_json({'P1': {'NOME': 'Uno', 'LAT': 46.1, 'LON': 13.0},
                          'P2': {'NOME': 'Due', 'LAT': 46.5, 'LON': 13.0}},
                         os.path.join(self.parse('PC_FVG'), 'stazioni.json'))
        with open(os.path.join(self.base, 'FVG', 'stazioni_coords.csv'), 'w', encoding='utf-8') as f:
            f.write('scode,lat,lon,nome,match\nA1,46.1,13.0,Uno,sigla\n')

    def main(self):
        argv = ['history.py', '--out', self.out, '--cache', self.cache]
        with mock.patch.object(sys, 'argv', argv), contextlib.redirect_stdout(io.StringIO()):
            history.main()

    def test_osmer_in_cache_ma_non_pubblicata(self):
        os.makedirs(os.path.join(self.out, 'FVG', 'A1'))           # pubblicata prima di nasconderla
        self.main()
        self.assertFalse(os.path.exists(os.path.join(self.out, 'FVG')))
        self.assertTrue(os.path.exists(os.path.join(self.cache, 'FVG.json')))
        with open(os.path.join(self.out, 'index.json'), encoding='utf-8') as f:
            self.assertEqual(sorted(json.load(f)['regions']), ['PC_FVG'])
        self.assertEqual(os.listdir(os.path.join(self.out, 'PC_FVG', 'P1')), ['LIVIDRO.json'])
        self.assertFalse(self.has_v1('PC_FVG', 'P1'))                # niente temperatura per la Climatologia
        self.assertEqual(self.v2('PC_FVG', 'P2', 'TEMP')['d0'], '20200101')

    def test_riaccesa_torna_tutto(self):
        self.main()
        with mock.patch.object(comune, 'HIDDEN_SOURCES', set()):
            self.main()
        self.assertEqual(self.v2('FVG', 'A1', 'TEMP')['d0'], '20200101')
        self.assertEqual(self.v2('PC_FVG', 'P1', 'TEMP')['d0'], '20200101')


if __name__ == '__main__':
    unittest.main()
