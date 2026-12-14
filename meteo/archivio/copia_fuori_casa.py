#!/usr/bin/env python3

# copia_fuori_casa.py - copia dell'archivio lontano dal Pi, per quando Pi e chiavetta si rompono insieme.
# In due tempi, perche' l'rsync del Mac (openrsync) si blocca con i 270 mila file dell'archivio:
#   prepara  sul Pi (cron 04:55, dopo il backup): rifa' in /mnt/usb/archivio/ i pacchi cambiati
#            dei dati dell'ultima versione notturna, un .tar.gz per cartella e mese (i file con la data nel
#            nome) e uno per cartella con il resto, e indice.json con l'impronta di ogni pacco.
#   scarica  sul Mac (ogni ora con launchd com.meteo.copia-fuori-casa, quando e' acceso): porta su iCloud
#            Drive, in METEO-archivio/, i pacchi nuovi o cambiati con un solo tar via ssh, toglie quelli
#            spariti, poi scrive sul Pi la data della versione (.tracking/copia_fuori_casa):
#            'Warning - backup off' avvisa se ha piu' di 7 giorni.
# Se l'archivio (i file di data-parsed) scende sotto il 90% dell'ultima volta, i pacchi non si toccano.
#
# Uso:        python3 -m meteo.archivio.copia_fuori_casa prepara|scarica
# Ripristino: in una cartella vuota, tar -xzf di ogni pacco: insieme ricompongono METEO-dati/ (sul Pi
# METEO/DATI).

import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import time

USB = '/mnt/usb'
BACKUP_ROOT = os.path.join(USB, 'backup')
PACKS = os.path.join(USB, 'archivio')
PI = 'pitail'
STAMP_ON_PI = 'METEO/DATI/.tracking/copia_fuori_casa'
WORK = os.path.expanduser('~/Library/Application Support/meteo-archivio')
DEST = os.path.expanduser('~/Library/Mobile Documents/com~apple~CloudDocs/METEO-archivio')
SSH = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=20', '-o', 'LogLevel=ERROR']
SKIP = {'old'}                     # nelle versioni di prima del riordino, con codice e dati in METEO/
DATE = re.compile(r'(20\d\d)(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])')


def log(text):
    print(time.strftime('%Y-%m-%d %H:%M:%S'), text, flush=True)


def read_json(path):
    try:
        with open(path, encoding='utf-8') as fp:
            return json.load(fp)
    except (OSError, ValueError):
        return {}


def write_json(path, data):
    with open(path + '.tmp', 'w', encoding='utf-8') as fp:
        json.dump(data, fp)
    os.replace(path + '.tmp', path)


def pack_name(relpath):
    """Il pacco di un file dell'archivio, dato il percorso relativo a METEO-dati/:
    <cartella>/<cartella>-AAAA-MM.tar.gz se ha una data nel nome, <cartella>/<cartella>-altro.tar.gz se no,
    _radice.tar.gz per i file della cartella principale; None per quelli da lasciare fuori."""
    parts = relpath.split('/')
    if len(parts) == 1:
        return '_radice.tar.gz'
    top = parts[0]
    if top in SKIP:
        return None
    date = DATE.search(parts[-1])
    period = '%s-%s' % date.group(1, 2) if date else 'altro'
    return '%s/%s-%s.tar.gz' % (top, top, period)


def plan(source):
    """{pacco: [[percorso relativo, byte, mtime in ns], ...]} dei file di source, in ordine."""
    packs = {}
    for folder, dirs, files in os.walk(source):
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(folder, name)
            relpath = os.path.relpath(path, source)
            pack = pack_name(relpath)
            if pack:
                info = os.lstat(path)
                packs.setdefault(pack, []).append([relpath, info.st_size, info.st_mtime_ns])
    return packs


def update(source, dest, index, scratch):
    """Rifa in dest i pacchi che non ci sono o sono cambiati da index (impronte e file d'archivio dell'ultima
    volta) e toglie quelli spariti. Ritorna (indice nuovo, pacchi rifatti, byte scritti), o None senza toccare
    dest se i file di data-parsed sono meno del 90% dell'ultima volta. Ogni pacco si scrive in scratch e si
    sposta in dest gia' finito."""
    packs = plan(source)
    archive = sum(1 for members in packs.values() for member in members if '/data-parsed/' in member[0])
    if archive * 10 < index.get('file', 0) * 9:
        return None
    old = index.get('pacchi', {})
    prints, rebuilt, written = {}, 0, 0
    for pack, members in sorted(packs.items()):
        prints[pack] = hashlib.sha1(json.dumps(members).encode('utf-8')).hexdigest()
        target = os.path.join(dest, pack)
        if prints[pack] == old.get(pack) and os.path.exists(target):
            continue
        tmp = os.path.join(scratch, 'pacco.tmp')
        with tarfile.open(tmp, 'w:gz') as tar:
            for relpath, _, _ in members:
                tar.add(os.path.join(source, relpath), arcname=relpath, recursive=False)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        written += os.path.getsize(tmp)
        os.replace(tmp, target)
        rebuilt += 1
    for pack in sorted(set(old) - set(packs)):
        if os.path.exists(os.path.join(dest, pack)):
            os.remove(os.path.join(dest, pack))
    return {'file': archive, 'pacchi': prints}, rebuilt, written


def prepare():
    """Sul Pi: i pacchi dell'ultima versione notturna in PACKS, con indice.json."""
    if not os.path.ismount(USB):
        log('ERRORE: chiavetta assente -- %s non montata' % USB)
        return 1
    versions = sorted(glob.glob(os.path.join(BACKUP_ROOT, '20??-??-??')))
    if not versions:
        log('ERRORE: nessuna versione -- niente in %s' % BACKUP_ROOT)
        return 1
    version = os.path.basename(versions[-1])
    index_path = os.path.join(PACKS, 'indice.json')
    index = read_json(index_path)
    if index.get('versione') == version:
        return 0
    started = time.time()
    scratch = os.path.join(PACKS, '.lavoro')
    os.makedirs(scratch, exist_ok=True)
    source = os.path.join(versions[-1], 'METEO-dati')
    if not os.path.isdir(source):                  # versione di prima del riordino
        source = os.path.join(versions[-1], 'METEO')
    result = update(source, PACKS, index, scratch)
    if result is None:
        log('ATTENZIONE: archivio sceso -- meno del 90%% dei file dell\'ultima volta, pacchi non toccati')
        return 1
    index, rebuilt, written = result
    index['versione'] = version
    write_json(index_path, index)
    log('fatto in %ds: versione %s, %d pacchi rifatti su %d (%.1f MB)'
        % (time.time() - started, version, rebuilt, len(index['pacchi']), written / 2 ** 20))
    return 0


def to_fetch(index, state, dest):
    """I pacchi di index che in dest mancano o sono cambiati da state (l'ultimo indice scaricato)."""
    have = state.get('pacchi', {})
    return [pack for pack, mark in sorted(index.get('pacchi', {}).items())
            if have.get(pack) != mark or not os.path.exists(os.path.join(dest, pack))]


def download():
    """Sul Mac: i pacchi nuovi o cambiati da PACKS del Pi a DEST (iCloud)."""
    answer = subprocess.run(SSH + [PI, 'cat %s/indice.json' % PACKS], capture_output=True, text=True)
    try:
        index = json.loads(answer.stdout)
    except ValueError:
        log('ERRORE: indice non letto -- %s' % (answer.stderr.strip()[-200:] or 'Pi non raggiungibile'))
        return 1
    os.makedirs(WORK, exist_ok=True)
    state_path = os.path.join(WORK, 'scaricati.json')
    state = read_json(state_path)
    fetch = to_fetch(index, state, DEST)
    if state.get('versione') == index.get('versione') and not fetch:
        return 0
    started = time.time()
    got = 0
    if fetch:
        command = 'tar -C %s -cf - %s' % (PACKS, ' '.join(shlex.quote(pack) for pack in fetch))
        tar_stream = subprocess.Popen(SSH + [PI, command], stdout=subprocess.PIPE)
        try:
            with tarfile.open(fileobj=tar_stream.stdout, mode='r|') as tar:
                for member in tar:
                    if not member.isfile() or member.name not in fetch:
                        continue
                    tmp = os.path.join(WORK, 'pacco.tmp')
                    with open(tmp, 'wb') as out:
                        shutil.copyfileobj(tar.extractfile(member), out)
                    target = os.path.join(DEST, member.name)
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    os.replace(tmp, target)
                    got += member.size
        except (tarfile.TarError, OSError, EOFError) as error:
            tar_stream.kill()
            log('ERRORE: scarico interrotto -- %s' % error)
            return 1
        if tar_stream.wait() != 0 or to_fetch(index, dict(index), DEST):
            log('ERRORE: scarico interrotto -- riprovo fra un\'ora')
            return 1
    for pack in sorted(set(state.get('pacchi', {})) - set(index.get('pacchi', {}))):
        if os.path.exists(os.path.join(DEST, pack)):
            os.remove(os.path.join(DEST, pack))
    write_json(state_path, index)
    mark = subprocess.run(SSH + [PI, 'echo %s > %s' % (index['versione'], STAMP_ON_PI)],
                          capture_output=True, text=True)
    if mark.returncode != 0:
        log('ATTENZIONE: data non scritta sul Pi -- %s' % mark.stderr.strip()[-200:])
    log('fatto in %ds: versione %s, %d pacchi scaricati su %d (%.1f MB)'
        % (time.time() - started, index['versione'], len(fetch), len(index['pacchi']), got / 2 ** 20))
    return 0


if __name__ == '__main__':
    commands = {'prepara': prepare, 'scarica': download}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        sys.exit('uso: python3 -m meteo.archivio.copia_fuori_casa prepara|scarica')
    raise SystemExit(commands[sys.argv[1]]())
