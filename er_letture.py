#!/usr/bin/env python3

# er_letture.py - le letture dell'archivio storico ARPAE (Emilia-Romagna e mare, dal 2006) nei file
# giornalieri dell'archivio di ER e MAR_ER, come quelli dello scarico in tempo reale. Stazioni e grandezze
# come in dati_mare.py: le stazioni dell'allerta riconosciute dalle coordinate, le altre A_<nome>, boe e
# mareografi in MAR_ER, fuori la rete partecipativa rmap. Per stazione, grandezza e giorno un solo passo,
# l'istantaneo o il piu' breve. Si scrivono solo i file che mancano, gia' compressi: quelli dello scarico in
# tempo reale restano come sono.
#
# I mesi fatti sono in .tracking/er_letture.json e non si rifanno. L'ora fra le 00 e l'01 del primo giorno
# di un mese sta nel file del mese prima: il primo mese di un giro legge anche quello.
#
# Con --giornalieri aggiunge ai giornalieri di er_storico/ i giorni-stazione che ci sono nelle letture e
# mancano li', calcolati come in history.py, fino a history.LIVE_FROM (dopo li calcola history.py
# dall'archivio). I giorni che ci sono gia' restano come sono.
#
# Uso: python3 er_letture.py [--da 2006-01] [--a 2026-10] [--giornalieri]

import argparse
import datetime
import gzip
import json
import os
import time

import comune
import dati_mare
import er_storico
import history

STATE_PATH = os.path.join(er_storico.BASE, '.tracking', 'er_letture.json')
UNITS = {'ER': dati_mare.ER_LAND_UNITS, 'MAR_ER': dati_mare.UNITS}


def read_month(path, api, registry, acc, stations):
    ''' Aggiunge ad acc[(regione, giorno, grandezza)][stazione] = [passo, istanti, valori] le letture di un
        file del mese, solo quelle del passo migliore visto fin li'. stations[(regione, stazione)] = blocco
        STAZIONE dei file. '''
    with gzip.open(path, 'rt', encoding='utf-8') as f:
        for line in f:
            try:
                o = json.loads(line)
            except ValueError:
                continue
            net = o.get('network')
            if net == 'rmap':
                continue
            moment, meta = dati_mare.er_moment_meta(o)
            if moment is None:
                continue
            name = meta.get('B01019')
            sea = net in dati_mare.ER_NETWORKS
            if sea:
                region, sc = 'MAR_ER', comune.slug(name) if name else None
            else:
                region = 'ER'
                sc = api.get((o.get('lon'), o.get('lat'))) or ('A_' + comune.slug(name) if name else None)
            if sc is None:
                continue
            if (region, sc) not in stations:
                known = registry.get(sc) if region == 'ER' else None
                stations[(region, sc)] = known or {
                    'SCODE': sc, 'NOME': name, 'LAT': comune.to_float(meta.get('B05001')),
                    'LON': comune.to_float(meta.get('B06001'))}
            for var, step, x in dati_mare.er_measures(o, dati_mare.ER_SEA if sea else dati_mare.ER_LAND):
                per = acc.setdefault((region, moment[:8], var), {})
                cell = per.get(sc)
                if cell is None or step < cell[0]:
                    per[sc] = [step, [moment], [x]]
                elif step == cell[0]:
                    cell[1].append(moment)
                    cell[2].append(x)


def write_days(acc, stations, first, last):
    ''' Scrive i giorni da first a last (AAAAMMGG) che mancano nell'archivio e li toglie da acc, insieme a
        quelli prima di first. Ritorna i file scritti. '''
    written = 0
    for key in sorted(k for k in acc if k[1] <= last):
        region, day, var = key
        per = acc.pop(key)
        path = os.path.join(comune.region_dir(region), 'data-parsed', var, '%s-%s.json' % (var, day))
        if day < first or os.path.exists(path) or os.path.exists(path + '.gz'):
            continue
        out = {}
        for sc, (_, moments, values) in sorted(per.items()):
            by_moment = {}
            for t, x in zip(moments, values):
                by_moment.setdefault(t, x)
            ts = sorted(by_moment)
            out[sc] = {'STAZIONE': stations[(region, sc)], 'UM': UNITS[region].get(var),
                       'MISURE': {'ISTANTE': ts, 'VALORE': [by_moment[t] for t in ts]}}
        save_gz(out, path + '.gz')
        written += 1
    return written


def save_gz(data, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    blob = gzip.compress(json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
    tmp = '%s.%d.tmp' % (path, os.getpid())
    with open(tmp, 'wb') as f:
        f.write(blob)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def month_before(month):
    return (datetime.date(int(month[:4]), int(month[5:7]), 1) - datetime.timedelta(days=1)).strftime('%Y-%m')


def month_end(month):
    y, m = int(month[:4]), int(month[5:7])
    return (datetime.date(y + m // 12, m % 12 + 1, 1) - datetime.timedelta(days=1)).strftime('%Y%m%d')


def mark_done(state, month, written):
    ''' Riletto prima di scriverlo: piu' giri insieme aggiornano lo stesso file. '''
    state.update(comune.load_json(STATE_PATH))
    state[month] = written
    comune.save_json(state, STATE_PATH)


def run(first, last):
    api = er_storico.land_codes()
    registry = comune.load_json(os.path.join(comune.region_dir('ER'), 'data-parsed', 'stazioni.json'))
    tmp = os.path.join(er_storico.OUT, '.letture-%d.tmp' % os.getpid())      # piu' giri insieme
    os.makedirs(er_storico.OUT, exist_ok=True)
    state, acc, stations, prev = comune.load_json(STATE_PATH), {}, {}, None
    for month in er_storico.months(first, last):
        if month in state:
            prev = None
            continue
        t = time.time()
        if prev is None:
            acc.clear()
            if month > er_storico.FIRST and er_storico.download(month_before(month), tmp):
                read_month(tmp, api, registry, acc, stations)
        if not er_storico.download(month, tmp):
            print('%s: nessun file' % month, flush=True)
            prev = None
            continue
        read_month(tmp, api, registry, acc, stations)
        n = write_days(acc, stations, month.replace('-', '') + '01', month_end(month))
        mark_done(state, month, n)
        prev = month
        print('%s: %d file (%.0fs)' % (month, n, time.time() - t), flush=True)
    if os.path.exists(tmp):
        os.remove(tmp)


def fill_daily(first, last):
    ''' Completa i giornalieri dei mesi da first a last; ritorna i giorni-stazione aggiunti. '''
    added = 0
    for region in ('ER', 'MAR_ER'):
        files = [{v: comune.day_files(os.path.join(p, v), v) for v in history.source_vars(p)}
                 for _, p in history.sources_of(region)]
        by_month = {}
        for fm in files:
            for by_day in fm.values():
                for day in by_day:
                    if day < history.LIVE_FROM[region]:
                        by_month.setdefault(day[:6], set()).add(day)
        for month in er_storico.months(first, last):
            t, meta, new = time.time(), {}, {}
            for day in sorted(by_month.get(month.replace('-', ''), ())):
                for sc, per in history.day_record(region, files, day, meta).items():
                    for var, agg in per.items():
                        new.setdefault(var, {}).setdefault(sc, {})[day] = agg
            if new:
                n = merge_daily(region, month, new, meta)
                added += n
                print('%s %s: %d giorni-stazione (%.0fs)' % (region, month, n, time.time() - t), flush=True)
    return added


def merge_daily(region, month, new, meta):
    ''' Aggiunge new = {grandezza: {stazione: {giorno: aggregato}}} ai file del mese di er_storico/ dove quei
        giorni mancano; meta[stazione][grandezza] = [tipo, unita']. Ritorna quanti ne ha aggiunti. '''
    out, added = {}, 0
    for var, stations in new.items():
        path = os.path.join(er_storico.OUT, region, var, '%s-%s.json.gz' % (var, month))
        old, before = comune.load_json(path) or {}, added
        for sc, days in stations.items():
            kind, unit = meta[sc][var]
            e = old.setdefault(sc, {'k': kind, 'u': unit, 'giorni': {}})
            missing = {d: agg for d, agg in days.items() if d not in e['giorni']}
            if e['k'] == kind and missing:
                e['giorni'] = dict(sorted({**e['giorni'], **missing}.items()))
                added += len(missing)
        if added > before:
            out[(region, var)] = old
    er_storico.write_month(out, month)
    return added


def main():
    today = comune.now_solar().date()
    last = (today.replace(day=1) - datetime.timedelta(days=1)).strftime('%Y-%m')
    ap = argparse.ArgumentParser(description="Letture dell'archivio ARPAE nei file di ER e MAR_ER.")
    ap.add_argument('--da', default=er_storico.FIRST, help='primo mese AAAA-MM')
    ap.add_argument('--a', default=last, help='ultimo mese AAAA-MM')
    ap.add_argument('--giornalieri', action='store_true', help='completa i giornalieri di er_storico/')
    a = ap.parse_args()
    t0 = time.time()
    if a.giornalieri:
        n = fill_daily(a.da, a.a)
        print('Fatto in %.0fs: %d giorni-stazione' % (time.time() - t0, n))
        return
    run(a.da, a.a)
    print('Fatto in %.0fs' % (time.time() - t0))


if __name__ == '__main__':
    main()
