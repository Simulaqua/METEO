import calendar
import datetime
import unittest

from meteo.fonti import aeroporti as aero


def metar(icao, raw, **fields):
    epoch = calendar.timegm(datetime.datetime(2026, 12, 2, 11, 50).timetuple())
    rec = {'icaoId': icao, 'obsTime': epoch, 'rawOb': raw, 'lat': 45.5, 'lon': 12.35, 'elev': 3}
    rec.update(fields)
    return rec


class AeroportiTest(unittest.TestCase):
    def test_visibility_from_the_bulletin_in_metres(self):
        self.assertEqual(aero.visibility('METAR LIPZ 021150Z 02005KT CAVOK 07/01 Q1031', '6+'), 10000)
        raw = 'METAR LIPX 021150Z VRB02KT 2000 -RA BR FEW008 03/02 Q1028'
        self.assertEqual(aero.visibility(raw, 1.24), 2000)
        self.assertEqual(aero.visibility('METAR LIPB 021150Z 27004KT 9999 FEW040 05/M01 Q1030', '6+'), 10000)
        self.assertEqual(aero.visibility('METAR LIMJ 021150Z 00000KT 0800 FG VV001 01/01 Q1010', 0.5), 800)
        self.assertEqual(aero.visibility('METAR LIPE 021150Z 27004KT 1/2SM FG Q1010', 0.5), 800)
        self.assertIsNone(aero.visibility('METAR LIPE 021150Z 27004KT Q1010', None))

    def test_precipitation_type_and_cloudiness_on_the_osmer_scales(self):
        self.assertEqual([aero.prec_type(w) for w in (None, 'BR', '-RA BR', '+SHRASN', '-SN VCSH', 'TSGR')],
                         [0, 0, 1, 2, 3, 3])
        covers = ('CAVOK', 'NSC', 'FEW', 'SCT', 'BKN', 'OVC', 'VV', None)
        self.assertEqual([aero.cloudiness(c) for c in covers], [1, 1, 2, 3, 4, 5, 5, None])

    def test_parse_units_and_solar_time(self):
        records = [
            metar('LIPZ', 'METAR LIPZ 021150Z 02005G15KT CAVOK 07/01 Q1031 NOSIG', temp=7, dewp=1, wdir=20,
                  wspd=5, wgst=15, altim=1031, visib='6+', cover='CAVOK', clouds=[]),
            metar('LIPX', 'METAR LIPX 021150Z VRB02KT 2000 -RA BR FEW008 BKN015 03/02 Q1028', temp=3, dewp=2,
                  wdir='VRB', wspd=2, altim=1028, visib=1.24, cover='BKN', wxString='-RA BR',
                  clouds=[{'cover': 'FEW', 'base': 800}, {'cover': 'BKN', 'base': 1500}]),
            metar('LIMJ', 'METAR LIMJ 021150Z 00000KT 9999 OVC012 01/00 Q1010', temp=None, dewp=0, wdir=0,
                  wspd=0, altim=1010, cover='OVC', clouds=[{'cover': 'OVC', 'base': 1200}]),
            metar('LSZH', 'METAR LSZH 021150Z 00000KT CAVOK 01/00 Q1010', temp=1)]
        stations, readings = aero.parse(records)
        self.assertEqual(sorted(stations), ['LIMJ', 'LIPX', 'LIPZ'])
        self.assertEqual(stations['LIPZ'], {'NOME': 'Venezia Tessera', 'COMUNE': 'Venezia', 'PROVINCIA': 'VE',
                                            'LAT': 45.5, 'LON': 12.35, 'QUOTA': 3})
        at = '202612021250'
        self.assertEqual(readings['TEMP'], {'LIPZ': [(at, 7.0)], 'LIPX': [(at, 3.0)]})
        self.assertEqual(readings['TDEW'], {'LIPZ': [(at, 1.0)], 'LIPX': [(at, 2.0)], 'LIMJ': [(at, 0.0)]})
        self.assertEqual(readings['DVENTO'], {'LIPZ': [(at, 20.0)]})
        self.assertEqual(readings['VVENTO'], {'LIPZ': [(at, 2.6)], 'LIPX': [(at, 1.0)], 'LIMJ': [(at, 0.0)]})
        self.assertEqual(readings['VVENTOMAX'], {'LIPZ': [(at, 7.7)]})
        self.assertEqual(readings['PRESS'],
                         {'LIPZ': [(at, 1031.0)], 'LIPX': [(at, 1028.0)], 'LIMJ': [(at, 1010.0)]})
        self.assertEqual(readings['VISIB'],
                         {'LIPZ': [(at, 10000)], 'LIPX': [(at, 2000)], 'LIMJ': [(at, 10000)]})
        self.assertEqual(readings['CLOUDINESS'], {'LIPZ': [(at, 1)], 'LIPX': [(at, 4)], 'LIMJ': [(at, 5)]})
        self.assertEqual(readings['BASENUBI'], {'LIPX': [(at, 240)], 'LIMJ': [(at, 370)]})
        self.assertEqual(readings['PREC_TYPE'], {'LIPZ': [(at, 0)], 'LIPX': [(at, 1)], 'LIMJ': [(at, 0)]})
        self.assertEqual(readings['METAR']['LIPX'],
                         [(at, 'METAR LIPX 021150Z VRB02KT 2000 -RA BR FEW008 BKN015 03/02 Q1028')])


if __name__ == '__main__':
    unittest.main()
