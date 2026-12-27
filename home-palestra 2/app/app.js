(() => {
const $ = s => document.querySelector(s);
let ST = null, tab = 'go', openEx = null, restTimer = null, wake = null, saveT = {};
const GIORNI = ['dom','lun','mar','mer','gio','ven','sab'];

function h(tag, attrs, ...kids){
  const e = document.createElement(tag);
  for (const [k,v] of Object.entries(attrs||{})){
    if (k === 'class') e.className = v; else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k === 'value') e.value = v; else if (v !== false && v != null) e.setAttribute(k, v);
  }
  for (const c of kids.flat()) if (c != null && c !== false) e.append(c.nodeType ? c : document.createTextNode(c));
  return e;
}
const kg = v => v == null ? '—' : String(v).replace('.', ',') + ' kg';
const num = v => { const s = String(v).trim().replace(',', '.'); return s === '' ? null : Number(s); };
const two = n => String(n).padStart(2, '0');
const hhmm = t => { const d = new Date(t*1000); return two(d.getHours()) + ':' + two(d.getMinutes()); };
const dur = s => { s = Math.max(0, Math.round(s)); const hh = Math.floor(s/3600), mm = Math.floor(s%3600/60); return hh ? `${hh} h ${two(mm)} min` : `${mm} min`; };
const clock = s => { s = Math.max(0, Math.round(s)); const hh = Math.floor(s/3600); return (hh ? hh + ':' : '') + two(Math.floor(s%3600/60)) + ':' + two(s%60); };
const dayLabel = t => { const d = new Date(t*1000); return GIORNI[d.getDay()] + ' ' + d.getDate() + ' ' + d.toLocaleDateString('it-IT',{month:'short'}) + (d.getFullYear() !== new Date().getFullYear() ? ' ' + d.getFullYear() : ''); };
const weekStart = (t) => { const d = new Date(t*1000); d.setHours(0,0,0,0); d.setDate(d.getDate() - (d.getDay() + 6) % 7); return d.getTime()/1000; };

async function api(path, data){
  const r = await fetch(path, data === undefined ? {} : {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)});
  const j = await r.json().catch(() => ({error:'Risposta non valida'}));
  if (!r.ok) throw new Error(j.error || 'Errore');
  return j;
}
function toast(t){ const e = $('#toast'); e.textContent = t; e.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => e.hidden = true, 2600); }
async function act(path, data){ try { await api(path, data); await load(); } catch(x){ toast(x.message); } }

function ph(){
  const s = document.createElementNS('http://www.w3.org/2000/svg','svg'); s.setAttribute('viewBox','0 0 24 24'); s.setAttribute('aria-hidden','true');
  const p = document.createElementNS('http://www.w3.org/2000/svg','path'); p.setAttribute('d','M6 7v10M3 9.5v5M18 7v10M21 9.5v5M6 12h12'); s.append(p); return s;
}
const exById = id => { for (const s of ST.schede) for (const e of s.esercizi) if (e.id === id) return [s, e]; return [null, null]; };
const loadStr = e => e.carico == null && e.carico2 == null ? '' :
  [e.carico != null ? kg(e.carico) + (e.etichetta1 ? ' ' + e.etichetta1 : '') : null, e.carico2 != null ? kg(e.carico2) + (e.etichetta2 ? ' ' + e.etichetta2 : '') : null].filter(Boolean).join(' · ');
const isCardio = e => (e.gruppo || '').toLowerCase() === 'cardio';

/* ---------- caricamento ---------- */
async function load(){
  ST = await api('/api/state');
  draw();
}
function draw(){
  const tabs = [['go','Allenati'],['log','Storico'],['plan','Schede']];
  $('#tabs').replaceChildren(...tabs.map(([k,l]) => h('button', {role:'tab', 'aria-selected':String(k === tab), onclick:() => { tab = k; draw(); }}, l)));
  $('#v-go').hidden = tab !== 'go'; $('#v-log').hidden = tab !== 'log'; $('#v-plan').hidden = tab !== 'plan';
  const wk = weekCount(); $('#sub').textContent = 'Questa settimana: ' + wk + ' di ' + ST.obiettivo + (wk >= ST.obiettivo ? ' · obiettivo raggiunto' : '');
  drawGo(); drawLog(); drawPlan();
  if (openEx) showDetail(openEx, true);
  syncWake();
}
function weekCount(){ const w = weekStart(Date.now()/1000); return ST.sessioni.filter(s => s.start >= w).length; }

/* ---------- allenati ---------- */
function exRow(e, done){
  const a = ST.attiva, row = a && a.fatte[e.id], n = row ? row.filter(Boolean).length : 0;
  const full = row && n === row.length;
  return h('button', {class:'ex' + (full ? ' done' : ''), onclick:() => showDetail(e.id)},
    h('div', {class:'th'}, e.img ? h('img', {src:'/img/' + e.img, alt:'', loading:'lazy'}) : ph()),
    h('div', {class:'b'}, h('div', {class:'n'}, e.nome),
      h('div', {class:'i'}, isCardio(e) ? e.ripetute : `${e.serie} × ${e.ripetute}` + (e.recupero ? ` · rec ${e.recupero}″` : '') + (loadStr(e) ? ' · ' + loadStr(e) : ''))),
    row ? h('div', {class:'p'}, full ? '✓' : n + '/' + row.length) : null);
}
function lastDone(sid){ const s = ST.sessioni.filter(x => x.scheda === sid).pop(); return s ? dayLabel(s.start) : 'mai'; }
function drawGo(){
  const v = $('#v-go'), a = ST.attiva;
  if (!ST.schede.length) { v.replaceChildren(h('div', {class:'card'}, h('p', {class:'note'}, 'Nessuna scheda: aggiungila dalla scheda «Schede».'))); return; }
  if (!a) {
    const last = ST.sessioni[ST.sessioni.length - 1], ids = ST.schede.map(s => s.id);
    const next = last ? ids[(ids.indexOf(last.scheda) + 1) % ids.length] : ids[0];
    v.replaceChildren(h('h2', {}, 'Scegli la scheda di oggi'), h('div', {class:'pick'}, ...ST.schede.map(s => h('div', {class:'card' + (s.id === next ? ' sug' : '')},
      h('div', {class:'t'}, s.nome), h('div', {class:'m'}, s.esercizi.length + ' esercizi · ultima volta: ' + lastDone(s.id) + (s.id === next ? ' · consigliata' : '')),
      h('div', {style:'margin-top:10px'}, h('button', {class:'btn primary block', onclick:() => act('/api/start', {scheda:s.id})}, 'Inizia allenamento'))))));
    return;
  }
  const sc = ST.schede.find(s => s.id === a.scheda); if (!sc) return;
  const tot = sc.esercizi.reduce((n,e) => n + e.serie, 0), done = Object.values(a.fatte).reduce((n,r) => n + r.filter(Boolean).length, 0);
  const t = h('div', {class:'big', id:'live-t'}, clock(Date.now()/1000 - a.start)), bar = h('i', {}); bar.style.width = (tot ? done/tot*100 : 0) + '%';
  const body = []; let g = null;
  sc.esercizi.forEach(e => { if (e.gruppo !== g) { g = e.gruppo; body.push(h('div', {class:'grp'}, g || ' ')); } body.push(exRow(e)); });
  v.replaceChildren(h('div', {class:'card live'}, h('div', {class:'row', style:'justify-content:space-between'}, h('div', {}, h('div', {style:'font-weight:800'}, sc.nome), h('div', {class:'note'}, 'Iniziato alle ' + hhmm(a.start))), t),
      h('div', {class:'bar'}, bar), h('div', {class:'note'}, `${done} di ${tot} serie fatte`)),
    ...body,
    h('button', {class:'btn primary block', onclick:finish}, 'Termina allenamento'),
    h('button', {class:'btn danger block', onclick:() => confirmBox('Annullare l\'allenamento?', 'Quello che hai spuntato finora non viene salvato.', 'Sì, annulla', () => act('/api/discard', {}))}, 'Annulla allenamento'));
}
function finish(){
  const a = ST.attiva, tot = Object.values(a.fatte).reduce((n,r) => n + r.length, 0), done = Object.values(a.fatte).reduce((n,r) => n + r.filter(Boolean).length, 0);
  confirmBox('Terminare l\'allenamento?', done < tot ? `Hai spuntato ${done} serie su ${tot}.` : 'Hai fatto tutte le serie.', 'Termina e salva', async () => {
    const start = a.start; try { await api('/api/finish', {}); } catch(x){ toast(x.message); return; }
    stopRest(); openEx = null; $('#detail').hidden = true; await load(); toast('Allenamento salvato · ' + dur(Date.now()/1000 - start));
  });
}
setInterval(() => { const e = $('#live-t'); if (e && ST && ST.attiva) e.textContent = clock(Date.now()/1000 - ST.attiva.start); }, 1000);

/* ---------- dettaglio esercizio ---------- */
function showDetail(id, redraw){
  const [sc, e] = exById(id); if (!e) { openEx = null; $('#detail').hidden = true; return; }
  const keepScroll = redraw ? $('#detail').scrollTop : 0;
  openEx = id; const a = ST.attiva, row = a && a.scheda === sc.id ? a.fatte[id] : null;
  const fact = (k, v) => h('div', {class:'c'}, h('div', {class:'k'}, k), h('div', {class:'v'}, v));
  const parts = [
    h('div', {class:'row', style:'justify-content:space-between'}, h('button', {class:'btn small', onclick:closeDetail}, '← Indietro'),
      h('div', {class:'row'}, h('button', {class:'btn small', onclick:() => legend()}, 'Legenda'), h('button', {class:'btn small', onclick:() => tips(e)}, 'Consigli'))),
    h('div', {class:'hero'}, e.img ? h('img', {src:'/img/' + e.img, alt:e.nome}) : ph()),
    h('div', {}, h('h3', {id:'d-title'}, e.nome), h('div', {class:'note'}, [sc.nome, e.gruppo].filter(Boolean).join(' · '))),
    isCardio(e) ? h('div', {class:'facts', style:'grid-template-columns:1fr'}, fact('Durata', e.ripetute))
      : h('div', {class:'facts'}, fact('Serie', e.serie), fact('Ripetute', e.ripetute), fact('Recupero', e.recupero ? e.recupero + '″' : 'nessuno')),
  ];
  if (e.note) parts.push(h('div', {class:'card'}, h('strong', {}, e.note)));
  if (row) {
    parts.push(h('div', {class:'card stack'}, h('h2', {style:'margin:0'}, 'Serie (tocca quando la finisci)'),
      h('div', {class:'sets'}, ...row.map((d,i) => h('button', {class:'setb', 'aria-pressed':String(d), 'aria-label':'Serie ' + (i+1), onclick:() => toggleSet(e, i, !d)}, String(i+1))))));
  }
  if (!isCardio(e)) {
    parts.push(loadBox(e, 1)); if (e.carico2 != null) parts.push(loadBox(e, 2));
  }
  const det = $('#detail'); det.replaceChildren(h('div', {class:'in'}, ...parts)); det.hidden = false; det.scrollTop = keepScroll;
}
function closeDetail(){ openEx = null; $('#detail').hidden = true; draw(); }
async function toggleSet(e, i, done){
  try { await api('/api/set', {ex:e.id, i, done}); } catch(x){ toast(x.message); return; }
  const row = ST.attiva.fatte[e.id]; row[i] = done;
  if (done && e.recupero && i < row.length - 1) startRest(e.recupero, e.nome);
  if (!done) stopRest();
  draw();
}
function loadBox(e, q){
  const key = q === 2 ? 'carico2' : 'carico', label = (q === 2 ? e.etichetta2 : e.etichetta1) || (q === 2 ? 'Secondo carico' : 'Carico');
  const inp = h('input', {type:'text', inputmode:'decimal', value:e[key] == null ? '' : String(e[key]).replace('.', ','), 'aria-label':label});
  const msg = h('span', {class:'hist'}, '');
  const commit = () => {
    const v = num(inp.value); if (v == null || isNaN(v) || v < 0) { msg.textContent = 'Scrivi un numero.'; return; }
    e[key] = v; inp.value = String(v).replace('.', ','); msg.textContent = 'Salvo…';
    clearTimeout(saveT[key + e.id]); saveT[key + e.id] = setTimeout(async () => {
      try { await api('/api/carico', {ex:e.id, kg:v, quale:q}); msg.textContent = 'Salvato'; ST.carichi.push({ex:e.id, kg:v, t:Math.floor(Date.now()/1000), quale:q}); } catch(x){ msg.textContent = x.message; }
    }, 500);
  };
  const step = d => h('button', {class:'btn', onclick:() => { const c = num(inp.value) || 0; inp.value = String(Math.max(0, Math.round((c + d) * 100) / 100)).replace('.', ','); commit(); }}, (d > 0 ? '+' : '−') + String(Math.abs(d)).replace('.', ','));
  inp.addEventListener('change', commit);
  const hist = ST.carichi.filter(c => c.ex === e.id && (c.quale || 1) === q).slice(-5).map(c => String(c.kg).replace('.', ',')).join(' → ');
  return h('div', {class:'card load'}, h('div', {class:'l'}, label + ' (kg)'), h('div', {class:'stepper'}, step(-2.5), step(-1), inp, step(1), step(2.5)),
    msg, hist ? h('div', {class:'hist'}, 'Storico carichi: ' + hist) : null);
}
function tips(e){
  const lines = (e.consigli || '').split('\n').filter(Boolean);
  const para = x => { const m = x.match(/^((?:Come|Evita|Attenzione|Leg curl, come|Leg curl, evita|Calf, come|Calf, evita|Retroversione del bacino|Serie da 8-8-8-12|DropSet 10 \+ 10|Superserie gambe|Superserie braccia|Ultima serie in DropSet|1" di fermo in contrazione)): ?(.*)$/s); return m ? h('p', {}, h('strong', {}, m[1] + ': '), m[2]) : h('p', {}, x); };
  modal(h('h3', {}, e.nome), e.note ? h('p', {}, h('strong', {}, e.note)) : null, ...(lines.length ? lines.map(para) : [h('p', {class:'note'}, 'Nessun consiglio inserito per questo esercizio.')]),
    h('p', {class:'note'}, 'Indicazioni generali, non sostituiscono il tuo trainer. Se senti dolore acuto, fermati.'),
    h('button', {class:'btn primary', onclick:closeModal}, 'Ho capito'));
}
function legend(){
  modal(h('h3', {}, 'Come si leggono le indicazioni'), ...(ST.legenda.length ? ST.legenda.map(x => h('div', {}, h('strong', {}, x.titolo), h('p', {class:'note'}, x.testo))) : [h('p', {class:'note'}, 'Legenda vuota.')]),
    h('button', {class:'btn primary', onclick:closeModal}, 'Chiudi'));
}

/* ---------- recupero ---------- */
function startRest(sec, name){
  sessionStorage.setItem('rest', JSON.stringify({end:Date.now() + sec*1000, name, fired:false})); tickRest();
  if (!restTimer) restTimer = setInterval(tickRest, 250);
}
function stopRest(){ sessionStorage.removeItem('rest'); clearInterval(restTimer); restTimer = null; $('#rest').hidden = true; }
function tickRest(){
  let r; try { r = JSON.parse(sessionStorage.getItem('rest')); } catch(_) { r = null; }
  if (!r) return stopRest();
  const left = (r.end - Date.now())/1000, box = $('#rest');
  box.hidden = false; box.classList.toggle('end', left <= 0); $('#rest-n').textContent = r.name || '';
  $('#rest-t').textContent = left > 0 ? clock(Math.ceil(left)) : 'Via!';
  if (left <= 0 && !r.fired) { r.fired = true; sessionStorage.setItem('rest', JSON.stringify(r)); beep(); if (navigator.vibrate) navigator.vibrate([250,120,250]); setTimeout(() => { if (JSON.parse(sessionStorage.getItem('rest') || 'null')?.fired) stopRest(); }, 8000); }
}
function beep(){
  try { const c = new (window.AudioContext || window.webkitAudioContext)(); [0, .28, .56].forEach(t => { const o = c.createOscillator(), g = c.createGain(); o.frequency.value = 880; o.connect(g); g.connect(c.destination); g.gain.setValueAtTime(.2, c.currentTime + t); o.start(c.currentTime + t); o.stop(c.currentTime + t + .18); }); } catch(_) {}
}
$('#rest-skip').addEventListener('click', stopRest);
$('#rest-plus').addEventListener('click', () => { try { const r = JSON.parse(sessionStorage.getItem('rest')); r.end = Math.max(r.end, Date.now()) + 15000; r.fired = false; sessionStorage.setItem('rest', JSON.stringify(r)); tickRest(); } catch(_) {} });
if (sessionStorage.getItem('rest')) restTimer = setInterval(tickRest, 250);

/* ---------- schermo acceso durante l'allenamento ---------- */
async function syncWake(){
  try {
    if (ST.attiva && !wake && navigator.wakeLock && !document.hidden) { wake = await navigator.wakeLock.request('screen'); wake.addEventListener('release', () => { wake = null; }); }
    else if (!ST.attiva && wake) { await wake.release(); wake = null; }
  } catch(_) {}
}
document.addEventListener('visibilitychange', () => { if (!document.hidden) { tickRest(); if (ST) load().catch(() => {}); } });

/* ---------- storico ---------- */
function drawLog(){
  const v = $('#v-log'), S = ST.sessioni, now = new Date(), y0 = new Date(now.getFullYear(), 0, 1)/1000, m0 = new Date(now.getFullYear(), now.getMonth(), 1)/1000, w0 = weekStart(Date.now()/1000);
  const c = (k, n, s) => h('div', {class:'c'}, h('div', {class:'k'}, k), h('div', {class:'v'}, String(n)), h('div', {class:'s'}, s));
  const q = S.filter(s => s.start >= y0).length;
  const list = S.slice().reverse().map(s => {
    const fatte = s.esercizi.reduce((n,e) => n + e.fatte, 0), tot = s.esercizi.reduce((n,e) => n + e.serie, 0);
    return h('div', {class:'sess'}, h('div', {class:'a'}, h('span', {}, dayLabel(s.start) + ' · ' + s.nome),
        h('button', {class:'btn small danger', 'aria-label':'Elimina', onclick:() => confirmBox('Eliminare questo allenamento?', dayLabel(s.start) + ' · ' + s.nome, 'Elimina', () => act('/api/delsession', {id:s.id}))}, '✕')),
      h('div', {class:'b'}, `${hhmm(s.start)} – ${hhmm(s.end)} · ${dur(s.end - s.start)} · serie ${fatte}/${tot}`));
  });
  const today = new Date().toLocaleDateString('sv-SE');
  const f = {sc:h('select', {}, ...ST.schede.map(s => h('option', {value:s.id}, s.nome))), d:h('input', {type:'date', value:today}), a:h('input', {type:'time', value:'18:00'}), b:h('input', {type:'time', value:'19:00'})};
  v.replaceChildren(h('div', {class:'stats'}, c('Settimana', S.filter(s => s.start >= w0).length, 'obiettivo ' + ST.obiettivo), c('Mese', S.filter(s => s.start >= m0).length, now.toLocaleDateString('it-IT',{month:'long'})), c('Anno', q, String(now.getFullYear())), c('Totale', S.length, 'allenamenti')),
    h('h2', {}, 'Allenamenti'), ...(list.length ? list : [h('p', {class:'note'}, 'Nessun allenamento registrato.')]),
    h('details', {class:'card'}, h('summary', {}, 'Aggiungi un allenamento dimenticato'), h('div', {class:'stack'},
      h('div', {}, h('label', {}, 'Scheda'), f.sc), h('div', {}, h('label', {}, 'Giorno'), f.d), h('div', {class:'two'}, h('div', {}, h('label', {}, 'Inizio'), f.a), h('div', {}, h('label', {}, 'Fine'), f.b)),
      h('button', {class:'btn', onclick:() => { const s = new Date(f.d.value + 'T' + f.a.value)/1000, e = new Date(f.d.value + 'T' + f.b.value)/1000; act('/api/addsession', {scheda:f.sc.value, start:s, end:e}); }}, 'Aggiungi'))));
}

/* ---------- schede (modifica) ---------- */
const rid = () => Array.from(crypto.getRandomValues(new Uint8Array(4)), b => b.toString(16).padStart(2, '0')).join('');
async function savePlan(extra){
  try { await api('/api/schede', Object.assign({schede:ST.schede}, extra || {})); await load(); } catch(x){ toast(x.message); await load(); }
}
function drawPlan(){
  const v = $('#v-plan'), blocks = ST.schede.map((s, si) => h('div', {class:'card stack'},
    h('div', {class:'row', style:'justify-content:space-between'}, h('strong', {}, s.nome), h('button', {class:'btn small', onclick:() => renameScheda(si)}, 'Rinomina')),
    ...s.esercizi.map((e, ei) => h('div', {class:'row', style:'flex-wrap:nowrap'},
      h('div', {style:'flex:1;min-width:0'}, exRow(e)),
      h('div', {style:'display:grid;gap:4px'}, h('button', {class:'btn small', 'aria-label':'Su', disabled:ei === 0, onclick:() => move(si, ei, -1)}, '↑'), h('button', {class:'btn small', 'aria-label':'Giù', disabled:ei === s.esercizi.length - 1, onclick:() => move(si, ei, 1)}, '↓')),
      h('button', {class:'btn small', onclick:() => editEx(si, ei)}, 'Modifica'))),
    h('button', {class:'btn', onclick:() => editEx(si, -1)}, '+ Aggiungi esercizio')));
  const obj = h('select', {onchange:e => savePlan({obiettivo:+e.target.value})}, ...[1,2,3,4,5,6,7].map(n => h('option', {value:n, selected:n === ST.obiettivo ? 'selected' : false}, n + (n === 1 ? ' volta' : ' volte') + ' a settimana')));
  const ta = h('textarea', {rows:'8', spellcheck:'false', 'aria-label':'Schede in formato JSON'}); ta.value = JSON.stringify({schede:ST.schede.map(s => ({...s, esercizi:s.esercizi.map(({img, ...r}) => r)})), legenda:ST.legenda}, null, 1);
  v.replaceChildren(...blocks, h('div', {class:'card stack'}, h('div', {}, h('label', {}, 'Obiettivo'), obj), h('button', {class:'btn', onclick:legend}, 'Legenda delle sigle')),
    h('details', {class:'card'}, h('summary', {}, 'Importa / esporta (JSON)'), h('div', {class:'stack'}, h('p', {class:'note'}, 'Copia questo testo per salvare le schede. Incollando un testo nello stesso formato e premendo Importa, le schede vengono sostituite (le immagini restano agli esercizi con lo stesso identificativo).'), ta,
      h('button', {class:'btn', onclick:() => { let j; try { j = JSON.parse(ta.value); } catch(_) { toast('JSON non valido.'); return; } confirmBox('Sostituire le schede?', 'Le schede attuali verranno sostituite con il testo incollato.', 'Importa', () => api('/api/schede', j).then(load).catch(x => toast(x.message))); }}, 'Importa'))));
}
function move(si, ei, d){ const a = ST.schede[si].esercizi; [a[ei], a[ei+d]] = [a[ei+d], a[ei]]; savePlan(); }
function renameScheda(si){
  const n = h('input', {type:'text', value:ST.schede[si].nome, maxlength:'40'});
  modal(h('h3', {}, 'Nome della scheda'), n, h('div', {class:'row'}, h('button', {class:'btn primary', onclick:() => { ST.schede[si].nome = n.value; closeModal(); savePlan(); }}, 'Salva'), h('button', {class:'btn', onclick:closeModal}, 'Annulla')));
}
function editEx(si, ei){
  const isNew = ei < 0, e = isNew ? {id:rid(), nome:'', gruppo:'', serie:3, ripetute:'10', recupero:60, carico:null, etichetta1:null, carico2:null, etichetta2:null, note:'', consigli:'', img:null} : {...ST.schede[si].esercizi[ei]};
  const T = (k, label, type) => { const i = h('input', {type:'text', value:e[k] == null ? '' : String(e[k]).replace('.', ','), inputmode:type === 'n' ? 'decimal' : null}); return [h('div', {}, h('label', {}, label), i), i]; };
  const [rn, n] = T('nome', 'Nome'), [rg, g] = T('gruppo', 'Gruppo muscolare'), [rs, s] = T('serie', 'Serie', 'n'), [rr, r] = T('ripetute', 'Ripetute'), [rc, c] = T('recupero', 'Recupero (secondi)', 'n'),
    [rk, k] = T('carico', 'Carico (kg)', 'n'), [rl, l] = T('etichetta1', 'Etichetta carico (facoltativa)'), [rk2, k2] = T('carico2', 'Secondo carico (kg, facoltativo)', 'n'), [rl2, l2] = T('etichetta2', 'Etichetta secondo carico');
  const note = h('input', {type:'text', value:e.note || ''}), cons = h('textarea', {}); cons.value = e.consigli || '';
  const file = h('input', {type:'file', accept:'image/png,image/jpeg,image/gif'});
  modal(h('h3', {}, isNew ? 'Nuovo esercizio' : 'Modifica esercizio'), rn, rg, h('div', {class:'two'}, rs, rr), h('div', {class:'two'}, rc, rk), h('div', {class:'two'}, rl, rk2), rl2,
    h('div', {}, h('label', {}, 'Nota breve'), note), h('div', {}, h('label', {}, 'Consigli (un paragrafo per riga)'), cons),
    h('div', {}, h('label', {}, 'Immagine (JPG, PNG o GIF)'), e.img ? h('img', {class:'upimg', src:'/img/' + e.img, alt:''}) : null, file),
    h('div', {class:'row'}, h('button', {class:'btn primary', onclick:async () => {
        const out = {...e, nome:n.value, gruppo:g.value, serie:num(s.value), ripetute:r.value, recupero:num(c.value) ?? 0, carico:num(k.value), etichetta1:l.value, carico2:num(k2.value), etichetta2:l2.value, note:note.value, consigli:cons.value};
        const list = ST.schede[si].esercizi; if (isNew) list.push(out); else list[ei] = out;
        try { await api('/api/schede', {schede:ST.schede}); if (file.files[0]) { const rr2 = await fetch('/api/img/' + e.id, {method:'POST', headers:{'Content-Type':'application/octet-stream'}, body:file.files[0]}); const j = await rr2.json(); if (!rr2.ok) throw new Error(j.error); } closeModal(); await load(); }
        catch(x){ toast(x.message); await load(); editEx(si, isNew ? ST.schede[si].esercizi.length - 1 : ei); }
      }}, 'Salva'), h('button', {class:'btn', onclick:closeModal}, 'Annulla'),
      isNew ? null : h('button', {class:'btn danger', onclick:() => { closeModal(); confirmBox('Eliminare l\'esercizio?', e.nome, 'Elimina', () => { ST.schede[si].esercizi.splice(ei, 1); savePlan(); }); }}, 'Elimina')));
}

/* ---------- finestre ---------- */
function modal(...kids){ $('#modal-box').replaceChildren(...kids); $('#modal').hidden = false; }
function closeModal(){ $('#modal').hidden = true; }
$('#modal').addEventListener('click', e => { if (e.target.id === 'modal') closeModal(); });
function confirmBox(t, p, yes, fn){
  modal(h('h3', {}, t), p ? h('p', {class:'note'}, p) : null, h('div', {class:'row'}, h('button', {class:'btn primary', onclick:() => { closeModal(); fn(); }}, yes), h('button', {class:'btn', onclick:closeModal}, 'Indietro')));
}

load().catch(x => { $('#sub').textContent = x.message; });
setInterval(() => { if (ST && !document.hidden && $('#modal').hidden && !openEx) load().catch(() => {}); }, 60000);
})();
