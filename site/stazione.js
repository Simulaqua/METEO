// stazione.js: la scheda della stazione (apertura, riga delle variabili con "+" e "Altro", periodi e
// Confronta, Impilate, schede, link). Gli ascoltatori sono in buildStationControls(), chiamata dall'avvio
// (comune.js).

function resetPanel(){
  exitHist();
  el('stationName').textContent = 'Seleziona una stazione';
  el('stationName').title = '';
  el('stationMeta').textContent = '';
  el('stNow').hidden = true;
  el('stInfo').hidden = true;
  cardClose();
  closeMenus();
  el('vars').innerHTML = '';
  el('source').innerHTML = '';
  el('pact').hidden = el('ptools').hidden = el('pbar').hidden = true;
  document.body.classList.remove('rose-mode', 'clima-mode');
  el('windrose').innerHTML = '';
}
const TZNOTE = 'Dati non validati.';
// riga sotto il grafico: le fonti delle stazioni mostrate, con la licenza, e l'avviso
const sourceNote = stations => [creditLine(stations, true), TZNOTE].filter(Boolean).join('. ');

// variabile con cui si apre una stazione, se la mappa non ne ha scelta una
const OPEN_ORDER = ['TEMP', 'PREC', 'LIVIDRO'];
// tutte le variabili della stazione aperta, con le pseudo-variabili del vento
let stationVars = [];
// ultima variabile a grafico: ci si torna lasciando la rosa
let chartVar = null;
const selVars = () => [currentVar].concat(extraVars).filter(Boolean);
const maxVars = () => PHONE.matches ? 3 : 5;
let stLast = null;                                   // ora civile dell'ultimo dato, per la "i" della stazione

// Codice e ultimo dato nel titolo del nome; accanto, solo se i dati sono fermi: oltre STALE_HOURS ore o tre
// passi della serie (i dati giornalieri, come le polveri, non sono fermi dopo 3 ore). c = ora civile.
function setMeta(code, c, table){
  let when = '', stale = false;
  stLast = c;
  if(c != null){
    const limit = Math.max(STALE_HOURS * 3600, 3 * (table ? medianStep(table.x.filter(x => x != null)) : 0));
    const now = civT(Date.now() / 1000), d = new Date(c * 1000), n = new Date(now * 1000),
          hm = pad(d.getUTCHours()) + ':' + pad(d.getUTCMinutes()),
          today = d.toISOString().slice(0, 10) === n.toISOString().slice(0, 10);
    when = today ? hm : pad(d.getUTCDate()) + '/' + pad(d.getUTCMonth() + 1) +
           (d.getUTCFullYear() === n.getUTCFullYear() ? '' : '/' + d.getUTCFullYear()) + ' ' + hm;
    stale = now - c > limit;
    if(stale) when = (today ? 'alle ' : 'al ') + when;
  }
  el('stationName').title = code + (when && !stale ? ', ultimo dato ' + when : '');
  el('stationMeta').textContent = stale ? 'dati fermi ' + when : '';
}
// Pioggia del radar nel punto della stazione (punti/<REG>.json del Pi), per le barre accanto al
// pluviometro. Se arriva dopo il grafico, il grafico della pioggia si ridisegna.
async function loadRadarPoints(props, fresh){
  if(typeof Radar === 'undefined' || !Radar.points) return;
  const seq = props._radarSeq = (props._radarSeq || 0) + 1;
  const all = await Radar.points(props._region, fresh);
  if(props._radarSeq !== seq) return;              // nel frattempo e' partita una richiesta piu' nuova
  const v = all && all.s && all.s[props.scode];
  props._radar = v && v.some(x => x != null) ? { t:all.t, v } : null;
  const m = chart && chart._m;
  if(showRadar && currentStation === props && m && m.st === props && m.s1 && m.s1.src === 'PREC'
     && m.radarSrc !== props._radar && !isCompareMode() && !histMode) renderChart(currentVar);
}
// Le barre del radar distraggono: spente all'inizio, si accendono da "Altro" e la scelta resta.
let showRadar = false;
try { showRadar = localStorage.getItem('stRadar') === '1'; } catch(e){}
const hasRain = p => !!p && (p.variables || []).includes('PREC');
const radarFits = () => currentVar === 'PREC' && !isCompareMode() && !histMode && !stacked()
  && typeof Radar !== 'undefined' && !!Radar.points;
function setRadar(on){
  showRadar = on;
  try { localStorage.setItem('stRadar', on ? '1' : '0'); } catch(e){}
  if(on && hasRain(currentStation) && currentStation._radar === undefined) loadRadarPoints(currentStation);
  if(currentStation && currentVar === 'PREC' && !isCompareMode() && !histMode) renderChart(currentVar);
}
async function selectStation(props){
  snapPause();
  closeSheet();
  el('stNow').hidden = true;                    // il valore della stazione di prima non resta col nuovo nome
  // serie recente (< 5 min, cambio scheda) riusata; il radar si riprende con la serie, solo con la pioggia
  const fresh = props._table && props._tableAt && (Date.now() - props._tableAt) < 5*60*1000;
  const radarLoad = showRadar && hasRain(props) && (!fresh || props._radar === undefined)
    ? loadRadarPoints(props) : null;
  const prevSel = selVars();
  chartVar = null;
  el('stationName').title = '';
  currentStation = props;
  selectedKey = props._region + '|' + props.scode;
  const region = props._region;
  openStationTab(props);
  if(props._lat != null) map.panTo([props._lat, props._lon]);
  currentUnits = unitsByRegion[region] || {};
  el('panel').scrollTop = 0;            // su telefono: la stazione si vede dall'inizio
  el('stationName').textContent = prettyName(props.name || props.scode);
  el('stationMeta').textContent = '';
  el('source').innerHTML = sourceNote([props]);
  setStatus('Carico la serie…');

  if(!fresh) await ensureTable(props);
  const table = props._table;            // {header:[datetime,VAR,...], cols:{name:[...]}, x:[epoch]}
  if(!table){
    if(currentStation === props) setStatus('Serie non disponibile.');
    return;
  }
  // il radar di solito arriva con la serie; se tarda, il grafico esce subito e si ridisegna dopo
  if(radarLoad) await Promise.race([radarLoad, new Promise(r => setTimeout(r, 1500))]);
  if(currentStation !== props) return;           // nel frattempo si e' aperta un'altra stazione

  setMeta(props.scode, civSec(props.latest_time), table);
  el('pact').hidden = el('ptools').hidden = el('pbar').hidden = false;
  el('stInfo').hidden = false;
  cardClose();

  // le profondita' di suolo e neve stanno nella voce del loro gruppo
  const listed = (props.variables && props.variables.length) ? props.variables : table.header.slice(1);
  stationVars = [...new Set(listed.map(varGroup))];
  if(windObsCount(table) >= 10) stationVars.push(WARROW, WROSE);
  if(stationVars.includes('PREC') && stationVars.includes('ET0')) stationVars.push(WBIL);
  if(stationVars.includes('LIVNEVE')) stationVars.push(SNOWNEW);
  // la Climatologia viene dalla pioggia e dalla temperatura dello Storico
  if(stationVars.some(v => v === 'PREC' || v === 'TEMP')) stationVars.push(WCLIMA);
  extraVars = [];
  document.body.classList.remove('rose-mode', 'clima-mode');
  el('histbtn').style.display = 'none';   // "Storico": se la stazione ha variabili con lo Storico pubblicato
  histIndex().then(ix => {                // regione senza Storico: niente Climatologia
    if(currentStation !== props || (ix && ix.regions && ix.regions[props._region])) return;
    stationVars = stationVars.filter(v => v !== WCLIMA);
    if(currentVar !== WCLIMA) buildVarRow();
  });
  const histReady = histVarsReady(props).then(hv => {
    if(currentStation === props && hv.length) el('histbtn').style.display = '';
    return hv;
  });
  // Impilate resta acceso cambiando stazione, con le variabili di prima che questa ha
  const keep = [...new Set(prevSel.map(varGroup))].filter(v => !isView(v) && stationVars.includes(v));
  const hv = histMode ? await histReady : [];
  if(currentStation !== props) return;
  if(histMode && !hv.length) exitHist();
  if(histMode){
    if(!hv.includes(histVar)) histVar = varCols(currentVar).find(c => hv.includes(c)) || hv[0];
    currentVar = histVar;
    buildVarRow();
    renderHist();
  } else if(stackMode && keep.length >= 2){
    currentVar = keep[0];
    extraVars = keep.slice(1);
    chartVar = currentVar;
    buildVarRow();
    renderChart(currentVar);
  } else {
    // Vicine accese: restano solo se questa stazione ha una misura per cui valgono
    if(chartMode === 'near' && !stationVars.some(nearOk)) chartMode = 'week';
    const pool = rowVars(), main = pool.filter(v => isMainVar(v, pool)).sort(byVarOrder);
    // la variabile scelta sulla mappa; se no temperatura, poi pioggia, poi livello; se no la prima
    const mapVar = varGroup(filterVar);
    const pick = (mapVar && pool.includes(mapVar)) ? mapVar
               : (OPEN_ORDER.find(v => main.includes(v)) || main[0] || pool.slice().sort(byVarOrder)[0]);
    if(pick) drawVar(pick);
    else { currentVar = null; buildVarRow(); clearChart(); }
  }
  setStatus('');
  markSelected();
  updateHash();
}

// Una chip della riga: il nome (col trattino del suo colore se e' nel grafico); "+" la aggiunge, "×" la
// toglie.
function varItem(v, on, plus){
  const item = document.createElement('span');
  item.className = 'vn' + (on ? ' on' : '') + (plus ? ' plus' : '');
  item.dataset.var = v;
  item.style.setProperty('--c', varColor(v));
  item.style.setProperty('--t', varTint(v));
  const b = document.createElement('button');
  b.className = 'vb';
  b.dataset.var = v;
  b.textContent = varShort(v);
  b.title = varLabel(v);
  b.setAttribute('aria-pressed', String(on));
  if(on){
    const k = document.createElement('i');
    k.className = 'key';
    k.style.background = varColor(v);
    b.prepend(k);
  }
  item.appendChild(b);
  if(plus){
    const p = document.createElement('button'), x = extraVars.includes(v);
    p.className = 'vp';
    p.dataset.var = v;
    p.textContent = x ? '×' : '+';
    p.setAttribute('aria-label', (x ? 'Togli ' : 'Aggiungi ') + varShort(v));
    item.appendChild(p);
  }
  return item;
}
function rowButton(id, text, extra){
  const b = document.createElement('button');
  b.id = id;
  b.textContent = text;
  Object.entries(extra || {}).forEach(([k, val]) => b.setAttribute(k, val));
  return b;
}
const altButton = () => rowButton('altBtn', 'Altro',
  { 'aria-haspopup': 'menu', 'aria-expanded': 'false', 'aria-controls': 'altMenu' });
// La riga si ricostruisce a ogni scelta: il fuoco della tastiera torna sullo stesso comando.
function keepFocus(box, build){
  const f = document.activeElement;
  const was = !box.contains(f) ? null
            : f.id ? '#' + f.id : '.' + f.className + '[data-var="' + f.dataset.var + '"]';
  build();
  const back = was && (box.querySelector(was) || box.querySelector(was.replace(/^\.vp/, '.vb')));
  if(back) back.focus({ preventScroll:true });
}
// Riga delle variabili: le misure principali in ordine fisico, piu' quelle scelte da "Altro".
// Nei confronti si guarda una variabile alla volta: niente "+".
function buildVarRow(){
  keepFocus(el('vars'), fillVarRow);
}
// variabili della riga: nello Storico quelle che ce l'hanno; nelle Vicine solo quelle che valgono; nei
// confronti niente neve fresca (la calcola la pagina, non c'e' nelle serie)
const rowVars = () => histMode ? stationHistVars(currentStation)
                    : chartMode === 'near' ? stationVars.filter(nearOk)
                    : isCompareMode() ? stationVars.filter(v => v !== SNOWNEW) : stationVars;
function fillVarRow(){
  const box = el('vars'), all = rowVars(), cmp = isCompareMode();
  const sel = cmp ? [currentVar] : selVars();
  const main = all.filter(v => isMainVar(v, all)).sort(byVarOrder);
  const shown = main.concat(sel.filter(v => v && all.includes(v) && !main.includes(v)).sort(byVarOrder));
  const plus = !cmp && !histMode && !isView(currentVar);
  box.innerHTML = '';
  shown.forEach(v => box.appendChild(varItem(v, sel.includes(v), plus && v !== currentVar && !isView(v))));
  if(all.some(v => !isMainVar(v, all)) || radarFits()) box.appendChild(altButton());
  if(!cmp && !histMode && !isView(currentVar) && (sel.length >= 2 || stackMains().length >= 2))
    box.appendChild(rowButton('stackbtn', 'Impilate', {
      'aria-pressed': String(stackMode), title: 'Una fascia per variabile, con cursore e zoom insieme'
    }));
  showNow();
}
// In testa il valore attuale della variabile scelta, come sulla mappa (al cursore i valori li scrive il
// grafico); niente se e' in ritardo, lo dice gia' "dati fermi"
function showNow(){
  const p = currentStation, v = currentVar === WARROW ? 'VVENTO' : currentVar, box = el('stNow');
  const text = p && v && !isView(v) && !isLate(p, v, nowRome()) ? nowText(p, v) : null;
  box.hidden = !text;
  if(!text) return;
  const d = new Date(varTime(p, v)), hm = pad(d.getUTCHours()) + ':' + pad(d.getUTCMinutes());
  const today = d.toISOString().slice(0, 10) === new Date(nowRome()).toISOString().slice(0, 10);
  el('stNowVal').textContent = text;
  el('stNowWhen').textContent = MAP_REF[v] ? ''
    : today ? 'alle ' + hm : pad(d.getUTCDate()) + '/' + pad(d.getUTCMonth() + 1) + ' ' + hm;
}
// Codici e durate come nel grafico: il nome del codice (senza nome e' un dato mancante), i minuti
function nowText(p, v){
  const lt = p.latest || {};
  if(!hasVal(lt, v)) return varValueText(p, v);
  if(VAR_CODES[v]) return codeName(v, +lt[v]);
  return secDuration(v, unitOf(p._region, v)) ? numTxt(lt[v] / 60, v, 'min') + ' min' : varValueText(p, v);
}

function drawVar(v){
  if(histMode){
    if(stationHistVars(currentStation).includes(v)){
      currentVar = v;
      histVar = v;
      buildVarRow();
      renderHist();
      return;
    }
    exitHist();
  }
  currentVar = v;
  extraVars = [];
  if(!isView(v)) chartVar = v;
  document.body.classList.toggle('rose-mode', v === WROSE);
  document.body.classList.toggle('clima-mode', v === WCLIMA);
  syncModes();
  buildVarRow();
  if(v === WROSE) updateWindRose();
  else if(v === WCLIMA) renderClima();
  else renderChart(v);
  if(currentStation) updateHash();
}
// "+": aggiunge la variabile al grafico (asse a destra, del suo colore); "×" la toglie
function addVar(v){
  if(isView(v) || isCompareMode() || histMode || !currentStation) return;
  const i = extraVars.indexOf(v);
  if(i >= 0) extraVars.splice(i, 1);
  else if(v !== currentVar){
    if(selVars().length >= maxVars()){ toast('Al massimo ' + maxVars() + ' variabili'); return; }
    extraVars.push(v);
  }
  buildVarRow();
  renderChart(currentVar);
  updateHash();
}

// "Altro": misure secondarie, derivate, indici (e la rosa), in tre gruppi; nel Confronto schede quelle
// con dati in almeno due schede
function altOpen(){
  const m = el('altMenu');
  if(!el('altBtn')) return;
  const cmp = document.body.classList.contains('view-compare');
  const all = cmp ? compareVars : rowVars(), sel = cmp ? [compareVar] : selVars();
  const rest = all.filter(v => !isMainVar(v, all)).sort(byVarOrder);
  m.innerHTML = '';
  if(!cmp && radarFits()){
    const it = document.createElement('button');
    it.dataset.opt = 'radar';
    it.setAttribute('role', 'menuitemcheckbox');
    it.setAttribute('aria-checked', String(showRadar));
    it.tabIndex = -1;
    it.textContent = 'Radar';
    it.classList.toggle('on', showRadar);
    m.appendChild(it);
  }
  ['dirette', 'derivate', 'indici'].map(c => rest.filter(v => varCat(v) === c)).filter(g => g.length)
    .forEach(g => {
      if(m.childElementCount) m.appendChild(document.createElement('hr'));
      g.forEach(v => {
        const it = document.createElement('button');
        it.dataset.var = v;
        it.setAttribute('role', 'menuitemradio');
        it.setAttribute('aria-checked', String(sel.includes(v)));
        it.tabIndex = -1;
        it.textContent = varShort(v);
        it.classList.toggle('on', sel.includes(v));
        m.appendChild(it);
      });
    });
  menuOpen('altMenu');
}

// Una sola richiesta per stazione anche se piu' righe della scheda la chiedono insieme; una serie gia' in
// memoria si ricontrolla sul server, come i file orari accanto
async function ensureTable(p){
  if(p._table && p._tableAt && Date.now() - p._tableAt < 5 * 60 * 1000) return;
  if(!p._tableP) p._tableP = (async () => {
    try {
      const path = `${p._region}/${p.series}`, r = await (p._table ? freshData(path) : fdata(path));
      if(!r.ok) throw new Error('serie ' + r.status);
      const csv = await r.text();
      p._table = parseCSV(csv);
      p._csv = csv;
      p._tableAt = Date.now();
    } catch(e){}
    p._tableP = null;
  })();
  return p._tableP;
}
// La serie di p di nuovo dal server (che risponde vuoto se non e' cambiata): true se e' cambiata
async function freshTable(p){
  const r = await freshData(`${p._region}/${p.series}`);
  if(!r.ok) throw new Error('serie ' + r.status);
  const csv = await r.text();
  p._tableAt = Date.now();
  if(p._table && csv === p._csv) return false;
  p._table = parseCSV(csv);
  p._csv = csv;
  p._table30Old = true;                            // il bilancio e i 30 giorni si riprendono freschi
  return true;
}
const ensureTabTables = () => Promise.all(openTabs.map(t => ensureTable(t.props)));
const hasData = (p, v) => !!p._table && (p._table.cols[v] || []).some(x => x != null);

// VICINE: la stazione e le piu' vicine con la stessa misura. Le grandezze di un corpo d'acqua non valgono (la
// vicina misura un'altra acqua); temperatura e pressione dipendono dalla quota.
const NEAR_KM = 25, NEAR_N = 3, NEAR_DZ = { TEMP:300, TDEW:300, TAPP:300, PRESS:50 };
const WATER_VARS = new Set(['LIVIDRO', 'PORTATA', 'FREATICA', 'TEMPACQUA', 'SOLIDI', 'LIVLAGO', 'AFFLUSSO',
  'DEFLUSSO', 'VOLINVASO', 'MAREA', 'ONDE', 'SALINITA', 'OSSIGENO', 'OSSIGENO_SAT', 'PH', 'CLOROFILLA',
  'CONDUCIBILITA', 'PORTATASUP', 'PORTATAINF', 'VELACQUA', 'VELACQUASUP', 'VELACQUAINF', 'TORBIDITA',
  'POTREDOX', 'ONDEMAX', 'ONDEPERIODO', 'ONDEPERIODOM', 'ONDEDIR', 'CORRENTE', 'CORRENTEDIR', 'PCO2']);
const nearOk = v => !!v && !isView(v) && v !== WARROW && v !== SNOWNEW && !WATER_VARS.has(v);
function distKm(a, b){
  const r = Math.PI / 180, dLat = (b._lat - a._lat) * r, dLon = (b._lon - a._lon) * r;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a._lat * r) * Math.cos(b._lat * r) * Math.sin(dLon / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(h));
}
// Fino a NEAR_N stazioni entro NEAR_KM con dati di v nella serie a 7 giorni, dalla piu' vicina. Dove la rete
// non da' la quota vale la sola distanza.
async function nearStations(props, v){
  const dz = NEAR_DZ[v];
  const sameHeight = p => dz == null || p.quota == null || props.quota == null
                          || Math.abs(p.quota - props.quota) <= dz;
  const near = allFeatures.map(f => f.properties)
    .filter(p => p !== props && p._lat != null && (p.variables || []).includes(v) && sameHeight(p))
    .map(p => ({ props:p, km:distKm(props, p) }))
    .filter(o => o.km <= NEAR_KM)
    .sort((a, b) => a.km - b.km);
  const out = [], step = NEAR_N + 2;
  for(let i = 0; i < near.length && out.length < NEAR_N; i += step){
    const part = near.slice(i, i + step);
    await Promise.all(part.map(o => ensureTable(o.props)));
    out.push(...part.filter(o => hasData(o.props, v)));
  }
  return out.slice(0, NEAR_N);
}
const fmtKm = km => (km < 10 ? Math.round(km * 10) / 10 : Math.round(km)) + ' km';

// Ultimo dato MISURATO: salta le righe con sole derivate/indici (GDD/ET0 alle 12:00 solari, la mattina sono
// "nel futuro").
function lastMeasured(t){
  for(let i = t.x.length - 1; i >= 0; i--){
    for(const v of t.header.slice(1)) if(varCat(v) === 'dirette' && t.cols[v][i] != null) return t.x[i];
  }
  return null;
}
// La stazione aperta ridisegnata con la sua serie (pulsante «Aggiorna» e aggiornamento automatico)
async function redrawStation(){
  const st = currentStation, t = st._table;
  if(currentVar === WROSE) updateWindRose();
  else if(currentVar !== WCLIMA){                  // la Climatologia non usa la serie dei 7 giorni
    const has = currentVar && varCols(currentVar).some(c => t.cols[c]);
    if(currentVar && ([WARROW, WBIL, SNOWNEW].includes(currentVar) || has)) await renderChart(currentVar);
    else drawVar(t.header[1]);
  }
  const lastX = lastMeasured(t);
  setMeta(st.scode, lastX ? civT(lastX) : null, t);
}

async function refreshStation(){
  if(!currentStation) return;
  const st = currentStation, btn = el('refresh'), icon = btn.innerHTML;
  btn.textContent = '⏳';
  btn.disabled = true;
  try {
    await freshTable(st);
    st._table30 = null;
    if(chartMode === 'compare30') await ensureTable30();
    if(showRadar) await loadRadarPoints(st, true);
    else st._radar = undefined;                    // spento: quando si riaccende si riprende fresco
    if(currentStation === st) await redrawStation();
  } catch(e){ setStatus('Aggiornamento non riuscito.'); }
  btn.innerHTML = icon;
  btn.disabled = false;
}

// AGGIORNAMENTO AUTOMATICO della scheda (lo chiama stato.js): le serie mostrate si ricontrollano e il grafico
// si ridisegna solo se una e' cambiata, con lo stesso zoom e la scheda allo stesso punto. Non mentre lo si
// usa (mouse sopra, un tocco da poco, un menu o la «i» aperti): si riprova fra 15 secondi. Se intanto si
// cambia vista, il ridisegno aspetta il giro dopo. Storico e Climatologia: i dati del giorno.
let _liveRetry = null, _liveDirty = false, _touchAt = 0;
// sul telefono il «passaggio» resta dopo un tocco: conta solo dove c'e' un mouse
function chartInUse(){
  const hover = matchMedia('(hover: hover)').matches;
  return (hover && el('chartwrap').matches(':hover'))
    || Date.now() - _touchAt < 15000
    || Object.keys(MENUS).concat('stCard').some(id => !el(id).hidden);
}
const liveView = () => [currentStation, chartMode, currentVar, histMode, compareVar,
  document.body.classList.contains('view-station'), document.body.classList.contains('view-compare')];
const sameView = v => liveView().every((x, i) => x === v[i]);
function shownStations(cmp){
  if(cmp) return openTabs.map(t => t.props);
  const near = chartMode === 'near' && ((stackObj && stackObj.near) || (chart && chart._near));
  return near ? near.map(o => o.props) : [currentStation];
}
// barre del radar accese: i punti di nuovo, true se sono cambiati; senza risposta restano quelli di prima
async function freshRadar(p){
  const all = await Radar.points(p._region, true);
  if(!all || !all.s) return false;
  const v = all.s[p.scode], r = v && v.some(x => x != null) ? { t:all.t, v } : null;
  if(JSON.stringify(r) === JSON.stringify(p._radar || null)) return false;
  p._radar = r;
  return true;
}
async function liveStation(){
  clearTimeout(_liveRetry);
  const v0 = liveView(), st = currentStation, cmp = document.body.classList.contains('view-compare');
  const shown = document.body.classList.contains('view-station');
  if(document.hidden || !shown || histMode || (!cmp && (!st || currentVar === WCLIMA))) return;
  const later = () => { _liveRetry = setTimeout(liveStation, 15000); };
  if(chartInUse()) return later();
  if((await Promise.all(shownStations(cmp).map(p => freshTable(p).catch(() => false)))).some(Boolean))
    _liveDirty = true;
  if(!cmp && showRadar && radarFits() && await freshRadar(st).catch(() => false)) _liveDirty = true;
  if(!_liveDirty || !sameView(v0)) return;
  if(chartInUse()) return later();
  // la scheda non si accorcia mentre il grafico si rifa': sul telefono resterebbe in cima
  const z = zoomState(), pn = el('panel'), top = pn.scrollTop, box = el('chart');
  box.style.minHeight = box.offsetHeight + 'px';
  try {
    if(cmp){ if(compareVar) renderCompareTabs(compareVar); }
    else {
      if(chartMode === 'compare30') await ensureTable30();
      if(sameView(v0)) await redrawStation();
    }
    if(!sameView(v0)) return;
    restoreZoom(z);
    _liveDirty = false;
  } finally { box.style.minHeight = ''; }
  pn.scrollTop = top;
}

// "Impilate": una fascia per variabile scelta. Resta una preferenza: con una variabile sola il grafico e'
// unico.
let stackMode = false, stackObj = null, stackPrev = null;
const stacked = () => stackMode && selVars().length >= 2 && !isCompareMode() && !isView(currentVar);
// le misure principali da impilare, con la scelta per prima
const stackMains = () => [currentVar]
  .concat(stationVars.filter(v => isMainVar(v, stationVars)).sort(byVarOrder))
  .filter((v, i, a) => v && !isView(v) && a.indexOf(v) === i).slice(0, maxVars());
function exitStack(){
  if(!stackMode) return;
  stackMode = false;
  document.body.classList.remove('stacked');
  if(stackObj){ stackObj.destroy(); stackObj = null; }
}
function setStackMode(on, vars){
  if(on){
    if(!currentStation) return;
    let ok = (vars || []).filter(v => !isView(v) && stationVars.includes(v));
    if(ok.length < 2 && selVars().length < 2){            // una variabile sola: le principali in fila
      stackPrev = { cur:currentVar, extra:extraVars.slice() };
      ok = stackMains();
    }
    if(ok.length >= 2){
      currentVar = chartVar = ok[0];
      extraVars = ok.slice(1, maxVars());
    }
    if(isCompareMode()){                          // il confronto non ha senso a fasce: torna ai 7 giorni
      chartMode = 'week';
      syncModes();
    }
    document.body.classList.remove('rose-mode', 'clima-mode');
    stackMode = true;
  } else {
    exitStack();
    // si torna alla curva di prima solo sulla stazione che ce l'ha
    if(stackPrev && stationVars.includes(stackPrev.cur)){
      currentVar = chartVar = stackPrev.cur;
      extraVars = stackPrev.extra.filter(v => stationVars.includes(v));
    }
    stackPrev = null;
  }
  buildVarRow();
  if(currentStation && currentVar) renderChart(currentVar);
  updateHash();
}
function renderStackView(){
  const t = currentStation && currentStation._table;
  if(!t) return;
  const vars = selVars().filter(v => (v === WARROW ? ['VVENTO'] : varCols(v)).some(c => t.cols[c]));
  // lo stesso periodo della curva singola da cui si arriva (e a cui si torna): stesse ore sull'asse
  const single = stackPrev ? [stackPrev.cur].concat(stackPrev.extra) : vars;
  const win = mainModel(currentStation, single, chartMode).win;
  stackObj = createStack(el('chart'), { station: currentStation, table: t, vars, mode: chartMode, win });
}

let openTabs = [];
const MAX_TABS = 8;
const tabKeyOf = p => p._region + '|' + p.scode;
function openStationTab(props){
  const key = tabKeyOf(props);
  const t = openTabs.find(x => x.key === key);
  if(t) t.props = props;
  else {
    openTabs.push({key, props});
    if(openTabs.length > MAX_TABS) openTabs.shift();
  }
  document.body.classList.add('view-station');
  document.body.classList.remove('view-compare');
  renderTabbar(key);
}
function renderTabbar(activeKey){
  const bar = el('tabbar');
  [...bar.querySelectorAll('.tab.station')].forEach(b => b.remove());
  openTabs.forEach(t => {
    const b = document.createElement('button');
    b.className = 'tab station' + (activeKey === t.key ? ' active' : '');
    b.innerHTML = '<span class="tnm"></span><span class="x" title="Chiudi">×</span>';
    b.querySelector('.tnm').textContent = prettyName(t.props.name || t.props.scode);
    b.onclick = (e) => {
      if(e.target.classList.contains('x')) closeTab(t.key);
      else selectStation(t.props);
    };
    bar.appendChild(b);
  });
  if(compareOpen){
    const b = document.createElement('button');
    b.className = 'tab station' + (activeKey === CMP_KEY ? ' active' : '');
    b.innerHTML = '<span class="tnm">Confronto</span><span class="x" title="Chiudi">×</span>';
    b.onclick = (e) => {
      if(e.target.classList.contains('x')) closeCompare();
      else { renderTabbar(CMP_KEY); renderCompareView(); }
    };
    bar.appendChild(b);
  }
  el('tabMap').classList.toggle('active', !activeKey);
}
let compareOpen = false, compareVar = null;
const CMP_KEY = '__cmp__';
function openCompareTab(){
  compareOpen = true;
  renderTabbar(CMP_KEY);
  renderCompareView();
}
function closeCompare(){
  compareOpen = false;
  if(document.body.classList.contains('view-compare')) showMapView();
  else renderTabbar(
    document.body.classList.contains('view-station') && currentStation ? tabKeyOf(currentStation) : null
  );
}
// riga della scheda Confronto: una variabile alla volta; come nella scheda le misure principali e quella
// scelta, il resto in "Altro"
let compareVars = [];
function buildCompareRow(){
  const box = el('vars'), all = compareVars, main = all.filter(v => isMainVar(v, all));
  const shown = main.concat(compareVar && !main.includes(compareVar) ? [compareVar] : []);
  keepFocus(box, () => {
    box.innerHTML = '';
    shown.forEach(v => box.appendChild(varItem(v, v === compareVar, false)));
    if(all.some(v => !isMainVar(v, all))) box.appendChild(altButton());
  });
}
// una scheda entra nel confronto di v se la sua tabella ha almeno un valore di v
const tabHas = (t, v) => hasData(t.props, v);
// vista della scheda Confronto: le variabili con dati in almeno due schede aperte, una curva per stazione
async function renderCompareView(){
  exitHist();
  exitStack();
  menuClose('altMenu');
  document.body.classList.add('view-station', 'view-compare');
  document.body.classList.remove('rose-mode', 'clima-mode');
  el('panel').scrollTop = 0;
  el('stationName').textContent = 'Confronto schede';
  el('stationName').title = '';
  el('stInfo').hidden = true;
  cardClose();
  el('stationMeta').textContent = openTabs.length ? '' : 'nessuna scheda aperta';
  el('source').innerHTML = sourceNote(openTabs.map(t => t.props));
  el('pact').hidden = el('ptools').hidden = el('pbar').hidden = false;
  el('windrose').innerHTML = '';
  history.replaceState(null, '', '#confronto');
  await ensureTabTables();
  if(!document.body.classList.contains('view-compare')) return;      // nel frattempo si e' aperta una scheda
  const vars = new Set(openTabs.flatMap(t => t.props.variables || []));
  compareVars = [...vars].filter(v => openTabs.filter(t => tabHas(t, v)).length >= 2).sort(byVarOrder);
  if(!compareVars.includes(compareVar))
    compareVar = varCols(currentVar).find(v => compareVars.includes(v)) || compareVars[0] || null;
  buildCompareRow();
  if(isCompareMode()) chartMode = 'week';
  syncModes();
  if(compareVar) renderCompareTabs(compareVar);
  else {
    clearChart();
    el('chartlegend').innerHTML = '';
    const why = openTabs.length < 2 ? 'Servono almeno due schede.' : 'Nessuna variabile in comune.';
    setStatus(openTabs.length ? why : '');
  }
}
function pickCompareVar(v){
  compareVar = v;
  buildCompareRow();
  renderCompareTabs(v);
}
function showMapView(){
  document.body.classList.remove('view-station', 'view-compare');
  renderTabbar(null);
  history.replaceState(null, '', location.pathname + location.search);
}
function closeTab(key){
  openTabs = openTabs.filter(t => t.key !== key);
  if(document.body.classList.contains('view-compare')){
    renderTabbar(CMP_KEY);
    renderCompareView();
    return;
  }
  if(currentStation && tabKeyOf(currentStation) === key) showMapView();
  else renderTabbar(
    currentStation && document.body.classList.contains('view-station') ? tabKeyOf(currentStation) : null
  );
}

// la serie resta della stazione che l'ha chiesta; false anche se nel frattempo se ne e' aperta un'altra
async function ensureTable30(){
  const st = currentStation;
  if(!st) return false;
  if(st._table30 && !st._table30Old) return true;
  // dopo dati nuovi (_table30Old) si ricontrolla sul server; se la nuova non arriva resta quella di prima
  const path = `${st._region}/series30/${st.scode}.csv`, old = st._table30;
  if(!old) setStatus('Carico gli ultimi 30 giorni…');
  try {
    const r = await (old ? freshData(path) : fdata(path, {cache:'no-store'}));
    if(!r.ok) throw new Error('serie30 ' + r.status);
    st._csv30 = await r.text();
    st._table30 = parseCSV(st._csv30);
    st._table30Old = false;
    if(currentStation !== st) return false;
    if(!old) setStatus('');
    return true;
  } catch(e){
    if(currentStation !== st) return false;
    if(old) return true;
    setStatus('Serie a 30 giorni non ancora disponibile.');
    return false;
  }
}

// Periodi (Oggi, 24 h, 3 g, 7 g) e, nel menu "Confronta", Confronto 7 giorni / 30 giorni / schede / Vicine.
// Un periodo chiude lo Storico e la Climatologia; la rosa segue il periodo.
let lastPeriod = 'week';                            // spento un confronto si torna qui
async function pickMode(mode){
  if(mode === 'tabs'){ openCompareTab(); return; }
  if(['mn', 'day', 'day3', 'week'].includes(mode)) lastPeriod = mode;
  if(histMode) exitHist();
  chartMode = mode;
  // la rosa non ha giorni da confrontare, la Climatologia nessun periodo: torna al grafico
  if(currentVar === WCLIMA || currentVar === WBIL || (isCompareMode() && currentVar === WROSE)){
    const first = stationVars.slice().sort(byVarOrder).find(v => isMainVar(v, stationVars));
    currentVar = stationVars.includes(chartVar) ? chartVar : (first || currentVar);
    extraVars = extraVars.filter(v => v !== currentVar);
    document.body.classList.remove('rose-mode', 'clima-mode');
  }
  if(mode === 'near' && !nearOk(currentVar)){
    const ok = rowVars();
    currentVar = ok.filter(v => isMainVar(v, ok)).sort(byVarOrder)[0] || ok[0] || currentVar;
  }
  if(isCompareMode() && currentVar === SNOWNEW) currentVar = 'LIVNEVE';
  syncModes();
  if(document.body.classList.contains('view-compare')){ renderCompareTabs(compareVar); return; }
  buildVarRow();
  if(!currentStation || !currentVar) return;
  if(chartMode === 'compare30' && !(await ensureTable30())) return;
  if(currentVar === WROSE) updateWindRose();
  else renderChart(currentVar);
  updateHash();
}
// periodo acceso (sottolineato); un confronto acceso accende "Confronta", che ne prende il nome
const CMP_LABEL = { compare:'Confronto 7 g', compare30:'Confronto 30 g', near:'Vicine' };
function syncModes(){
  const free = histMode || currentVar === WCLIMA || currentVar === WBIL;     // viste senza periodo
  document.querySelectorAll('#modes .mode[data-mode]').forEach(b => {
    const on = !free && b.dataset.mode === chartMode;
    b.classList.toggle('active', on);
    b.setAttribute('aria-pressed', String(on));
  });
  el('cmpMenu').querySelectorAll('[role="menuitemradio"]').forEach(b => {
    b.classList.toggle('on', b.dataset.mode === chartMode);
    b.setAttribute('aria-checked', String(b.dataset.mode === chartMode));
  });
  const cmp = !free && CMP_LABEL[chartMode];
  el('cmpBtn').classList.toggle('active', !!cmp);
  el('cmpBtn').firstElementChild.textContent = cmp || 'Confronta';
  el('cmpOff').hidden = !cmp;
  el('histbtn').classList.toggle('active', histMode);
  el('histbtn').setAttribute('aria-pressed', String(histMode));
  el('histOff').hidden = !histMode;
}

function cmpOpen(){
  el('cmpMenu').querySelector('[data-mode="near"]').hidden = !stationVars.some(nearOk);
  menuOpen('cmpMenu');
}
// La "i" della stazione: dove sta (se la fonte lo dice), rete, coordinate, codice, misure, ultimo dato e, con
// il file dell'anno pm, i giorni del PM10 oltre il limite
function stationCard(pm){
  const p = currentStation, rows = [];
  const prov = p.prov ? ' (' + p.prov + ')' : '';
  const town = p.comune ? prettyName(p.comune) + prov : p.prov ? 'provincia di ' + p.prov : '';
  const where = [town, p.quota != null ? p.quota + ' m' : ''].filter(Boolean).join(', ');
  if(where) rows.push(['Dove', where]);
  rows.push(['Rete', (SOURCES[p._region] || {}).name || p._region]);
  if(p._lat != null) rows.push(['Coordinate', p._lat.toFixed(3) + ' N, ' + p._lon.toFixed(3) + ' E']);
  rows.push(['Codice', p.scode]);
  const main = stationVars.filter(v => isMainVar(v, stationVars)).sort(byVarOrder)
                          .map(v => varShort(v).toLowerCase());
  if(main.length) rows.push(['Misure', main.join(', ')]);
  if(stLast != null){
    const d = new Date(stLast * 1000);
    rows.push(['Ultimo dato', pad(d.getUTCDate()) + '/' + pad(d.getUTCMonth() + 1) + ' alle ' +
               pad(d.getUTCHours()) + ':' + pad(d.getUTCMinutes())]);
  }
  const pr = pm && pm10Row(p, pm);
  if(pr) rows.push(pr);
  return '<h4>' + escHtml(prettyName(p.name || p.scode)) + '</h4><dl>' +
         rows.map(([k, v]) => '<dt>' + escHtml(k) + '</dt><dd>' + escHtml(v) + '</dd>').join('') + '</dl>';
}
function cardOpen(){
  const st = currentStation;
  if(!st) return;
  el('stCard').innerHTML = stationCard();
  el('stCard').hidden = false;
  el('stInfo').setAttribute('aria-expanded', 'true');
  // il file del PM10 arriva dopo: la sua riga in fondo, se la scheda e' ancora aperta su questa stazione
  if(/^AQ_/.test(st._region) && aqPolls(st).includes('PM10')) loadPm10Year(st._region).then(pm => {
    if(pm && st === currentStation && !el('stCard').hidden) el('stCard').innerHTML = stationCard(pm);
  });
}
function cardClose(){
  el('stCard').hidden = true;
  el('stInfo').setAttribute('aria-expanded', 'false');
}

// Esporta: i dati della vista mostrata (la serie, lo Storico, la Climatologia o le schede confrontate),
// l'immagine o il link
function exportData(){
  if(document.body.classList.contains('view-compare'))
    exportCompareCSV('confronto_schede_' + compareVar + '.csv');
  else if(histMode) exportHistCSV();
  else if(currentVar === WCLIMA) exportClimaCSV();
  else if(currentVar === WBIL) exportBilancioCSV();
  else if(chartMode === 'near' && ((chart && chart._near) || (stackObj && stackObj.near)))
    exportCompareCSV(pngBase() + '_vicine_' + currentVar + '.csv');
  else if(currentStation){
    // il testo gia' scaricato: online i dati stanno su un altro dominio e un link aprirebbe la pagina
    const p = currentStation, d30 = chartMode === 'compare30' && p._csv30, txt = d30 || p._csv;
    if(!txt) return;
    const name = prettyName(p.name || p.scode).replace(/[^\w-]+/g, '_') + '_' + p._region;
    saveBlob(new Blob([txt], { type:'text/csv;charset=utf-8' }), name + (d30 ? '_30g' : '') + '.csv');
  }
}
async function copyLink(){
  try {
    await navigator.clipboard.writeText(location.href);
    toast('Link copiato');
  } catch(e){ toast('Link non copiato'); }
}

// Menu sotto il comando (Esporta, Confronta, Altro): frecce, Inizio e Fine fra le voci; Esc e Tab chiudono
// tornando al comando; il clic fuori chiude. "Altro" sta nella riga delle variabili e puo' mancare.
const MENUS = { expMenu:'expBtn', cmpMenu:'cmpBtn', altMenu:'altBtn' };
function menuOpen(id){
  const m = el(id), b = el(MENUS[id]);
  m.hidden = false;
  b.setAttribute('aria-expanded', 'true');
  placeMenu(m, b);
  (m.querySelector('.on') || m.querySelector('button')).focus({ preventScroll:true });
}
function menuClose(id, refocus){
  const m = el(id), b = el(MENUS[id]);
  if(m.hidden) return;
  m.hidden = true;
  if(!b) return;
  b.setAttribute('aria-expanded', 'false');
  if(refocus) b.focus({ preventScroll:true });
}
const closeMenus = () => Object.keys(MENUS).forEach(id => menuClose(id));
function menuNav(id){
  const menu = el(id);
  menu.addEventListener('keydown', e => {
    const bs = [...menu.querySelectorAll('button:not([hidden])')], i = bs.indexOf(document.activeElement);
    if(e.key === 'Tab'){ menuClose(id, true); if(e.shiftKey) e.preventDefault(); return; }
    const j = {
      ArrowDown:Math.min(i + 1, bs.length - 1), ArrowUp:Math.max(i - 1, 0), Home:0, End:bs.length - 1
    }[e.key];
    if(j == null) return;
    e.preventDefault();
    bs[j].focus({ preventScroll:true });
    bs[j].scrollIntoView({ block:'nearest' });
  });
}

// ---- link condivisibili: #REGIONE/CODICE/VARIABILE[/V:aggiunte | /S:impilate | /H:VAR:VISTA] ----
// Aggiornato a ogni scelta; all'apertura, se c'e', riporta alla stessa vista. Separatore '/': '|' non e'
// ammesso negli URL e i client di posta e chat spezzavano il link. I link con '|' o '%7C' si aprono ancora.
function updateHash(){
  if(!currentStation) return;
  const parts = [currentStation._region, currentStation.scode, currentVar || ''];
  if(histMode) parts.push('H:' + histVar + ':' + histView);
  else if(stacked()) parts.push('S:' + selVars().join(','));
  else if(extraVars.length && !isCompareMode()) parts.push('V:' + extraVars.join(','));
  const enc = p => encodeURIComponent(p).replace(/%3A/gi, ':').replace(/%2C/gi, ',');   // ':' e ',' leggibili
  history.replaceState(null, '', '#' + parts.map(enc).join('/'));
}
async function applyHash(){
  const parts = location.hash.slice(1).replace(/%7C/gi, '|').split(/[\/|]/).map(decodeURIComponent);
  if(parts.length < 2 || !parts[0]) return;
  const [reg, sc] = parts, v = varGroup(parts[2]);       // i link a una profondita' aprono il suo gruppo
  // i link agli idrometri del Piemonte con regione PC_PIE aprono la stessa stazione in PIE
  const find = () => allFeatures.find(x => x.properties._region === reg && x.properties.scode === sc)
         || (reg === 'PC_PIE'
             ? allFeatures.find(x => x.properties._region === 'PIE' && x.properties.scode === sc)
             : null);
  let f = find();
  if(!f && AMATEUR.has(reg) && !amateurOn && el('region').value === 'ALL'){
    await setAmateurs(true, false);              // stazione amatoriale: accese solo per questa volta
    f = find();
  }
  if(!f) return;
  await selectStation(f.properties);
  if(v && stationVars.includes(v)) drawVar(v);
  const sp = parts[3];
  const list = sp ? [...new Set(sp.slice(2).split(',').filter(Boolean).map(varGroup))] : [];
  if(sp && sp.startsWith('S:')) setStackMode(true, list);
  else if(sp && sp.startsWith('V:')){                            // "V:UMID,PRESS" -> variabili aggiunte
    list.filter(x => !isView(x) && stationVars.includes(x) && x !== currentVar)
      .slice(0, maxVars() - 1).forEach(x => extraVars.push(x));
    buildVarRow();
    renderChart(currentVar);
    updateHash();
  } else if(sp && sp.startsWith('H:')){                            // "H:PREC:anni" -> Storico
    const [, hv, hw] = sp.split(':');
    await setHistMode(true, hv, ['mesi', 'anni', 'giorni', 'tabella'].includes(hw) ? hw : undefined);
  }
  syncPills();
}

let _rsT = null;
function buildStationControls(){
  window.addEventListener('resize', () => {
    clearTimeout(_rsT);           // ridisegna il grafico alla nuova taglia (evita canvas troppo alti)
    _rsT = setTimeout(() => {
      if(!currentStation || !currentVar || histMode || !document.body.classList.contains('view-station') ||
         document.body.classList.contains('view-compare')) return;
      if(currentVar === WROSE) updateWindRose();
      else if(currentVar === WCLIMA) renderClima();
      else {
        const z = zoomState();
        renderChart(currentVar);
        restoreZoom(z);
      }
    }, 250);
  });
  el('refresh').addEventListener('click', refreshStation);
  ['touchstart', 'touchmove'].forEach(ev =>
    el('chartwrap').addEventListener(ev, () => { _touchAt = Date.now(); }, { passive:true }));
  el('stInfo').addEventListener('click', () => el('stCard').hidden ? cardOpen() : cardClose());
  el('expBtn').addEventListener('click', () => {
    if(el('expMenu').hidden) menuOpen('expMenu'); else menuClose('expMenu');
  });
  el('expMenu').addEventListener('click', e => {
    const b = e.target.closest('[data-act]');
    if(!b) return;
    menuClose('expMenu', true);
    ({ csv:exportData, png:exportPNG, link:copyLink })[b.dataset.act]();
  });
  el('tabMap').addEventListener('click', showMapView);
  document.querySelectorAll('#modes .mode[data-mode]')
    .forEach(b => b.addEventListener('click', () => pickMode(b.dataset.mode)));
  el('vars').addEventListener('click', e => {
    const b = e.target.closest('button');
    if(!b) return;
    if(b.id === 'altBtn'){ el('altMenu').hidden ? altOpen() : menuClose('altMenu'); return; }
    if(b.id === 'stackbtn'){ setStackMode(!stackMode); return; }
    const v = b.dataset.var;
    if(!v) return;
    if(document.body.classList.contains('view-compare')) pickCompareVar(v);
    else if(b.classList.contains('vp')) addVar(v);
    else {
      exitStack();
      stackPrev = null;
      drawVar(v);
    }
  });
  el('altMenu').addEventListener('click', e => {
    if(e.target.closest('[data-opt="radar"]')){ menuClose('altMenu', true); setRadar(!showRadar); return; }
    const b = e.target.closest('[data-var]');
    if(!b) return;
    menuClose('altMenu');
    if(document.body.classList.contains('view-compare')) pickCompareVar(b.dataset.var);
    else {
      exitStack();
      stackPrev = null;
      drawVar(b.dataset.var);
    }
    if(el('altBtn')) el('altBtn').focus({ preventScroll:true });
  });
  el('cmpBtn').addEventListener('click', () => el('cmpMenu').hidden ? cmpOpen() : menuClose('cmpMenu'));
  el('cmpMenu').addEventListener('click', e => {
    const b = e.target.closest('[data-mode]');
    if(b){ menuClose('cmpMenu', true); pickMode(b.dataset.mode === chartMode ? lastPeriod : b.dataset.mode); }
  });
  el('cmpOff').addEventListener('click', () => pickMode(lastPeriod));
  Object.keys(MENUS).forEach(id => menuNav(id));
  document.addEventListener('click', e => {
    for(const [m, b] of Object.entries(MENUS)) if(!e.target.closest('#' + m + ', #' + b)) menuClose(m);
    if(!e.target.closest('#stCard, #stInfo')) cardClose();
  });
  document.addEventListener('keydown', e => {
    if(e.key !== 'Escape') return;
    Object.keys(MENUS).forEach(id => menuClose(id, el(id).contains(document.activeElement)));
    if(!el('stCard').hidden){ cardClose(); el('stInfo').focus({ preventScroll:true }); }
  });
  // I menu sono fissi: non seguirebbero il comando se scorre il pannello
  el('panel').addEventListener('scroll', closeMenus, { passive:true });
  window.addEventListener('resize', () => {
    for(const [m, b] of Object.entries(MENUS)) if(!el(m).hidden && el(b)) placeMenu(el(m), el(b));
  });
}
