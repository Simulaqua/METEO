#!/usr/bin/env python3
# Anteprima della pagina sul Mac: serve i file di web/ e, per tutto il resto, la cartella del sito nei dati
# (METEO-dati/site: export locale, _radar_test/ delle prove), come se fossero una cartella sola.
#   python3 tests/web/anteprima.py [porta]        (8772 se manca)
import functools, http.server, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from meteo import comune

WEB = os.path.join(ROOT, 'web')
SITE = os.path.join(comune.DATA, 'site')


class Handler(http.server.SimpleHTTPRequestHandler):

    def translate_path(self, path):
        page = super().translate_path(path)
        return page if os.path.exists(page) else os.path.join(SITE, os.path.relpath(page, WEB))


if __name__ == '__main__':
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8772
    handler = functools.partial(Handler, directory=WEB)
    http.server.ThreadingHTTPServer(('127.0.0.1', port), handler).serve_forever()
