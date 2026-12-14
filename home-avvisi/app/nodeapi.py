"""Parlare con il tuo nodo Bitcoin Core e riconoscere i tuoi indirizzi. Solo chiavi pubbliche (xpub/ypub/zpub)."""
import base64
import http.client
import hashlib
import json
import urllib.error
import urllib.request

RANGE = 300
SCRIPTS_FOR_XPUB = ("pkh", "wpkh", "sh(wpkh", "tr")     # una xpub puo nascondere qualunque tipo: li controlliamo tutti

B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
XPUB = bytes.fromhex("0488b21e")
# versione -> (script, nome). Le versioni «multisig» (Ypub, Zpub) e testnet non sono supportate.
PUB = {"0488b21e": "pkh", "049d7cb2": "sh(wpkh", "04b24746": "wpkh"}
PRIV = ("xprv", "yprv", "zprv", "tprv", "uprv", "vprv", "Yprv", "Zprv")
RANGE = 300


def b58decode_check(s):
    n = 0
    for ch in s:
        n = n * 58 + B58.index(ch)
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    raw = b"\0" * (len(s) - len(s.lstrip("1"))) + raw
    if len(raw) < 5 or hashlib.sha256(hashlib.sha256(raw[:-4]).digest()).digest()[:4] != raw[-4:]:
        raise ValueError("Chiave non valida (controllo di errore fallito): ricontrolla di averla copiata tutta.")
    return raw[:-4]


def b58encode_check(payload):
    raw = payload + hashlib.sha256(hashlib.sha256(payload).digest()).digest()[:4]
    n = int.from_bytes(raw, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = B58[r] + out
    return "1" * (len(raw) - len(raw.lstrip(b"\0"))) + out


def parse_key(key):
    """-> (xpub, tipo di script). Rifiuta chiavi private e formati non supportati."""
    key = key.strip()
    if key.startswith(PRIV):
        raise ValueError("Questa è una chiave PRIVATA: non inserirla mai qui. Serve la chiave pubblica (xpub/ypub/zpub).")
    if not key[:4] in ("xpub", "ypub", "zpub"):
        raise ValueError("Formato non supportato: servono chiavi che iniziano con xpub, ypub o zpub "
                         "(in Electrum: Wallet → Informazioni → Chiave pubblica master).")
    payload = b58decode_check(key)
    ver = payload[:4].hex()
    if ver not in PUB or len(payload) != 78:
        raise ValueError("Formato della chiave non riconosciuto.")
    return b58encode_check(XPUB + payload[4:]), PUB[ver]




_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Node:
    def __init__(self, host, port, user, password, scheme="http", timeout=60):
        self.url = "%s://%s:%s/" % (scheme, host, port)
        self.auth = "Basic " + base64.b64encode(("%s:%s" % (user, password)).encode()).decode()
        self.timeout = timeout

    def rpc(self, method, params=None, timeout=None):
        body = json.dumps({"jsonrpc": "1.0", "id": "avvisi", "method": method, "params": params or []}).encode()
        req = urllib.request.Request(self.url, body, {"Authorization": self.auth, "Content-Type": "application/json"})
        try:
            with _DIRECT.open(req, timeout=timeout or self.timeout) as r:
                j = json.load(r)
        except urllib.error.HTTPError as e:
            try:
                j = json.load(e)
            except Exception:
                raise RuntimeError("Il nodo ha risposto con errore %s (credenziali o permessi RPC?)" % e.code)
        except (urllib.error.URLError, OSError, http.client.HTTPException, ValueError) as e:      # anche risposte troncate (IncompleteRead)
            raise RuntimeError("Non riesco a raggiungere il nodo (%s). E acceso? Tailscale e connesso?" % e)
        if j.get("error"):
            raise RuntimeError(j["error"].get("message", "errore del nodo"))
        return j["result"]


def descriptors_all(key):
    """(tipo, catena, descrittore) di ricezione e resto. Per una xpub si provano tutti i tipi di indirizzo."""
    xpub, script = parse_key(key)
    scripts = SCRIPTS_FOR_XPUB if key.strip().startswith("xpub") else (script,)
    out = []
    for s in scripts:
        close = ")" if s == "sh(wpkh" else ""
        for chain in (0, 1):
            out.append((s, chain, "%s(%s/%d/*)%s" % (s, xpub, chain, close)))
    return out


def scan_objects(node, key):
    return [{"desc": node.rpc("getdescriptorinfo", [d])["descriptor"], "range": RANGE} for _, _, d in descriptors_all(key)]


def derive(node, key):
    """{indirizzo: (tipo, catena, indice)} per i primi RANGE indirizzi di ogni descrittore."""
    addrs = {}
    for s, chain, d in descriptors_all(key):
        desc = node.rpc("getdescriptorinfo", [d])["descriptor"]
        for i, a in enumerate(node.rpc("deriveaddresses", [desc, [0, RANGE - 1]])):
            addrs[a] = (s, chain, i)
    return addrs


# ---- indirizzo a partire dallo scriptPubKey (il nodo non lo restituisce nella scansione) ----
_B32 = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"


def _polymod(values):
    gen = [0x3b6a57b2, 0x26508e6d, 0x1ea119fa, 0x3d4233dd, 0x2a1462b3]
    chk = 1
    for v in values:
        top = chk >> 25
        chk = (chk & 0x1ffffff) << 5 ^ v
        for i in range(5):
            chk ^= gen[i] if (top >> i) & 1 else 0
    return chk


def _bech32(hrp, ver, prog):
    acc, bits, data = 0, 0, [ver]
    for byte in prog:
        acc = (acc << 8) | byte
        bits += 8
        while bits >= 5:
            bits -= 5
            data.append((acc >> bits) & 31)
    if bits:
        data.append((acc << (5 - bits)) & 31)
    const = 1 if ver == 0 else 0x2bc830a3
    exp = [ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp]
    pm = _polymod(exp + data + [0] * 6) ^ const
    data += [(pm >> 5 * (5 - i)) & 31 for i in range(6)]
    return hrp + "1" + "".join(_B32[d] for d in data)


def _base58check(version, payload):
    import hashlib
    raw = bytes([version]) + payload
    raw += hashlib.sha256(hashlib.sha256(raw).digest()).digest()[:4]
    n = int.from_bytes(raw, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"[r] + out
    return "1" * (len(raw) - len(raw.lstrip(b"\0"))) + out


def address_from_script(hexscript):
    """Indirizzo mainnet dallo scriptPubKey (P2PKH, P2SH, P2WPKH, P2WSH, P2TR); None se non riconosciuto."""
    try:
        sc = bytes.fromhex(hexscript)
    except (ValueError, TypeError):
        return None
    if len(sc) == 25 and sc[:3] == b"\x76\xa9\x14" and sc[23:] == b"\x88\xac":
        return _base58check(0x00, sc[3:23])
    if len(sc) == 23 and sc[:2] == b"\xa9\x14" and sc[22] == 0x87:
        return _base58check(0x05, sc[2:22])
    if len(sc) in (22, 34) and sc[0] == 0 and sc[1] == len(sc) - 2:
        return _bech32("bc", 0, sc[2:])
    if len(sc) == 34 and sc[0] == 0x51 and sc[1] == 0x20:
        return _bech32("bc", 1, sc[2:])
    return None



def analyze_block(blk, addrs):
    """Cambiamenti dei tuoi indirizzi in un blocco: (uscite, entrate).
    uscite  = [{txid, wallet, speso, ritorno, outpoints}]   entrate = {"txid:n": (valore, indirizzo)}"""
    spends, recv = [], {}
    for tx in blk.get("tx", []):
        spent, names, ops_, spent_addrs = 0.0, set(), [], set()
        for vin in tx.get("vin", []):
            pv = vin.get("prevout")
            a = (pv or {}).get("scriptPubKey", {}).get("address")
            if a in addrs:
                spent += float(pv["value"])
                names.add(addrs[a][3] if len(addrs[a]) > 3 else "")
                ops_.append("%s:%s" % (vin["txid"], vin["vout"]))
                spent_addrs.add(a)
        back = 0.0
        for n, o in enumerate(tx.get("vout", [])):
            a = o.get("scriptPubKey", {}).get("address")
            if a in addrs:
                recv["%s:%s" % (tx["txid"], o.get("n", n))] = (float(o["value"]), a)
                back += float(o["value"])
        if ops_:
            spends.append(dict(txid=tx["txid"], wallet=", ".join(sorted(x for x in names if x)), speso=round(spent, 8),
                               ritorno=round(back, 8), outpoints=ops_, indirizzi=sorted(spent_addrs)))
    return spends, recv
