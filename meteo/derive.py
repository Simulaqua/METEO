#!/usr/bin/env python3

# derive.py - grandezze derivate e indici calcolati al volo dall'export, dalle misure grezze della
# finestra pubblicata. Nulla finisce in data-parsed: le derivate vivono solo in site/.
# derive_station(per_var, meta) -> {sigla_derivata: {istante: valore}} da unire a per_var.

import datetime
import math

from meteo.comune import to_float

# --- unita' delle grandezze derivate e degli indici (per il front-end)
DERIVED_UM = {
    'TDEW': '°C', 'TAPP': '°C', 'VPD': 'kPa', 'QSPEC': 'g/kg', 'PSLM': 'hPa',
    'UWND': 'm/s', 'VWND': 'm/s',
    'EAQI': '', 'O3_8H': 'µg/m³',
    'PREC1': 'mm', 'PREC3': 'mm', 'PREC6': 'mm', 'PREC12': 'mm', 'PREC24': 'mm', 'PREC48': 'mm',
    'GDD': '°C·g', 'HDD': '°C·g', 'CDD': '°C·g', 'ET0': 'mm',
}
# finestre (ore) delle cumulate di pioggia -> sigla
ACC_WINDOWS = ((1, 'PREC1'), (3, 'PREC3'), (6, 'PREC6'), (12, 'PREC12'), (24, 'PREC24'), (48, 'PREC48'))
ACC_MIN_COVER = 0.7        # frazione minima di letture attese nella finestra

def _es(T):
    ''' pressione di vapore saturo (kPa), T in gradi C (Tetens/FAO-56). '''
    return 0.6108 * math.exp(17.27 * T / (T + 237.3))

def _first_number(meta, keys):
    ''' Primo valore numerico di meta sotto una delle chiavi (None se manca). '''
    if not isinstance(meta, dict):
        return None
    for k in keys:
        a = to_float(meta.get(k))
        if a is not None:
            return a
    return None

ALT_KEYS = ('QUOTA', 'ALT', 'quota', 'quote', 'ALTITUDE', 'altitudine', 'station_altitude')
# Fonti che danno la pressione gia' ridotta al livello del mare (a 1470 m l'Alto Adige segna ~1000 hPa): non
# si riduce di nuovo, e nell'ET0 si usa la pressione della quota
SEA_LEVEL_PRESS = {'VEN', 'BZ', 'LIG', 'MAR_VEN', 'MAR_ER', 'MAR_FVG', 'AERO'}
# L'Alto Adige riscrive di notte i giorni passati a 5 minuti, mentre il dato in diretta arriva ogni 10
# (CADENCE di recover.py): le letture di oggi si contano col passo in diretta
LIVE_STEP = {'BZ': 600}


def step_cap(region, usual):
    ''' Il passo piu' lungo con cui contare le letture: quello abituale della stazione, o quello in diretta
        della rete se piu' lungo. Un giorno con letture perse ha i passi piu' lunghi e abbasserebbe le
        letture richieste: una somma a meta' sembrerebbe valida. '''
    return max(usual, LIVE_STEP.get(region, 0))


_MOMENTS = {}

def _moment(ist):
    ''' L'istante AAAAMMGGhhmm come datetime, letto una volta sola: strptime e' lento e le stazioni di una
        regione hanno gli stessi istanti. '''
    m = _MOMENTS.get(ist)
    if m is None:
        m = _MOMENTS[ist] = datetime.datetime.strptime(ist, '%Y%m%d%H%M')
    return m

def _parsed(series):
    ''' [(momento, istante, valore)] in ordine, senza istanti illeggibili (che fermerebbero la stazione). '''
    out = []
    for ist, v in series.items():
        try:
            out.append((_moment(ist), ist, to_float(v)))
        except (TypeError, ValueError):
            continue
    return sorted(out)


def _station_pressure(p0, t, alt):
    ''' Dalla pressione al livello del mare a quella della quota (l'inversa della riduzione di PSLM). '''
    tk = (t if t is not None else 15.0) + 273.15
    return p0 * math.pow(1 - 0.0065 * alt / (tk + 0.0065 * alt), 5.257)
LAT_KEYS = ('LAT', 'Y', 'lat', 'latitude', 'Latitude')

def put(out, name, ist, val):
    if val is not None:
        out.setdefault(name, {})[ist] = val

def _wind_factor(units):
    ''' Fattore per avere il vento in m/s: OSMER (FVG) lo da' in km/h. '''
    return 1 / 3.6 if (units or {}).get('VVENTO') == 'km/h' else 1.0

# --- Grandezze derivate istantanee: per istante, dove esistono gli input concomitanti
def _derive_instant(per_var, meta, region, units):
    out = {}
    T  = per_var.get('TEMP', {}); RH = per_var.get('UMID', {})
    WS = per_var.get('VVENTO', {}); WD = per_var.get('DVENTO', {}); P = per_var.get('PRESS', {})
    alt = _first_number(meta, ALT_KEYS)
    to_ms = _wind_factor(units)

    # punto di rugiada (Magnus) e VPD: servono T + RH
    for ist in T:
        t = to_float(T[ist]); rh = to_float(RH.get(ist))
        if t is None or rh is None or rh <= 0:
            continue
        rh = min(rh, 100.0)
        g = math.log(rh / 100.0) + 17.62 * t / (243.12 + t)
        put(out, 'TDEW', ist, round(243.12 * g / (17.62 - g), 1))
        es = _es(t)
        put(out, 'VPD', ist, round(es * (1 - rh / 100.0), 3))
        # temperatura percepita (Australian BOM): T + RH + vento
        ws = to_float(WS.get(ist))
        if ws is not None:
            e = (rh / 100.0) * 6.105 * math.exp(17.27 * t / (237.7 + t))   # hPa
            put(out, 'TAPP', ist, round(t + 0.33 * e - 0.70 * ws * to_ms - 4.00, 1))
        # umidita' specifica: T + RH + P (della quota: quella gia' ridotta darebbe valori bassi in montagna)
        p = to_float(P.get(ist))
        if p is not None and region in SEA_LEVEL_PRESS and alt is not None:
            p = _station_pressure(p, t, alt)
        if p is not None:
            e_hpa = (rh / 100.0) * 6.112 * math.exp(17.62 * t / (243.12 + t))
            put(out, 'QSPEC', ist, round(622.0 * e_hpa / (p - 0.378 * e_hpa), 2))

    # pressione al livello del mare: P ridotta con la quota (e T); quella gia' ridotta vale com'e', anche
    # senza quota
    if alt is not None or region in SEA_LEVEL_PRESS:
        for ist in P:
            p = to_float(P[ist]); t = to_float(T.get(ist))
            if p is None:
                continue
            if region in SEA_LEVEL_PRESS:
                put(out, 'PSLM', ist, round(p, 1))
                continue
            tk = (t if t is not None else 15.0) + 273.15
            p0 = p * math.pow(1 - 0.0065 * alt / (tk + 0.0065 * alt), -5.257)
            put(out, 'PSLM', ist, round(p0, 1))

    # componenti del vento (convenzione meteo: direzione = provenienza)
    for ist in WS:
        ws = to_float(WS[ist]); wd = to_float(WD.get(ist))
        if ws is None or wd is None:
            continue
        ws *= to_ms
        th = math.radians(wd)
        put(out, 'UWND', ist, round(-ws * math.sin(th), 2))
        put(out, 'VWND', ist, round(-ws * math.cos(th), 2))
    return out

# --- Indici qualita' dell'aria
# Soglie EAQI (EEA): per inquinante i limiti superiori delle classi 1 Buona ... 5 Molto scarsa;
# oltre l'ultimo limite e' la 6 Pessima.
_EAQI_BANDS = {
    'PM25': [10, 20, 25, 50, 75], 'PM10': [20, 40, 50, 100, 150],
    'NO2':  [40, 90, 120, 230, 340], 'O3': [50, 100, 130, 240, 380],
    'SO2':  [100, 200, 350, 500, 750],
}
def _eaqi_subindex(poll, val):
    lim = _EAQI_BANDS.get(poll)
    if lim is None or val is None:
        return None
    for i, up in enumerate(lim):
        if val <= up:
            return i + 1
    return 6

def _derive_airquality(per_var):
    out = {}
    # EAQI = peggior sotto-indice fra gli inquinanti disponibili, per istante. Applicato ai valori
    # riportati, non alle medie ufficiali (PM su 24h): e' un indice indicativo.
    ists = set()
    for p in _EAQI_BANDS:
        ists |= set(per_var.get(p, {}).keys())
    for ist in ists:
        worst = None
        for p in _EAQI_BANDS:
            si = _eaqi_subindex(p, to_float(per_var.get(p, {}).get(ist)))
            if si is not None:
                worst = si if worst is None else max(worst, si)
        put(out, 'EAQI', ist, worst)
    o3 = _o3_8h(per_var.get('O3', {}))
    if o3:
        out['O3_8H'] = o3
    return out

def _o3_8h(o3):
    ''' {istante: media mobile di 8 ore dell'ozono} (D.Lgs. 155/2010): le 8 ore che finiscono in quella
        della lettura, valida con almeno 6. Un valore per ora, la media delle sue letture: ARPAV ripete la
        stessa oraria quattro volte. '''
    readings = _parsed(o3)
    by_hour = {}
    for t, _, v in readings:
        if v is not None:
            by_hour.setdefault(t.replace(minute=0), []).append(v)
    hours = sorted((hour, sum(vs) / len(vs)) for hour, vs in by_hour.items())
    means, left = {}, 0
    for right, (hour, _) in enumerate(hours):
        while (hour - hours[left][0]).total_seconds() >= 8 * 3600:
            left += 1
        if right - left + 1 >= 6:
            window = [v for _, v in hours[left:right + 1]]
            means[hour] = round(sum(window) / len(window), 1)
    out = {}
    for t, ist, _ in readings:
        mean = means.get(t.replace(minute=0))
        if mean is not None:
            out[ist] = mean
    return out

# --- Accumuli e indici cumulati: pioggia, gradi-giorno, ET0 giornaliera
def _Ra(lat_deg, doy):
    ''' radiazione extraterrestre giornaliera Ra (MJ/m2/giorno), FAO-56. '''
    phi = math.radians(lat_deg)
    dr = 1 + 0.033 * math.cos(2 * math.pi * doy / 365.0)
    dec = 0.409 * math.sin(2 * math.pi * doy / 365.0 - 1.39)
    x = -math.tan(phi) * math.tan(dec)
    ws = math.acos(max(-1.0, min(1.0, x)))
    return (24 * 60 / math.pi) * 0.0820 * dr * (ws * math.sin(phi) * math.sin(dec)
             + math.cos(phi) * math.cos(dec) * math.sin(ws))

def _et0_penman(tmin, tmax, tmean, rh, rs_mj, u2, p_kpa, lat, doy, z):
    ''' ET0 di riferimento FAO-56 Penman-Monteith (mm/giorno). rs_mj = radiazione solare giornaliera
        (MJ/m2), u2 = vento a 2 m (m/s), p_kpa = pressione (kPa), z = quota (m). '''
    es = (_es(tmax) + _es(tmin)) / 2.0
    ea = _es(tmean) * max(0.0, min(rh, 100.0)) / 100.0
    delta = 4098 * _es(tmean) / (tmean + 237.3) ** 2
    gamma = 0.000665 * p_kpa
    Ra = _Ra(lat, doy)
    Rso = (0.75 + 2e-5 * z) * Ra
    Rns = 0.77 * rs_mj
    ratio = 1.0 if Rso <= 0 else max(0.0, min(rs_mj / Rso, 1.0))
    Rnl = 4.903e-9 * (((tmax + 273.16) ** 4 + (tmin + 273.16) ** 4) / 2.0) \
          * (0.34 - 0.14 * math.sqrt(max(0.0, ea))) * (1.35 * ratio - 0.35)
    Rn = Rns - Rnl
    num = 0.408 * delta * Rn + gamma * (900.0 / (tmean + 273.0)) * u2 * (es - ea)
    den = delta + gamma * (1 + 0.34 * u2)
    return max(0.0, num / den) if den else None

def _daily_agg(per_var, varname):
    ''' {day: [min, max, sum, cnt]} per una variabile. '''
    agg = {}
    for ist, v in per_var.get(varname, {}).items():
        fv = to_float(v)
        if fv is None:
            continue
        d = ist[:8]; a = agg.get(d)
        if a is None:
            agg[d] = [fv, fv, fv, 1]
        else:
            if fv < a[0]: a[0] = fv
            if fv > a[1]: a[1] = fv
            a[2] += fv; a[3] += 1
    return agg

def _derive_accumulations(per_var, meta, region, units):
    out = {}

    # PREC1..48: pioggia cumulata mobile (PREC = mm dell'intervallo che TERMINA all'istante).
    # Finestra (t-W, t]: la lettura esattamente a t-W non conta.
    ep = [e for e in _parsed(per_var.get('PREC', {})) if e[2] is not None]          # ordine cronologico
    if ep:
        # Cadenza = mediana dei passi, giorno per giorno: un archivio riscritto di notte a un passo diverso
        # (l'Alto Adige a 5 minuti, contro i 10 in diretta) non deve svuotare le finestre di oggi. Il passo di
        # un giorno non supera step_cap: le letture perse lo allungherebbero. Una finestra usa la cadenza piu'
        # lenta fra il suo primo e il suo ultimo giorno, e vale solo se e' quasi piena (ACC_MIN_COVER) e piu'
        # lunga della cadenza: dopo un buco resta vuota, non sottostima.
        secs = [(e[0] - ep[0][0]).total_seconds() for e in ep]       # minuti interi: differenze esatte
        steps = sorted(secs[i + 1] - secs[i] for i in range(len(ep) - 1))
        step = steps[len(steps) // 2] if steps else 0
        cap = step_cap(region, step)
        by_day = {}
        for i in range(len(ep) - 1):
            day = ep[i + 1][1][:8]
            if ep[i][1][:8] == day:
                by_day.setdefault(day, []).append(secs[i + 1] - secs[i])
        day_step = {d: min(sorted(s)[len(s) // 2], cap) for d, s in by_day.items() if len(s) >= 2}
        cadence = [day_step.get(e[1][:8], step) for e in ep]
        for win_h, name in ACC_WINDOWS:
            win = win_h * 3600
            if step and win < step:
                continue
            needs = {}
            left = 0; run = 0.0                                   # somma scorrevole O(n)
            for right in range(len(ep)):
                run += ep[right][2]
                while secs[right] - secs[left] >= win:
                    run -= ep[left][2]; left += 1
                slow = max(cadence[left], cadence[right])
                if slow and win < slow:
                    continue
                if slow not in needs:
                    needs[slow] = max(1, int(math.ceil(ACC_MIN_COVER * win / slow - 1e-9))) if slow else 1
                if right - left + 1 < needs[slow]:
                    continue
                v = round(run, 1)
                put(out, name, ep[right][1], v if v > 0 else 0.0)      # niente "-0.0" (residui ~1e-16)

    # Gradi-giorno (GDD base 10, HDD base 18, CDD base 21) ed ET0: valori giornalieri marcati alle 12:00.
    for day, a in _daily_temp(per_var):
        tmin, tmax, tmean = a[0], a[1], a[2] / a[3]
        stamp = day + '1200'
        put(out, 'GDD', stamp, round(max(0.0, (tmax + tmin) / 2 - 10.0), 1))
        put(out, 'HDD', stamp, round(max(0.0, 18.0 - tmean), 1))
        put(out, 'CDD', stamp, round(max(0.0, tmean - 21.0), 1))
    out.update(daily_et0(per_var, meta, region, units))
    return out

def _daily_temp(per_var):
    ''' (giorno, [min, max, somma, n]) della temperatura, solo i giorni con almeno 6 letture. '''
    return [(day, a) for day, a in _daily_agg(per_var, 'TEMP').items() if a[3] >= 6]

def daily_et0(per_var, meta, region='', units=None):
    ''' {'ET0': {giorno + '1200': mm}}: Penman-Monteith dove ci sono tutti gli input (T, umidita',
        radiazione, vento), altrimenti Hargreaves (sola temperatura). Anche da sola, per la serie a 30
        giorni che non ha le altre derivate. units = unita' della regione: OSMER (FVG) da' la radiazione
        come energia dell'ora in kJ/m², non W/m², e il vento in km/h. '''
    out = {}
    lat, z = _first_number(meta, LAT_KEYS), _first_number(meta, ALT_KEYS)
    if lat is None:
        return out
    RHd = _daily_agg(per_var, 'UMID')
    RAd = _daily_agg(per_var, 'RADSOL')
    Wd = _daily_agg(per_var, 'VVENTO')
    Pd = _daily_agg(per_var, 'PRESS') if region not in SEA_LEVEL_PRESS else {}
    to_mj = 0.024 if (units or {}).get('RADSOL') == 'KJ/m^2' else 0.0864     # media dell'ora -> MJ/m2/giorno
    to_ms = _wind_factor(units)
    for day, a in _daily_temp(per_var):
        tmin, tmax, tmean = a[0], a[1], a[2] / a[3]
        doy = datetime.datetime.strptime(day, '%Y%m%d').timetuple().tm_yday
        rh_a, ra_a, w_a = RHd.get(day), RAd.get(day), Wd.get(day)
        et0 = None
        if rh_a and ra_a and w_a and rh_a[3] >= 6 and ra_a[3] >= 6 and w_a[3] >= 6:
            # Penman-Monteith: radiazione media -> MJ/m2/giorno; vento 10 m -> 2 m (x0.748)
            zz = z if z is not None else 0.0
            rh = rh_a[2] / rh_a[3]
            rs_mj = (ra_a[2] / ra_a[3]) * to_mj
            u2 = (w_a[2] / w_a[3]) * to_ms * 0.748
            p_a = Pd.get(day)
            p_kpa = (p_a[2] / p_a[3]) / 10.0 if p_a else 101.3 * ((293 - 0.0065 * zz) / 293) ** 5.26
            et0 = _et0_penman(tmin, tmax, tmean, rh, rs_mj, u2, p_kpa, lat, doy, zz)
        if et0 is None and tmax > tmin:
            et0 = 0.0023 * (tmean + 17.8) * math.sqrt(tmax - tmin) * _Ra(lat, doy) * 0.408
        if et0 is not None:
            put(out, 'ET0', day + '1200', round(max(0.0, et0), 2))
    return out

# --- API pubblica
def derive_station(per_var, meta, region='', units=None):
    ''' Ritorna {sigla_derivata: {istante: valore}} da unire a per_var. Calcola solo dove esistono
        gli input; non tocca l'archivio. region e units (le unita' della regione) servono dove le fonti
        misurano in modo diverso (pressione gia' ridotta, radiazione in kJ/m², vento in km/h). '''
    out = {}
    out.update(_derive_instant(per_var, meta or {}, region, units))
    out.update(_derive_airquality(per_var))
    out.update(_derive_accumulations(per_var, meta or {}, region, units))
    return out
