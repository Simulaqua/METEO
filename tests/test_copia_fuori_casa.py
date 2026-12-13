# Copia fuori casa (copia_fuori_casa.py): i pacchi per cartella e mese, rifatti solo se cambiati, e la scelta di
# quelli da scaricare sul Mac. Lo scarico vero (ssh e tar dal Pi) non gira qui.
#   /usr/bin/python3 -m unittest tests.test_copia_fuori_casa -v
import os, sys, tarfile, tempfile, unittest

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT)
from meteo.archivio import copia_fuori_casa as copia


def write(path, text, mtime=1764600000):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as fp:
        fp.write(text)
    os.utime(path, (mtime, mtime))


def unpacked(dest):
    """{percorso: testo} di tutti i pacchi di dest estratti insieme, come per un ripristino."""
    out = {}
    for folder, _, files in os.walk(dest):
        for name in files:
            with tarfile.open(os.path.join(folder, name)) as tar:
                for member in tar.getmembers():
                    out[member.name] = tar.extractfile(member).read().decode('utf-8')
    return out


class TestCopiaFuoriCasa(unittest.TestCase):

    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.mirror, self.dest, self.scratch = (os.path.join(self.root.name, name)
                                                for name in ('METEO-dati', 'icloud', 'lavoro'))
        os.makedirs(self.scratch)
        self.files = {'ER/data-parsed/TEMP/TEMP-20261201.json.gz': 'a',
                      'ER/data-parsed/TEMP/TEMP-20261130.json.gz': 'b',
                      'ER/data-parsed/stazioni.json': 'c', 'VEN/data-parsed/PREC/PREC-20221006.json': 'd',
                      'VEN/zero_idrometrici.json': 'e', 'tracking.log': 'f'}
        # altri dieci giorni di dicembre: togliere un mese di un solo file resta sopra il 90% dell'archivio
        self.files.update({'ER/data-parsed/UMID/UMID-202612%02d.json.gz' % day: str(day) for day in range(1, 11)})
        for relpath, text in self.files.items():
            write(os.path.join(self.mirror, relpath), text)
        write(os.path.join(self.mirror, 'old', 'download_data.py'), 'vecchio ARPAV')

    def test_nomi_dei_pacchi(self):
        self.assertEqual(copia.pack_name('ER/data-parsed/TEMP/TEMP-20261201.json.gz'), 'ER/ER-2026-12.tar.gz')
        self.assertEqual(copia.pack_name('ER/data-parsed/stazioni.json'), 'ER/ER-altro.tar.gz')
        self.assertEqual(copia.pack_name('tracking.log'), '_radice.tar.gz')
        # un numero che non e' una data resta nel pacco del resto; old/ resta fuori
        self.assertEqual(copia.pack_name('LOM/data-parsed/S20261399.json'), 'LOM/LOM-altro.tar.gz')
        self.assertIsNone(copia.pack_name('old/download_data.py'))

    def test_pacchi_rifatti_solo_se_cambiati(self):
        state, rebuilt, _ = copia.update(self.mirror, self.dest, {}, self.scratch)
        self.assertEqual(rebuilt, 6)
        self.assertEqual(sorted(state['pacchi']), ['ER/ER-2026-11.tar.gz', 'ER/ER-2026-12.tar.gz', 'ER/ER-altro.tar.gz',
                                                   'VEN/VEN-2022-10.tar.gz', 'VEN/VEN-altro.tar.gz', '_radice.tar.gz'])
        self.assertEqual(state['file'], 14)
        self.assertEqual(unpacked(self.dest), self.files)
        self.assertEqual(os.listdir(self.scratch), [])
        # niente di cambiato: nessun pacco rifatto
        self.assertEqual(copia.update(self.mirror, self.dest, state, self.scratch)[1], 0)
        # un file cambiato rifa' solo il suo pacco; un mese sparito toglie il suo
        write(os.path.join(self.mirror, 'ER/data-parsed/TEMP/TEMP-20261201.json.gz'), 'a2', mtime=1764700000)
        os.remove(os.path.join(self.mirror, 'VEN/data-parsed/PREC/PREC-20221006.json'))
        state, rebuilt, _ = copia.update(self.mirror, self.dest, state, self.scratch)
        self.assertEqual(rebuilt, 1)
        self.assertFalse(os.path.exists(os.path.join(self.dest, 'VEN', 'VEN-2022-10.tar.gz')))
        self.assertEqual(unpacked(self.dest)['ER/data-parsed/TEMP/TEMP-20261201.json.gz'], 'a2')

    def test_archivio_sceso_non_tocca_icloud(self):
        state, _, _ = copia.update(self.mirror, self.dest, {}, self.scratch)
        before = unpacked(self.dest)
        # due file d'archivio su quattordici spariti: sotto il 90%
        for relpath in ('ER/data-parsed/TEMP/TEMP-20261130.json.gz',
                        'VEN/data-parsed/PREC/PREC-20221006.json'):
            os.remove(os.path.join(self.mirror, relpath))
        self.assertIsNone(copia.update(self.mirror, self.dest, state, self.scratch))
        self.assertEqual(unpacked(self.dest), before)


    def test_pacchi_da_scaricare(self):
        index = {'pacchi': {'ER/ER-2026-12.tar.gz': 'b', 'ER/ER-altro.tar.gz': 'c', '_radice.tar.gz': 'd'}}
        state = {'pacchi': {'ER/ER-2026-12.tar.gz': 'a', 'ER/ER-altro.tar.gz': 'c', '_radice.tar.gz': 'd'}}
        for pack in ('ER/ER-2026-12.tar.gz', 'ER/ER-altro.tar.gz'):
            write(os.path.join(self.dest, pack), 'x')
        # cambiato da state o mancante in dest: si scarica; uguale e presente: no
        self.assertEqual(copia.to_fetch(index, state, self.dest), ['ER/ER-2026-12.tar.gz', '_radice.tar.gz'])


if __name__ == '__main__':
    unittest.main()
