(() => {
const $ = s => document.querySelector(s);
const MESI = ['gennaio','febbraio','marzo','aprile','maggio','giugno','luglio','agosto','settembre','ottobre','novembre','dicembre'];
const ASK_AFTER_MS = 4 * 60 * 1000;        // dopo quanto tempo, con il buono aperto, chiede se è stato speso
const AWAY_MS = 15 * 1000;                 // se esci dall'app per più di così e torni, chiede se è stato speso
let TABS = [], ST = null, year = null, tab = null, reading = null, askTimer = null, hiddenAt = 0, filter = '';

function h(tag, attrs, ...kids){
  const e = document.createElement(tag);
  for (const [k,v] of Object.entries(attrs||{})){
    if (k === 'class') e.className = v; else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) e.setAttribute(k, v);
  }
  for (const c of kids.flat()) if (c != null && c !== false) e.append(c.nodeType ? c : document.createTextNode(c));
  return e;
}
const money = c => { const a = Math.abs(c), i = String(Math.floor(a/100)).replace(/\B(?=(\d{3})+$)/g,'.'); return i + ',' + String(a % 100).padStart(2,'0') + '\u00a0€'; };
const monthLabel = k => { const [y,m] = k.split('-'); return MESI[+m-1] + ' ' + y; };
const cap = s => s.charAt(0).toUpperCase() + s.slice(1);

async function api(path, data, opts){
  const r = await fetch(path, data === undefined ? {} : {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)});
  const j = await r.json().catch(() => ({error:'Risposta non valida'}));
  if (!r.ok) { const e = new Error(j.error || 'Errore'); e.code = r.status; throw e; }
  return j;
}

/* ---------- accesso ---------- */
async function boot(){
  const me = await api('/api/me');
  if (!me.configured) return gate('setup');
  if (!me.role) return gate('login');
  await load();
}
function gate(mode){
  $('#app').hidden = true; $('#gate').hidden = false; $('#sub').textContent = '';
  const setup = mode === 'setup';
  $('#gate-setup').hidden = !setup; $('#gate-login').hidden = setup;
  $('#gate-title').textContent = setup ? 'Prima configurazione' : 'Accesso';
  $('#gate-go').textContent = setup ? 'Salva e continua' : 'Entra';
  $('#gate-note').textContent = setup ? 'Scegli la password per gestire i buoni (caricarli e abbinarli ai mesi) e il codice da dare a chi li userà.' : '';
  $('#gate-form').dataset.mode = mode; $('#gate-msg').textContent = '';
}
$('#gate-form').addEventListener('submit', async e => {
  e.preventDefault(); const msg = $('#gate-msg'); msg.className = 'msg'; msg.textContent = '';
  try {
    if (e.target.dataset.mode === 'setup') await api('/api/setup', {admin:$('#s-admin').value, viewer:$('#s-viewer').value});
    else await api('/api/login', {code:$('#code').value});
    $('#code').value = $('#s-admin').value = $('#s-viewer').value = '';
    await load();
  } catch(x){ msg.className = 'msg bad'; msg.textContent = x.message; }
});
$('#logout').addEventListener('click', async () => { await api('/api/logout', {}); ST = null; gate('login'); });

/* ---------- dati ---------- */
async function load(){
  try { ST = await api('/api/state' + (year ? '?y=' + year : '')); }
  catch(x){ if (x.code === 401) return gate('login'); throw x; }
  year = ST.summary.year;
  $('#gate').hidden = true; $('#app').hidden = false;
  const admin = ST.role === 'admin';
  const tabs = admin ? [['admin','Gestione'],['now','Da spendere'],['sum','Riepilogo']] : [['now','Da spendere'],['sum','Riepilogo']];
  if (!tab || !tabs.some(t => t[0] === tab)) tab = tabs[0][0];
  TABS = tabs.map(t => t[0]);
  $('#tabs').replaceChildren(...tabs.map(([k,l]) => h('button', {role:'tab', onclick:() => { tab = k; draw(); }}, l)));
  draw();
}
function draw(){
  if (!ST) return;
  $('#tabs').querySelectorAll('button').forEach((b,i) => b.setAttribute('aria-selected', String(TABS[i] === tab)));
  $('#sub').textContent = cap(monthLabel(ST.month));
  $('#v-now').hidden = tab !== 'now'; $('#v-sum').hidden = tab !== 'sum'; $('#v-admin').hidden = tab !== 'admin';
  drawNow(); drawSum(); if (ST.role === 'admin') drawAdmin();
}

/* ---------- buoni del mese ---------- */
function drawNow(){
  $('#now-title').textContent = 'Buoni di ' + monthLabel(ST.month);
  $('#now-list').replaceChildren(...ST.now.map(v => h('div', {class:'vcard'},
    h('div', {}, h('div', {class:'t'}, v.name), v.amount ? h('div', {class:'a'}, money(v.amount)) : null),
    h('button', {class:'btn primary', onclick:() => openReader(v)}, 'Apri'))));
  $('#now-empty').hidden = ST.now.length > 0;
}

/* ---------- lettore + conferma "speso?" ---------- */
function openReader(v){
  reading = v; $('#rd-title').textContent = v.name; $('#rd-frame').src = '/api/pdf/' + v.id;
  const viewer = ST.role === 'viewer';
  $('#rd-spent').hidden = !viewer; $('#rd-spent').textContent = 'Speso';
  $('#reader').hidden = false; document.body.style.overflow = 'hidden';
  if (viewer) armTimer();
}
function closeReader(){
  clearTimeout(askTimer); $('#reader').hidden = true; $('#rd-frame').src = 'about:blank'; reading = null; document.body.style.overflow = '';
}
function armTimer(){ clearTimeout(askTimer); askTimer = setTimeout(() => ask(false), ASK_AFTER_MS); }
function ask(closing){
  if (!reading || !$('#ask').hidden) return;
  const v = reading; clearTimeout(askTimer);
  $('#ask-q').textContent = 'Hai speso «' + v.name + '»?';
  $('#ask').hidden = false; $('#ask-yes').focus();
  const done = async spent => {
    $('#ask').hidden = true;
    $('#ask-yes').onclick = $('#ask-no').onclick = null;
    if (spent) {
      try { await api('/api/spend', {id:v.id}); } catch(x){ alert(x.message); }
      closeReader(); await load();
    } else if (closing) closeReader();
    else armTimer();
  };
  $('#ask-yes').onclick = () => done(true); $('#ask-no').onclick = () => done(false);
}
$('#rd-close').addEventListener('click', () => { if (ST.role === 'viewer') ask(true); else closeReader(); });
$('#rd-spent').addEventListener('click', () => ask(false));
document.addEventListener('visibilitychange', () => {
  if (document.hidden) { hiddenAt = Date.now(); return; }
  if (reading && ST && ST.role === 'viewer' && hiddenAt && Date.now() - hiddenAt > AWAY_MS) ask(false);
  else if (!reading && ST) load().catch(() => {});
  hiddenAt = 0;
});

/* ---------- riepilogo ---------- */
$('#y-prev').addEventListener('click', () => step(-1)); $('#y-next').addEventListener('click', () => step(1));
function step(d){ const ys = ST.years, i = ys.indexOf(year) + d; if (i >= 0 && i < ys.length) { year = ys[i]; load(); } }
function drawSum(){
  const S = ST.summary, T = S.total, ys = ST.years, hasAmt = T.amt > 0;
  $('#y-title').textContent = 'Anno ' + S.year;
  $('#y-prev').disabled = ys.indexOf(year) <= 0; $('#y-next').disabled = ys.indexOf(year) >= ys.length - 1;
  const card = (k, v, s) => h('div', {class:'c'}, h('div', {class:'k'}, k), h('div', {class:'v'}, String(v)), s ? h('div', {class:'s'}, s) : null);
  $('#sum-cards').replaceChildren(card('Buoni', T.n, hasAmt ? money(T.amt) : ''), card('Spesi', T.spent, hasAmt ? money(T.amt_spent) : ''), card('Disponibili', T.avail, hasAmt ? money(T.amt_avail) : ''));
  const head = h('tr', {}, ...['Mese','Buoni','Spesi','Da spendere'].map(t => h('th', {scope:'col'}, t)));
  const rows = S.months.map((m,i) => h('tr', {class:m.now ? 'now' : ''}, h('th', {scope:'row'}, cap(MESI[i])),
    h('td', {}, m.n || h('span', {class:'dim'}, '·')), h('td', {}, m.n ? m.spent : h('span', {class:'dim'}, '·')),
    h('td', {class:m.late ? 'late' : ''}, m.n ? (m.avail + (hasAmt && m.amt_avail ? ' · ' + money(m.amt_avail) : '')) : h('span', {class:'dim'}, '·'))));
  rows.push(h('tr', {class:'tot'}, h('th', {scope:'row'}, 'Totale'), h('td', {}, T.n), h('td', {}, T.spent), h('td', {}, T.avail)));
  $('#sum-table').replaceChildren(h('thead', {}, head), h('tbody', {}, ...rows));
  const late = S.months.reduce((s,m) => s + m.late, 0);
  $('#sum-note').textContent = late ? late + (late === 1 ? ' buono di un mese passato non è stato speso.' : ' buoni di mesi passati non sono stati spesi.') : '';
}

/* ---------- gestione (solo amministratore) ---------- */
function monthOptions(extra){
  const o = [h('option', {value:''}, extra || '— non assegnato —')];
  ST.years.forEach(y => MESI.forEach((n,i) => o.push(h('option', {value:`${y}-${String(i+1).padStart(2,'0')}`}, cap(n) + ' ' + y))));
  return o;
}
function drawAdmin(){
  const keep = $('#up-month').value; $('#up-month').replaceChildren(...monthOptions()); $('#up-month').value = keep || '';
  const f = $('#flt'); f.replaceChildren(h('option', {value:'*'}, 'Tutti'), h('option', {value:'-'}, 'Non assegnati'), ...monthOptions().slice(1)); f.value = filter || '*';
  const list = ST.vouchers.filter(v => (filter || '*') === '*' || (filter === '-' ? !v.month : v.month === filter));
  $('#adm-list').replaceChildren(...list.map(v => {
    const nm = h('input', {type:'text', value:v.name, maxlength:'80', 'aria-label':'Nome del buono'});
    const am = h('input', {type:'text', inputmode:'decimal', value:v.amount ? String(v.amount/100).replace('.',',') : '', placeholder:'Importo € (facoltativo)', 'aria-label':'Importo'});
    const mo = h('select', {'aria-label':'Mese'}, ...monthOptions()); mo.value = v.month;
    const save = async () => { try { await api('/api/update', {id:v.id, name:nm.value, amount:am.value, month:mo.value}); await load(); } catch(x){ alert(x.message); await load(); } };
    nm.addEventListener('change', save); am.addEventListener('change', save); mo.addEventListener('change', save);
    const del = h('button', {class:'btn small danger'}, 'Elimina');
    del.addEventListener('click', async () => {
      if (del.dataset.sure !== '1') { del.dataset.sure = '1'; del.textContent = 'Conferma eliminazione'; setTimeout(() => { del.dataset.sure = ''; del.textContent = 'Elimina'; }, 4000); return; }
      try { await api('/api/delete', {id:v.id}); await load(); } catch(x){ alert(x.message); }
    });
    return h('div', {class:'arow'}, nm, h('div', {class:'two'}, am, mo),
      h('div', {class:'acts'}, h('span', {class:'badge ' + (v.spent ? 'spent' : '')}, v.spent ? 'Speso' : (v.month ? 'Da spendere' : 'Non assegnato')),
        h('button', {class:'btn small', onclick:() => openReader(v)}, 'Apri'),
        v.spent ? h('button', {class:'btn small', onclick: async () => { await api('/api/unspend', {id:v.id}); await load(); }}, 'Rimetti tra i disponibili')
                : h('button', {class:'btn small', onclick: async () => { await api('/api/spend', {id:v.id}); await load(); }}, 'Segna speso'), del));
  }));
  $('#adm-empty').hidden = list.length > 0;
}
$('#flt').addEventListener('change', e => { filter = e.target.value; drawAdmin(); });
$('#up-form').addEventListener('submit', async e => {
  e.preventDefault(); const files = [...$('#up-files').files], msg = $('#up-msg'), go = $('#up-go');
  if (!files.length) { msg.className = 'msg bad'; msg.textContent = 'Scegli almeno un file PDF.'; return; }
  go.disabled = true; let ok = 0; const errs = [];
  for (const [i,f] of files.entries()) {
    msg.className = 'msg'; msg.textContent = `Carico ${i+1} di ${files.length}…`;
    const name = f.name.replace(/\.pdf$/i, '').replace(/[_]+/g, ' ');
    try {
      const r = await fetch('/api/upload?' + new URLSearchParams({name, month:$('#up-month').value}), {method:'POST', headers:{'Content-Type':'application/pdf'}, body:f});
      const j = await r.json().catch(() => ({})); if (!r.ok) throw new Error(j.error || 'Errore');
      ok++;
    } catch(x){ errs.push(f.name + ': ' + x.message); }
  }
  go.disabled = false; $('#up-files').value = '';
  msg.className = errs.length ? 'msg bad' : 'msg ok'; msg.textContent = ok + (ok === 1 ? ' buono caricato.' : ' buoni caricati.') + (errs.length ? ' Non caricati: ' + errs.join('; ') : '');
  await load();
});
$('#codes-form').addEventListener('submit', async e => {
  e.preventDefault(); const msg = $('#codes-msg');
  try { await api('/api/codes', {admin:$('#n-admin').value, viewer:$('#n-viewer').value}); $('#n-admin').value = $('#n-viewer').value = ''; msg.className = 'msg ok'; msg.textContent = 'Codici cambiati.'; }
  catch(x){ msg.className = 'msg bad'; msg.textContent = x.message; }
});

setInterval(() => { if (ST && !document.hidden && !reading && $('#ask').hidden) load().catch(() => {}); }, 60000);
boot().catch(x => { $('#sub').textContent = x.message; });
})();
