// clima.js: la Climatologia della stazione dai dati giornalieri dello Storico. Per ogni mese le medie fra
// gli anni dei soli mesi completi (le regole dello Storico: giorno completo con almeno 20 ore, mese intero
// col 90% dei giorni completi) e un punto per ogni anno. Temperatura e pioggia in due grafici, affiancati
// se c'e' posto. I valori si leggono al cursore; CSV e PNG da Esporta.

let climaPlots = [], climaData = null, _climaSeq = 0;
const CLIMA_SIDE = 900;            // larghezza da cui i due grafici stanno affiancati
const CLIMA_FULL = 8;              // anni da cui mediana e quartili dicono qualcosa
const CLIMA_UNIT = { t:'°C', p:'mm' };

// [{tn, tm, tx, p, nt, np, yt, yp}] da gennaio a dicembre; yt e yp = [anno, valore] dei mesi completi
// (temperatura media e pioggia), nt e np quanti sono
function climaStats(h){
  const days = {};                     // massime e minime dei giorni completi, per mese di ogni anno
  for(let i = 0; i < h.n; i++){
    if(h.tm[i] == null || !(h.ht[i] >= 20)) continue;
    const d = new Date(h.x[i] * 1000), k = d.getUTCFullYear() + '-' + d.getUTCMonth();
    const o = days[k] || (days[k] = { x:0, nx:0, n:0, nn:0 });
    if(h.tx[i] != null){ o.x += h.tx[i]; o.nx++; }
    if(h.tn[i] != null){ o.n += h.tn[i]; o.nn++; }
  }
  const per = MESI_BR.map(() => ({ tx:[], tn:[], yt:[], yp:[] }));
  if(h.hasT) histMonths(h, 'TEMP').filter(c => c.full).forEach(c => {
    const o = per[c.m], e = days[c.y + '-' + c.m];
    o.yt.push([c.y, c.val]);
    if(e && e.nx) o.tx.push(e.x / e.nx);
    if(e && e.nn) o.tn.push(e.n / e.nn);
  });
  if(h.hasP) histMonths(h, 'PREC').filter(c => c.full && c.val != null)
    .forEach(c => per[c.m].yp.push([c.y, c.val]));
  const mean = a => a.length ? Math.round(a.reduce((s, v) => s + v, 0) / a.length * 10) / 10 : null;
  return per.map(o => ({
    tn:mean(o.tn), tm:mean(o.yt.map(p => p[1])), tx:mean(o.tx), p:mean(o.yp.map(p => p[1])),
    nt:o.yt.length, np:o.yp.length, yt:o.yt, yp:o.yp
  }));
}
// i grafici da fare: 't' temperatura, 'p' pioggia
const climaKinds = s => ['t', 'p'].filter(k => s.some(o => (k === 'p' ? o.p : o.tm) != null));
const climaYears = (s, k) => s.map(o => k === 'p' ? o.yp : o.yt);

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
// in cima al cursore il mese e quanti anni; con uno solo, quale
const climaTop = (m, ys) => MESI_BR[m] + (ys.length === 1 ? ' · ' + ys[0][0]
                                         : ys.length ? ' · ' + ys.length + ' anni' : '');
// righe del cursore sotto le medie: da due anni minimo e massimo con l'anno, da CLIMA_FULL anche la mediana e
// la meta' centrale degli anni
function climaLines(ys, num, unit){
  const s = ys.length > 1 ? climaSpread(ys) : null, u = ' ' + unit;
  if(!s) return [];
  const mid = s.med == null ? []
            : ['mediana ' + num(s.med) + u, 'metà degli anni ' + num(s.q1) + '–' + num(s.q3) + u];
  const end = (t, p) => t + ' ' + num(p[1]) + u + ' (' + p[0] + ')';
  return mid.concat(end('min', s.lo), end('max', s.hi));
}
// colore dei punti: grigio per la temperatura (sta sotto le linee), quello della pioggia per la pioggia
const climaDotColor = (k, hi) => k === 'p' ? varColor('PREC', false, hi)
                                            : withAlpha(hi ? '#22303c' : AXTX(), 0.42);

// Un punto per anno, spostato di poco di lato sempre allo stesso modo per lo stesso anno: anni con valori
// vicini non si coprono. ring = bordo del colore del fondo (i punti della pioggia stanno sopra le barre).
function climaDots(u, years, scale, fill, ring, r){
  const ctx = u.ctx, pr = ctx.canvas.width / Math.max(1, u.width);
  const cw = u.valToPos(1, 'x', true) - u.valToPos(0, 'x', true);
  ctx.save();
  ctx.fillStyle = fill;
  ctx.strokeStyle = ring || fill;
  ctx.lineWidth = pr;
  years.forEach((ys, m) => ys.forEach(([y, v]) => {
    const j = ys.length > 1 ? ((y * 7) % 9 - 4) / 4 * cw * 0.17 : 0;
    ctx.beginPath();
    ctx.arc(u.valToPos(m, 'x', true) + j, u.valToPos(v, scale, true), r * pr, 0, 2 * Math.PI);
    ctx.fill();
    if(ring) ctx.stroke();
  }));
  ctx.restore();
}

// Opzioni uPlot di un grafico, k = 't' o 'p'; o = {w, h, hi}, hi = PNG (font grandi, niente cursore). Asse a
// sinistra; la scala comprende anche i punti degli anni, quella della pioggia parte da 0. Temperatura: fascia
// fra minima e massima, media piu' spessa, punti sotto le linee. Pioggia: barre e punti sopra.
function climaOpts(s, k, o){
  const hi = !!o.hi, rain = k === 'p', { fnt, grid, ax } = plotLook(hi);
  const size = hi ? 82 : o.w < 520 ? 38 : 54, months = MESI_BR.map((_, m) => m);
  const years = climaYears(s, k), all = years.flat().map(p => p[1]);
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
  const scales = { x:{ time:false, range:[-0.5, 11.5] } }, series = [{}], bands = [];
  if(rain){
    const c = varColor('PREC', false, hi);
    series.push({
      label:'Pioggia (mm)', kind:'bars', scale:'mm', stroke:c, fill:withAlpha(c, 0.28), width:1,
      paths:uPlot.paths.bars({ size:[0.55, 64] }), points:{ show:false }
    });
    scales.mm = { range:(u, mn, mx) => {
      const top = span(0, mx)[1];
      return [0, top > 0 ? Math.max(1, uPlot.rangeNum(0, top, 0.1, true)[1]) : 1];
    } };
  } else {
    const red = '#e34948', blue = '#2b6cb0', ink = hi ? '#22303c' : AXTX();
    const line = (label, color, width) => mkSeries({ label, color, width, kind:'line', pts:true }, hi);
    series.push(line('Temperatura massima (°C)', red), line('Temperatura minima (°C)', blue),
                line('Temperatura media (°C)', ink, hi ? 3.5 : 2));
    bands.push({ series:[1, 2], fill:withAlpha(red, 0.1) });
    scales.y = { range:(u, mn, mx) => uPlot.rangeNum(...span(mn, mx), 0.1, true) };
  }
  const bg = hi ? '#fff' : getComputedStyle(document.body).getPropertyValue('--bg').trim() || '#fff';
  const dots = u => climaDots(u, years, rain ? 'mm' : 'y', climaDotColor(k, hi), rain && bg,
                              hi ? 5 : o.w < 400 ? 2.4 : 3);
  const hooks = rain ? { draw:[drawUnits, dots] } : { drawAxes:[dots], draw:[drawUnits] };
  if(!hi) hooks.setCursor = [u => { if(u._labs) cursorLabels(u); }];
  return {
    width:o.w, height:o.h, legend:{ show:false }, padding:[hi ? 44 : 24, 12, 0, 0],
    scales, axes, series, bands,
    cursor:hi ? { show:false } : { y:false, drag:{ x:false, y:false }, points:{ show:hoverPt },
                                   sync:{ key:'clima', setSeries:false, scales:['x', null] } },
    hooks
  };
}
const climaSeries = (s, k) => [s.map((_, m) => m)]
  .concat(k === 'p' ? [s.map(o => o.p)] : [s.map(o => o.tx), s.map(o => o.tn), s.map(o => o.tm)]);

// La vista: prende il posto del grafico (body.clima-mode), alta come lui; i due grafici stanno affiancati da
// CLIMA_SIDE px, se no uno sotto l'altro (sul telefono alti 36vh, il pannello scorre)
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
  const hosts = ks.map(() => {
    const d = document.createElement('div');
    d.className = 'clima-plot';
    return box.appendChild(d);
  });
  climaPlots = ks.map((k, i) => {
    const host = hosts[i], years = climaYears(s, k), unit = CLIMA_UNIT[k];
    const num = k === 'p' ? v => String(Math.round(v)) : fmt1, dot = climaDotColor(k);
    const key = '<i class="k dot" style="background:' + dot + '"></i>';
    const opts = climaOpts(s, k, { w:host.clientWidth, h:host.clientHeight });
    const u = new uPlot(opts, climaSeries(s, k), host);
    u._fmt = (j, v) => num(v) + ' ' + unit;
    u._top = m => climaTop(m, years[m]);
    u._tail = m => climaLines(years[m], num, unit).map(t => key + t);
    u._fit = true;
    addLabels(u);
    u.over.parentNode.appendChild(chartKeyEl([{ label:'un anno', color:dot, dot:true }]));
    return u;
  });
  el('chartsum').textContent = 'Climatologia. ' + s.map((o, m) => {
    const t = o.tm == null ? [] : [[o.tn, o.tm, o.tx].filter(v => v != null).map(fmt1).join(', ') + ' °C'];
    const all = t.concat(o.p == null ? [] : [Math.round(o.p) + ' mm']);
    return all.length ? MESI_BR[m] + ': ' + all.join(', ') : '';
  }).filter(Boolean).join('; ') + '.';
}

// una riga per mese: le medie, poi per temperatura media e pioggia mediana, quartili, minimo e massimo con
// l'anno (mediana e quartili da CLIMA_FULL anni)
function exportClimaCSV(){
  if(!climaData || !currentStation) return;
  const c = v => v == null ? '' : v, r = v => v == null ? '' : Math.round(v * 10) / 10;
  const more = k => ['mediana', 'p25', 'p75', 'min', 'min_anno', 'max', 'max_anno'].map(n => k + '_' + n);
  const spread = ys => {
    const s = climaSpread(ys) || {}, lo = s.lo || [], hi = s.hi || [];
    return [r(s.med), r(s.q1), r(s.q3), r(lo[1]), c(lo[0]), r(hi[1]), c(hi[0])];
  };
  const head = ['mese', 'anni_temperatura', 'tmin', 'tmedia', 'tmax', 'anni_pioggia', 'pioggia_mm']
    .concat(more('tmedia'), more('pioggia'));
  const rows = [head.join(';')].concat(climaData.s.map((o, m) => [MESI_BR[m], o.nt, c(o.tn), c(o.tm), c(o.tx),
    o.np, c(o.p)].concat(spread(o.yt), spread(o.yp)).join(';')));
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
  const legend = [{}].concat(...ks.map((k, i) => opts[i].series.slice(1)
    .concat({ label:'Un anno (' + CLIMA_UNIT[k] + ')', kind:'dots', stroke:climaDotColor(k, true) })));
  const day = ts => new Date(ts * 1000).toISOString().slice(0, 10).split('-').reverse().join('/');
  const { cv, ctx, top } = pngFrame(L + W + 12, H, {
    title: prettyName(currentStation.name || currentStation.scode) + ' — Climatologia',
    what: 'Medie dei mesi completi e un punto per anno, dati dal ' + day(h.x[0]) + ' al ' + day(h.x[h.n - 1]),
    withSource: true, when: 'Giorno solare (UTC+1)'
  }, legend);
  plots.forEach((p, i) => {
    ctx.drawImage(p.u.ctx.canvas, L + i * (w + GAP), top, w, H);
    p.done();
  });
  return { blob:toPng(cv), fname:pngBase() + '_climatologia.png' };
}
