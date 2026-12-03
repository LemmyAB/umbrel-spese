(function(){
"use strict";
var $=function(id){return document.getElementById(id)};
var D=null,timer=null;
function el(tag,attrs){
  var e=document.createElement(tag);
  if(attrs)for(var k in attrs){if(k==="class")e.className=attrs[k];else if(k==="text")e.textContent=attrs[k];else e.setAttribute(k,attrs[k])}
  for(var i=2;i<arguments.length;i++){var c=arguments[i];if(c!=null)e.append(c)}
  return e;
}
function say(id,t,k){var m=$(id);m.textContent=t||"";m.className="msg"+(k?" "+k:"")}
async function api(path,body){
  var opt=body===undefined?{credentials:"same-origin"}:{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)};
  var r=await fetch(path,opt),j=null;
  try{j=await r.json()}catch(e){}
  if(r.status===401){showGate("locked");throw new Error("Sblocca con la password.")}
  if(!r.ok)throw new Error((j&&j.error)||"Errore "+r.status);
  return j;
}
function showGate(state){
  clearInterval(timer);
  $("app").hidden=true;$("gate").hidden=false;
  var isNew=state==="new";
  $("gate-title").textContent=isNew?"Scegli una password":"Sblocca";
  $("gate-hint").textContent=isNew?"Cifra i dati degli avvisi (chiavi pubbliche, accesso al nodo, bot Telegram). Non si può recuperare: se la perdi, devi reinserire tutto. Almeno 8 caratteri.":"Inserisci la password per riavviare gli avvisi.";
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

function when(ts){return ts?new Date(ts*1000).toLocaleString("it-IT",{day:"numeric",month:"short",hour:"2-digit",minute:"2-digit"}):"—"}
function render(){
  var s=D.status,pill=$("st-pill");
  pill.textContent=s.state;pill.className="pill "+(s.state==="attivo"?"ok":(s.state==="bloccato"||s.state==="in attesa"||s.state==="scansione iniziale"||s.state==="da configurare"?"":"bad"));
  $("st-detail").textContent=s.detail||"";
  var kv=$("st-list");kv.replaceChildren();
  function row(k,v){kv.append(el("dt",{text:k}),el("dd",{text:String(v)}))}
  row("Ultimo controllo",when(s.checked));
  row("Blocco controllato",s.height==null?"—":s.height);
  row("Blocco del nodo",s.tip==null?"—":s.tip);
  row("Mempool",s.mempool);
  row("Output osservati",s.utxos);
  row("Saldo osservato",(s.balance||0).toFixed(8)+" BTC");
  row("Ultimo avviso",s.last_alert?when(s.last_alert.ts)+" · "+s.last_alert.text:"nessuno");
  if(D.node){$("n-host").value=D.node.host;$("n-port").value=D.node.port;$("n-user").value=D.node.user;$("n-pass").placeholder=D.node.has_password?"(salvata: lascia vuoto per non cambiarla)":""}
  var w=$("wallets");w.replaceChildren();
  if(!D.wallets.length)w.append(el("p",{class:"sub",text:"Nessun wallet ancora."}));
  D.wallets.forEach(function(x){
    var b=el("button",{class:"small danger",type:"button",text:"Scollega"});
    var armed=false;
    b.onclick=async function(){
      if(!armed){armed=true;b.textContent="Conferma";setTimeout(function(){armed=false;b.textContent="Scollega"},4000);return}
      try{D=await api("/api/wallet/delete",{name:x.name});render()}catch(e){say("m-wallet",e.message,"err")}
    };
    w.append(el("div",{class:"item"},el("span",{text:x.name+" ("+x.key+")"}),b));
  });
  var t=D.tg;
  $("tg-state").textContent=!t.has_token?"Bot non collegato.":(t.has_chat?"Collegato al bot @"+t.bot+".":"Bot @"+t.bot+" salvato: ora scrivigli /start su Telegram e premi «Collega la mia chat».");
}
async function refresh(){try{D=await api("/api/data");render()}catch(e){}}
async function boot(){
  var st=await api("/api/status");
  if(st.state!=="open"){showGate(st.state);return}
  $("gate").hidden=true;$("app").hidden=false;
  await refresh();
  clearInterval(timer);timer=setInterval(refresh,10000);
}
$("f-node").addEventListener("submit",async function(ev){
  ev.preventDefault();say("m-node","Provo il collegamento…");
  try{
    D=await api("/api/node",{host:$("n-host").value,port:$("n-port").value,user:$("n-user").value,password:$("n-pass").value});
    $("n-pass").value="";say("m-node",D.info,"ok");render();
  }catch(e){say("m-node",e.message,"err")}
});
$("f-wallet").addEventListener("submit",async function(ev){
  ev.preventDefault();say("m-wallet","");
  try{D=await api("/api/wallet/add",{name:$("w-name").value,key:$("w-key").value});$("w-name").value=$("w-key").value="";say("m-wallet","Aggiunto. La prima scansione può durare qualche minuto.","ok");render()}
  catch(e){say("m-wallet",e.message,"err")}
});
$("f-bulk").addEventListener("submit",async function(ev){
  ev.preventDefault();say("m-bulk","");
  try{D=await api("/api/wallet/bulk",{text:$("w-bulk").value});$("w-bulk").value="";say("m-bulk",D.info,"ok");render()}
  catch(e){say("m-bulk",e.message,"err")}
});
$("f-tg").addEventListener("submit",async function(ev){
  ev.preventDefault();say("m-tg","");
  try{D=await api("/api/tg/token",{token:$("t-token").value});$("t-token").value="";say("m-tg","Bot salvato.","ok");render()}
  catch(e){say("m-tg",e.message,"err")}
});
$("tg-chat").onclick=async function(){
  say("m-tg","Cerco il tuo messaggio…");
  try{D=await api("/api/tg/chat",{});say("m-tg","Collegato: ti ho scritto un messaggio su Telegram.","ok");render()}catch(e){say("m-tg",e.message,"err")}
};
$("tg-test").onclick=async function(){
  say("m-tg","Invio…");
  try{await api("/api/tg/test",{});say("m-tg","Messaggio di prova inviato.","ok")}catch(e){say("m-tg",e.message,"err")}
};
$("rescan").onclick=async function(){
  try{D=await api("/api/rescan",{});say("m-other","Scansione in programma: parte entro pochi secondi.","ok");render()}catch(e){say("m-other",e.message,"err")}
};
$("f-pass").addEventListener("submit",async function(ev){
  ev.preventDefault();
  try{await api("/api/password",{old:$("p-old").value,new:$("p-new").value});$("p-old").value=$("p-new").value="";say("m-other","Password cambiata.","ok")}
  catch(e){say("m-other",e.message,"err")}
});
$("show-secrets").addEventListener("change",function(){["n-pass","t-token"].forEach(function(id){$(id).classList.toggle("show",$("show-secrets").checked)})});
boot().catch(function(){showGate("locked")});
})();
