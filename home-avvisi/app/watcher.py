"""Il controllo vero e proprio: mempool ogni pochi secondi, blocchi come rete di sicurezza, avviso su Telegram."""
import json
import threading
import time
import urllib.parse
import urllib.request

import nodeapi

TICK = 20                  # secondi tra un controllo e l'altro
MAX_CATCHUP = 2000         # blocchi arretrati controllati dopo uno spegnimento
DOWN_ALERT = 600           # nodo irraggiungibile da tanti secondi -> avviso
KEEP_ALERTED = 300


def tg_call(token, method, params=None, timeout=20):
    data = urllib.parse.urlencode(params or {}).encode()
    req = urllib.request.Request("https://api.telegram.org/bot%s/%s" % (token, method), data=data)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            j = json.loads(r.read().decode())
    except Exception as e:
        raise RuntimeError("Telegram non raggiungibile o token non valido (%s)." % type(e).__name__)
    if not j.get("ok"):
        raise RuntimeError(j.get("description", "errore Telegram"))
    return j["result"]


def msg_spend(ev, where):
    net = round(ev["speso"] - ev["ritorno"], 8)
    return ("⚠️ Bitcoin: un indirizzo del wallet «%s» sta SPENDENDO (%s).\n"
            "Usciti dagli indirizzi: %.8f BTC, tornati ai tuoi indirizzi (resto): %.8f BTC, uscita netta: %.8f BTC.\n"
            "Transazione: %s\nSe non sei stato tu, muovi subito i fondi rimasti."
            % (ev["wallet"] or "?", where, ev["speso"], ev["ritorno"], net, ev["txid"]))


class Watcher:
    def __init__(self, vault, send=None, now=time.time):
        self.V = vault
        self.send_fn = send            # send(testo) per i test; altrimenti Telegram dai dati cifrati
        self.now = now
        self.status = dict(state="bloccato", detail="", node_ok=None, height=None, tip=None, mempool="?", utxos=0, balance=0.0,
                           checked=None, last_alert=None)
        self.addrs, self.addr_keys = {}, None
        self.down_since, self.down_sent = None, False
        self.lock = threading.RLock()      # solo per modifiche rapide ai dati (mai durante chiamate lunghe al nodo)
        self.run = threading.Lock()        # un solo giro di controllo alla volta
        self.gen = 0                       # cambia quando i wallet cambiano: scarta una scansione ormai superata

    # ---- invio ----
    def send(self, text):
        if self.send_fn:
            return self.send_fn(text)
        tg = self.V.data.get("tg") or {}
        if not (tg.get("token") and tg.get("chat")):
            raise RuntimeError("Telegram non collegato.")
        tg_call(tg["token"], "sendMessage", dict(chat_id=tg["chat"], text=text))

    def alert(self, text):
        self.send(text)
        with self.lock:
            self.V.data["state"]["last_alert"] = dict(ts=int(self.now()), text=text.split("\n")[0])
            self.status["last_alert"] = self.V.data["state"]["last_alert"]

    # ---- nodo e indirizzi ----
    def node(self):
        c = self.V.data.get("node")
        return nodeapi.Node(c["host"], c["port"], c["user"], c["password"], c.get("scheme", "http")) if c else None

    def refresh_addrs(self, node):
        wallets = list(self.V.data["wallets"])
        keys = tuple(w["key"] for w in wallets)
        if keys == self.addr_keys:
            return
        out = {}
        for w in wallets:
            for a, (s, ch, i) in nodeapi.derive(node, w["key"]).items():
                out.setdefault(a, (s, ch, i, w["name"]))
        self.addrs, self.addr_keys = out, keys

    def initial_scan(self, node):
        st = self.V.data["state"]
        gen = self.gen
        self.status.update(state="scansione iniziale", detail="Scansione dei tuoi indirizzi sul nodo: puo durare qualche minuto.")
        objs = []
        for w in self.V.data["wallets"]:
            objs += nodeapi.scan_objects(node, w["key"])
        res = node.rpc("scantxoutset", ["start", objs], timeout=3600)
        if gen != self.gen:
            return
        if not res.get("success"):
            raise RuntimeError("Scansione non riuscita (ne e in corso un'altra?): riprovo.")
        utxos = {}
        for u in res.get("unspents", []):
            a = nodeapi.address_from_script(u.get("scriptPubKey"))
            ws = self.V.data["wallets"]
            name = self.addrs[a][3] if a in self.addrs else (ws[0]["name"] if len(ws) == 1 else "")
            utxos["%s:%s" % (u["txid"], u["vout"])] = [float(u["amount"]), a or "?", name]
        with self.lock:
            if gen != self.gen:                  # nel frattempo i wallet sono cambiati: questa scansione non vale piu
                return
            st["utxos"], st["height"] = utxos, int(res["height"])
            st.setdefault("alerted", [])
            self.V.save()

    # ---- un giro di controllo ----
    def tick(self):
        if not self.run.acquire(blocking=False):      # un giro e gia in corso (magari la scansione iniziale)
            return
        try:
            return self._tick()
        finally:
            self.run.release()

    def _tick(self):
        V = self.V
        if not V.is_open():
            self.status.update(state="bloccato", detail="Apri l'app e inserisci la password per riavviare gli avvisi.")
            return
        node = self.node()
        if not node or not V.data["wallets"]:
            self.status.update(state="da configurare", detail="Manca il nodo o almeno un wallet.")
            return
        if not (V.data.get("tg") or {}).get("chat") and not self.send_fn:
            self.status.update(state="da configurare", detail="Collega Telegram: senza non posso avvisarti.")
            return
        try:
            tip = node.rpc("getblockcount")
            info = node.rpc("getblockchaininfo")
        except RuntimeError as e:
            self.node_down(str(e))
            return
        self.node_up()
        self.status.update(node_ok=True, tip=tip)
        if info.get("initialblockdownload"):
            self.status.update(state="in attesa", detail="Il nodo non ha ancora finito di sincronizzarsi.")
            return
        st = V.data["state"]
        try:
            self.refresh_addrs(node)
            if st.get("height") is None or "utxos" not in st:
                self.initial_scan(node)
                if st.get("height") is None or "utxos" not in st:
                    return                       # scansione scartata: si rifa al prossimo giro
            self.blocks(node, tip)
            self.mempool(node)
        except RuntimeError as e:
            self.status.update(state="errore", detail=str(e))
            return
        ut = st["utxos"]
        self.status.update(state="attivo", detail="", height=st["height"], utxos=len(ut), balance=round(sum(v[0] for v in ut.values()), 8),
                           checked=int(self.now()), last_alert=st.get("last_alert"))

    def node_down(self, why):
        self.status.update(state="nodo non raggiungibile", detail=why, node_ok=False)
        if self.down_since is None:
            self.down_since = self.now()
        if not self.down_sent and self.now() - self.down_since >= DOWN_ALERT:
            try:
                self.send("⚠️ Bitcoin: il nodo non e raggiungibile da %d minuti: gli avvisi sono fermi finche non torna." % (DOWN_ALERT // 60))
                self.down_sent = True
            except RuntimeError:
                pass

    def node_up(self):
        if self.down_sent:
            try:
                self.send("✅ Bitcoin: il nodo e di nuovo raggiungibile, gli avvisi sono ripartiti.")
            except RuntimeError:
                pass
        self.down_since, self.down_sent = None, False

    def blocks(self, node, tip):
        st = self.V.data["state"]
        last = st["height"]
        if tip <= last:
            return
        if tip - last > MAX_CATCHUP:
            self.send("⚠️ Bitcoin: gli avvisi sono rimasti fermi per %d blocchi: rifaccio la scansione completa." % (tip - last))
            with self.lock:
                st.pop("utxos", None)
                st["height"] = None
            self.initial_scan(node)
            return
        gen = self.gen
        for h in range(last + 1, tip + 1):
            blk = node.rpc("getblock", [node.rpc("getblockhash", [h]), 3], timeout=300)
            spends, recv = nodeapi.analyze_block(blk, self.addrs)
            alerted = st.setdefault("alerted", [])
            for ev in spends:
                if ev["txid"] not in alerted:
                    self.alert(msg_spend(ev, "confermata nel blocco %d" % h))
                    with self.lock:
                        alerted.append(ev["txid"])
            with self.lock:
                if gen != self.gen or "utxos" not in st:
                    return                       # wallet cambiati durante il giro: si riparte
                for ev in spends:
                    for op in ev["outpoints"]:
                        st["utxos"].pop(op, None)
                for op, (val, a) in recv.items():
                    st["utxos"][op] = [val, a, self.addrs[a][3]]
                del alerted[:-KEEP_ALERTED]
                st["height"] = h
                self.V.save()

    def mempool(self, node):
        st = self.V.data["state"]
        with self.lock:
            ut = dict(st.get("utxos") or {})
        if not ut:
            self.status["mempool"] = "ok"
            return
        ops_ = list(ut)
        found = {}
        try:
            for i in range(0, len(ops_), 500):
                res = node.rpc("gettxspendingprevout", [[dict(txid=o.split(":")[0], vout=int(o.split(":")[1])) for o in ops_[i:i + 500]]])
                for r in res:
                    if r.get("spendingtxid"):
                        found.setdefault(r["spendingtxid"], []).append("%s:%s" % (r["txid"], r["vout"]))
        except RuntimeError as e:
            self.status["mempool"] = "non disponibile (%s)" % e
            return
        self.status["mempool"] = "ok"
        alerted = st.setdefault("alerted", [])
        for txid, mine in found.items():
            if txid in alerted:
                continue
            try:
                tx = node.rpc("getrawtransaction", [txid, True])
            except RuntimeError:
                continue
            names = {ut[o][2] for o in mine if o in ut}
            speso = round(sum(ut[o][0] for o in mine if o in ut), 8)
            back = 0.0
            for o in tx.get("vout", []):
                a = o.get("scriptPubKey", {}).get("address")
                if a in self.addrs:
                    back += float(o["value"])
            ev = dict(txid=txid, wallet=", ".join(sorted(n for n in names if n)), speso=speso, ritorno=round(back, 8))
            self.alert(msg_spend(ev, "in attesa di conferma"))
            with self.lock:
                alerted.append(txid)
                del alerted[:-KEEP_ALERTED]
                self.V.save()

    def rescan(self):
        """Rifai la scansione (wallet aggiunti o tolti): non aspetta mai il giro in corso."""
        with self.lock:
            self.gen += 1
            st = self.V.data["state"]
            st.pop("utxos", None)
            st["height"] = None
            self.addr_keys = None
            self.V.save()
        try:                                       # se sta girando la scansione vecchia, la interrompe: si riparte subito
            n = self.node()
            if n:
                n.rpc("scantxoutset", ["abort"], timeout=10)
        except Exception:
            pass

    def loop(self):
        while True:
            try:
                self.tick()
            except Exception as e:             # qualunque errore imprevisto: riprovo al giro dopo
                self.status.update(state="errore", detail=str(e)[:200])
            time.sleep(TICK)
