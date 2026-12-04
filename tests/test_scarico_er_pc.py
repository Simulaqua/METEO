# Prove di dati_pc.py, dati_emilia_romagna.py e recover.py su risposte finte, senza rete: i casi che le risposte
# registrate di test_scarico.py non hanno.
#   /usr/bin/python3 -m unittest tests.test_scarico_er_pc -v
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


if __name__ == '__main__':
    unittest.main()
