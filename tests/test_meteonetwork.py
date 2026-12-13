import datetime
import unittest
from unittest import mock

from meteo.fonti import meteonetwork as mnw


def station(code, prods, lat=45.4, lon=11.9):
    return {'stat': {'lat': lat, 'lon': lon, 'net': 'mnw', 'details': [{'var': 'B01019', 'val': code}]},
            'prod': [{'var': var, 'lev': '103,2000,0,0', 'trange': trange,
                      'val': [{'val': x, 'ref': ref, 'rel': rel} for ref, x, rel in vals]}
                     for var, trange, vals in prods]}


class MeteoNetworkTest(unittest.TestCase):
    def test_query_last_hours_of_our_products(self):
        q = mnw.query(datetime.datetime(2026, 12, 2, 11, 25))
        self.assertEqual(q['q'], 'reftime: >=2026-12-02 05:25,<=2026-12-02 11:25;product:B12101 or B13003 or '
                                 'B13011 or B11001 or B11002 or B14198;license:CCBY_COMPLIANT')
        self.assertEqual((q['networks'], q['lonmin'], q['latmax']), ('mnw', 6.6, 47.1))

    def test_parse_our_regions_units_and_solar_time(self):
        answer = {'data': [
            station('vnt012', [('B12101', '254,0,0', [('2026-12-02T10:00:00', 275.15, 1),
                                                      ('2026-12-02T11:00:00', 280.0, 0)]),
                               ('B13011', '1,0,3600', [('2026-12-02T11:00:00', 0.4, 1)]),
                               ('B13011', '254,0,0', [('2026-12-02T11:00:00', 9.9, 1)]),
                               ('B11002', '254,0,0', [('2026-12-02T11:00:00', 2.5, 1)]),
                               ('B99999', '254,0,0', [('2026-12-02T11:00:00', 1.0, 1)])]),
            station('tsc001', [('B12101', '254,0,0', [('2026-12-02T10:00:00', 280.0, 1)])])]}
        stations, readings = mnw.parse(answer)
        self.assertEqual(stations, {'vnt012': {'LAT': 45.4, 'LON': 11.9}})
        self.assertEqual(readings, {'TEMP': {'vnt012': [('202612021100', 2.0)]},
                                    'PREC': {'vnt012': [('202612021200', 0.4)]},
                                    'VVENTO': {'vnt012': [('202612021200', 2.5)]}})

    def test_place_from_the_two_nominatim_answers(self):
        town = {'name': 'Frassinoro', 'place_rank': 16, 'address': {'village': 'Frassinoro'}}
        spot = {'address': {'hamlet': 'Pianello', 'village': 'Sassatella', 'ISO3166-2-lvl6': 'IT-MO'}}
        self.assertEqual(mnw.place(town, spot), ('Sassatella', 'Frassinoro', 'MO'))
        town = {'name': 'Gambettola', 'place_rank': 16, 'address': {'ISO3166-2-lvl6': 'IT-FC'}}
        spot = {'address': {'hamlet': 'Bulgaria'}}
        self.assertEqual(mnw.place(town, spot), ('Bulgaria', 'Gambettola', 'FC'))
        self.assertEqual(mnw.place({'name': 'Mare Adriatico', 'place_rank': 4}, {}), (None, None, None))

    def test_names_once_per_station_and_without_duplicates(self):
        answers = {45.1: ({'name': 'Padova', 'place_rank': 16}, {'address': {'city': 'Padova'}}),
                   45.2: ({'name': 'Padova', 'place_rank': 16}, {'address': {'city': 'Padova'}}),
                   45.3: ({'name': 'Mare', 'place_rank': 4}, {})}
        asked = []
        find = lambda lat, lon, zoom: asked.append((lat, zoom)) or answers[lat][zoom == 14]
        stations = {code: {'LAT': 45.0 + i / 10, 'LON': 11.0 + i / 10}
                    for i, code in enumerate(('vnt000', 'vnt001', 'vnt002', 'vnt003', 'vnt004'))}
        registry = {'vnt000': {'NOME': 'Abano Terme', 'COMUNE': 'Abano Terme', 'PROVINCIA': 'PD'}}
        with mock.patch.object(mnw.time, 'sleep'):
            self.assertEqual(mnw.name_stations(stations, registry, budget=3, find=find), 3)
        self.assertEqual(asked, [(45.1, 10), (45.1, 14), (45.2, 10), (45.2, 14), (45.3, 10), (45.3, 14)])
        self.assertEqual({c: (m['NOME'], m.get('COMUNE'), m.get('PROVINCIA')) for c, m in stations.items()},
                         {'vnt000': ('Abano Terme', 'Abano Terme', 'PD'),
                          'vnt001': ('Padova', 'Padova', None),
                          'vnt002': ('Padova (vnt002)', 'Padova', None),
                          'vnt003': ('vnt003', None, None),
                          'vnt004': ('vnt004', None, None)})
        self.assertIn('COMUNE', stations['vnt003'])              # cercata senza esito: non si ricerca
        self.assertNotIn('COMUNE', stations['vnt004'])           # oltre il limite: il prossimo giro

    def test_altitudes_once_per_station_in_batches_of_100(self):
        stations = {'vnt%03d' % i: {'LAT': 45.0, 'LON': 11.0 + i / 1000} for i in range(103)}
        registry = {'vnt000': {'QUOTA': 12}, 'vnt001': {'QUOTA': None}}
        asked = []

        def fetch(points):
            asked.append(len(points))
            return [100.4] * len(points) if len(asked) == 1 else [None]
        with mock.patch.object(mnw.time, 'sleep'):
            self.assertEqual(mnw.add_altitudes(stations, registry, fetch=fetch), 101)
        self.assertEqual(asked, [100, 1])
        self.assertEqual([stations[c]['QUOTA'] for c in ('vnt000', 'vnt001', 'vnt002', 'vnt102')],
                         [12, None, 100, None])

    def test_altitudes_stop_at_the_first_error(self):
        def fetch(points):
            raise IOError('429')
        stations = {'vnt001': {'LAT': 45.1, 'LON': 11.1}}
        self.assertEqual(mnw.add_altitudes(stations, {}, fetch=fetch), 0)
        self.assertEqual(stations, {'vnt001': {'LAT': 45.1, 'LON': 11.1}})

    def test_naming_stops_at_the_first_error(self):
        def find(lat, lon, zoom):
            raise IOError('429')
        stations = {'vnt001': {'LAT': 45.1, 'LON': 11.1}, 'vnt002': {'LAT': 45.2, 'LON': 11.2}}
        self.assertEqual(mnw.name_stations(stations, {}, find=find), 0)
        self.assertEqual(stations, {'vnt001': {'LAT': 45.1, 'LON': 11.1, 'NOME': 'vnt001'},
                                    'vnt002': {'LAT': 45.2, 'LON': 11.2, 'NOME': 'vnt002'}})


if __name__ == '__main__':
    unittest.main()
