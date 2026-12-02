// ricerca.js: la barra in alto (filtri a cascata, pillole e menu, ricerca delle stazioni, Note e Tema).
// Gli ascoltatori sono in buildSearchControls(), chiamata dall'avvio (comune.js).

// ------------------------------------------------------------------------------------------------
// FILTRI A CASCATA (regione -> stazione -> variabile)
// ------------------------------------------------------------------------------------------------
const featKey  = f => f.properties._region + '|' + f.properties.scode;
const featName = f => prettyName(f.properties.name || f.properties.scode);
const selectedFeature = () => selectedKey ? allFeatures.find(f => featKey(f) === selectedKey) : null;

// stazioni di una pagina; gli indici valgono anche per chi misura temperatura o pioggia
function pageStations(page){
  return allFeatures.filter(f => {
    const vars = f.properties.variables || [];
    return vars.some(v => varCat(v) === page)
        || (page === 'indici' && (vars.includes('TEMP') || vars.includes('PREC')));
  });
}
// stazioni in elenco e sulla mappa: quelle con la variabile scelta; senza variabile tutte, qualunque pagina
// sia rimasta (la pagina e' solo stato interno)
function stationsForList(){
  if(!filterVar) return pageStations('dirette');
  return pageStations(currentPage).filter(f => (f.properties.variables || []).includes(filterVar));
}

function refreshFilters(){
  const allVars = new Set();
  allFeatures.forEach(f => (f.properties.variables || []).forEach(v => allVars.add(v)));
  if(filterVar && !allVars.has(filterVar)) filterVar = '';
  buildStationFilter();
  buildVarFilter();
}

function buildStationFilter(){
  const list = stationsForList().slice().sort((a,b) => featName(a).localeCompare(featName(b)));
  const sel = el('stationFilter');
  sel.innerHTML = '<option value="">Tutte le stazioni</option>';
  list.forEach(f => {
    const o = document.createElement('option');
    o.value = featKey(f);
    o.textContent = featName(f);
    sel.appendChild(o);
  });
  sel.value = (selectedKey && list.some(f => featKey(f) === selectedKey)) ? selectedKey : '';
}

// tutte le variabili della pagina: ne' la stazione aperta ne' la variabile scelta accorciano l'elenco
function buildVarFilter(){
  const set = new Set();
  pageStations(currentPage).forEach(f => (f.properties.variables || []).forEach(v => {
    if(varCat(v) === currentPage) set.add(v);
  }));
  const sel = el('varFilter');
  sel.innerHTML = '<option value="">Tutte le variabili</option>';
  [...set].sort((a,b) => natLabel(varLabel(a), varLabel(b))).forEach(v => {
    const o = document.createElement('option');
    o.value = v;
    o.textContent = varLabel(v);
    sel.appendChild(o);
  });
  if(filterVar && !set.has(filterVar)) filterVar = '';
  sel.value = filterVar;
}

function _syncThemeBtn(){
  el('themeBtn').textContent = document.body.classList.contains('dark') ? 'Tema chiaro' : 'Tema scuro';
}

// ---- PILLOLE della barra in alto -------------------------------------------------------------
// Il menu delle regioni passa dalla tendina nascosta #region; quello delle variabili da setMapVar, che porta
// anche la pagina (misure dirette, derivate, indici: stato interno, #pages nascosto).
let menuAnchor = null;
// Menu delle variabili: un elenco solo, a gruppi per tema (derivate e indici nel loro tema), il radar in
// fondo; una variabile senza gruppo va in "Altro"
const VAR_GROUPS = [
  ['Temperatura e umidità', ['TEMP', 'TEMP50', 'TEMP0', 'TAPP', 'TDEW', 'UMID', 'QSPEC', 'VPD', 'GDD', 'HDD',
                             'CDD']],
  ['Pioggia e neve', ['PREC', 'PREC1', 'PREC3', 'PREC6', 'PREC12', 'PREC24', 'PREC48', 'PREC_TYPE', 'LIVNEVE',
                      'TNEVESUP', 'TNEVE0', 'TNEVE30', 'TNEVE60', 'TNEVE90', 'ET0']],
  ['Vento', ['VVENTO', 'VVENTOMAX', 'VVENTOSCAL', 'DVENTO', 'DVENTOMAX', 'VVENTOVETT', 'DVENTOVETT',
             'VVENTO2', 'VVENTOMAX2', 'DVENTO2', 'DVENTOMAX2', 'VVENTOVETT2', 'DVENTOVETT2', 'VVENTOMAX1S',
             'DVENTOMAX1S', 'UWND', 'VWND']],
  ['Sole e pressione', ['RADSOL', 'RADRIFL', 'SOLEGG', 'CLOUDINESS', 'VISIB', 'BAGNATURA', 'PRESS', 'PSLM']],
  ['Suolo', ['TSUOLO5', 'TSUOLO10', 'TSUOLO20', 'TSUOLO30', 'TSUOLO40', 'TSUOLO50', 'USUOLO5', 'USUOLO10',
             'USUOLO20', 'USUOLO30', 'USUOLO40', 'USUOLO50']],
  ['Fiumi e laghi', ['LIVIDRO', 'PORTATA', 'PORTATASUP', 'PORTATAINF', 'VELACQUA', 'VELACQUASUP',
                     'VELACQUAINF', 'FREATICA', 'LIVLAGO', 'AFFLUSSO', 'DEFLUSSO', 'VOLINVASO', 'TEMPACQUA',
                     'SOLIDI', 'TORBIDITA', 'POTREDOX']],
  ['Mare', ['MAREA', 'ONDE', 'ONDEMAX', 'ONDEPERIODO', 'ONDEPERIODOM', 'ONDEDIR', 'CORRENTE', 'CORRENTEDIR',
            'SALINITA', 'OSSIGENO', 'OSSIGENO_SAT', 'PH', 'CLOROFILLA', 'CONDUCIBILITA', 'PCO2']],
  ['Aria', ['EAQI', 'PM10', 'PM25', 'NO2', 'O3', 'O3_8H', 'SO2', 'CO', 'C6H6', 'GAMMA']]
];
const RADAR_V = 'RADAR';
const RADAR_STATE = { nd:'Radar non disponibile', zoom:'Radar visibile fino a zoom 10',
                      fermo:'Radar fermo: ultimo fotogramma vecchio' };
// Voci: le variabili delle stazioni caricate, di tutte le pagine, anche con una stazione aperta.
// { head } = titolo del gruppo ('' = linea).
function varMenuItems(){
  const have = new Set(), cur = Radar.on ? RADAR_V : filterVar || '';
  allFeatures.forEach(f => (f.properties.variables || []).forEach(v => have.add(v)));
  const item = v => ({ v, label:varLabel(v), on:v === cur });
  const items = [{ v:'', label:'Tutte le variabili', on:!cur }], placed = new Set();
  VAR_GROUPS.forEach(([head, vs]) => {
    const own = vs.filter(v => have.has(v));
    own.forEach(v => placed.add(v));
    if(own.length) items.push({ head }, ...own.map(item));
  });
  const rest = [...have].filter(v => !placed.has(v)).sort((a, b) => natLabel(varLabel(a), varLabel(b)));
  if(rest.length) items.push({ head:'Altro' }, ...rest.map(item));
  items.push({ head:'' }, { v:RADAR_V, label:'Radar', on:cur === RADAR_V });
  return items;
}
// Scelta dal menu: il radar si accende o si spegne (tornando alla variabile di prima); un'altra voce lo
// spegne; "Tutte le variabili" torna alle misure dirette
function pickMapVar(v){
  if(v === RADAR_V){
    if(Radar.on) radarOff(true); else radarOn();
    return;
  }
  if(Radar.on) radarOff(false);
  if(!v && currentPage !== 'dirette') document.querySelector('#pages .pg[data-page="dirette"]').click();
  setMapVar(v);
}
// minuscole, senza accenti, punteggiatura -> spazio (filtri dei menu e ricerca delle stazioni)
function normTxt(s){
  return String(s == null ? '' : s).normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()
         .replace(/[^a-z0-9]+/g, ' ').trim();
}
// sotto la pillola e dentro lo schermo; sul telefono largo quanto lo schermo meno 16 px
function placeMenu(m, anchor){
  const r = anchor.getBoundingClientRect(), top = Math.round(r.bottom + 6);
  m.style.top = top + 'px';
  m.style.maxHeight = Math.max(120, innerHeight - top - 16) + 'px';
  if(PHONE.matches){
    m.style.left = '8px';
    m.style.right = '8px';
    return;
  }
  m.style.right = 'auto';
  m.style.left = Math.round(Math.max(8, Math.min(r.left, innerWidth - m.offsetWidth - 8))) + 'px';
}
function openMenu(anchor, items, onPick, opts){
  closeMenu();
  closeProdMenu();
  const m = el('pillMenu'), list = document.createElement('div');
  m.innerHTML = '';
  list.className = 'pm-list';
  items.forEach(it => {
    if(it.head !== undefined){
      const h = document.createElement('div');
      h.className = 'pm-h';
      h.textContent = it.head;
      list.appendChild(h);
      return;
    }
    const b = document.createElement('button');
    b.dataset.v = it.v;
    b.textContent = it.label;
    b.tabIndex = -1;                                     // le voci si scorrono con le frecce
    b.setAttribute('role', 'menuitemradio');
    b.setAttribute('aria-checked', String(!!it.on));
    if(it.on) b.className = 'on';
    b.addEventListener('click', () => {
      const a = menuAnchor;
      closeMenu();
      if(a) a.focus();
      onPick(it.v);
    });
    list.appendChild(b);
  });
  if(opts && opts.filter){
    const f = document.createElement('input');
    f.className = 'pm-filter';
    f.type = 'text';
    f.placeholder = 'Filtra…';
    f.autocomplete = 'off';
    f.spellcheck = false;
    f.setAttribute('aria-label', 'Filtra le voci');
    f.addEventListener('input', () => {                 // un titolo resta solo con qualche voce sotto
      const q = normTxt(f.value);
      let head = null, any = false;
      const closeGroup = () => { if(head) head.hidden = !any; };
      [...list.children].forEach(c => {
        if(c.classList.contains('pm-h')){
          closeGroup();
          head = c;
          any = false;
          return;
        }
        c.hidden = !!q && !normTxt(c.textContent).includes(q);
        any = any || !c.hidden;
      });
      closeGroup();
    });
    m.appendChild(f);
  }
  m.appendChild(list);
  m.hidden = false;
  menuAnchor = anchor;
  anchor.setAttribute('aria-expanded', 'true');
  placeMenu(m, anchor);
  const cur = list.querySelector('.on') || list.firstElementChild;
  // sul telefono il campo non prende il fuoco: aprirebbe la tastiera
  if(opts && opts.filter && !PHONE.matches) m.querySelector('.pm-filter').focus();
  else if(cur) cur.focus();
  if(cur) cur.scrollIntoView({ block:'nearest' });
}
// Frecce e Inizio/Fine; dal filtro la freccia giu' va alle voci e Invio sceglie la prima.
// Tab chiude e riparte dalla pillola (Maiusc+Tab si ferma sulla pillola).
function menuKeys(e){
  const m = e.currentTarget, btns = [...m.querySelectorAll('button')].filter(b => !b.hidden);
  const f = m.querySelector('.pm-filter'), i = btns.indexOf(document.activeElement);
  let j = null;
  if(e.key === 'Tab'){
    const a = m.id === 'moreMenu' ? el('moreBtn') : menuAnchor;
    closeMenu();
    if(a){
      a.focus();
      if(e.shiftKey) e.preventDefault();
    }
    return;
  }
  if(e.target === f){
    if(e.key === 'ArrowDown') j = 0;
    else if(e.key === 'Enter' && btns.length){
      e.preventDefault();
      btns[0].click();
      return;
    }
  }
  else if(e.key === 'ArrowDown') j = Math.min(i + 1, btns.length - 1);
  else if(e.key === 'ArrowUp'){
    if(i <= 0 && f){
      e.preventDefault();
      f.focus();
      return;
    }
    j = Math.max(i - 1, 0);
  }
  else if(e.key === 'Home') j = 0;
  else if(e.key === 'End') j = btns.length - 1;
  if(j == null || !btns[j]) return;
  e.preventDefault();
  btns[j].focus();
}
function closeMenu(){
  el('pillMenu').hidden = true;
  el('moreMenu').hidden = true;
  menuAnchor = null;
  document.querySelectorAll('#pillRow [aria-expanded="true"]')
    .forEach(b => b.setAttribute('aria-expanded', 'false'));
}
// col radar acceso la pillola dice "Radar" e il suo stato (attenuata se non si vede)
function syncPills(){
  const rp = el('regPill'), vp = el('varPill'), r = el('region'), ro = r.options[r.selectedIndex];
  const set = (b, what, txt) => {
    b.querySelector('span').textContent = txt;
    b.setAttribute('aria-label', what + ': ' + txt);
  };
  const all = !ro || ro.value === 'ALL';                      // sul telefono la riga e' stretta: "Tutte"
  set(rp, 'Regione', all ? (PHONE.matches ? 'Tutte' : 'Tutte le regioni') : ro.textContent);
  rp.classList.toggle('on', !all);
  set(vp, 'Variabile', Radar.on ? 'Radar' : filterVar ? varLabel(filterVar) : 'Tutte le variabili');
  vp.classList.toggle('on', Radar.on || !!filterVar);
  const st = Radar.on ? Radar.state : '';
  vp.classList.toggle('dim', st === 'zoom' || st === 'nd');
  vp.title = RADAR_STATE[st] || '';
}
function pillToggle(btn, items, onPick, opts){
  if(menuAnchor === btn) closeMenu();
  else openMenu(btn, items(), onPick, opts);
}
function setSelect(id, v){
  const s = el(id);
  if(s.value === v) return;
  s.value = v;
  s.dispatchEvent(new Event('change'));
  syncPills();
}

// ---- RICERCA STAZIONE: campo in alto con suggerimenti (nome, regione, valore principale) ------
// Ogni parola scritta deve essere l'inizio di una parola del nome (accenti, maiuscole e punteggiatura
// non contano), oppure la richiesta e' il codice della stazione o la sigla della regione.
// Ordine: nome che comincia con la richiesta, poi una parola che comincia, poi il resto; a parita'
// alfabetico. Al massimo 8.
function searchStations(q, list){
  const nq = normTxt(q);
  if(!nq) return [];
  const qw = nq.split(' '), hits = [];
  list.forEach(f => {
    const p = f.properties, nn = normTxt(p.name || p.scode), words = nn.split(' ');
    let rank = 2;
    if(nn.startsWith(nq)) rank = 0;
    else if(words.some(w => w.startsWith(nq))) rank = 1;
    else if(!qw.every(x => words.some(w => w.startsWith(x)))
            && normTxt(p.scode) !== nq && normTxt(p._region) !== nq) return;
    hits.push({ f, rank, nn, k: p._region + ' ' + p.scode });
  });
  // a parita' di nome (omonimi) l'ordine resta fisso
  hits.sort((a, b) => a.rank - b.rank || a.nn.localeCompare(b.nn) || a.k.localeCompare(b.k));
  return hits.slice(0, 8).map(h => h.f);
}
// Ultimo valore come nel tooltip: il livello e' in quota assoluta se c'e' lo zero idrometrico (cm -> /100).
function latestText(p, v){
  const units = unitsByRegion[p._region] || {};
  const off = (v === 'LIVIDRO' && p.zero_idro != null) ? p.zero_idro : 0;
  const scale = (off && units[v] === 'cm') ? 0.01 : 1;
  let val = (off && p.latest[v] != null)
    ? Math.round((p.latest[v] * scale + off) * 1000) / 1000
    : p.latest[v];
  if(val !== '' && isFinite(+val) && /\.\d{3,}/.test(String(val)))
    val = Math.round(val * 100) / 100;                   // medie: 20.8333 -> 20.83
  const u = off ? 'm s.m.m.' : (units[v] || '');
  return val + (u ? ' ' + u : '');
}
// Valore principale di una stazione: la variabile scelta se la misura ("n.d." senza dato recente),
// altrimenti la prima fra temperatura, livello (fiume, lago, falda), pioggia 24 h, indice dell'aria.
const MAIN_VARS = ['TEMP', 'LIVIDRO', 'LIVLAGO', 'FREATICA', 'PREC24', 'EAQI'];
const hasVal = (lt, v) => lt[v] != null && lt[v] !== '';
// Il valore di v come sulla mappa: col suo riferimento (pioggia di oggi, aria di ieri...), la marea in cm
// sullo zero di Punta della Salute, il resto com'e' letto (i livelli in quota); null se non c'e'
function varValueText(p, v){
  const lt = p.latest || {};
  if(MAP_REF[v] && !LEVEL_HOURS[v] && (p.variables || []).includes(v)){
    const u = unitOf(p._region, v), x = mapValue(p, v, u);
    return x == null ? null : labelText(v, x) + (u ? ' ' + u : '') + ' ' + MAP_REF[v];
  }
  const tide = v === 'MAREA' && hasVal(lt, v) ? mapValue(p, v, 'cm') : null;
  if(tide != null) return labelText(v, tide) + ' cm';
  return hasVal(lt, v) ? latestText(p, v) : null;
}
function stationMainValue(p){
  const lt = p.latest || {}, v = filterVar;
  if(v && (hasVal(lt, v) || (p.variables || []).includes(v)))
    return { v, label: varLabel(v), text: varValueText(p, v) || 'n.d.' };
  const k = MAIN_VARS.find(x => hasVal(lt, x));
  return k ? { v: k, label: varLabel(k), text: latestText(p, k) } : null;
}
// nome della regione come nella pillola (il gruppo che contiene la sigla: PC_FVG -> Friuli V.G.)
function regionLabel(reg){
  const o = [...el('region').options]
    .find(o => o.value !== 'ALL' && (REGION_GROUPS[o.value] || [o.value]).includes(reg));
  return o ? o.textContent : reg;
}
// Apre la stazione e vola sulla mappa; dopo selectStation, perche' il suo panTo fermerebbe il volo.
function pickStation(f){
  const p = f.properties;
  selectStation(p);
  if(p._lat != null) map.flyTo([p._lat, p._lon], Math.max(map.getZoom(), 10), { duration:0.8 });
}
let srHits = [], srIdx = 0;                               // risultati e riga attiva
function closeSearch(){
  el('searchList').classList.remove('open');
  el('stationQ').setAttribute('aria-expanded', 'false');
  el('stationQ').removeAttribute('aria-activedescendant');
}
function markSearch(){
  [...el('searchList').querySelectorAll('[data-k]')].forEach((r, i) => {
    r.classList.toggle('act', i === srIdx);
    r.setAttribute('aria-selected', String(i === srIdx));
    if(i === srIdx){
      el('stationQ').setAttribute('aria-activedescendant', r.id);
      r.scrollIntoView({ block:'nearest' });
    }
  });
}
function renderSearch(){
  const q = el('stationQ'), box = el('searchList');
  if(!normTxt(q.value)){
    srHits = [];
    closeSearch();
    return;
  }
  closeMenu();
  srHits = searchStations(q.value, stationsForList());
  srIdx = 0;
  box.innerHTML = '';
  if(!srHits.length) box.innerHTML = '<div class="sr-none">Nessuna stazione</div>';
  // Omonimi nella stessa regione (Arba di ARPA FVG e della Protezione Civile): si aggiunge
  // la fonte o il codice.
  const same = f => srHits.filter(x => featName(x) === featName(f)
    && regionLabel(x.properties._region) === regionLabel(f.properties._region));
  srHits.forEach((f, i) => {
    const p = f.properties, mv = stationMainValue(p), r = document.createElement('div'), twins = same(f);
    let where = regionLabel(p._region);
    if(twins.length > 1){
      const src = (SOURCES[p._region] || {}).name;
      where += ' · ' + (src && twins.filter(x => x.properties._region === p._region).length === 1
                        ? src : p.scode);
    }
    r.className = 'sr';
    r.id = 'sr' + i;
    r.dataset.k = featKey(f);
    r.setAttribute('role', 'option');
    r.innerHTML = '<span class="sr-n"></span><span class="sr-r"></span><span class="sr-v"></span>';
    r.querySelector('.sr-n').textContent = featName(f);
    r.querySelector('.sr-r').textContent = where;
    if(mv){
      r.querySelector('.sr-v').textContent = mv.text;
      r.title = mv.label + ': ' + mv.text;
    }
    box.appendChild(r);
  });
  box.classList.add('open');
  q.setAttribute('aria-expanded', 'true');
  markSearch();
}
function chooseSearch(f){
  const q = el('stationQ');
  q.value = '';
  srHits = [];
  closeSearch();
  q.blur();
  pickStation(f);
}

// Note: la "i" accanto a Fonti le apre e le chiude
function showNotes(on){
  el('notepanel').style.display = on ? 'block' : 'none';
  el('noteBtn').setAttribute('aria-expanded', String(on));
}
function buildSearchControls(){
  el('noteBtn').addEventListener('click', (e) => {
    e.stopPropagation();                           // gli altri pannelli si chiudono qui
    el('srcpanel').style.display = 'none';
    closeMenu();
    closeSearch();
    showNotes(el('notepanel').style.display !== 'block');
  });
  document.addEventListener('click', (e) => {
    if(el('notepanel').style.display === 'block' && !el('notepanel').contains(e.target)) showNotes(false);
  });
  // tema chiaro/scuro, ricordato; al cambio si ridisegna il grafico per griglia e assi
  try { if(localStorage.getItem('theme') === 'dark'){ document.body.classList.add('dark'); } } catch(e){}
  _syncThemeBtn();
  el('themeBtn').addEventListener('click', () => {
    document.body.classList.toggle('dark');
    try {
      localStorage.setItem('theme', document.body.classList.contains('dark') ? 'dark' : 'light');
    } catch(e){}
    _syncThemeBtn();
    if(!document.body.classList.contains('view-station')) return;
    if(document.body.classList.contains('view-compare')){ if(compareVar) pickCompareVar(compareVar); }
    else if(histMode) renderHist();
    else if(currentVar === WCLIMA) renderClima();
    else if(currentStation && currentVar && currentVar !== WROSE){
      buildVarRow();                              // i trattini dei colori cambiano col tema
      renderChart(currentVar);
    }
  });
  el('region').addEventListener('change', e => {
    const v = e.target.value;
    loadRegions(v === 'ALL' ? mapRegions() : (REGION_GROUPS[v] || [v]));
  });

  // scelta dal menu: apre la stazione (o la deseleziona)
  el('stationFilter').addEventListener('change', e => {
    selectedKey = e.target.value;
    const f = selectedFeature();
    if(f){ selectStation(f.properties); }
    else {
      clearChart();
      resetPanel();
      buildVarFilter();
      renderMarkers();
    }
  });

  // scelta della variabile: filtra le stazioni e l'elenco
  el('varFilter').addEventListener('change', e => {
    filterVar = e.target.value;
    // il radar vive con la variabile del suo prodotto
    if(filterVar !== radarDotsVar() && !radarUi.switching) radarOff(false);
    const f = selectedFeature();
    if(f && filterVar && !(f.properties.variables || []).includes(filterVar)){
      selectedKey = '';
      clearChart();
      resetPanel();
    }
    buildStationFilter();
    buildVarFilter();
    renderMarkers();
    const f2 = selectedFeature();
    if(f2 && filterVar && f2.properties._table) drawVar(filterVar);
    snapSync();                                    // cursore aperto: ricarica per la variabile
  });

  el('resetBtn').addEventListener('click', () => {
    radarOff(false);
    el('region').value = 'ALL';
    filterVar = '';
    selectedKey = '';
    currentPage = 'dirette';
    [...document.querySelectorAll('#pages .pg')]
      .forEach(x => x.classList.toggle('active', x.dataset.page === 'dirette'));
    syncPills();
    loadRegions(mapRegions());
  });

  // Le 3 pagine (dirette, derivate, indici) cambiano le variabili della mappa; la scheda della stazione le ha
  // tutte (le derivate e gli indici sotto "Altro") e non cambia.
  [...document.querySelectorAll('#pages .pg')].forEach(b => b.addEventListener('click', () => {
    if(!radarUi.switching) radarOff(false);
    currentPage = b.dataset.page;
    [...document.querySelectorAll('#pages .pg')].forEach(x => x.classList.toggle('active', x === b));
    filterVar = '';
    buildStationFilter();
    buildVarFilter();
    renderMarkers();
    snapSync();
  }));
  ['pillMenu', 'moreMenu'].forEach(id => el(id).addEventListener('keydown', menuKeys));
  el('regPill').addEventListener('click', () => pillToggle(el('regPill'),
    () => [...el('region').options].map(o => ({
      v:o.value, label:o.value === 'ALL' ? 'Tutte le regioni' : o.textContent, on:o.selected
    })),
    v => setSelect('region', v)));
  el('varPill').addEventListener('click', () => {
    const items = varMenuItems();
    pillToggle(el('varPill'), () => items, pickMapVar,
               { filter:items.filter(it => it.head === undefined).length > 12 });
  });
  el('moreBtn').addEventListener('click', () => {
    const mm = el('moreMenu');
    if(!mm.hidden){
      closeMenu();
      return;
    }
    closeMenu();
    closeProdMenu();
    mm.hidden = false;
    el('moreBtn').setAttribute('aria-expanded', 'true');
    placeMenu(mm, el('moreBtn'));
    mm.querySelector('button').focus();
  });
  // in cattura: "Note" ferma la propagazione del clic. L'interruttore lascia il menu aperto: si vede scattare
  el('moreMenu').addEventListener('click', e => {
    if(e.target.closest('#amateurBtn')) return;
    closeMenu();
    el('moreBtn').focus();
  }, true);
  el('amateurBtn').setAttribute('aria-checked', String(amateurOn));
  el('amateurBtn').addEventListener('click', () => setAmateurs(!amateurOn, true));
  document.addEventListener('click', e => {
    if(e.target.closest('#pillMenu, #moreMenu, #regPill, #varPill, #moreBtn')) return;
    if(menuAnchor || !el('moreMenu').hidden) closeMenu();
  });
  document.addEventListener('keydown', e => {
    if(e.key !== 'Escape' || (!menuAnchor && el('moreMenu').hidden)) return;
    const a = menuAnchor || el('moreBtn'), ae = document.activeElement;
    const inMenu = el('pillMenu').contains(ae) || el('moreMenu').contains(ae);
    closeMenu();
    if(inMenu) a.focus();
  });
  // rotazione o tastiera del telefono: il menu resta al suo posto
  window.addEventListener('resize', () => {
    if(menuAnchor) placeMenu(el('pillMenu'), menuAnchor);
    else if(!el('moreMenu').hidden) placeMenu(el('moreMenu'), el('moreBtn'));
  });
  syncPills();
  if(PHONE.addEventListener) PHONE.addEventListener('change', syncPills);
  el('stationQ').addEventListener('input', renderSearch);
  el('stationQ').addEventListener('focus', renderSearch);
  el('stationQ').addEventListener('keydown', e => {
    if(e.key === 'ArrowDown' || e.key === 'ArrowUp'){
      if(!srHits.length) return;
      e.preventDefault();
      srIdx = (srIdx + (e.key === 'ArrowDown' ? 1 : -1) + srHits.length) % srHits.length;
      markSearch();
    } else if(e.key === 'Enter'){
      if(srHits[srIdx]){
        e.preventDefault();
        chooseSearch(srHits[srIdx]);
      }
    } else if(e.key === 'Escape'){
      e.preventDefault();
      closeSearch();
      el('stationQ').blur();
    }
  });
  el('searchList').addEventListener('pointerdown', e => e.preventDefault());   // il campo tiene il fuoco
  el('searchList').addEventListener('mousemove', e => {
    const r = e.target.closest('[data-k]'), i = r ? srHits.findIndex(f => featKey(f) === r.dataset.k) : -1;
    if(i >= 0 && i !== srIdx){
      srIdx = i;
      markSearch();
    }
  });
  el('searchList').addEventListener('click', e => {
    const r = e.target.closest('[data-k]'), f = r && srHits.find(x => featKey(x) === r.dataset.k);
    if(f) chooseSearch(f);
  });
  document.addEventListener('click', e => { if(!e.target.closest('.tb-q, #searchList')) closeSearch(); });
  // "/" e Ctrl/⌘+K portano alla ricerca, ma non mentre si scrive in un altro campo
  document.addEventListener('keydown', e => {
    const cmdK = (e.ctrlKey || e.metaKey) && !e.altKey && (e.key === 'k' || e.key === 'K');
    if(!cmdK && !(e.key === '/' && !e.ctrlKey && !e.metaKey && !e.altKey)) return;
    const a = document.activeElement;
    if(a && (a.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName))) return;
    e.preventDefault();
    closeMenu();
    if(document.body.classList.contains('view-station') || document.body.classList.contains('view-compare'))
      showMapView();
    el('stationQ').focus();
  });
}
