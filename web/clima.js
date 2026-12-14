// clima.js: la Climatologia della stazione dai dati giornalieri dello Storico, fra gli anni dei soli mesi
// completi (le regole dello Storico: giorno completo con almeno 20 ore, mese intero col 90% dei giorni
// completi). Per ogni mese una scatola per serie con un punto per anno: temperatura minime, media e massime
// affiancate, pioggia sopra la barra della media. Temperatura e pioggia in due grafici, affiancati se c'e'
// posto, ognuno con sotto la tabellina del mese al cursore. CSV e PNG da Esporta.

let climaPlots = [], climaData = null, _climaSeq = 0;
const CLIMA_SIDE = 900;            // larghezza da cui i due grafici stanno affiancati
const CLIMA_FULL = 8;              // anni da cui mediana e quartili, cioe' la scatola, dicono qualcosa
const CLIMA_UNIT = { t:'°C', p:'mm' };

// [{yn, yt, yx, yp, tn, tm, tx, p, nt, np}] da gennaio a dicembre: yn, yt, yx e yp = [anno, valore] dei mesi
// completi (minime, media e massime della temperatura, pioggia), tn, tm, tx e p le loro medie, nt e np quanti
function climaStats(h){
  const days = {};                     // massime e minime dei giorni completi, per mese di ogni anno
  for(let i = 0; i < h.n; i++){
    if(h.tm[i] == null || !(h.ht[i] >= 20)) continue;
    const d = new Date(h.x[i] * 1000), k = d.getUTCFullYear() + '-' + d.getUTCMonth();
    const o = days[k] || (days[k] = { x:0, nx:0, n:0, nn:0 });
    if(h.tx[i] != null){ o.x += h.tx[i]; o.nx++; }
    if(h.tn[i] != null){ o.n += h.tn[i]; o.nn++; }
  }
  const per = MESI_BR.map(() => ({ yn:[], yt:[], yx:[], yp:[] }));
  if(h.hasT) histMonths(h, 'TEMP').filter(c => c.full).forEach(c => {
    const o = per[c.m], e = days[c.y + '-' + c.m];
    o.yt.push([c.y, c.val]);
    if(e && e.nx) o.yx.push([c.y, e.x / e.nx]);
    if(e && e.nn) o.yn.push([c.y, e.n / e.nn]);
  });
  if(h.hasP) histMonths(h, 'PREC').filter(c => c.full && c.val != null)
    .forEach(c => per[c.m].yp.push([c.y, c.val]));
  const mean = a => a.length ? Math.round(a.reduce((s, p) => s + p[1], 0) / a.length * 10) / 10 : null;
  return per.map(o => Object.assign(o, {
    tn:mean(o.yn), tm:mean(o.yt), tx:mean(o.yx), p:mean(o.yp), nt:o.yt.length, np:o.yp.length
  }));
}
// i grafici da fare: 't' temperatura, 'p' pioggia
const climaKinds = s => ['t', 'p'].filter(k => s.some(o => (k === 'p' ? o.p : o.tm) != null));

// Le scatole di un grafico da sinistra a destra: i loro anni (key), la loro media, il nome nella tabellina e
// nel PNG; off = posto rispetto alla scatola di mezzo, fill = opacita' del riempimento
function climaGroups(k, hi){
  if(k === 'p') return [{ key:'yp', mean:'p', name:'pioggia', label:'Pioggia (mm)',
                          color:varColor('PREC', false, hi), off:0, fill:0.28 }];
  const ink = hi ? '#22303c' : AXTX(), t = what => 'Temperatura ' + what + ' (°C)';
  return [
    { key:'yn', mean:'tn', name:'minime', label:t('minima'), color:'#2b6cb0', off:-1, fill:0.12 },
    { key:'yt', mean:'tm', name:'media', label:t('media'), color:ink, off:0, fill:0.07 },
    { key:'yx', mean:'tx', name:'massime', label:t('massima'), color:'#e34948', off:1, fill:0.12 }
  ];
}

// minimo e massimo con l'anno; da CLIMA_FULL anni anche mediana e quartili (lineari, come numpy)
function climaSpread(ys){
  if(!ys.length) return null;
  const v = ys.map(p => p[1]).sort((a, b) => a - b), n = v.length;
  const q = f => {
    const i = (n - 1) * f, k = Math.floor(i);
    return v[k] + (v[Math.min(k + 1, n - 1)] - v[k]) * (i - k);
  };
  const lo = ys.reduce((a, p) => p[1] < a[1] ? p : a), hi = ys.reduce((a, p) => p[1] > a[1] ? p : a);
  return Object.assign({ lo, hi }, n < CLIMA_FULL ? {} : { med:q(0.5), q1:q(0.25), q3:q(0.75) });
}
// il mese e quanti anni; con uno solo, quale
const climaTop = (m, ys) => MESI_BR[m] + (ys.length === 1 ? ' · ' + ys[0][0]
                                         : ys.length ? ' · ' + ys.length + ' anni' : '');

// Un punto per anno, in colonna sulla scatola: spostato di lato solo quando toccherebbe un altro (un anno a
// destra e uno a sinistra), mai oltre half. ys e r in pixel; torna gli spostamenti.
function climaSwarm(ys, half, r){
  const d = 2.3 * r, step = 0.8 * r, cand = [0], xs = ys.map(() => 0), placed = [];
  for(let i = 1; i * step <= half; i++) cand.push(i * step, -i * step);
  ys.map((y, j) => j).sort((a, b) => ys[a] - ys[b]).forEach((j, rank) => {
    let best = 0, far = -1;
    for(const c0 of cand){
      const c = rank % 2 ? -c0 : c0;
      const near = Math.min(Infinity, ...placed.map(([px, py]) => Math.hypot(c - px, ys[j] - py)));
      if(near >= d){ best = c; break; }
      if(near > far){ best = c; far = near; }
    }
    placed.push([best, ys[j]]);
    xs[j] = best;
  });
  return xs;
}

// Le scatole (hook draw di uPlot). Temperatura: le medie unite da una linea sottile, poi per ogni mese le tre
// scatole affiancate. Scatola = meta' centrale degli anni con la mediana, baffi fino all'anno piu' basso e
// piu' alto; con meno di CLIMA_FULL anni solo baffi e punti. I punti stanno fra il riempimento e il contorno;
// la mediana sopra tutto, bordata del colore del fondo. look = {rain, hi, r, caps, bg}
function climaDraw(u, s, groups, look){
  const ctx = u.ctx, pr = ctx.canvas.width / Math.max(1, u.width), scale = look.rain ? 'mm' : 'y';
  const cw = u.valToPos(1, 'x', true) - u.valToPos(0, 'x', true);
  // la scatola della pioggia sta dentro la barra (larga il 55% del mese, al piu' 64 px)
  const bw = look.rain ? Math.min(cw * 0.33, 38 * pr) : cw * 0.25, step = bw + cw * 0.035, r = look.r * pr;
  const X = (m, g) => u.valToPos(m, 'x', true) + g.off * step, Y = v => u.valToPos(v, scale, true);
  const seg = (x0, y0, x1, y1) => {
    ctx.beginPath();
    ctx.moveTo(x0, y0);
    ctx.lineTo(x1, y1);
    ctx.stroke();
  };
  ctx.save();
  if(!look.rain) groups.forEach(g => {
    ctx.strokeStyle = withAlpha(g.color, 0.5);
    ctx.lineWidth = (look.hi ? 2 : 1.3) * pr;
    ctx.beginPath();
    s.forEach((o, m) => {
      if(o[g.mean] == null) return;
      const on = m > 0 && s[m - 1][g.mean] != null;
      if(on) ctx.lineTo(X(m, g), Y(o[g.mean]));
      else ctx.moveTo(X(m, g), Y(o[g.mean]));
    });
    ctx.stroke();
  });
  s.forEach((o, m) => groups.forEach(g => {
    const ys = o[g.key];
    if(!ys.length) return;
    const sp = climaSpread(ys), x = X(m, g), lo = Y(sp.lo[1]), hi = Y(sp.hi[1]), box = sp.med != null;
    const q1 = box ? Y(sp.q1) : lo, q3 = box ? Y(sp.q3) : hi, bh = Math.max(pr, q1 - q3);
    ctx.strokeStyle = g.color;
    ctx.lineWidth = pr;
    seg(x, lo, x, q1);
    if(box) seg(x, q3, x, hi);
    if(look.caps && ys.length > 1){
      seg(x - bw * 0.3, lo, x + bw * 0.3, lo);
      seg(x - bw * 0.3, hi, x + bw * 0.3, hi);
    }
    if(box){
      ctx.fillStyle = look.rain ? look.bg : withAlpha(g.color, g.fill);
      ctx.fillRect(x - bw / 2, q3, bw, bh);
    }
    const py = ys.map(p => Y(p[1])), dx = climaSwarm(py, bw / 2 - 0.3 * r, r);
    ctx.fillStyle = g.color;
    ctx.strokeStyle = look.bg;
    ctx.lineWidth = 0.7 * pr;
    py.forEach((y, j) => {
      ctx.beginPath();
      ctx.arc(x + dx[j], y, r, 0, 2 * Math.PI);
      ctx.fill();
      ctx.stroke();
    });
    if(!box) return;
    const md = Y(sp.med), e = 0.6 * pr;
    ctx.strokeStyle = g.color;
    ctx.lineWidth = 1.2 * pr;
    ctx.strokeRect(x - bw / 2, q3, bw, bh);
    ctx.strokeStyle = look.bg;
    ctx.lineWidth = 4.4 * pr;
    seg(x - bw / 2 + e, md, x + bw / 2 - e, md);
    ctx.strokeStyle = g.color;
    ctx.lineWidth = 2.2 * pr;
    seg(x - bw / 2, md, x + bw / 2, md);
  }));
  ctx.restore();
}

// il cursore sta sul mese piu' vicino, in mezzo alle sue scatole
const climaSnap = (u, l, t) => l < 0 ? [l, t]
  : [u.valToPos(Math.max(0, Math.min(11, Math.round(u.posToVal(l, 'x')))), 'x'), t];

// Opzioni uPlot di un grafico, k = 't' o 'p'; o = {w, h, hi}, hi = PNG (font grandi, niente cursore). Asse a
// sinistra; la scala comprende tutti gli anni, quella della pioggia parte da 0. Le serie della temperatura
// servono solo alla scala: medie e scatole le disegna climaDraw.
function climaOpts(s, k, o){
  const hi = !!o.hi, rain = k === 'p', { fnt, grid, ax } = plotLook(hi), groups = climaGroups(k, hi);
  const size = hi ? 82 : o.w < 520 ? 38 : 54, months = MESI_BR.map((_, m) => m), phone = !hi && o.w < 400;
  const all = groups.flatMap(g => s.flatMap(x => x[g.key].map(p => p[1])));
  const span = (mn, mx) => {
    const a = all.concat([mn, mx].filter(v => v != null));
    return [Math.min(...a), Math.max(...a)];
  };
  const axes = [Object.assign({
    grid:{ show:false }, stroke:ax, size:hi ? 46 : 30, splits:() => months,
    // sul telefono un mese si' e uno no, se non ci stanno tutti
    values:(u, sp) => sp.map((m, i) => (u.width - size - 12) / 12 < (hi ? 46 : 28) && i % 2 ? '' : MESI_BR[m])
  }, fnt), Object.assign({
    scale:rain ? 'mm' : 'y', unit:CLIMA_UNIT[k], unitSize:hi ? 20 : 12, stroke:ax, side:3,
    size:valAxisSize(hi, size),
    grid:{ stroke:grid }, space:hi ? 70 : 44, incrs:TICK_STEPS, values:tickTexts
  }, fnt)];
  const scales = { x:{ time:false, range:[-0.5, 11.5] } }, series = [{}];
  if(rain){
    const c = groups[0].color;
    series.push({
      label:'Pioggia (mm)', kind:'bars', scale:'mm', stroke:c, fill:withAlpha(c, 0.28), width:1,
      paths:uPlot.paths.bars({ size:[0.55, 64] }), points:{ show:false }
    });
    scales.mm = { range:(u, mn, mx) => {
      const top = span(0, mx)[1];
      return [0, top > 0 ? Math.max(1, uPlot.rangeNum(0, top, 0.1, true)[1]) : 1];
    } };
  } else {
    groups.forEach(g => series.push({ label:g.label, stroke:g.color, paths:() => null,
                                      points:{ show:false } }));
    scales.y = { range:(u, mn, mx) => uPlot.rangeNum(...span(mn, mx), 0.1, true) };
  }
  const bg = hi ? '#fff' : getComputedStyle(document.body).getPropertyValue('--bg').trim() || '#fff';
  const r = hi ? (rain ? 3.5 : 3.2) : phone ? (rain ? 1.6 : 1.5) : (rain ? 2.3 : 2.1);
  const look = { rain, hi, bg, r, caps:rain || !phone };
  const hooks = { draw:[drawUnits, u => climaDraw(u, s, groups, look)] };
  if(!hi) hooks.setCursor = [u => { if(u._tab) u._tab(u.cursor.idx); }];
  return {
    width:o.w, height:o.h, legend:{ show:false }, padding:[hi ? 44 : 24, 12, 0, 0],
    scales, axes, series,
    cursor:hi ? { show:false } : { y:false, drag:{ x:false, y:false }, points:{ show:false }, move:climaSnap,
                                   sync:{ key:'clima', setSeries:false, scales:['x', null] } },
    hooks
  };
}
const climaSeries = (s, k) => [s.map((_, m) => m)].concat(climaGroups(k).map(g => s.map(o => o[g.mean])));

// La tabellina sotto il grafico, per il mese m: per ogni scatola la media, la meta' centrale degli anni (da
// CLIMA_FULL anni) e l'anno piu' basso e piu' alto (da due); la pioggia anche la mediana. Le temperature
// dall'alto in basso come nel grafico: massime, media, minime.
function climaTabHtml(s, k, groups, m){
  const rain = k === 'p', o = s[m], no = '–', nw = t => '<span class="nw">' + t + '</span>';
  const num = rain ? v => nw(Math.round(v) + ' mm') : v => nw(fmt1(v));
  const end = p => num(p[1]) + ' (' + p[0] + ')', right = rain ? 2 : 1;
  const head = [climaTop(m, rain ? o.yp : o.yt)].concat(rain
    ? ['media', 'mediana', 'metà degli anni', 'più secco', 'più piovoso']
    : ['media', 'metà degli anni', 'più bassa', 'più alta']);
  const rows = (rain ? groups : groups.slice().reverse()).map(g => {
    const ys = o[g.key], sp = ys.length > 1 ? climaSpread(ys) : null, q = sp && sp.med != null;
    const mid = !q ? no : rain ? nw(Math.round(sp.q1) + '–' + Math.round(sp.q3) + ' mm')
                               : nw(fmt1(sp.q1) + '–' + fmt1(sp.q3));
    const cells = [o[g.mean] == null ? no : num(o[g.mean])]
      .concat(rain ? [q ? num(sp.med) : no] : [], mid, sp ? end(sp.lo) : no, sp ? end(sp.hi) : no);
    const sw = '<i style="background:' + withAlpha(g.color, g.fill * (rain ? 1 : 2)) +
               ';box-shadow:inset 0 0 0 1px ' + g.color + '"></i>';
    const td = (c, i) => '<td' + (i < right ? ' class="n"' : '') + '>' + c + '</td>';
    return '<tr><td>' + sw + g.name + '</td>' + cells.map(td).join('') + '</tr>';
  });
  return '<thead><tr>' + head.map((t, i) => '<th' + (i && i <= right ? ' class="n"' : '') + '>' + t + '</th>')
    .join('') + '</tr></thead><tbody>' + rows.join('') + '</tbody>';
}
// la chiave: le scatole della temperatura (quadratino col bordo del loro colore) e il punto di un anno
function climaKeyEl(k, groups){
  const rain = k === 'p';
  const items = (rain ? [] : groups.map(g => ({ label:g.name, color:withAlpha(g.color, g.fill * 2) })))
    .concat({ label:'un anno', color:rain ? groups[0].color : AXTX(), dot:true });
  const ck = chartKeyEl(items);
  if(!rain) [...ck.querySelectorAll('i')].slice(0, groups.length).forEach((i, n) => {
    i.style.boxShadow = 'inset 0 0 0 1.2px ' + groups[n].color;
  });
  return ck;
}

// La vista: prende il posto del grafico (body.clima-mode), alta come lui; i due grafici stanno affiancati da
// CLIMA_SIDE px, se no uno sotto l'altro (sul telefono alti 36vh, il pannello scorre). Sotto ognuno la
// tabellina: del mese al cursore, fuori dal grafico di quello di oggi.
async function renderClima(){
  const st = currentStation, box = el('climaview'), seq = ++_climaSeq;
  climaPlots.forEach(u => u.destroy());
  climaPlots = [];
  climaData = null;
  box.innerHTML = '';
  box.className = '';
  el('chartsum').textContent = '';
  if(!st) return;
  const h = await histLoad(st);
  if(seq !== _climaSeq || currentStation !== st || currentVar !== WCLIMA) return;
  const s = h && climaStats(h), ks = s ? climaKinds(s) : [];
  if(!ks.length){
    const why = h ? 'Ancora nessun mese completo.' : 'Climatologia non disponibile.';
    box.innerHTML = '<div class="hint">' + why + '</div>';
    return;
  }
  climaData = { h, s };
  box.classList.toggle('two', ks.length > 1);
  box.classList.toggle('side', ks.length > 1 && box.clientWidth >= CLIMA_SIDE);
  const now = new Date().getMonth();
  const cols = ks.map(k => {
    const [col, host, below] = [0, 1, 2].map(() => document.createElement('div'));
    const tab = document.createElement('table'), groups = climaGroups(k);
    col.className = 'clima-col';
    host.className = 'clima-plot';
    below.className = 'clima-below';
    tab.className = 'clima-tab';
    tab.innerHTML = climaTabHtml(s, k, groups, now);
    below.appendChild(tab);
    col.append(host, below);
    box.appendChild(col);
    return { k, host, below, tab, groups };
  });
  climaPlots = cols.map(({ k, host, below, tab, groups }) => {
    const opts = climaOpts(s, k, { w:host.clientWidth, h:host.clientHeight });
    const u = new uPlot(opts, climaSeries(s, k), host);
    let shown = null;
    below.style.setProperty('--clima-left', u.over.offsetLeft + 'px');
    u._tab = m => {
      const want = m == null ? now : m;
      if(want !== shown) tab.innerHTML = climaTabHtml(s, k, groups, shown = want);
    };
    u.over.parentNode.appendChild(climaKeyEl(k, groups));
    return u;
  });
  // Le tabelline partono dove parte il grafico, in uno spazio alto quanto il mese piu' lungo da scrivere e
  // uguale per tutte: al passaggio del cursore niente salta e i grafici restano alti uguali
  const tall = Math.max(...cols.map(({ k, tab, groups }) => Math.max(...MESI_BR.map((_, m) => {
    tab.innerHTML = climaTabHtml(s, k, groups, m);
    return tab.offsetHeight;
  }))));
  climaPlots.forEach((u, i) => {
    const host = cols[i].host;
    cols[i].below.style.height = tall + 'px';
    u._tab(null);
    if(host.clientHeight !== u.height) u.setSize({ width:host.clientWidth, height:host.clientHeight });
  });
  el('chartsum').textContent = 'Climatologia. ' + s.map((o, m) => {
    const t = o.tm == null ? [] : [[o.tn, o.tm, o.tx].filter(v => v != null).map(fmt1).join(', ') + ' °C'];
    const all = t.concat(o.p == null ? [] : [Math.round(o.p) + ' mm']);
    return all.length ? MESI_BR[m] + ': ' + all.join(', ') : '';
  }).filter(Boolean).join('; ') + '.';
}

// una riga per mese: le medie, poi per temperatura media, pioggia, minime e massime mediana, quartili, minimo
// e massimo con l'anno (mediana e quartili da CLIMA_FULL anni); le colonne nuove in fondo
function exportClimaCSV(){
  if(!climaData || !currentStation) return;
  const c = v => v == null ? '' : v, r = v => v == null ? '' : Math.round(v * 10) / 10;
  const more = k => ['mediana', 'p25', 'p75', 'min', 'min_anno', 'max', 'max_anno'].map(n => k + '_' + n);
  const spread = ys => {
    const s = climaSpread(ys) || {}, lo = s.lo || [], hi = s.hi || [];
    return [r(s.med), r(s.q1), r(s.q3), r(lo[1]), c(lo[0]), r(hi[1]), c(hi[0])];
  };
  const head = ['mese', 'anni_temperatura', 'tmin', 'tmedia', 'tmax', 'anni_pioggia', 'pioggia_mm']
    .concat(more('tmedia'), more('pioggia'), more('tmin'), more('tmax'));
  const rows = [head.join(';')].concat(climaData.s.map((o, m) => [MESI_BR[m], o.nt, c(o.tn), c(o.tm), c(o.tx),
    o.np, c(o.p)].concat(spread(o.yt), spread(o.yp), spread(o.yn), spread(o.yx)).join(';')));
  saveBlob(new Blob([rows.join('\n') + '\n'], { type:'text/csv;charset=utf-8' }),
           'climatologia_' + pngBase() + '.csv');
}

// PNG: i grafici grandi, affiancati, su bianco, con la legenda in alto (nell'immagine non c'e' il cursore)
async function climaPNG(){
  if(!climaData || !currentStation) return null;
  const { h, s } = climaData, ks = climaKinds(s), W = 1500, H = 760, L = 12, GAP = 40;
  const w = ks.length > 1 ? (W - GAP) / 2 : W, opts = ks.map(k => climaOpts(s, k, { w, h:H, hi:true }));
  const plots = [];
  for(let i = 0; i < ks.length; i++) plots.push(await offPlot(opts[i], climaSeries(s, ks[i]), w, H));
  const legend = [{}].concat(...ks.map(k => climaGroups(k, true)
    .map(g => ({ label:g.label, kind:'bars', fill:withAlpha(g.color, k === 'p' ? 0.28 : 0.45) }))
    .concat({ label:'Un anno (' + CLIMA_UNIT[k] + ')', kind:'dots',
              stroke:k === 'p' ? varColor('PREC', false, true) : '#22303c' })));
  const day = ts => new Date(ts * 1000).toISOString().slice(0, 10).split('-').reverse().join('/');
  const { cv, ctx, top } = pngFrame(L + W + 12, H, {
    title: prettyName(currentStation.name || currentStation.scode) + ' — Climatologia',
    what: 'Mesi completi, un punto per anno; scatola: metà degli anni e mediana; baffi: anno più basso e ' +
          'più alto; dati dal ' + day(h.x[0]) + ' al ' + day(h.x[h.n - 1]),
    withSource: true, when: 'Giorno solare (UTC+1)'
  }, legend);
  plots.forEach((p, i) => {
    ctx.drawImage(p.u.ctx.canvas, L + i * (w + GAP), top, w, H);
    p.done();
  });
  return { blob:toPng(cv), fname:pngBase() + '_climatologia.png' };
}
