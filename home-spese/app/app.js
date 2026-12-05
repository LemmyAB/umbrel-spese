(function(){
"use strict";
var $=function(id){return document.getElementById(id)};
var S={cats:[],pays:[],entries:[],rules:[]};
var cat="",pay="",mode="month",month="",editId="",pending=false,sureId="",sureTimer=null;
var NEW="__new__";
var MN=["Gen","Feb","Mar","Apr","Mag","Giu","Lug","Ago","Set","Ott","Nov","Dic"];

function el(tag,attrs){
  var e=document.createElement(tag);
  if(attrs)for(var k in attrs){if(k==="class")e.className=attrs[k];else if(k==="text")e.textContent=attrs[k];else e.setAttribute(k,attrs[k])}
  for(var i=2;i<arguments.length;i++){var c=arguments[i];if(c!=null)e.append(c)}
  return e;
}
function pad(n){return String(n).padStart(2,"0")}
function todayISO(){var d=new Date();return d.getFullYear()+"-"+pad(d.getMonth()+1)+"-"+pad(d.getDate())}
function eur(n){return n.toLocaleString("it-IT",{minimumFractionDigits:2,maximumFractionDigits:2})+" €"}
function num2(n){return n.toLocaleString("it-IT",{minimumFractionDigits:2,maximumFractionDigits:2})}
function mlabel(ym){var p=ym.split("-");return new Date(+p[0],+p[1]-1,1).toLocaleDateString("it-IT",{month:"long",year:"numeric"})}
function dlabel(iso){var p=iso.split("-");return new Date(+p[0],+p[1]-1,+p[2]).toLocaleDateString("it-IT",{weekday:"short",day:"numeric",month:"short"})}
function say(id,t,k){var m=$(id);m.textContent=t||"";m.className="msg"+(k?" "+k:"")}
function parseAmount(s){
  s=String(s).trim().replace(/\s|€/g,"");
  if(/,/.test(s))s=s.replace(/\./g,"").replace(",",".");
  var n=Number(s);return isFinite(n)&&n>0&&n<1e7?Math.round(n*100)/100:NaN;
}
function lastGet(k){try{return localStorage.getItem(k)||""}catch(e){return ""}}
function lastSet(k,v){try{localStorage.setItem(k,v)}catch(e){}}

async function api(path,body){
  var opt=body===undefined?{credentials:"same-origin"}:{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)};
  var r=await fetch(path,opt),j=null;
  try{j=await r.json()}catch(e){}
  if(r.status===401){showGate("locked");throw new Error("Sblocca con la password.")}
  if(!r.ok)throw new Error((j&&j.error)||"Errore "+r.status);
  return j;
}

/* ---------- accesso ---------- */
function showGate(state){
  $("app").hidden=true;$("gate").hidden=false;
  var isNew=state==="new";
  $("gate-title").textContent=isNew?"Scegli una password":"Sblocca";
  $("gate-hint").textContent=isNew?"Cifra le tue spese. Non si può recuperare: se la perdi, i dati sono persi. Almeno 8 caratteri.":"Inserisci la password per aprire le spese.";
  $("pw2-wrap").hidden=!isNew;$("pw2").required=isNew;
  $("pw").autocomplete=isNew?"new-password":"current-password";
  $("gate-btn").textContent=isNew?"Crea e apri":"Sblocca";
  $("status").textContent="";
  $("gate").dataset.state=state;
}
$("gate-form").addEventListener("submit",async function(ev){
  ev.preventDefault();
  var isNew=$("gate").dataset.state==="new",pw=$("pw").value;
  if(isNew&&pw!==$("pw2").value){say("gate-msg","Le due password non coincidono.","err");return}
  $("gate-btn").disabled=true;say("gate-msg","Un attimo…");
  try{await api(isNew?"/api/setup":"/api/unlock",{password:pw});$("pw").value=$("pw2").value="";say("gate-msg","");await boot()}
  catch(e){say("gate-msg",e.message,"err")}
  $("gate-btn").disabled=false;
});
$("lock").onclick=async function(){try{await api("/api/lock",{})}catch(e){}showGate("locked")};

/* ---------- schede ---------- */
function tab(name){
  ["spese","importa","altro"].forEach(function(t){
    $("v-"+t).hidden=t!==name;$("t-"+t).setAttribute("aria-selected",String(t===name));
  });
  if(name==="altro")drawRules();
  try{history.replaceState(null,"","#"+name)}catch(e){}
}
["spese","importa","altro"].forEach(function(t){$("t-"+t).onclick=function(){tab(t)}});

/* ---------- elenchi di scelta ---------- */
function fillLists(){
  var dl=$("catlist");dl.textContent="";S.cats.forEach(function(c){dl.append(el("option",{value:c}))});
  var pl=$("paylist");pl.textContent="";S.pays.forEach(function(c){pl.append(el("option",{value:c}))});
}
function drawChips(box,list,cur,newLabel,onPick,wrap,input){
  box.textContent="";
  list.concat([NEW]).forEach(function(c){
    var b=el("button",{type:"button","class":"chip",text:c===NEW?newLabel:c,"aria-pressed":String(cur===c)});
    b.onclick=function(){onPick(cur===c?"":c)};
    box.append(b);
  });
  wrap.hidden=cur!==NEW;
}
function drawForm(){
  drawChips($("chips"),S.cats,cat,"+ Nuova",function(v){cat=v;drawForm();if(v===NEW)$("newcat").focus()},$("newcat-wrap"));
  drawChips($("paychips"),S.pays,pay,"+ Nuovo",function(v){pay=v;drawForm();if(v===NEW)$("newpay").focus()},$("newpay-wrap"));
}

/* ---------- riepilogo ---------- */
function period(){return mode==="year"?month.slice(0,4):month}
function inPeriod(){var p=period();return S.entries.filter(function(e){return e.date.slice(0,p.length)===p})}
function cell(tag,txt,cls){var c=el(tag,{text:txt});if(cls)c.className=cls;return c}
function barList(box,list,tot){
  box.textContent="";
  list.forEach(function(q){
    var f=el("div",{"class":"fill"});f.style.width=(q[1]/list[0][1]*100)+"%";
    box.append(el("div",{"class":"bar"},
      el("div",{"class":"t"},el("span",{text:q[0]}),el("span",{"class":"num",text:eur(q[1])+" · "+Math.round(q[1]/tot*100)+"%"})),
      el("div",{"class":"track"},f)));
  });
}
function sortedPairs(o){return Object.keys(o).map(function(k){return [k,o[k]]}).sort(function(a,b){return b[1]-a[1]})}
function drawMonth(){
  var cur=todayISO(),p=period();
  $("m-month").setAttribute("aria-pressed",String(mode==="month"));
  $("m-year").setAttribute("aria-pressed",String(mode==="year"));
  $("mlabel").textContent=mode==="year"?month.slice(0,4):mlabel(month);
  $("next").disabled=(mode==="year"?+p:+p.slice(0,4))>=+cur.slice(0,4)+10;
  $("yearonly").hidden=mode!=="year";
  var rows=inPeriod().sort(function(a,b){return a.date<b.date?1:a.date>b.date?-1:b.ts-a.ts});
  var tot=rows.reduce(function(s,e){return s+e.amount},0);
  var fut=rows.filter(function(e){return e.date>cur}),futTot=fut.reduce(function(s,e){return s+e.amount},0);
  var allFut=rows.length>0&&fut.length===rows.length;
  $("total").textContent=eur(tot);
  var div=p.length===4?(p===cur.slice(0,4)?Math.max(+cur.slice(5,7),1):12):1;
  $("count").textContent=rows.length?rows.length+(rows.length===1?" spesa":" spese")+(allFut?" previste":fut.length?" · di cui "+fut.length+" previste ("+eur(futTot)+")":"")+(mode==="year"?" · media "+eur(tot/div)+" al mese":""):"";
  $("h-month").textContent=allFut?"Riepilogo previsto":"Riepilogo";
  var by={},pb={};
  rows.forEach(function(e){by[e.cat]=(by[e.cat]||0)+e.amount;pb[e.pay]=(pb[e.pay]||0)+e.amount});
  var list=sortedPairs(by);
  barList($("bars"),list,tot);barList($("paybars"),sortedPairs(pb),tot);
  if(mode==="year"){
    var mt=new Array(12).fill(0),grid={};
    rows.forEach(function(e){var m=+e.date.slice(5,7)-1;mt[m]+=e.amount;(grid[e.cat]=grid[e.cat]||new Array(12).fill(0))[m]+=e.amount});
    var mx=Math.max.apply(null,mt.concat([1])),ml=$("mlist");ml.textContent="";
    mt.forEach(function(v,i){
      var f=el("div",{"class":"fill"});f.style.width=(v/mx*100)+"%";
      ml.append(el("div",{"class":"mrow"},el("span",{text:MN[i]+" "+month.slice(2,4)}),el("div",{"class":"track"},f),cell("span",v?eur(v):"–","num")));
    });
    var g=$("grid");g.textContent="";
    var hr=el("tr");hr.append(cell("th","Categoria"));MN.forEach(function(m){hr.append(cell("th",m))});hr.append(cell("th","Totale"));
    g.append(el("thead",null,hr));
    var tb=el("tbody");
    list.forEach(function(q){
      var r=el("tr");r.append(cell("td",q[0]));
      grid[q[0]].forEach(function(v){r.append(cell("td",v?num2(v):"·","num"))});
      r.append(cell("td",num2(q[1]),"num"));tb.append(r);
    });
    g.append(tb);
    var fr=el("tr");fr.append(cell("td","Totale"));
    mt.forEach(function(v){fr.append(cell("td",v?num2(v):"·","num"))});
    fr.append(cell("td",num2(tot),"num"));g.append(el("tfoot",null,fr));
  }
  var ul=$("list");ul.textContent="";
  $("empty").hidden=rows.length>0;
  $("empty").textContent=mode==="year"?"Nessuna spesa in questo anno.":"Nessuna spesa in questo mese. Inserisci la prima qui sopra.";
  rows.forEach(function(e){ul.append(itemLi(e,cur))});
  var top=rows.slice().sort(function(a,b){return b.amount-a.amount}).slice(0,8),tl=$("toplist");tl.textContent="";
  $("top-wrap").hidden=!top.length;
  top.forEach(function(e){tl.append(itemLi(e,cur))});
}
function itemLi(e,cur){
  var sm=el("small",{text:(e.date>cur?"Prevista · ":"")+dlabel(e.date)+(e.pay?" · "+e.pay:"")+(e.note?" · "+e.note:"")});
  var del=el("button",{type:"button","class":sureId===e.id?"sure":"",text:sureId===e.id?"Tocca ancora per eliminare":"Elimina"});
  del.onclick=function(){remove(e.id)};
  var ed=el("button",{type:"button",text:"Modifica"});ed.onclick=function(){startEdit(e)};
  return el("li",{"class":"item"},el("div",{"class":"what"},el("span",{text:e.cat}),sm),el("div",{"class":"amt num",text:eur(e.amount)}),el("div",{"class":"acts"},ed,del));
}
function drawAll(){fillLists();drawForm();drawMonth();$("status").textContent=S.entries.length?"Salvate "+S.entries.length+(S.entries.length===1?" spesa":" spese"):"Ancora nessuna spesa registrata"}

function step(d){
  var p=month.split("-"),y=+p[0],m=+p[1];
  if(mode==="year"){y+=d}else{m+=d;if(m<1){m=12;y--}if(m>12){m=1;y++}}
  if(y>+todayISO().slice(0,4)+10||y<2000)return;
  month=y+"-"+pad(m);drawMonth();
}
$("prev").onclick=function(){step(-1)};
$("next").onclick=function(){step(1)};
$("m-month").onclick=function(){mode="month";drawMonth()};
$("m-year").onclick=function(){mode="year";drawMonth()};

/* ---------- inserimento, modifica, eliminazione ---------- */
function resetForm(){
  editId="";$("amount").value=$("note").value=$("newcat").value=$("newpay").value="";$("date").value=todayISO();
  $("add").textContent="Aggiungi spesa";$("cancel").hidden=true;$("h-new").textContent="Nuova spesa";
}
function startEdit(e){
  editId=e.id;cat=e.cat;pay=e.pay;
  $("amount").value=String(e.amount).replace(".",",");$("date").value=e.date;$("note").value=e.note||"";
  $("add").textContent="Salva modifica";$("cancel").hidden=false;$("h-new").textContent="Modifica spesa";
  drawForm();say("msg","");window.scrollTo({top:0,behavior:"smooth"});$("amount").focus();
}
$("cancel").onclick=function(){resetForm();say("msg","")};
async function remove(id){
  if(sureId!==id){sureId=id;clearTimeout(sureTimer);sureTimer=setTimeout(function(){sureId="";drawMonth()},4000);drawMonth();return}
  sureId="";clearTimeout(sureTimer);
  try{S=await api("/api/delete",{id:id});drawAll();say("msg","Spesa eliminata.","ok")}catch(e){say("msg",e.message,"err")}
}
$("f").addEventListener("submit",async function(ev){
  ev.preventDefault();
  if(pending)return;
  var amount=parseAmount($("amount").value);
  if(isNaN(amount)){say("msg","Scrivi un importo maggiore di zero, per esempio 12,50.","err");$("amount").focus();return}
  var c=cat===NEW?$("newcat").value.trim():cat;
  if(!c){say("msg","Scegli una categoria o creane una nuova.","err");return}
  var pm=pay===NEW?$("newpay").value.trim():pay;
  if(!pm){say("msg","Scegli come hai pagato o aggiungi un nuovo metodo.","err");return}
  var date=$("date").value||todayISO(),wasEdit=!!editId;
  pending=true;$("add").disabled=true;say("msg","Salvo…");
  try{
    S=await api(editId?"/api/update":"/api/add",{id:editId,date:date,amount:amount,cat:c,pay:pm,note:$("note").value});
    lastSet("spese-pay",pm);month=date.slice(0,7);
    cat=cat===NEW?c:cat;pay=pm;resetForm();drawAll();
    say("msg",wasEdit?"Modifica salvata.":eur(amount)+" in "+c+" ("+pm+") aggiunti.","ok");
    if(!wasEdit)$("amount").focus();
  }catch(e){say("msg",e.message,"err")}
  pending=false;$("add").disabled=false;
});

/* ---------- regole e password ---------- */
var undoId="",undoTimer=null;
function drawImports(){
  var ul=$("imports");ul.textContent="";
  var list=S.imports||[];
  $("imports-empty").hidden=list.length>0;
  list.forEach(function(g){
    var when=g.ts?new Date(g.ts).toLocaleDateString("it-IT",{day:"numeric",month:"short",year:"numeric"}):"";
    var b=el("button",{type:"button","class":undoId===g.id?"sure":"",text:undoId===g.id?"Tocca ancora per annullare":"Annulla importazione"});
    b.onclick=async function(){
      if(undoId!==g.id){undoId=g.id;clearTimeout(undoTimer);undoTimer=setTimeout(function(){undoId="";drawImports()},4000);drawImports();return}
      undoId="";
      try{S=await api("/api/import/undo",{id:g.id});drawAll();drawImports()}catch(e){say("imports-msg",e.message,"err")}
    };
    ul.append(el("li",{"class":"rule"},el("span",{text:(g.name||"Importazione")+" · "+(when?when+" · ":"")+g.count+(g.count===1?" spesa":" spese")+" · "+eur(g.total)+(g.pay?" · "+g.pay:"")}),b));
  });
}
var mgSel=[],mgSure="",mgTimer=null;
function drawMerge(){
  var cnt={};S.entries.forEach(function(e){cnt[e.cat]=(cnt[e.cat]||0)+1});
  mgSel=mgSel.filter(function(c){return S.cats.indexOf(c)>=0});
  var box=$("mg-chips");box.textContent="";
  S.cats.forEach(function(c){
    var b=el("button",{type:"button","class":"chip",text:c+(cnt[c]?" ("+cnt[c]+")":""),"aria-pressed":String(mgSel.indexOf(c)>=0)});
    b.onclick=function(){
      var i=mgSel.indexOf(c);
      if(i>=0)mgSel.splice(i,1);else{mgSel.push(c);if(mgSel.length>2)mgSel.shift()}
      mgSure="";say("mg-msg","");drawMerge();
    };
    box.append(b);
  });
  var act=$("mg-act");act.textContent="";act.hidden=mgSel.length!==2;
  if(mgSel.length!==2)return;
  mgSel.forEach(function(keep,i){
    var other=mgSel[1-i],sure=mgSure===keep;
    var b=el("button",{type:"button","class":sure?"btn sure":"btn",text:sure?"Tocca ancora per unire «"+other+"» in «"+keep+"»":"Unisci tenendo «"+keep+"»"});
    b.onclick=async function(){
      if(mgSure!==keep){mgSure=keep;clearTimeout(mgTimer);mgTimer=setTimeout(function(){mgSure="";drawMerge()},5000);drawMerge();return}
      mgSure="";
      try{
        var r=await api("/api/cat/merge",{from:other,to:keep});S=r;mgSel=[];
        drawAll();drawMerge();
        say("mg-msg","Fatto: "+r.merged+(r.merged===1?" spesa passata":" spese passate")+" da «"+other+"» a «"+keep+"».","ok");
      }catch(e){say("mg-msg",e.message,"err")}
    };
    act.append(b);
  });
}
function drawRules(){drawImports();drawMerge();
  var ul=$("rules");ul.textContent="";
  $("rules-empty").hidden=S.rules.length>0;
  S.rules.slice().sort(function(a,b){return a.match<b.match?-1:1}).forEach(function(r){
    var b=el("button",{type:"button",text:"Elimina"});
    b.onclick=async function(){try{S=await api("/api/rule/delete",{match:r.match});drawRules()}catch(e){}};
    ul.append(el("li",{"class":"rule"},el("span",{text:r.match+" → "+(r.cat==="__ignora__"?"ignora sempre":r.cat)}),b));
  });
}
$("pwf").addEventListener("submit",async function(ev){
  ev.preventDefault();
  try{await api("/api/password",{old:$("pw-old").value,"new":$("pw-new").value});$("pw-old").value=$("pw-new").value="";say("pw-msg","Password cambiata.","ok")}
  catch(e){say("pw-msg",e.message,"err")}
});

/* ---------- importazione estratto conto ---------- */
var IM=null;
function b64(buf){var s="",a=new Uint8Array(buf),n=0x8000;for(var i=0;i<a.length;i+=n)s+=String.fromCharCode.apply(null,a.subarray(i,i+n));return btoa(s)}
function fillYears(){
  var sel=$("imp-year"),y=new Date().getFullYear();sel.textContent="";
  sel.append(el("option",{value:"all",text:"Tutti"}));
  for(var i=y+1;i>=y-5;i--)sel.append(el("option",{value:String(i),text:String(i)}));
  sel.value=String(y);
}
async function impParse(sign){
  say("imp-msg","Leggo il file…");
  try{
    var r=await api("/api/import/parse",{name:IM.name,b64:IM.b64,sign:sign||undefined});
    IM.rows=r.rows;IM.info=r.info;S.cats=r.cats;S.pays=r.pays;fillLists();
    IM.rows.forEach(function(x){x.ign=x.cat==="__ignora__";x.val=x.ign?"":(x.cat||"");x.manual=false;x.chk=!x.ign;x.ignNew=false});
    $("imp-sign").value=r.info.sign;say("imp-msg","");$("imp-prev").hidden=false;impDraw();
  }catch(e){IM.rows=null;$("imp-prev").hidden=true;say("imp-msg",e.message,"err")}
}
$("imp-file").addEventListener("change",async function(){
  var f=this.files[0];if(!f)return;
  if(f.size>6*2**20){say("imp-msg","File troppo grande (massimo 6 MB).","err");return}
  IM={name:f.name,b64:b64(await f.arrayBuffer()),rows:null,info:null};
  impParse();
});
$("imp-sign").onchange=function(){if(IM)impParse(this.value)};
$("imp-year").onchange=function(){if(IM&&IM.rows)impDraw()};
$("imp-remember").onchange=function(){};
function impVisible(){
  var y=$("imp-year").value;
  return IM.rows.filter(function(r){return r.kind==="U"&&(y==="all"||r.date.slice(0,4)===y)});
}
function impDraw(){
  var vis=impVisible(),y=$("imp-year").value;
  var credRows=IM.rows.filter(function(r){return r.kind==="E"&&(y==="all"||r.date.slice(0,4)===y)});
  var cred=credRows.length;IM.credTot=credRows.reduce(function(s,r){return s+r.amount},0);
  var dups=vis.filter(function(r){return r.dup}).length;
  var ul=$("imp-list");ul.textContent="";
  vis.sort(function(a,b){
    var ta=(!a.dup&&!a.val)?0:1,tb=(!b.dup&&!b.val)?0:1;
    ta=(!a.dup&&!a.ign&&!a.val)?0:(a.ign?2:1);tb=(!b.dup&&!b.ign&&!b.val)?0:(b.ign?2:1);
    return ta-tb||(a.date<b.date?1:a.date>b.date?-1:0);
  });
  vis.forEach(function(r){
    var li=el("li",{"class":"imp"+(r.dup?" dup":"")+(r.ign?" dup":"")+(!r.dup&&!r.ign&&r.chk&&!r.val.trim()?" todo":"")});
    var cb=el("input",{type:"checkbox","aria-label":"Importa questa spesa"});cb.checked=r.chk&&!r.dup;cb.disabled=r.dup;
    if(r.ign)cb.checked=false;
    cb.onchange=function(){r.chk=cb.checked;if(r.ign&&cb.checked){r.ign=false;r.ignNew=false;impDraw();return}impSummary()};
    li.append(el("div",{"class":"line"},cb,el("div",{"class":"d"},el("span",{text:r.desc||"(senza descrizione)"}),el("small",{text:dlabel(r.date)+(r.dup?" · già presente":"")+(r.ign?" · ignorata (addebito cumulativo già nel dettaglio della carta). Spunta per importarla.":"")})),el("div",{"class":"num",text:eur(r.amount)})));
    if(!r.dup&&!r.ign){
      var inp=el("input",{type:"text",list:"catlist",placeholder:"Categoria",maxlength:"60","aria-label":"Categoria di "+(r.desc||"questa spesa")});
      inp.value=r.val;
      inp.oninput=function(){r.val=inp.value;r.manual=true;li.classList.toggle("todo",r.chk&&!inp.value.trim());impSummary()};
      inp.onchange=function(){
        var v=inp.value.trim();
        if(v&&r.key){IM.rows.forEach(function(o){if(o!==r&&o.key===r.key&&!o.dup&&!o.manual){o.val=v}});impDraw()}
      };
      var ig=el("button",{type:"button","class":"link",text:"Ignora sempre (non è una spesa nuova)"});
      ig.onclick=function(){IM.rows.forEach(function(o){if(o.key===r.key&&!o.dup){o.ign=true;o.chk=false;o.ignNew=true}});impDraw()};
      li.append(inp,ig);
    }
    ul.append(li);
  });
  IM.vis=vis;IM.cred=cred;IM.dups=dups;
  impSummary();
}
function impSummary(){
  var vis=IM.vis,chosen=vis.filter(function(r){return !r.dup&&!r.ign&&r.chk}),todo=chosen.filter(function(r){return !r.val.trim()}).length;
  var nign=vis.filter(function(r){return r.ign&&!r.dup}).length,newIgn=vis.filter(function(r){return r.ignNew});
  var tot=chosen.reduce(function(s,r){return s+r.amount},0);
  $("imp-sum").textContent=vis.length+" spese nel file"+(IM.dups?" · "+IM.dups+" già presenti":"")+(nign?" · "+nign+" ignorate":"")+(IM.cred?" · "+IM.cred+" accrediti ignorati ("+eur(IM.credTot)+")":"")+" · da classificare: "+todo;
  var b=$("imp-go");b.disabled=(!chosen.length&&!newIgn.length)||todo>0;
  b.textContent=todo>0?"Classifica ancora "+todo+(todo===1?" spesa":" spese"):chosen.length?"Importa "+chosen.length+(chosen.length===1?" spesa":" spese")+" ("+eur(tot)+")":newIgn.length?"Salva la regola «ignora»":"Niente da importare";
}
$("imp-go").onclick=async function(){
  var pm=$("imp-pay").value.trim();
  if(!pm){say("imp-msg2","Scrivi come hai pagato (per esempio Carta).","err");return}
  var rem=$("imp-remember").checked;
  var ignore=[],seenK={};IM.vis.forEach(function(r){if(r.ignNew&&!seenK[r.key]){seenK[r.key]=1;ignore.push(r.desc)}});
  var rows=IM.vis.filter(function(r){return !r.dup&&!r.ign&&r.chk}).map(function(r){return {date:r.date,amount:r.amount,desc:r.desc,h:r.h,cat:r.val.trim(),remember:rem&&(r.manual||!r.cat)}});
  $("imp-go").disabled=true;say("imp-msg2","Importo…");
  try{
    var r=await api("/api/import/commit",{pay:pm,rows:rows,ignore:ignore,name:IM.name});
    S=r;lastSet("spese-pay",pm);
    var last=rows.map(function(x){return x.date}).sort().pop();if(last)month=last.slice(0,7);
    IM=null;$("imp-file").value="";$("imp-prev").hidden=true;say("imp-msg2","");
    drawAll();tab("spese");say("msg","Importate "+r.added+" spese"+(r.skipped?" ("+r.skipped+" erano già presenti)":"")+".","ok");
  }catch(e){say("imp-msg2",e.message,"err");$("imp-go").disabled=false}
};

/* ---------- avvio ---------- */
async function boot(){
  try{S=await api("/api/data")}catch(e){return}
  $("gate").hidden=true;$("app").hidden=false;
  pay=lastGet("spese-pay");if(S.pays.indexOf(pay)<0)pay="";
  month=month||todayISO().slice(0,7);
  resetForm();fillYears();drawAll();
  var h=(location.hash||"").slice(1);tab(["importa","altro"].indexOf(h)>=0?h:"spese");
}
(async function(){
  month=todayISO().slice(0,7);
  var st="locked";
  try{var r=await fetch("/api/status",{credentials:"same-origin"});st=(await r.json()).state}
  catch(e){$("status").textContent="Non riesco a raggiungere il server.";return}
  if(st==="open")boot();else showGate(st);
})();
})();
