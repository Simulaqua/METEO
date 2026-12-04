// Le stazioni dell'aria. Sopra il grafico la striscia delle classi europee: una riga per l'indice e una per
// sostanza, una cella per ora, coi colori e le soglie della mappa (EAQI_BANDS, AQ_STEPS). Sotto, la sostanza
// scelta a barre colorate per classe (aqSeries, al posto della linea). L'indice di un'ora e' la classe
// peggiore fra le sostanze di quell'ora; le polveri valgono per tutto il loro giorno col valore del giorno
// della scheda al passaggio (aqDayValue): nei dati l'indice salta di classe per un'ora a mezzanotte, quando
// arriva il dato del giorno.

const AQ_ROWS = ['EAQI', 'PM10', 'PM25', 'NO2', 'O3', 'SO2'];
const AQ_SHORT = { EAQI:'Indice', PM10:'PM10', PM25:'PM2.5', NO2:'NO₂', O3:'O₃', SO2:'SO₂' };
const AQ_LONG = { EAQI:'Indice', PM10:'PM10', PM25:'PM2.5', NO2:'Biossido di azoto', O3:'Ozono',
                  SO2:'Biossido di zolfo' };
const AQ_DAILY = new Set(['PM10', 'PM25']);
const AQ_LIMIT = { PM10:50 };                         // limite della media del giorno
function aqClass(v, x){
  const s = AQ_STEPS[v];
  let k = 0;
  while(k < s.length && x > s[k]) k++;
  return k + 1;
}
const aqPolls = st => AQ_ROWS.filter(v => v !== 'EAQI' && (st.variables || []).includes(v));
const isAqStation = st => !!st && /^AQ_/.test(st._region) && aqPolls(st).length > 0;
// la striscia sta col grafico di una variabile: con «+», nei confronti e nello Storico il grafico di sempre
const aqStripOn = (st, vars) =>
  isAqStation(st) && vars.length === 1 && !isView(vars[0]) && !isCompareMode() && !histMode;
const solarDay = ts => Math.floor((ts + HOUR) / DAY_S);            // giorno solare (UTC+1), come l'export
const solarMidnight = d => d * DAY_S - HOUR;

// polveri: il valore di ogni giorno solare (l'Emilia-Romagna segna la fine del giorno, alle 00:00 dopo)
function aqDays(st, v){
  const t = st._table, col = t.cols[v] || [], reg = st._region, er = reg === 'AQ_ER' ? 60 : 0;
  const acc = new Map(), out = new Map();
  t.x.forEach((x, i) => {
    if(x == null || col[i] == null) return;
    const s = x + HOUR - er, d = Math.floor(s / DAY_S);
    if(!acc.has(d)) acc.set(d, { vals:[], hours:new Set() });
    acc.get(d).vals.push(col[i]);
    acc.get(d).hours.add(Math.floor(s / HOUR));
  });
  acc.forEach((a, d) => {
    const y = aqDayValue(reg, v, a.vals, a.hours);
    if(y != null) out.set(d, y);
  });
  return out;
}
// letture orarie per l'ora che chiudono; con piu' letture nella stessa ora la piu' alta
function aqHours(st, v){
  const t = st._table, col = t.cols[v] || [], out = new Map();
  t.x.forEach((x, i) => {
    if(x == null || col[i] == null) return;
    const h = Math.floor((x - 1) / HOUR) * HOUR;
    if(!out.has(h) || col[i] > out.get(h)) out.set(h, col[i]);
  });
  return out;
}
// polveri come media del giorno: una barra per giorno (Bolzano e Trento le danno ogni ora: barre orarie)
const aqDailyData = (st, v) => AQ_DAILY.has(v) && AQ_DAY_PM.has(st._region);
// i valori di una sostanza per giorno solare o per ora, letti una volta per tabella (zoom e cambi di riga
// ridisegnano la striscia)
const aqMemo = new WeakMap();
function aqCells(st, v, daily){
  const t = st._table, k = v + (daily ? '/g' : '/h');
  let memo = aqMemo.get(t);
  if(!memo) aqMemo.set(t, memo = new Map());
  if(!memo.has(k)) memo.set(k, daily ? aqDays(st, v) : aqHours(st, v));
  return memo.get(k);
}
// le ore di [a, b) e di ogni riga la cella di ogni ora, {y, c}; l'indice anche con le sostanze che lo fanno
function aqStrip(st, a, b){
  const hours = [];
  for(let h = Math.floor(a / HOUR) * HOUR; h < b; h += HOUR) hours.push(h);
  const rows = aqPolls(st).map(v => {
    const daily = AQ_DAILY.has(v), m = aqCells(st, v, daily);
    return { v, daily, cells:hours.map(h => {
      const y = m.get(daily ? solarDay(h) : h);
      return y == null ? null : { y, c:aqClass(v, y) };
    }) };
  });
  const index = hours.map((h, k) => rows.reduce((w, r) => {
    const c = r.cells[k];
    if(!c || (w && c.c < w.c)) return w;
    return w && c.c === w.c ? Object.assign(w, { by:w.by.concat(r.v) }) : { c:c.c, by:[r.v] };
  }, null));
  return { hours, rows:[{ v:'EAQI', cells:index }].concat(rows) };
}
// La serie del grafico, una barra per ora dall'inizio dell'ora (le polveri giornaliere una per giorno dalla
// mezzanotte solare), del colore della classe; per l'indice y = la classe. Le ore come la striscia: da
// quella in cui comincia il periodo a quella in corso.
function aqSeries(st, v, from, to){
  const x = [], y = [], h0 = Math.floor(from / HOUR) * HOUR;
  let slot = HOUR, slotTxt = 'range';
  if(v === 'EAQI'){
    const s = aqStrip(st, from, to);
    s.hours.forEach((h, k) => {
      const c = s.rows[0].cells[k];
      if(c){ x.push(h); y.push(c.c); }
    });
  } else if(aqDailyData(st, v)){
    slot = DAY_S;
    slotTxt = 'day';
    [...aqCells(st, v, true)].sort((p, q) => p[0] - q[0]).forEach(([d, val]) => {
      const m = solarMidnight(d);
      if(m + DAY_S > from && m <= to){ x.push(m); y.push(val); }
    });
  } else [...aqCells(st, v, false)].sort((p, q) => p[0] - q[0]).forEach(([h, val]) => {
    if(h >= h0 && h < to){ x.push(h); y.push(val); }
  });
  const colors = y.map(val => EAQI_COLORS[(v === 'EAQI' ? val : aqClass(v, val)) - 1]);
  return { kind:'aqbars', x, y, colors, slotTxt, win:x.length ? [x[0], x[x.length - 1] + slot] : null,
           rs:{ x, y, align:1, slot, hourly:false, step:slot, gaps:[] } };
}
const aqValTxt = (v, val, st) => v === 'EAQI' ? EAQI_BANDS[val - 1].l
  : fmtNum(val, v) + ' ' + (varUnit(v, st) || 'µg/m³') + ' · ' + EAQI_BANDS[aqClass(v, val) - 1].l;
// il giorno solare d, «gio 08/10»
function aqDayLabel(d){
  const t = new Date(d * DAY_S * 1000);
  return GIORNI[t.getUTCDay()] + ' ' + pad(t.getUTCDate()) + '/' + pad(t.getUTCMonth() + 1);
}
// per il riassunto: l'ora in cui finisce la barra o il giorno della media
const aqWhen = (s, i) => s.rs.slot === DAY_S ? ', media di ' + aqDayLabel(solarDay(s.x[i]))
  : ' alle ' + fmtDayTime(s.x[i] + HOUR);
// asse da zero: l'indice fino alla classe piu' alta (almeno Scarsa), le sostanze col limite dentro
const aqY = m => ({ range:m.aqTop ? () => [0, m.aqTop + 0.3] : (u, mn, mx) => {
  const top = mx > 0 ? uPlot.rangeNum(0, mx, 0.1, true)[1] : 1;
  return [0, Math.max(top, m.limit ? m.limit * 1.12 : 1)];
} });
let aqCtx = null;
function aqTextW(t, px){
  aqCtx = aqCtx || document.createElement('canvas').getContext('2d');
  aqCtx.font = cssFont(px);
  return aqCtx.measureText(t).width;
}
// asse sinistro largo quanto i nomi delle righe (interi sul computer, sigle sul telefono) e delle classi
function aqAxisSize(m, hi, narrow){
  const w = EAQI_BANDS.slice(0, m.aqTop).map(b => aqTextW(b.l, hi ? 20 : 12));
  const need = w.length ? Math.ceil(Math.max(...w)) + (hi ? 24 : 16) : 0;
  return Math.max(need, hi ? 82 : narrow ? 50 : 128);
}
// PM10: la linea tratteggiata del limite, sopra le barre
function drawLimit(lim, scale, hi){
  return u => {
    const ctx = u.ctx, k = ctx.canvas.width / Math.max(1, u.width);
    const y = Math.round(u.valToPos(lim, scale, true));
    ctx.save();
    ctx.strokeStyle = hi ? '#33475a' : AXTX();
    ctx.lineWidth = 1.5 * k;
    ctx.setLineDash([5 * k, 4 * k]);
    ctx.beginPath();
    ctx.moveTo(u.bbox.left, y);
    ctx.lineTo(u.bbox.left + u.bbox.width, y);
    ctx.stroke();
    ctx.restore();
  };
}
// legenda del PNG: le classi e il limite
const aqPngKey = m => [{}]
  .concat(EAQI_BANDS.slice(0, m.aqWorst || 4).map(b => ({ label:b.l, kind:'bars', fill:b.c })))
  .concat(m.limit ? [{ label:'limite ' + AQ_LONG[m.s1.src], stroke:'#33475a', dash:true }] : []);

// La striscia si disegna prima del grafico con le misure previste (il grafico prende l'altezza che
// resta), poi sulle sue colonne e di nuovo a ogni zoom e cambio di misura
const aqRowH = () => PHONE.matches ? 14 : 18, aqGap = () => PHONE.matches ? 3 : 4;
const svgEl = (tag, at, inner = '') => '<' + tag +
  Object.entries(at).map(([k, v]) => ' ' + k + '="' + v + '"').join('') + '>' + inner + '</' + tag + '>';
const keyItem = (mark, txt) => '<span>' + mark + txt + '</span>';
function aqStripRender(m, a, b, L, W){
  const box = el('aqStrip'), s = aqStrip(m.st, a, b), rh = aqRowH(), gap = aqGap();
  const span = Math.max(1, b - a), H = s.rows.length * (rh + gap) - gap;
  const X = t => L + Math.max(0, Math.min(W, (t - a) / span * W));
  let rows = '', sel = '', seps = '';
  s.rows.forEach((r, i) => {
    const y = i * (rh + gap), on = r.v === m.s1.src, name = (L >= 110 ? AQ_LONG : AQ_SHORT)[r.v];
    let cells = '';
    r.cells.forEach((c, k) => {
      const t = s.hours[k], x0 = X(t), x1 = X(t + HOUR);
      if(c && x1 > x0) cells += svgEl('rect', {
        'data-t':t, x:x0.toFixed(1), y, width:(x1 - x0 + 0.3).toFixed(1), height:rh, fill:EAQI_COLORS[c.c - 1]
      });
    });
    rows += svgEl('g', on ? { 'data-v':r.v, class:'on' } : { 'data-v':r.v },
      svgEl('rect', { class:'aq-hit', x:0, y:y - gap / 2, width:L + W, height:rh + gap }) +
      svgEl('rect', { class:'aq-track', x:L, y, width:W, height:rh }) +
      svgEl('text', { class:'aq-rl', x:L - 8, y:y + rh / 2 + 4 }, name) + cells);
    if(on) sel = svgEl('rect', { class:'aq-sel', x:L - 1.5, y:y - 1.5, width:W + 3, height:rh + 3, rx:3 });
  });
  for(let d = civDay(a) + 1; civMidnight(d) < b; d++){
    const x = X(civMidnight(d)).toFixed(1);
    seps += svgEl('line', { class:'aq-sep', x1:x, x2:x, y1:0, y2:H });
  }
  const key = EAQI_BANDS.slice(0, m.aqWorst).map(k => keyItem('<i style="background:' + k.c + '"></i>', k.l))
    .join('') + (m.limit ? keyItem('<i class="aq-lim"></i>', 'limite ' + AQ_LONG[m.s1.src]) : '');
  box.innerHTML = svgEl('svg', { width:L + W, height:H, role:'img',
                                 'aria-label':"Classe della qualità dell'aria ora per ora" },
    svgEl('rect', { class:'aq-plot', x:L, y:0, width:W, height:H }) + rows + seps + sel) +
    '<div class="aq-key" style="padding-left:' + L + 'px">' + key + '</div>' +
    '<div class="ctip aq-tip" hidden></div>';
  box._aq = { s, a, b, L, W, rh, gap, st:m.st };
  if(!box._wired) aqWire(box);
}
function aqStripPrepare(m){
  const box = el('aqStrip');
  box.hidden = !m.aqStrip;
  box._aq = null;
  if(!m.aqStrip){ box.innerHTML = ''; return; }
  const w = m.win || [0, HOUR], cw = chartWidth(), L = aqAxisSize(m, false, cw < 520);
  const cls = aqStrip(m.st, w[0], w[1]).rows.flatMap(r => r.cells.filter(Boolean).map(c => c.c));
  m.aqWorst = Math.max(4, ...cls);
  aqStripRender(m, w[0], w[1], L, Math.max(1, cw - L));
}
function aqStripDraw(u){
  const box = el('aqStrip'), m = u && u._m, sx = u && u.scales.x;
  if(!m || !m.aqStrip || u !== chart || !u.over.isConnected || !sx || sx.min == null) return;
  const h = box.offsetHeight, b = box.getBoundingClientRect(), o = u.over.getBoundingClientRect();
  aqStripRender(m, sx.min, sx.max, o.left - b.left, o.width);
  // la chiave andata a capo in un altro modo: il grafico riprende l'altezza che resta
  if(box.offsetHeight !== h) requestAnimationFrame(() => {
    if(chart === u) u.setSize({ width:chartWidth(), height:chartHeight() });
  });
}
// clic su una riga: quella sostanza; al passaggio l'ora (o il giorno), la sostanza, il valore e la classe
// (dell'indice le sostanze che lo fanno, se non e' Buona)
function aqWire(box){
  box._wired = true;
  const hide = () => {
    const t = box.querySelector('.aq-tip');
    if(t) t.hidden = true;
  };
  box.addEventListener('click', e => {
    const g = e.target.closest('g[data-v]');
    if(g && g.dataset.v !== currentVar) drawVar(g.dataset.v);
  });
  const tip = e => {
    const a = box._aq, t = box.querySelector('.aq-tip'), sv = box.querySelector('svg');
    if(!a || !t || !sv) return;
    const r = sv.getBoundingClientRect(), px = e.clientX - r.left, py = e.clientY - r.top;
    const row = a.s.rows[Math.floor((py + a.gap / 2) / (a.rh + a.gap))];
    const k = Math.floor((a.a + (px - a.L) / a.W * (a.b - a.a) - a.s.hours[0]) / HOUR);
    const c = row && px >= a.L && px <= a.L + a.W ? row.cells[k] : null;
    if(!c){ t.hidden = true; return; }
    const h = a.s.hours[k], name = a.L >= 110 ? AQ_LONG : AQ_SHORT;
    const when = row.daily ? aqDayLabel(solarDay(h)) : fmtDayTime(h) + '–' + hhmm(civT(h + HOUR - 1) + 1);
    t.textContent = when + ' · ' + (row.v !== 'EAQI'
      ? name[row.v] + ' ' + aqValTxt(row.v, c.y, a.st) + (row.daily ? ', media del giorno' : '')
      : 'Indice ' + EAQI_BANDS[c.c - 1].l + (c.c > 1 ? ' (' + c.by.map(v => name[v]).join(', ') + ')' : ''));
    t.hidden = false;
    const bx = box.getBoundingClientRect();
    t.style.left = Math.max(0, Math.min(e.clientX - bx.left + 12, bx.width - t.offsetWidth)) + 'px';
    t.style.top = (py + 14) + 'px';
  };
  box.addEventListener('pointermove', tip);
  box.addEventListener('pointerdown', tip);
  // col dito il suggerimento resta finche' non si tocca fuori dalla striscia
  box.addEventListener('pointerleave', e => { if(e.pointerType !== 'touch') hide(); });
  document.addEventListener('pointerdown', e => { if(!box.contains(e.target)) hide(); });
}
