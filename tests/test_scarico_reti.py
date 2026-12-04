# Prove degli scarichi a stazioni (Veneto, FVG, Trentino, Alto Adige, Lombardia), dell'aria e degli attrezzi di
# comune.py che usano, senza rete: le risposte sono finte e le cartelle temporanee.
#   /usr/bin/python3 -m unittest tests.test_scarico_reti -v
import contextlib, importlib.util, io, json, os, sys, tempfile, time, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_file(name):
    """Lo script come modulo nuovo, così una prova può cambiargli le cartelle senza toccare le altre."""
    spec = importlib.util.spec_from_file_location(os.path.splitext(name)[0], os.path.join(PROJECT, name))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_json(path):
    with open(path, encoding='utf-8') as fp:
        return json.load(fp)


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as fp:
        json.dump(data, fp)


def touch(path, hours_ago):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as fp:
        fp.write('[]')
    moment = time.time() - hours_ago * 3600
    os.utime(path, (moment, moment))


class TestLombardia(unittest.TestCase):

    def test_orfani_tolti(self):
        # un giro interrotto lascia i suoi file scaricati: un giro riuscito toglie quelli più vecchi di
        # STALE_HOURS ore, non quelli di un giro forse ancora in corso
        lom = load_file('dati_lombardia.py')
        answers = {'latest': (b'', [{'data': '2026-11-05T03:50:00.000'}]), 'window': (b'[]', [])}
        fetch = lambda url, params, timeout, debug=False: answers['latest' if '$select' in params else 'window']
        with tempfile.TemporaryDirectory() as folder:
            lom.DOWNLOAD_DIR = os.path.join(folder, 'data-downloaded')
            lom.PARSE_DIR = os.path.join(folder, 'data-parsed')
            lom.STATIONS_JSON = os.path.join(lom.PARSE_DIR, 'stazioni.json')
            lom.REGISTRY_JSON = os.path.join(lom.PARSE_DIR, 'anagrafica.json')
            write_json(lom.REGISTRY_JSON, [{'idsensore': '1', 'tipologia': 'Temperatura', 'idstazione': '7'}])
            raw = os.path.join(lom.DOWNLOAD_DIR, lom.RAW_SUBDIR)
            touch(os.path.join(raw, '20261104-200000-dati.json'), 7)
            touch(os.path.join(raw, '20261104-203000-dati.json.tmp'), 7)
            touch(os.path.join(raw, '20261105-030000-dati.json'), 1)
            with mock.patch.object(lom, 'fetch_json', side_effect=fetch), \
                    mock.patch.object(sys, 'argv', ['dati_lombardia.py']), \
                    contextlib.redirect_stdout(io.StringIO()):
                lom.main()
            self.assertEqual(os.listdir(raw), ['20261105-030000-dati.json'])


if __name__ == '__main__':
    unittest.main()
