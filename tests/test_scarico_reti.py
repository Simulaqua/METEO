# Prove degli scarichi a stazioni (Veneto, FVG, Trentino, Alto Adige, Lombardia), dell'aria e degli attrezzi
# di comune.py che usano, senza rete: le risposte sono finte e le cartelle temporanee.
#   /usr/bin/python3 -m unittest tests.test_scarico_reti -v
import contextlib, importlib.util, io, json, os, sys, tempfile, time, unittest
from unittest import mock

import requests

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT)
import comune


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


def use_folder(script, folder):
    """Le cartelle di uno script di scarico dentro folder."""
    script.DOWNLOAD_DIR = os.path.join(folder, 'data-downloaded')
    script.PARSE_DIR = os.path.join(folder, 'data-parsed')
    script.STATIONS_JSON = os.path.join(script.PARSE_DIR, 'stazioni.json')


def answer(body, status=200):
    """Una risposta HTTP finta con il corpo body."""
    response = requests.Response()
    response.status_code = status
    response._content = body.encode('utf-8') if isinstance(body, str) else body
    response.url = 'https://fonte.invalid/'
    return response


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
        def fetch(url, params, timeout, debug=False):
            return answers['latest' if '$select' in params else 'window']

        with tempfile.TemporaryDirectory() as folder:
            use_folder(lom, folder)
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


FVG_STATION = ('<data><meteo_data><observation_time>05/11/2026 01.00 UTC</observation_time>'
               '<station_id>%s</station_id><station_name>Stazione %s</station_name>'
               '<station_altitude quota="m">100</station_altitude>'
               '<t180 um="°C">9.5</t180></meteo_data></data>')
TN_LIST = ('<ArrayOfAnagrafica xmlns="http://www.meteotrentino.it/">'
           + ''.join('<anagrafica><codice>%s</codice><nome>Stazione %s</nome><fine /></anagrafica>'
                     % (code, code) for code in ('T1', 'T2', 'T3'))
           + '</ArrayOfAnagrafica>')
TN_STATION = ('<datiOggi xmlns="http://www.meteotrentino.it/"><temperature><temperatura_aria UM="°C">'
              '<data>2026-11-05T01:00:00</data><temperatura>9.5</temperatura>'
              '</temperatura_aria></temperature></datiOggi>')


class TestStazionePersa(unittest.TestCase):
    """Un file di stazione che non arriva salta solo quella stazione, con una riga SKIP: le altre del giro
    entrano lo stesso (FVG ha solo l'ultima ora, perderla per tutte non si recupera)."""

    def run_source(self, name, answers):
        """download e parse dello script name con comune.get che risponde answers(url); l'uscita del giro e le
        stazioni nel file della TEMP del 2026-11-05."""
        script = load_file(name)
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(comune, 'get', side_effect=lambda url, **kwargs: answers(url)), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            use_folder(script, folder)
            script.parse(script.download())
            day = read_json(os.path.join(script.PARSE_DIR, 'TEMP', 'TEMP-20261105.json'))
        return output.getvalue(), sorted(day)

    def test_fvg(self):
        def answers(url):
            if url.endswith('/B2.xml'):
                raise requests.Timeout('nessuna risposta')
            if url.endswith('.xml'):
                return answer(FVG_STATION % ((url[-6:-4],) * 2))
            return answer('<a href="stazioni/A1.xml"> <a href="stazioni/B2.xml"> <a href="stazioni/C3.xml">')

        output, stations = self.run_source('dati_fvg.py', answers)
        self.assertEqual(stations, ['A1', 'C3'])
        self.assertIn('SKIP 20', output)

    def test_trentino(self):
        def answers(url):
            if url.endswith('=T2'):
                raise requests.ConnectionError('rete assente')
            return answer(TN_STATION if '=' in url else TN_LIST)

        output, stations = self.run_source('dati_trentino.py', answers)
        self.assertEqual(stations, ['T1', 'T3'])
        self.assertIn('SKIP 20', output)


class TestComune(unittest.TestCase):

    def test_fetch(self):
        # un file che non arriva, per la rete o per lo stato HTTP, non si scrive e dà None
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()) as output:
            path = os.path.join(folder, 'a.xml')
            with mock.patch.object(comune, 'get', return_value=answer('<a/>')):
                self.assertEqual(comune.fetch('https://fonte.invalid/a.xml', path), path)
            with open(path, 'rb') as fp:
                self.assertEqual(fp.read(), b'<a/>')
            missing = os.path.join(folder, 'b.xml')
            with mock.patch.object(comune, 'get', return_value=answer('non trovato', 404)):
                self.assertIsNone(comune.fetch('https://fonte.invalid/b.xml', missing))
            with mock.patch.object(comune, 'get', side_effect=requests.Timeout('lenta')):
                self.assertIsNone(comune.fetch('https://fonte.invalid/b.xml', missing))
            self.assertFalse(os.path.exists(missing))
        self.assertEqual(output.getvalue().count('SKIP b.xml'), 2)


if __name__ == '__main__':
    unittest.main()
