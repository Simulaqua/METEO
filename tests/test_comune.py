import ast
import glob
import gzip
import http.server
import io
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from unittest import mock

import requests

from meteo import comune
from meteo.comune import (USER_AGENT, aware_to_solar, civil_to_solar, day_files, delete_downloaded, get, get_json,
                          get_text, is_dst_civil, is_dst_solar, load_json, merge_readings, save_json, save_url, slug,
                          to_float, utc_to_solar, value_key, write_parsed)

RADICE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ServerLocale:
    """Server HTTP locale: opzionalmente la prima connessione cade, le altre rispondono."""

    def __init__(self, cadi_la_prima=False, status=200, corpo=b'{"x": 1}', muto=False):
        self.user_agents = []
        self.fine = threading.Event()
        self.connessioni = 0
        padre = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                padre.connessioni += 1
                if muto:  # accetta e non risponde mai
                    padre.fine.wait(10)
                    return
                if cadi_la_prima and padre.connessioni == 1:
                    self.connection.close()
                    return
                padre.user_agents.append(self.headers.get('User-Agent'))
                self.send_response(status)
                self.send_header('Content-Length', str(len(corpo)))
                self.end_headers()
                self.wfile.write(corpo)

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = 'http://127.0.0.1:%d/' % self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.fine.set()
        self.server.shutdown()
        self.server.server_close()


class TestOraLegale(unittest.TestCase):
    def test_ora_legale_marzo(self):  # 2026: ultima domenica di marzo = 29
        self.assertEqual([is_dst_civil(datetime(2026, 3, 29, h)) for h in (1, 2, 3)], [False, True, True])

    def test_ora_legale_ottobre(self):  # 2026: ultima domenica di ottobre = 25
        self.assertEqual([is_dst_civil(datetime(2026, 10, 25, h)) for h in (1, 2, 3)], [True, True, False])

    def test_da_civile_a_solare(self):
        self.assertEqual(civil_to_solar(datetime(2026, 7, 1, 12, 30)), '202607011130')
        self.assertEqual(civil_to_solar(datetime(2026, 12, 1, 12, 30)), '202612011230')

    def test_da_utc_a_solare(self):
        self.assertEqual(utc_to_solar(datetime(2026, 7, 1, 23, 30)), '202607020030')

    def test_da_istante_con_fuso_a_solare(self):
        self.assertEqual(aware_to_solar(datetime(2026, 7, 1, 12, 0, tzinfo=timezone(timedelta(hours=2)))), '202607011100')
        self.assertEqual(aware_to_solar(datetime(2026, 1, 1, 23, 0, tzinfo=timezone.utc)), '202601020000')


class TestPiccoli(unittest.TestCase):
    def test_to_float(self):
        self.assertEqual([to_float(x) for x in ('1.5', 2, '', None, 'n.d.', 'nan')],
                         [1.5, 2.0, None, None, None, None])

    def test_region_dir(self):
        self.assertEqual(comune.region_dir('VEN'), os.path.join(comune.DATA, 'VEN'))

    def test_aux_path(self):
        # il file scritto da un programma fra i dati, se c'è, se no quello fisso di config/
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data)
        fixed = os.path.join(comune.CODE, 'config', 'VEN', 'zero_idrometrici.json')
        self.assertEqual(comune.aux_path('VEN', 'zero_idrometrici.json', data), fixed)
        self.assertTrue(os.path.isfile(fixed))
        written = os.path.join(data, 'VEN', 'zero_idrometrici.json')
        save_json({}, written)
        self.assertEqual(comune.aux_path('VEN', 'zero_idrometrici.json', data), written)

    def test_dati_accanto_al_codice(self):
        # senza METEO_DATI i dati stanno nella cartella sorella METEO-dati
        code = 'from meteo import comune; print(comune.CODE); print(comune.DATA)'
        env = {k: v for k, v in os.environ.items() if k != 'METEO_DATI'}
        out = subprocess.run([sys.executable, '-c', code], cwd=RADICE, env=env, capture_output=True, text=True)
        self.assertEqual(out.stdout.split(), [RADICE, os.path.join(os.path.dirname(RADICE), 'METEO-dati')])


class TestJson(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def test_salva_e_rilegge(self):
        p = os.path.join(self.dir, 'sotto', 'f.json')
        save_json({'b': 'àè', 'a': 1}, p, sort_keys=True)
        with open(p, 'rb') as fp:
            self.assertEqual(fp.read(), '{"a":1,"b":"àè"}'.encode('utf-8'))
        self.assertEqual(load_json(p), {'a': 1, 'b': 'àè'})
        self.assertEqual(os.listdir(os.path.dirname(p)), ['f.json'])

    def test_chiavi_non_ordinate_di_default(self):
        p = os.path.join(self.dir, 'f.json')
        save_json({'b': 1, 'a': 2}, p)
        with open(p, 'rb') as fp:
            self.assertEqual(fp.read(), b'{"b":1,"a":2}')

    def test_temporaneo_per_processo(self):
        # recover.py e uno scarico possono scrivere lo stesso file nello stesso momento: con un temporaneo comune il
        # JSON uscirebbe mescolato
        p = os.path.join(self.dir, 'f.json')
        with mock.patch.object(comune.os, 'replace', wraps=os.replace) as replace:
            save_json({'a': 1}, p)
        replace.assert_called_once_with('%s.%d.tmp' % (p, os.getpid()), p)
        self.assertEqual(os.listdir(self.dir), ['f.json'])

    def test_carica_mancante_vuoto_rotto(self):
        vuoto = os.path.join(self.dir, 'vuoto.json')
        rotto = os.path.join(self.dir, 'rotto.json')
        with open(vuoto, 'w') as fp:
            fp.write('  \n')
        with open(rotto, 'w') as fp:
            fp.write('{"a": [1,')
        mancante = os.path.join(self.dir, 'mancante.json')
        self.assertEqual([load_json(mancante), load_json(vuoto), load_json(rotto)], [{}, {}, {}])


class TestRete(unittest.TestCase):
    def test_get_manda_lo_user_agent_e_riprova(self):
        s = ServerLocale(cadi_la_prima=True)
        self.addCleanup(s.close)
        with mock.patch('meteo.comune.time.sleep') as dorme:
            self.assertEqual(get_json(s.url), {'x': 1})
        dorme.assert_called_once_with(5)
        self.assertEqual(s.user_agents, [USER_AGENT])

    def test_get_non_solleva_per_lo_stato(self):
        s = ServerLocale(status=404, corpo=b'no')
        self.addCleanup(s.close)
        self.assertEqual(get(s.url).status_code, 404)

    def test_get_json_errore_http(self):
        s = ServerLocale(status=500, corpo=b'{}')
        self.addCleanup(s.close)
        with self.assertRaises(requests.HTTPError):
            get_json(s.url)

    def test_get_text_decodifica_utf8(self):
        s = ServerLocale(corpo='àè'.encode('utf-8'))
        self.addCleanup(s.close)
        self.assertEqual(get_text(s.url), 'àè')

    def test_get_non_riprova_dopo_un_timeout(self):
        s = ServerLocale(muto=True)
        self.addCleanup(s.close)
        with mock.patch('meteo.comune.time.sleep') as dorme:
            with self.assertRaises(requests.Timeout):
                get(s.url, timeout=0.5)
        self.assertEqual(s.connessioni, 1)
        dorme.assert_not_called()

    def test_get_solleva_dopo_due_tentativi(self):
        with mock.patch('meteo.comune.time.sleep'), \
                mock.patch('meteo.comune.requests.get', side_effect=requests.ConnectionError) as g:
            with self.assertRaises(requests.ConnectionError):
                get('http://x.invalid/')
        self.assertEqual(g.call_count, 2)


class TestSaveUrl(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def test_slug(self):
        self.assertEqual(slug('Lago di Garda'), 'Lago_di_Garda')
        self.assertEqual(slug(''), 'staz')
        self.assertEqual(slug(None, 'lago'), 'lago')

    def test_save_url(self):
        s = ServerLocale(status=404, corpo=b'non trovato')
        self.addCleanup(s.close)
        path = os.path.join(self.dir, 'pagina.html')
        self.assertEqual(save_url(s.url, path), b'non trovato')
        with open(path, 'rb') as fp:
            self.assertEqual(fp.read(), b'non trovato')
        with mock.patch('meteo.comune.time.sleep'):
            with self.assertRaises(SystemExit) as uscita:
                save_url('http://127.0.0.1:1/', os.path.join(self.dir, 'no.html'))
        self.assertIn('Error downloading', str(uscita.exception))


class TestWriteParsed(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        for patcher in (mock.patch('meteo.comune.DATA', self.dir),
                        mock.patch('meteo.comune.now_solar', return_value=datetime(2026, 1, 10, 12, 0))):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.stations = {'S1': {'NOME': 'Uno', 'LAT': 45.0, 'LON': 11.0}}

    def giorno(self, var, day):
        return load_json(os.path.join(self.dir, 'XX', 'data-parsed', var, var + '-' + day + '.json'))

    def test_fonde_e_scarta(self):
        vecchia = '202601010000'  # più di 8 giorni prima dell'orologio fermo
        primo = {'TEMP': {'S1': [('202601100000', 1.0), ('202601100100', 2.0), (vecchia, 9.0),
                                 ('202601100200', None)]}}
        self.assertEqual(write_parsed('XX', self.stations, primo, {'TEMP': '°C'}), 2)
        secondo = {'TEMP': {'S1': [('202601100100', 5.0), ('202601100050', 1.5)]}}
        self.assertEqual(write_parsed('XX', self.stations, secondo, {'TEMP': '°C'}), 1)
        rec = self.giorno('TEMP', '20260110')['S1']
        self.assertEqual(rec['MISURE']['ISTANTE'], ['202601100000', '202601100050', '202601100100'])
        self.assertEqual(rec['MISURE']['VALORE'], [1.0, 1.5, 2.0])
        self.assertEqual(rec['UM'], '°C')
        self.assertEqual(rec['STAZIONE'], {'SCODE': 'S1', 'NOME': 'Uno', 'LAT': 45.0, 'LON': 11.0})
        vecchio_file = os.path.join(self.dir, 'XX', 'data-parsed', 'TEMP', 'TEMP-20260101.json')
        self.assertFalse(os.path.exists(vecchio_file))

    def test_quota_comune_e_provincia_nell_anagrafica(self):
        stations = {'S1': {'NOME': 'Uno', 'LAT': 45.0, 'LON': 11.0, 'QUOTA': 12, 'COMUNE': 'Padova',
                           'PROVINCIA': 'PD', 'ALTRO': 'x'}}
        write_parsed('XX', stations, {'TEMP': {'S1': [('202601100000', 1.0)]}}, {'TEMP': '°C'})
        registry = load_json(os.path.join(self.dir, 'XX', 'data-parsed', 'stazioni.json'))
        self.assertEqual(registry['S1'], {'SCODE': 'S1', 'NOME': 'Uno', 'LAT': 45.0, 'LON': 11.0, 'QUOTA': 12,
                                          'COMUNE': 'Padova', 'PROVINCIA': 'PD'})

    def test_days_none_tiene_le_vecchie(self):
        write_parsed('XX', self.stations, {'TEMP': {'S1': [('202601010000', 9.0)]}}, {'TEMP': '°C'}, days=None)
        self.assertEqual(self.giorno('TEMP', '20260101')['S1']['MISURE']['VALORE'], [9.0])

    def test_replace_sostituisce_solo_le_variabili_indicate(self):
        # una fonte che completa le sue serie dopo (la pioggia oraria di OMIRL) vince sul valore salvato;
        # le altre variabili tengono il primo, e un None non cancella niente
        units = {'PREC': 'mm', 'TEMP': '°C'}
        prima = {'PREC': {'S1': [('202601100100', 0.2), ('202601100200', 1.0)]},
                 'TEMP': {'S1': [('202601100100', 1.0)]}}
        write_parsed('XX', self.stations, prima, units)
        dopo = {'PREC': {'S1': [('202601100100', 1.4), ('202601100200', None), ('202601100300', 0.0)]},
                'TEMP': {'S1': [('202601100100', 5.0)]}}
        self.assertEqual(write_parsed('XX', self.stations, dopo, units, replace={'PREC'}), 1)
        measures = self.giorno('PREC', '20260110')['S1']['MISURE']
        self.assertEqual(measures['ISTANTE'], ['202601100100', '202601100200', '202601100300'])
        self.assertEqual(measures['VALORE'], [1.4, 1.0, 0.0])
        self.assertEqual(self.giorno('TEMP', '20260110')['S1']['MISURE']['VALORE'], [1.0])


class TestAttrezziParte3(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def scrivi(self, name, content=b'{}'):
        path = os.path.join(self.dir, name)
        with open(path, 'wb') as fp:
            fp.write(content)
        return path

    def test_ora_legale_solare_e_civile(self):
        marzo = [datetime(2026, 3, 29, h) for h in range(5)]
        ottobre = [datetime(2026, 10, 25, h) for h in range(5)]
        self.assertEqual([is_dst_solar(d) for d in marzo], [False, False, True, True, True])
        self.assertEqual([is_dst_civil(d) for d in marzo], [False, False, True, True, True])
        self.assertEqual([is_dst_solar(d) for d in ottobre], [True, True, False, False, False])
        self.assertEqual([is_dst_civil(d) for d in ottobre], [True, True, True, False, False])

    def test_carica_gz(self):
        buono = self.scrivi('a.json.gz', gzip.compress('{"a": "àè"}'.encode('utf-8')))
        self.assertEqual(load_json(buono), {'a': 'àè'})
        troncato = self.scrivi('b.json.gz', gzip.compress(b'{"a": [1, 2, 3, 4, 5, 6, 7, 8]}' * 50)[:-30])
        rovinato = self.scrivi('c.json.gz', b'\x1f\x8b\x08\x00' + b'non e un flusso deflate' * 5)
        for path in (troncato, rovinato):
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(load_json(path), {})
            self.assertEqual(out.getvalue().count('\n'), 1)
            self.assertTrue(out.getvalue().startswith('WARN: file JSON illeggibile ('), out.getvalue())
            self.assertTrue(out.getvalue().strip().endswith(', ignorato: ' + path), out.getvalue())

    def test_day_files(self):
        self.assertEqual(day_files(os.path.join(self.dir, 'manca'), 'TEMP'), {})
        for name in ('TEMP-20261103.json.gz', 'TEMP-20261101.json', 'TEMP-20261101.json.gz', 'TEMP-20261102.json',
                     'TEMP-2026110.json', 'TEMPX-20261101.json'):
            self.scrivi(name)
        trovati = day_files(self.dir, 'TEMP')
        self.assertEqual(list(trovati), ['20261101', '20261102', '20261103'])
        self.assertEqual(trovati['20261101'], os.path.join(self.dir, 'TEMP-20261101.json'))
        self.assertEqual(trovati['20261103'], os.path.join(self.dir, 'TEMP-20261103.json.gz'))

    def test_value_key(self):
        self.assertEqual((value_key('VEN'), value_key('FVG'), value_key('')), ('VM', 'VALORE', 'VALORE'))

    def test_merge_readings(self):
        path = os.path.join(self.dir, 'TEMP-20260110.json')
        save_json({'S1': {'STAZIONE': {'SCODE': 'S1'}, 'UM': 'C',
                          'MISURE': {'ISTANTE': ['202601100000', '202601100100'], 'VALORE': [1.0, 2.0]}}}, path)
        nuove = []

        def new_record(sc):
            nuove.append(sc)
            return {'STAZIONE': {'SCODE': sc}, 'UM': 'C', 'MISURE': {'ISTANTE': [], 'VALORE': []}}

        readings = {'S1': [('202601100100', 9.0), ('202601100050', 1.5), ('202601100200', None)],
                    'S2': [('202601100300', 4.0)]}
        self.assertEqual(merge_readings(self.dir, 'TEMP', readings, new_record), 2)
        self.assertEqual(nuove, ['S2'])
        dati = load_json(path)
        self.assertEqual(dati['S1']['MISURE']['ISTANTE'], ['202601100000', '202601100050', '202601100100'])
        self.assertEqual(dati['S1']['MISURE']['VALORE'], [1.0, 1.5, 2.0])
        self.assertEqual(dati['S2']['MISURE']['VALORE'], [4.0])

    def test_merge_readings_su_un_giorno_compresso(self):
        # il giorno c'è solo come .json.gz (la compressione delle 03:30): il .json scritto deve avere tutto il giorno,
        # perché day_files lo preferisce al .json.gz
        compresso = self.scrivi('TEMP-20260110.json.gz', gzip.compress(
            b'{"S1":{"STAZIONE":{"SCODE":"S1"},"UM":"C",'
            b'"MISURE":{"ISTANTE":["202601100000","202601100100"],"VALORE":[1.0,2.0]}}}'))
        with open(compresso, 'rb') as fp:
            prima = fp.read()
        new_record = lambda sc: {'STAZIONE': {'SCODE': sc}, 'UM': 'nuovo', 'MISURE': {'ISTANTE': [], 'VALORE': []}}
        readings = {'S1': [('202601100100', 9.0), ('202601100200', 3.0)]}
        self.assertEqual(merge_readings(self.dir, 'TEMP', readings, new_record), 1)
        dati = load_json(os.path.join(self.dir, 'TEMP-20260110.json'))
        self.assertEqual(dati['S1']['UM'], 'C')
        self.assertEqual(dati['S1']['MISURE'], {'ISTANTE': ['202601100000', '202601100100', '202601100200'],
                                                'VALORE': [1.0, 2.0, 3.0]})
        with open(compresso, 'rb') as fp:
            self.assertEqual(fp.read(), prima)


class TestCartelleGrezze(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        os.makedirs(os.path.join(self.dir, 'a'))
        os.makedirs(os.path.join(self.dir, 'b'))

    def tocca(self, sub, name, eta_min=0):
        p = os.path.join(self.dir, sub, name)
        with open(p, 'w') as fp:
            fp.write('x')
        t = time.time() - eta_min * 60
        os.utime(p, (t, t))
        return p

    def test_delete_solo_il_lotto(self):
        mio = self.tocca('a', '20260102-090000-x.xml')
        altro = self.tocca('a', '20260101-090000-x.xml', eta_min=1000)
        self.assertEqual(delete_downloaded(self.dir, ['a', 'manca'], '20260102-090000'), 1)
        self.assertFalse(os.path.exists(mio))
        self.assertTrue(os.path.exists(altro))

    def test_delete_con_stale_min_spazza_gli_orfani(self):
        mio = self.tocca('a', '20260102-090000-x.xml')
        orfano = self.tocca('b', '20260101-090000-x.xml', eta_min=200)
        fresco = self.tocca('b', '20260101-100000-x.xml', eta_min=5)
        self.assertEqual(delete_downloaded(self.dir, ['a', 'b'], '20260102-090000', stale_min=90), 2)
        self.assertFalse(os.path.exists(mio))
        self.assertFalse(os.path.exists(orfano))
        self.assertTrue(os.path.exists(fresco))


class TestFontiNascoste(unittest.TestCase):
    """Le stazioni della Protezione Civile FVG che sono anche OSMER: stesso posto, o stesso nome poco lontano."""

    def setUp(self):
        self.base = tempfile.mkdtemp()                  # codice e dati: l'elenco di OSMER è in config/
        self.addCleanup(shutil.rmtree, self.base, True)
        patcher = mock.patch.object(comune, 'CODE', self.base)
        patcher.start()
        self.addCleanup(patcher.stop)
        save_json({'P1': {'NOME': 'Grado mare', 'LAT': 45.6714, 'LON': 13.3966},       # 5 m
                   'P2': {'NOME': 'Grado Boa Meteo', 'LAT': 45.5945, 'LON': 13.3438},  # stesso nome, 2 km
                   'P3': {'NOME': 'Altro', 'LAT': 45.68, 'LON': 13.3966},              # 960 m, altro nome
                   'P4': {'NOME': 'Grado Boa Meteo'},                                 # senza coordinate
                   'P5': {'NOME': 'Lontano', 'LAT': 46.5, 'LON': 12.5}},
                  os.path.join(self.base, 'PC_FVG', 'data-parsed', 'stazioni.json'))

    def write_osmer(self):
        path = os.path.join(self.base, 'config', 'FVG', 'stazioni_coords.csv')
        os.makedirs(os.path.dirname(path))
        with open(path, 'w', encoding='utf-8') as fp:
            fp.write('# prova\nscode,lat,lon,nome,match\nGRM,45.671362,13.396556,Grado-mare,sigla\n'
                     '435000,45.609232,13.360072,Grado Boa Meteo,sigla\n')

    def test_stesso_posto_o_stesso_nome(self):
        self.write_osmer()
        self.assertEqual(comune.hidden_copies('PC_FVG', self.base), {'P1', 'P2', 'P4'})

    def test_senza_elenco_di_osmer_tutte(self):
        # meglio una stazione in meno che i dati nascosti in pubblico
        with redirect_stdout(io.StringIO()):
            self.assertEqual(comune.hidden_copies('PC_FVG', self.base), {'P1', 'P2', 'P3', 'P4', 'P5'})

    def test_osmer_riaccesa_nessuna(self):
        self.write_osmer()
        with mock.patch.object(comune, 'HIDDEN_SOURCES', set()):
            self.assertEqual(comune.hidden_copies('PC_FVG', self.base), set())

    def test_reti_senza_copie(self):
        self.write_osmer()
        self.assertEqual(comune.hidden_copies('PC_TN', self.base), set())


def script_python():
    found = sorted(glob.glob(os.path.join(RADICE, 'meteo', '**', '*.py'), recursive=True))
    assert len(found) > 20, found
    return found


class TestPython37(unittest.TestCase):
    def test_python37(self):
        vietate = [('math', 'prod'), ('math', 'dist'), ('functools', 'cache'), ('gzip', 'BadGzipFile')]
        for f in script_python():
            with open(f, encoding='utf-8') as fp:
                tree = ast.parse(fp.read(), feature_version=(3, 7))
            for nodo in ast.walk(tree):
                dove = '%s:%s' % (os.path.basename(f), getattr(nodo, 'lineno', '?'))
                if isinstance(nodo, ast.Import):
                    for a in nodo.names:
                        self.assertNotEqual(a.name.split('.')[0], 'zoneinfo', dove)
                elif isinstance(nodo, ast.ImportFrom):
                    self.assertNotEqual((nodo.module or '').split('.')[0], 'zoneinfo', dove)
                elif isinstance(nodo, ast.Attribute):
                    self.assertNotIn(nodo.attr, ('removeprefix', 'removesuffix'), dove)
                    if isinstance(nodo.value, ast.Name):
                        self.assertNotIn((nodo.value.id, nodo.attr), vietate, dove)


if __name__ == '__main__':
    unittest.main()
