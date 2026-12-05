// Le stazioni dell'aria: la sostanza scelta a barre colorate per classe europea (aqSeries, al posto della
// linea), coi colori e le soglie della mappa (EAQI_BANDS, AQ_STEPS). L'indice di un'ora e' la classe
// peggiore fra le sostanze di quell'ora; le polveri valgono per tutto il loro giorno col valore del giorno
// della scheda al passaggio (aqDayValue): nei dati l'indice salta di classe per un'ora a mezzanotte, quando
// arriva il dato del giorno.

const AQ_VARS = ['EAQI', 'PM10', 'PM25', 'NO2', 'O3', 'SO2'];
const AQ_DAILY = new Set(['PM10', 'PM25']);
const AQ_LIMIT = { PM10:50 };                         // limite della media del giorno
function aqClass(v, x){
  const s = AQ_STEPS[v];
  let k = 0;
  while(k < s.length && x > s[k]) k++;
  return k + 1;
}
const aqPolls = st => AQ_VARS.filter(v => v !== 'EAQI' && (st.variables || []).includes(v));
const isAqStation = st => !!st && /^AQ_/.test(st._region) && aqPolls(st).length > 0;
// le barre per classe stanno col grafico di una variabile: con «+», nei confronti e nello Storico il grafico
// di sempre
const aqBarsOn = (st, vars) =>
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
// i valori di una sostanza per giorno solare o per ora, letti una volta per tabella (periodi, indice e mappa
// li riusano)
const aqMemo = new WeakMap();
function aqValues(st, v, daily){
  const t = st._table, k = v + (daily ? '/g' : '/h');
  let memo = aqMemo.get(t);
  if(!memo) aqMemo.set(t, memo = new Map());
  if(!memo.has(k)) memo.set(k, daily ? aqDays(st, v) : aqHours(st, v));
  return memo.get(k);
}
// l'indice delle ore di [a, b) con dati: [ora, classe]
function aqIndex(st, a, b){
  const rows = aqPolls(st).map(v => ({ v, daily:AQ_DAILY.has(v), m:aqValues(st, v, AQ_DAILY.has(v)) }));
  const out = [];
  for(let h = Math.floor(a / HOUR) * HOUR; h < b; h += HOUR){
    const c = Math.max(0, ...rows.map(r => {
      const y = r.m.get(r.daily ? solarDay(h) : h);
      return y == null ? 0 : aqClass(r.v, y);
    }));
    if(c) out.push([h, c]);
  }
  return out;
}
// La serie del grafico, una barra per ora dall'inizio dell'ora (le polveri giornaliere una per giorno dalla
// mezzanotte solare), del colore della classe; per l'indice y = la classe. Le ore da quella in cui
// comincia il periodo a quella in corso. worst: la classe peggiore (almeno Scarsa), fin dove va la chiave.
function aqSeries(st, v, from, to){
  const x = [], y = [], h0 = Math.floor(from / HOUR) * HOUR;
  let slot = HOUR, slotTxt = 'range';
  if(v === 'EAQI') aqIndex(st, from, to).forEach(([h, c]) => { x.push(h); y.push(c); });
  else if(aqDailyData(st, v)){
    slot = DAY_S;
    slotTxt = 'day';
    [...aqValues(st, v, true)].sort((p, q) => p[0] - q[0]).forEach(([d, val]) => {
      const m = solarMidnight(d);
      if(m + DAY_S > from && m <= to){ x.push(m); y.push(val); }
    });
  } else [...aqValues(st, v, false)].sort((p, q) => p[0] - q[0]).forEach(([h, val]) => {
    if(h >= h0 && h < to){ x.push(h); y.push(val); }
  });
  const cls = y.map(val => v === 'EAQI' ? val : aqClass(v, val));
  return { kind:'aqbars', x, y, colors:cls.map(c => EAQI_COLORS[c - 1]), worst:Math.max(4, ...cls), slotTxt,
           win:x.length ? [x[0], x[x.length - 1] + slot] : null,
           rs:{ x, y, align:1, slot, hourly:false, step:slot, gaps:[] } };
}
// chiave: le classi e il tratteggio del limite; l'indice ha i nomi delle classi sull'asse
const aqKeyItems = (s, hi) => s.src === 'EAQI' || !s.x.length ? []
  : EAQI_BANDS.slice(0, s.worst).map(b => ({ label:b.l, color:b.c }))
    .concat(AQ_LIMIT[s.src] ? [{ label:'limite', color:plotLook(hi).ax, dash:true }] : []);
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
// l'indice: asse largo quanto i nomi delle classi
function aqAxisSize(m, hi, narrow){
  const w = EAQI_BANDS.slice(0, m.aqTop).map(b => aqTextW(b.l, hi ? 20 : 12));
  return Math.max(Math.ceil(Math.max(...w)) + (hi ? 24 : 16), hi ? 82 : narrow ? 38 : 54);
}
// PM10: la linea tratteggiata del limite, sopra le barre
function drawLimit(lim, scale, hi){
  return u => {
    const ctx = u.ctx, k = ctx.canvas.width / Math.max(1, u.width);
    const y = Math.round(u.valToPos(lim, scale, true));
    ctx.save();
    ctx.strokeStyle = plotLook(hi).ax;
    ctx.lineWidth = 1.5 * k;
    ctx.setLineDash([5 * k, 4 * k]);
    ctx.beginPath();
    ctx.moveTo(u.bbox.left, y);
    ctx.lineTo(u.bbox.left + u.bbox.width, y);
    ctx.stroke();
    ctx.restore();
  };
}

// PM10: i giorni dell'anno con la media oltre il limite (pm10_anno.json del Pi), una riga della scheda «i»
const pm10Years = new Map();
async function loadPm10Year(region){
  const hit = pm10Years.get(region);
  if(hit && Date.now() - hit.at < 10 * 60 * 1000) return hit.p;
  const p = fdata(region + '/pm10_anno.json').then(r => r.ok ? r.json() : null).catch(() => null);
  pm10Years.set(region, { at:Date.now(), p });
  return p;
}
const MESI = ['gennaio', 'febbraio', 'marzo', 'aprile', 'maggio', 'giugno', 'luglio', 'agosto', 'settembre',
              'ottobre', 'novembre', 'dicembre'];
const dalTxt = d => {                    // "dal 3 luglio", "dall'8 luglio", "dal 1° luglio"
  const n = d.getUTCDate();
  return (n === 8 || n === 11 ? 'dall\'' + n : 'dal ' + (n === 1 ? '1°' : n)) + ' ' + MESI[d.getUTCMonth()];
};
// «PM10 2026», «12 giorni oltre il limite, ammessi 35, dal 3 luglio»; null senza giorni della stazione
function pm10Row(st, y){
  const arr = y && y.s && y.s[st.scode], first = arr ? arr.findIndex(v => v != null) : -1;
  if(first < 0) return null;
  const n = arr.filter(v => v != null && v > y.soglia).length;
  const days = n ? n + (n === 1 ? ' giorno' : ' giorni') : 'Nessun giorno';
  const since = first > 0 ? ', ' + dalTxt(new Date(Date.UTC(y.anno, 0, 1 + first))) : '';
  return ['PM10 ' + y.anno, days + ' oltre il limite, ammessi ' + y.ammessi + since];
}
