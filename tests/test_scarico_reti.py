# Prove degli scarichi a stazioni (Veneto, FVG, Trentino, Alto Adige, Lombardia), dell'aria e degli attrezzi
# di comune.py che usano, senza rete: le risposte sono finte e le cartelle temporanee.
#   /usr/bin/python3 -m unittest tests.test_scarico_reti -v
import contextlib, datetime, gzip, importlib.util, io, json, os, sys, tempfile, time, types, unittest
from unittest import mock

import requests

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT)
from meteo import comune


def load_file(name):
    """Lo script come modulo nuovo, così una prova può cambiargli le cartelle senza toccare le altre."""
    path = os.path.join(PROJECT, 'meteo', 'fonti', name)
    spec = importlib.util.spec_from_file_location(os.path.splitext(name)[0], path)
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


def write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as fp:
        fp.write(text)


def write_gz(path, data):
    """Il giorno compresso come dalla compressione notturna."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as fp:
        fp.write(gzip.compress(json.dumps(data).encode('utf-8')))


def record(code, moments, values):
    return {'STAZIONE': {'SCODE': code}, 'UM': '°C', 'MISURE': {'ISTANTE': moments, 'VALORE': values}}


def saved_names(save):
    """I nomi dei file scritti con il comune.save_json finto save, in ordine."""
    return [os.path.basename(args[1]) for args, _ in save.call_args_list]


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
        lom = load_file('lombardia.py')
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
                    mock.patch.object(sys, 'argv', ['lombardia.py']), \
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

        output, stations = self.run_source('fvg.py', answers)
        self.assertEqual(stations, ['A1', 'C3'])
        self.assertIn('SKIP 20', output)

    def test_trentino(self):
        def answers(url):
            if url.endswith('=T2'):
                raise requests.ConnectionError('rete assente')
            return answer(TN_STATION if '=' in url else TN_LIST)

        output, stations = self.run_source('trentino.py', answers)
        self.assertEqual(stations, ['T1', 'T3'])
        self.assertIn('SKIP 20', output)


CODES = ['S%02d' % number for number in range(1, 13)]           # FVG li chiede in ordine di testo
TN_NS = 'http://www.meteotrentino.it/'
VEN_LIST_FIELDS = ('IDSTAZ', 'NOME', 'X', 'Y', 'QUOTA', 'TIPOSTAZ', 'COMUNE', 'PROVINCIA', 'LINKSTAZ')


def fvg_page(url):
    if '/stazioni/' not in url:
        return answer(''.join('<a href="stazioni/%s.xml">' % code for code in CODES))


def tn_page(url):
    if '=' not in url:
        items = ''.join('<anagrafica><codice>%s</codice><fine /></anagrafica>' % code for code in CODES)
        return answer('<ArrayOfAnagrafica xmlns="%s">%s</ArrayOfAnagrafica>' % (TN_NS, items))


def ven_page(url):
    if url.endswith('/stazioni.xml'):
        items = ''.join('<STAZIONE>%s</STAZIONE>' % ''.join(
            '<%s>%s</%s>' % (field, code + '.xml' if field == 'LINKSTAZ' else code, field)
            for field in VEN_LIST_FIELDS) for code in CODES)
        return answer('<CONTENITORE><ISTANTERUN>202611050100</ISTANTERUN>%s</CONTENITORE>' % items)
    if url.endswith(('/stazioni_idro.xml', '/stazioni_neve.xml')):
        return answer('non trovato', 404)


def ven_today(code):
    return ven_station(code, '202611050630', {'TEMP': [('202611050100', '9.5')]})


# script -> pagina principale o elenchi (None per un file di stazione), file di una stazione con la TEMP del
# 2026-11-05, argomenti di parse dopo il prefisso del giro
SOURCES = {'fvg.py': (fvg_page, lambda code: FVG_STATION % (code, code), ()),
           'trentino.py': (tn_page, lambda code: TN_STATION, ()),
           'veneto.py': (ven_page, ven_today, (['2026', '11', '05'],))}


class TestServerAppeso(unittest.TestCase):
    """Un server che non risponde più: dopo 5 errori di rete di fila lo scarico si ferma, invece di aspettare
    il timeout di ognuna delle ~200 stazioni, e il giro fonde le stazioni arrivate. Un 404 resta lo SKIP della
    sua stazione e ogni risposta del server azzera il conto."""

    def run_source(self, name, station_answers):
        """download e parse dello script name (SOURCES): il file della stazione numero i risponde
        station_answers[i] (un'eccezione si solleva). Le stazioni chieste, le loro attese, l'uscita del giro e
        le stazioni nel file della TEMP del 2026-11-05."""
        page, _, parse_args = SOURCES[name]
        script = load_file(name)
        asked, waits = [], set()

        def get(url, timeout=None, **kwargs):
            reply = page(url)
            if reply is None:
                asked.append(url)
                waits.add(timeout)
                reply = station_answers[len(asked) - 1]
            if isinstance(reply, Exception):
                raise reply
            return reply

        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(comune, 'get', side_effect=get), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            use_folder(script, folder)
            script.parse(script.download(), *parse_args)
            path = os.path.join(script.PARSE_DIR, 'TEMP', 'TEMP-20261105.json')
            stations = sorted(read_json(path)) if os.path.exists(path) else []
        return types.SimpleNamespace(asked=len(asked), waits=waits, output=output.getvalue(),
                                     stations=stations)

    def check(self, name):
        _, station, _ = SOURCES[name]
        timeout, refused = requests.Timeout('nessuna risposta'), requests.ConnectionError('rifiutata')
        arrived = [answer(station(code)) for code in CODES[:6]]
        run = self.run_source(name, arrived + [timeout] * 6)
        self.assertEqual((run.asked, run.stations), (11, CODES[:6]))
        self.assertIn('5 errori di rete di fila', run.output)
        # mai 5 di fila: una risposta, anche un 404, azzera il conto
        mixed = [timeout, refused, timeout, timeout, arrived[4], timeout, timeout, refused, timeout,
                 answer('non trovato', 404), timeout, timeout]
        run = self.run_source(name, mixed)
        self.assertEqual((run.asked, run.stations), (len(CODES), ['S05']))
        self.assertNotIn('errori di rete di fila', run.output)

    def test_fvg(self):
        self.check('fvg.py')

    def test_trentino(self):
        self.check('trentino.py')

    def test_veneto(self):
        self.check('veneto.py')

    def test_attesa(self):
        # un file di stazione si aspetta 60 s in FVG e TN, 30 s nel Veneto: come prima del contatore
        for name, wait in (('fvg.py', 60), ('trentino.py', 60), ('veneto.py', 30)):
            _, station, _ = SOURCES[name]
            run = self.run_source(name, [answer(station(code)) for code in CODES])
            self.assertEqual((name, run.waits), (name, {wait}))


VEN_FIELDS = ('IDSTAZ', 'NOME', 'X', 'Y', 'QUOTA', 'TIPOSTAZ', 'COMUNE', 'PROVINCIA', 'ATTIVAZIONE')


def ven_station(code, run, sensors):
    """Il file di una stazione ARPAV aggiornato a run, con i sensori sensors = {TYPE: [(ISTANTE, VM)]}."""
    station = ''.join('<%s>%s</%s>' % (field, code if field == 'IDSTAZ' else '-', field)
                      for field in VEN_FIELDS)
    for sensor_type, rows in sensors.items():
        data = ''.join('<DATI ISTANTE="%s"><VM>%s</VM></DATI>' % row for row in rows)
        station += '<SENSORE><TYPE>%s</TYPE>%s</SENSORE>' % (sensor_type, data)
    return '<CONTENITORE><ISTANTERUN>%s</ISTANTERUN><STAZIONE>%s</STAZIONE></CONTENITORE>' % (run, station)


def ven_parse(contents, date, saved=(), stamp='20261105-010600'):
    """parse di veneto con i file di stazione meteo contents = {codice: testo} e i file PREC saved =
    {nome: contenuto} (un .json.gz si scrive compresso), in una cartella temporanea: le chiamate a ET.parse,
    l'uscita e i file PREC dopo il giro, nome -> contenuto."""
    ven = load_file('veneto.py')
    with tempfile.TemporaryDirectory() as folder, \
            mock.patch.object(ven.ET, 'parse', wraps=ven.ET.parse) as parse, \
            contextlib.redirect_stdout(io.StringIO()) as output:
        use_folder(ven, folder)
        write_json(ven.STATIONS_JSON, {code: {'LINKSTAZ': code + '.xml'} for code in contents})
        for code, text in contents.items():
            write_text(os.path.join(ven.DOWNLOAD_DIR, 'meteo', stamp + '-' + code + '.xml'), text)
        for name in saved:
            write = write_gz if name.endswith('.gz') else write_json
            write(os.path.join(ven.PARSE_DIR, 'PREC', name), saved[name])
        ven.parse(stamp, date)
        prec = os.path.join(ven.PARSE_DIR, 'PREC')
        days = {name: comune.load_json(os.path.join(prec, name)) for name in os.listdir(prec)}
    return parse.call_count, output.getvalue(), days


def ven_meteo(code):
    return ven_station(code, '202611050630', {'PREC': [('202611041000', '0.2')],
                                              'TEMP': [('202611041000', '9.5')]})


class TestFileDiStazione(unittest.TestCase):
    """Ogni XML di stazione si legge una volta, non una per variabile; uno che non si legge (una pagina di
    errore) salta solo la sua stazione."""

    def test_veneto(self):
        calls, _, days = ven_parse({'610': ven_meteo('610'), '620': ven_meteo('620')}, ['2026', '11', '04'])
        self.assertEqual((calls, sorted(days['PREC-20261104.json'])), (2, ['610', '620']))

    def test_veneto_file_rotto(self):
        contents = {'610': ven_meteo('610'), '615': '<html>errore', '620': ven_meteo('620')}
        _, output, days = ven_parse(contents, ['2026', '11', '04'])
        self.assertEqual(sorted(days['PREC-20261104.json']), ['610', '620'])
        self.assertIn('SKIP 20261105-010600-615.xml', output)

    def test_veneto_file_incompleto(self):
        # un XML che si legge ma senza un elemento atteso salta solo la sua stazione, come uno illeggibile
        whole = ven_meteo('615')
        for missing in ('<ISTANTERUN>202611050630</ISTANTERUN>', '<IDSTAZ>615</IDSTAZ>',
                        '<ATTIVAZIONE>-</ATTIVAZIONE>', '<TYPE>PREC</TYPE>', ' ISTANTE="202611041000"',
                        '<VM>0.2</VM>'):
            contents = {'610': ven_meteo('610'), '615': whole.replace(missing, ''), '620': ven_meteo('620')}
            _, output, days = ven_parse(contents, ['2026', '11', '04'])
            self.assertEqual((missing, sorted(days['PREC-20261104.json'])), (missing, ['610', '620']))
            self.assertIn('SKIP 20261105-010600-615.xml', output)

    def tn_parse(self, contents):
        """parse di trentino con i file di stazione contents = {codice: testo}: le chiamate a ET.parse,
        l'uscita e le stazioni nel file della TEMP del 2026-11-05."""
        tn = load_file('trentino.py')
        stamp = '20261105-030000'
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(tn.ET, 'parse', wraps=tn.ET.parse) as parse, \
                contextlib.redirect_stdout(io.StringIO()) as output:
            use_folder(tn, folder)
            write_json(tn.STATIONS_JSON, {code: {'codice': code} for code in contents})
            for code, text in contents.items():
                write_text(os.path.join(tn.DOWNLOAD_DIR, tn.RAW_SUBDIR, stamp + '-' + code + '.xml'), text)
            tn.parse(stamp)
            day = read_json(os.path.join(tn.PARSE_DIR, 'TEMP', 'TEMP-20261105.json'))
        return parse.call_count, output.getvalue(), sorted(day)

    def test_trentino(self):
        calls, _, stations = self.tn_parse({'T1': TN_STATION, 'T2': TN_STATION})
        self.assertEqual((calls, stations), (2, ['T1', 'T2']))

    def test_trentino_file_rotto(self):
        _, output, stations = self.tn_parse({'T1': TN_STATION, 'T2': '<html>errore', 'T3': TN_STATION})
        self.assertEqual(stations, ['T1', 'T3'])
        self.assertIn('SKIP 20261105-030000-T2.xml', output)


def frozen_clock(utc, civil):
    """datetime.datetime con utcnow() fermo a utc e now() fermo a civil (l'ora civile italiana)."""
    class Clock(datetime.datetime):
        @classmethod
        def utcnow(cls):
            return utc

        @classmethod
        def now(cls, tz=None):
            return civil

    return mock.patch.object(datetime, 'datetime', Clock)


class TestVenetoDopoMezzanotte(unittest.TestCase):
    """Gli istanti ARPAV sono in ora solare e la misura delle 23:30 si pubblica dopo mezzanotte: nelle prime
    ore del giorno solare il giro di oggi fonde anche ieri, senza aspettare il giro delle 06:05."""

    def test_inverno(self):
        saved = {'PREC-20261104.json': {'610': {
            'ISTANTERUN': '202611042320', 'ORALEGALE': 0, 'STAZIONE': {}, 'SENSORE': {},
            'MISURE': {'ISTANTE': ['202611042230', '202611042300'], 'ORALEGALE': [0, 0],
                       'VM': ['0.0', '0.2']}}}}
        rows = [('202611042300', '0.2'), ('202611042330', '0.4'), ('202611050000', '0.0'),
                ('202611050030', '0.6')]
        with frozen_clock(datetime.datetime(2026, 11, 5, 0, 6), datetime.datetime(2026, 11, 5, 1, 6)):
            _, _, days = ven_parse({'610': ven_station('610', '202611050050', {'PREC': rows})}, ['t'], saved)
        yesterday = days['PREC-20261104.json']['610']['MISURE']
        self.assertEqual(yesterday['ISTANTE'], ['202611042230', '202611042300', '202611042330'])
        self.assertEqual(yesterday['VM'], ['0.0', '0.2', '0.4'])
        today = days['PREC-20261105.json']['610']['MISURE']
        self.assertEqual(today['ISTANTE'], ['202611050000', '202611050030'])

    def test_estate(self):
        # alle 00:36 civili del 16/07 in ora solare sono le 23:36 del 15: le misure vanno nel file del 15
        rows = [('202607152230', '0.2'), ('202607152300', '0.4')]
        with frozen_clock(datetime.datetime(2026, 7, 15, 22, 36), datetime.datetime(2026, 7, 16, 0, 36)):
            _, _, days = ven_parse({'610': ven_station('610', '202607152350', {'PREC': rows})}, ['t'])
        self.assertEqual(sorted(days), ['PREC-20260715.json'])
        measures = days['PREC-20260715.json']['610']['MISURE']
        self.assertEqual(measures['ISTANTE'], ['202607152230', '202607152300'])
        self.assertEqual(measures['ORALEGALE'], [1, 1])

    def test_giorni(self):
        ven = load_file('veneto.py')
        today = datetime.date(2026, 11, 5)
        yesterday = today - datetime.timedelta(days=1)
        for hour, date, days in [(1, ['t'], [yesterday, today]), (2, ['t'], [today]), (6, ['y'], [yesterday]),
                                 (6, ['2026', '10', '01'], [datetime.date(2026, 10, 1)])]:
            with mock.patch.object(comune, 'now_solar', return_value=datetime.datetime(2026, 11, 5, hour, 6)):
                self.assertEqual(ven.days_to_merge(date), days)


class TestVenetoGiornoCompresso(unittest.TestCase):

    def test_date(self):
        # recover.py rifà -date anche sui giorni già compressi, che l'XML non ha più: il .json scritto, che in
        # day_files vince sul .json.gz, ha tutto il giorno
        moments = ['202610201000', '202610201030']
        saved = {'PREC-20261020.json.gz': {'610': {
            'ISTANTERUN': '202610202350', 'ORALEGALE': 1, 'STAZIONE': {}, 'SENSORE': {},
            'MISURE': {'ISTANTE': moments, 'ORALEGALE': [1, 1], 'VM': ['0.2', '0.4']}}}}
        _, _, days = ven_parse({'610': ven_meteo('610')}, ['2026', '10', '20'], saved)
        measures = days['PREC-20261020.json']['610']['MISURE']
        self.assertEqual((measures['ISTANTE'], measures['VM']), (moments, ['0.2', '0.4']))


BZ_NOW = datetime.datetime(2026, 11, 5, 4, 12)                  # ora solare del giro


def bz_reading(code, date, value, sensor_type='LT'):
    return {'SCODE': code, 'TYPE': sensor_type, 'UNIT': '°C', 'DATE': date, 'VALUE': value}


class TestLettureNuove(unittest.TestCase):
    """BZ, FVG, TN e LOM aggiungono una lettura se è più recente dell'ultima della stazione (qui la prova è
    con BZ): ogni file del giorno si legge una volta, anche se il giorno è già compresso, e si riscrive
    solo se è entrato qualcosa."""

    def bz_run(self, folder, readings, stamp='20261105-041200'):
        """Un parse di altoadige con le letture readings: i nomi dei file scritti."""
        bz = load_file('altoadige.py')
        use_folder(bz, folder)
        raw = os.path.join(bz.DOWNLOAD_DIR, bz.RAW_SUBDIR)
        write_json(os.path.join(raw, stamp + '-stations.json'), {'features': []})
        write_json(os.path.join(raw, stamp + '-sensors.json'), readings)
        with mock.patch.object(comune, 'now_solar', return_value=BZ_NOW), \
                mock.patch.object(comune, 'save_json', wraps=comune.save_json) as save, \
                contextlib.redirect_stdout(io.StringIO()):
            bz.parse(stamp)
        return saved_names(save)

    def test_giorno_compresso(self):
        # una lettura nuova di un giorno già compresso: il .json scritto, che in day_files vince sul
        # .json.gz, ha tutto il giorno; una lettura già nel .json.gz non scrive niente
        with tempfile.TemporaryDirectory() as folder:
            temp = os.path.join(folder, 'data-parsed', 'TEMP')
            write_gz(os.path.join(temp, 'TEMP-20261103.json.gz'),
                     {'S1': record('S1', ['202611031000', '202611031010'], [1.0, 2.0])})
            write_gz(os.path.join(temp, 'TEMP-20261104.json.gz'),
                     {'S1': record('S1', ['202611041000'], [4.0])})
            self.bz_run(folder, [bz_reading('S1', '2026-11-03T10:20:00CET', 3.0),
                                 bz_reading('S1', '2026-11-04T10:00:00CET', 4.0)])
            measures = read_json(os.path.join(temp, 'TEMP-20261103.json'))['S1']['MISURE']
            self.assertEqual(measures['ISTANTE'], ['202611031000', '202611031010', '202611031020'])
            self.assertEqual(measures['VALORE'], [1.0, 2.0, 3.0])
            self.assertFalse(os.path.exists(os.path.join(temp, 'TEMP-20261104.json')))

    def test_niente_di_nuovo(self):
        # lo stesso giro due volte: la seconda volta nessun file del giorno si riscrive, solo stazioni.json
        readings = [bz_reading('S1', '2026-11-05T04:00:00CET', 1.0),
                    bz_reading('S2', '2026-11-04T23:50:00CET', 2.0)]
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(sorted(self.bz_run(folder, readings)),
                             ['TEMP-20261104.json', 'TEMP-20261105.json', 'stazioni.json'])
            self.assertEqual(self.bz_run(folder, readings), ['stazioni.json'])

    def test_sensore_fermo(self):
        # un sensore di BZ fermo da mesi ripete la sua ultima lettura: non tocca il file di quel giorno
        with tempfile.TemporaryDirectory() as folder:
            written = self.bz_run(folder, [bz_reading('S1', '2026-07-30T15:20:00CEST', 5.0, 'SD'),
                                           bz_reading('S2', '2026-11-04T09:00:00CET', 1.0)])
            self.assertEqual(sorted(written), ['TEMP-20261104.json', 'stazioni.json'])

    def test_merge_readings(self):
        # merge_readings riscrive solo i giorni che hanno ricevuto qualcosa: non crea il .json di un giorno
        # compresso, che nasconderebbe il .json.gz se avesse solo una parte del giorno
        new_record = lambda code: record(code, [], [])
        same = {'S1': [('202611041000', 1.0), ('202611051000', 2.0)]}
        changed = {'S1': [('202611041000', 1.0), ('202611051000', 2.5)]}
        with tempfile.TemporaryDirectory() as folder:
            write_gz(os.path.join(folder, 'TEMP-20261104.json.gz'),
                     {'S1': record('S1', ['202611041000'], [1.0])})
            write_json(os.path.join(folder, 'TEMP-20261105.json'),
                       {'S1': record('S1', ['202611051000'], [2.0])})
            with mock.patch.object(comune, 'save_json', wraps=comune.save_json) as save:
                self.assertEqual(comune.merge_readings(folder, 'TEMP', same, new_record), 0)
                self.assertEqual(comune.merge_readings(folder, 'TEMP', same, new_record, replace=True), 0)
                self.assertEqual(saved_names(save), [])
                self.assertEqual(comune.merge_readings(folder, 'TEMP', changed, new_record, replace=True), 0)
                self.assertEqual(saved_names(save), ['TEMP-20261105.json'])
            self.assertEqual(sorted(os.listdir(folder)), ['TEMP-20261104.json.gz', 'TEMP-20261105.json'])
            day = read_json(os.path.join(folder, 'TEMP-20261105.json'))
            self.assertEqual(day['S1']['MISURE']['VALORE'], [2.5])


LOM_SENSOR = {'idsensore': '1', 'nometiposensore': 'Biossido di Azoto', 'idstazione': '7',
              'nomestazione': 'Milano', 'lat': '45.46', 'lng': '9.19', 'unitamisura': 'µg/m³'}
LOM_FULL = ['anagrafica', 'ultimo', '2026-11-04', '2026-11-03', '2026-11-02', '2026-11-01', '2026-10-31']
LOM_SHORT = ['ultimo', '2026-11-04', '2026-11-03']


class TestAriaLombardia(unittest.TestCase):
    """L'anagrafica dei sensori si riscarica una volta al giorno e solo quel giro chiede cinque giorni di
    letture; gli altri chiedono l'ultimo giorno con dati e quello prima."""

    def run_lom(self, aria, fail=False):
        """download_lom con il portale finto (fail: le letture rispondono 429): le richieste, in ordine."""
        asked = []

        def get_json(url, params=None, **kwargs):
            if url == aria.LOM_ANAGRAFICA:
                asked.append('anagrafica')
                return [LOM_SENSOR, dict(LOM_SENSOR, idsensore='2', nometiposensore='Ammoniaca')]
            if '$select' in params:
                asked.append('ultimo')
                return [{'data': '2026-11-04T23:00:00.000'}]
            day = params['$where'][9:19]
            asked.append(day)
            if fail:
                raise requests.HTTPError('429 Client Error: Too Many Requests')
            return [{'idsensore': '1', 'data': day + 'T10:00:00.000', 'valore': '40', 'stato': 'VA'}]

        with mock.patch.object(comune, 'get_json', side_effect=get_json):
            stations, readings, _ = aria.download_lom()
        self.assertEqual(stations, {'7': {'NOME': 'Milano', 'LAT': 45.46, 'LON': 9.19}})
        self.assertEqual(len(readings['NO2']['7']), len(asked) - asked.index('ultimo') - 1)
        return asked

    def test_anagrafica_del_giorno(self):
        aria = load_file('aria.py')
        with tempfile.TemporaryDirectory() as folder:
            aria.LOM_REGISTRY_JSON = os.path.join(folder, 'anagrafica.json')
            # le letture non arrivano: la copia dell'anagrafica non si salva e il giro dopo rifà tutto
            with self.assertRaises(requests.HTTPError):
                self.run_lom(aria, fail=True)
            self.assertEqual(self.run_lom(aria), LOM_FULL)
            self.assertEqual(self.run_lom(aria), LOM_SHORT)
            self.assertEqual(self.run_lom(aria), LOM_SHORT)
            day_ago = time.time() - 25 * 3600
            os.utime(aria.LOM_REGISTRY_JSON, (day_ago, day_ago))
            self.assertEqual(self.run_lom(aria), LOM_FULL)

    def test_valore_in_ritardo(self):
        # il PM10 del 1° novembre esce il 4 alle 10, dopo il giro completo delle 09:12: lo prende il giro
        # completo del giorno dopo
        aria = load_file('aria.py')
        sensor = dict(LOM_SENSOR, nometiposensore='PM10 (SM2005)')

        def get_json(url, params=None, **kwargs):
            now = datetime.datetime.fromtimestamp(time.time())         # l'ora del giro: time.time è finto
            if url == aria.LOM_ANAGRAFICA:
                return [sensor]
            if '$select' in params:
                return [{'data': (now - datetime.timedelta(hours=1)).strftime('%Y-%m-%dT%H:00:00.000')}]
            day = params['$where'][9:19]
            if day == '2026-11-01' and now >= datetime.datetime(2026, 11, 4, 10, 0):
                return [{'idsensore': '1', 'data': day + 'T00:00:00.000', 'valore': '40', 'stato': 'VA'}]
            return []

        found = []
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(comune, 'get_json', side_effect=get_json):
            aria.LOM_REGISTRY_JSON = os.path.join(folder, 'anagrafica.json')
            for hour in range(27):                                      # un giro all'ora fino al giorno dopo
                now = datetime.datetime(2026, 11, 4, 9, 12) + datetime.timedelta(hours=hour)
                epoch = time.mktime(now.timetuple())
                with mock.patch.object(aria.time, 'time', return_value=epoch):
                    _, readings, _ = aria.download_lom()
                if os.path.getmtime(aria.LOM_REGISTRY_JSON) > epoch:     # copia appena salvata: ora del giro
                    os.utime(aria.LOM_REGISTRY_JSON, (epoch, epoch))
                found += readings.get('PM10', {}).get('7', [])
        self.assertEqual(found, [('202611010000', 40.0)])


def tn_payload(day, hours):
    """Il bollettino APPA di un giorno: una stazione, il PM10 uguale al numero dell'ora."""
    return {'stazione': [{'nome': 'Parco S. Chiara', 'dati': {day: {h: {'pm10': int(h)} for h in hours}}}]}


class TestAriaTrento(unittest.TestCase):
    """Il bollettino dell'ultimo giorno esce solo nei feriali e salta venerdì e sabato: ogni giro chiede per
    data gli ultimi sette giorni, e il lunedì arrivano anche quelli."""

    def run_tn(self, aria, fail=()):
        """download_tn di lunedì 14 dicembre con il bollettino finto (fail: i giorni che non rispondono)."""
        asked = []

        def get_json(url, params=None, **kwargs):
            day = url.split('/json/')[1].split('/')[0]
            asked.append(day)
            if day in fail:
                raise requests.HTTPError('503 Server Error')
            return tn_payload(day, ['01', '24'])

        monday = datetime.datetime(2026, 12, 14, 13, 0)
        with mock.patch.object(comune, 'get_json', side_effect=get_json), \
                mock.patch.object(comune, 'now_solar', return_value=monday), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            result = aria.download_tn()
        return asked, result, output.getvalue()

    def test_ultimi_sette_giorni(self):
        aria = load_file('aria.py')
        asked, (stations, readings, _), _ = self.run_tn(aria)
        self.assertEqual(asked, ['2026-12-%02d' % d for d in range(7, 14)])
        chiara = {'NOME': 'Parco S. Chiara', 'LAT': 46.0633, 'LON': 11.1262}
        self.assertEqual(stations, {'Parco_S__Chiara': chiara})
        pm10 = readings['PM10']['Parco_S__Chiara']
        # venerdì e sabato ci sono; l'ora 24 è la mezzanotte del giorno dopo
        self.assertIn(('202612110100', 1), pm10)
        self.assertIn(('202612130000', 24), pm10)
        self.assertEqual(pm10[-1], ('202612140000', 24))

    def test_giorno_che_non_arriva(self):
        aria = load_file('aria.py')
        asked, (_, readings, _), output = self.run_tn(aria, fail={'2026-12-11'})
        self.assertEqual(len(asked), 7)
        pm10 = readings['PM10']['Parco_S__Chiara']
        self.assertNotIn(('202612110100', 1), pm10)
        self.assertIn(('202612120100', 1), pm10)
        self.assertIn('2026-12-11', output)

    def test_nessun_giorno(self):
        aria = load_file('aria.py')
        with self.assertRaises(requests.HTTPError):
            self.run_tn(aria, fail={'2026-12-%02d' % d for d in range(7, 14)})

    def test_stazione_chiusa(self):
        # se la richiesta nomina una stazione che non c'è più, la fonte risponde con una frase e nessun dato
        def get(url, **kwargs):
            day, _, codes = url.split('/json/')[1].partition('/')
            if '23' in codes.split(','):
                return answer('Stazione 23 non trovata')
            return answer(json.dumps(tn_payload(day, ['01'])))

        aria = load_file('aria.py')
        readings = {}
        with mock.patch.object(comune, 'get', side_effect=get):
            aria.tn_day('2026-12-30', {}, readings, {}, set())
        self.assertEqual(readings['PM10']['Parco_S__Chiara'], [('202612300100', 1)])

    def test_zeri_provvisori(self):
        # dopo l'ultimo giorno convalidato la fonte mette 0 dove mancano le polveri; prima lo 0 è una misura
        def values(day):
            hours = {'01': {'pm10': 0, 'pm25': 0, 'no2': 0}, '02': {'pm10': 12, 'pm25': 7, 'no2': 3}}
            station = {'nome': 'Parco S. Chiara', 'data_ultima_acquisizione': '2026-12-30',
                       'dati': {day: hours}}
            readings = {}
            with mock.patch.object(comune, 'get_json', return_value={'stazione': [station]}):
                aria.tn_day(day, {}, readings, {}, set())
            return {var: [value for _, value in per['Parco_S__Chiara']] for var, per in readings.items()}

        aria = load_file('aria.py')
        self.assertEqual(values('2026-12-30'), {'PM10': [0, 12], 'PM25': [0, 7], 'NO2': [0, 3]})
        self.assertEqual(values('2026-12-31'), {'PM10': [12], 'PM25': [7], 'NO2': [0, 3]})

    def test_valori_corretti_dalla_fonte(self):
        # un giorno si richiede per una settimana: se intanto la fonte lo corregge, vale l'ultimo valore
        aria = load_file('aria.py')
        monday = datetime.datetime(2026, 12, 14, 13, 0)
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(comune, 'DATA', folder), \
                mock.patch.object(comune, 'now_solar', return_value=monday), \
                mock.patch.object(sys, 'argv', ['aria', '-r', 'TN']), \
                contextlib.redirect_stdout(io.StringIO()):
            for value in (10, 52):
                hours = {'01': {'pm10': value}}
                payload = {'stazione': [{'nome': 'Parco S. Chiara', 'dati': {'2026-12-11': hours}}]}
                with mock.patch.object(comune, 'get_json', return_value=payload):
                    aria.main()
            path = os.path.join(comune.region_dir('AQ_TN'), 'data-parsed', 'PM10', 'PM10-20261211.json')
            saved = comune.load_json(path)
        self.assertEqual(saved['Parco_S__Chiara']['MISURE'], {'ISTANTE': ['202612110100'], 'VALORE': [52]})

    def test_estate(self):
        # in estate l'ora civile è avanti di una: l'ora 24 del 17 luglio è il 17 alle 23 solari
        aria = load_file('aria.py')
        stations, readings, units = {}, {}, {}
        with mock.patch.object(comune, 'get_json', return_value=tn_payload('2026-07-17', ['01', '24'])):
            aria.tn_day('2026-07-17', stations, readings, units, set())
        self.assertEqual(readings['PM10']['Parco_S__Chiara'], [('202607170000', 1), ('202607172300', 24)])


class TestComune(unittest.TestCase):

    def test_fetch(self):
        # un file che non arriva, per la rete o per lo stato HTTP, non si scrive e dà None
        fetcher = comune.Fetcher()
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()) as output:
            path = os.path.join(folder, 'a.xml')
            with mock.patch.object(comune, 'get', return_value=answer('<a/>')):
                self.assertEqual(fetcher.fetch('https://fonte.invalid/a.xml', path), path)
            with open(path, 'rb') as fp:
                self.assertEqual(fp.read(), b'<a/>')
            missing = os.path.join(folder, 'b.xml')
            with mock.patch.object(comune, 'get', return_value=answer('non trovato', 404)):
                self.assertIsNone(fetcher.fetch('https://fonte.invalid/b.xml', missing))
            with mock.patch.object(comune, 'get', side_effect=requests.Timeout('lenta')):
                self.assertIsNone(fetcher.fetch('https://fonte.invalid/b.xml', missing))
            self.assertFalse(os.path.exists(missing))
        self.assertEqual(output.getvalue().count('SKIP b.xml'), 2)


if __name__ == '__main__':
    unittest.main()
