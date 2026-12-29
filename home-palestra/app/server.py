#!/usr/bin/env python3
"""Palestra: le tue schede, serie e recuperi, carichi e registro degli allenamenti. Nessuna libreria esterna."""
import json
import os
import re
import secrets
import shutil
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("DATA_DIR", "/data")
IMG = os.path.join(DATA, "img")
FILE = os.path.join(DATA, "palestra.json")
LOCK = threading.RLock()
MAX_JSON = 512 * 1024
MAX_IMG = 4 * 1024 * 1024
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
STATIC = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/app.css": ("app.css", "text/css; charset=utf-8"), "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
          "/icon-180.png": ("icon-180.png", "image/png"), "/icon-512.png": ("icon-512.png", "image/png"),
          "/awake.mp4": ("awake.mp4", "video/mp4"), "/awake.webm": ("awake.webm", "video/webm")}
IMG_TYPES = {b"\x89PNG\r\n\x1a\n": ("png", "image/png"), b"\xff\xd8\xff": ("jpg", "image/jpeg"), b"GIF8": ("gif", "image/gif")}


class Bad(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.code = code


def empty():
    return dict(schede=[], sessioni=[], attiva=None, carichi=[], obiettivo=2, legenda=[])


def load():
    try:
        with open(FILE, encoding="utf-8") as f:
            d = empty()
            d.update(json.load(f))
            return d
    except (OSError, ValueError):
        return empty()


def seed():
    """Primo avvio: carica le schede di partenza (seed/seed.json) e le loro immagini."""
    try:
        with open(os.path.join(HERE, "seed", "seed.json"), encoding="utf-8") as f:
            sd = json.load(f)
    except (OSError, ValueError):
        return empty()
    d = empty()
    os.makedirs(IMG, exist_ok=True)
    for sc in sd.get("schede", []):
        for e in sc["esercizi"]:
            img = e.get("img")
            if img and img.startswith("seed:"):
                kind = img[5:].rsplit(".", 1)[-1]
                name = secrets.token_hex(6) + "." + kind
                try:
                    with open(os.path.join(HERE, "seed", "img", img[5:]), "rb") as src, open(os.path.join(IMG, name), "wb") as dst:
                        dst.write(src.read())
                    e["img"] = name
                except OSError:
                    e["img"] = None
    d["schede"] = sd.get("schede", [])
    d["legenda"] = sd.get("legenda", [])
    return d


if os.path.exists(FILE):
    D = load()
else:
    D = seed()


def save():
    os.makedirs(DATA, exist_ok=True)
    tmp = FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(D, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, FILE)


MIX = ["a-legpress", "a-panca", "b-lat", "a-legcurl", "a-alzate", "b-pushdown", "b-curlcavo", "a-plank"]


def chiave(e):
    """Esercizi uguali in schede diverse (campo rif) hanno la stessa chiave e lo stesso carico."""
    return e.get("rif") or e["id"]


def add_mix():
    """Una volta sola: aggiunge la scheda Mix copiando gli esercizi dalle schede dell'utente, con i carichi attuali."""
    if D.get("mix"):
        return
    D["mix"] = 1
    cur = {e["id"]: e for sc in D["schede"] for e in sc["esercizi"]}
    if any(sc["id"] == "MIX" for sc in D["schede"]) or not any(x in cur for x in MIX) or len(D["schede"]) >= 10:
        save()
        return

    def copia(e, **k):
        n = dict(e, **k)
        n["img"] = None
        if e.get("img"):
            name = secrets.token_hex(6) + "." + e["img"].rsplit(".", 1)[-1]
            try:
                shutil.copyfile(os.path.join(IMG, e["img"]), os.path.join(IMG, name))
                n["img"] = name
            except OSError:
                pass
        return n

    risc = dict(id="m-risc", nome="Riscaldamento: camminata su tappeto", gruppo="Riscaldamento", serie=1, ripetute="10 minuti", recupero=0, carico=None, etichetta1=None,
                carico2=None, etichetta2=None, note="Ritmo facile, poi aumenta un po' alla volta", rif=None, img=(cur.get("a-cardio") or {}).get("img"),
                consigli="Come: parti piano e aumenta passo e pendenza poco alla volta, fino a scaldarti senza avere il fiatone.\n"
                         "Come: prima della leg press e della panca fai anche una o due serie leggere dello stesso esercizio.\n"
                         "Attenzione: qui serve a preparare il corpo, non a stancarti: conserva le energie per i pesi.")
    es = [copia(risc)] + [copia(cur[x], id="m-" + x[2:], rif=chiave(cur[x])) for x in MIX if x in cur]
    D["schede"].append(dict(id="MIX", nome="Mix · Settimana singola", jolly=True, esercizi=es))
    save()


def archivio():
    """Archivio di esercizi pronti (archivio/archivio.json), da cui pescare quando si cambia scheda."""
    try:
        with open(os.path.join(HERE, "archivio", "archivio.json"), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return []


def foto_archivio(e):
    img = e.get("img") or ""
    if not img:
        return None
    return os.path.join(HERE, "seed", "img", img[5:]) if img.startswith("seed:") else os.path.join(HERE, "archivio", img)


def da_archivio(f):
    """Aggiunge un esercizio dell'archivio a una scheda, oppure lo mette al posto di un altro (campo al)."""
    lib = next((x for x in ARCH if x["id"] == str(f.get("arch"))), None)
    sc = next((x for x in D["schede"] if x["id"] == f.get("scheda")), None)
    if not lib or not sc:
        raise Bad("Esercizio o scheda non trovati.", 404)
    es = sc["esercizi"]
    pos = next((i for i, x in enumerate(es) if x["id"] == f.get("al")), None)
    if f.get("al") and pos is None:
        raise Bad("Esercizio da sostituire non trovato.", 404)
    if any(chiave(x) == lib["id"] for i, x in enumerate(es) if i != pos):
        raise Bad("Questo esercizio è già nella scheda.")
    n = dict(lib, id=secrets.token_hex(4), rif=lib["id"], img=None)
    gemello = next((x for s in D["schede"] for x in s["esercizi"] if chiave(x) == lib["id"]), None)
    if gemello:
        n["carico"], n["carico2"] = gemello["carico"], gemello.get("carico2")
    src = foto_archivio(lib)
    if src:
        name = secrets.token_hex(6) + ".jpg"
        try:
            os.makedirs(IMG, exist_ok=True)
            shutil.copyfile(src, os.path.join(IMG, name))
            n["img"] = name
        except OSError:
            pass
    if pos is None:
        es.append(n)
    else:
        es[pos] = n
    D["schede"] = clean_plan(D["schede"])
    clean_att()


ARCH = archivio()


def add_lombari():
    """Una volta sola: iperestensioni per la zona lombare nella scheda Mix, prima del plank."""
    if D.get("mix", 0) >= 2:
        return
    D["mix"] = 2
    sc = next((x for x in D["schede"] if x["id"] == "MIX"), None)
    if sc and not any(e["id"] == "m-lombari" for x in D["schede"] for e in x["esercizi"]):
        img = secrets.token_hex(6) + ".jpg"
        try:
            os.makedirs(IMG, exist_ok=True)
            shutil.copyfile(os.path.join(HERE, "seed", "img", "m-lombari.jpg"), os.path.join(IMG, img))
        except OSError:
            img = None
        e = dict(id="m-lombari", nome="Iperestensioni su panca a 45°", gruppo="Lombari", serie=3, ripetute="10 / 12", recupero=60, carico=None, etichetta1=None,
                 carico2=None, etichetta2=None, note="A corpo libero, sali solo fino al corpo in linea", rif=None, img=img,
                 consigli="Come: regola il cuscino appena sotto le ossa del bacino, così il busto si piega libero. Talloni ben fermi, braccia incrociate sul petto.\n"
                          "Come: scendi lentamente con la schiena dritta, piegandoti dalle anche; risali stringendo i glutei e fermati quando spalle, schiena e gambe sono in linea.\n"
                          "Evita: salire oltre la linea inarcando la schiena. È l'errore più comune e quello che carica di più la zona lombare.\n"
                          "Evita: slancio, movimenti veloci e testa buttata all'indietro.\n"
                          "Attenzione: parti senza peso. Aggiungi un disco leggero al petto solo quando 3 serie da 12 ti vengono facili e controllate.\n"
                          "Attenzione: se hai o hai avuto mal di schiena o un'ernia, chiedi prima al trainer o al medico. Se senti dolore alla schiena, o che scende nella gamba, fermati.")
        es = sc["esercizi"]
        es.insert(next((i for i, x in enumerate(es) if x["id"] == "m-plank"), len(es)), e)
        a = D["attiva"]
        if a and a["scheda"] == "MIX":
            a["fatte"].setdefault("m-lombari", [False] * e["serie"])
    save()


def num(v, lo, hi, nome, intero=False, vuoto=False):
    if v in (None, "") and vuoto:
        return None
    try:
        x = float(str(v).replace(",", ".")) if not isinstance(v, (int, float)) else float(v)
    except ValueError:
        raise Bad(f"{nome}: non è un numero.")
    if not lo <= x <= hi:
        raise Bad(f"{nome}: valore fuori limite ({lo}–{hi}).")
    return int(x) if intero else round(x, 2)


def txt(v, n):
    return re.sub(r"[ \t]+", " ", str(v or "").strip())[:n]


def clean_plan(schede):
    """Controlla e normalizza le schede: [{id, nome, esercizi:[{id, nome, gruppo, serie, ripetute, recupero, carico, note, consigli, img}]}]."""
    if not isinstance(schede, list) or len(schede) > 10:
        raise Bad("Formato delle schede non valido.")
    old = {e["id"]: e for s in D["schede"] for e in s["esercizi"]}
    out, seen_s, seen_e = [], set(), set()
    for s in schede:
        sid = txt(s.get("id"), 40) or secrets.token_hex(4)
        if not ID_RE.match(sid) or sid in seen_s:
            raise Bad("Identificativo scheda non valido o doppio.")
        seen_s.add(sid)
        es = []
        for e in s.get("esercizi", []):
            eid = txt(e.get("id"), 40) or secrets.token_hex(4)
            if not ID_RE.match(eid) or eid in seen_e:
                raise Bad("Identificativo esercizio non valido o doppio.")
            seen_e.add(eid)
            nome = txt(e.get("nome"), 80)
            if not nome:
                raise Bad("Ogni esercizio ha bisogno di un nome.")
            img = old.get(eid, {}).get("img")                 # l'immagine si cambia solo dal caricamento
            es.append(dict(id=eid, nome=nome, gruppo=txt(e.get("gruppo"), 40), serie=num(e.get("serie", 3), 1, 20, "Serie", True),
                           ripetute=txt(e.get("ripetute", "10"), 40), recupero=num(e.get("recupero", 60), 0, 900, "Recupero", True),
                           carico=num(e.get("carico"), 0, 1000, "Carico", vuoto=True), etichetta1=txt(e.get("etichetta1"), 30) or None,
                           carico2=num(e.get("carico2"), 0, 1000, "Secondo carico", vuoto=True), etichetta2=txt(e.get("etichetta2"), 30) or None, note=txt(e.get("note"), 300),
                           consigli=str(e.get("consigli") or "").strip()[:1500], rif=(txt(e.get("rif"), 40) if ID_RE.match(txt(e.get("rif"), 40)) else None), img=img))
        out.append(dict(id=sid, nome=txt(s.get("nome"), 40) or ("Scheda " + sid), jolly=bool(s.get("jolly")), esercizi=es))
    for k in ("carico", "carico2"):                           # carico cambiato in una scheda: vale anche per lo stesso esercizio nelle altre
        nuovi = {chiave(e): e[k] for s in out for e in s["esercizi"] if e["id"] in old and old[e["id"]].get(k) != e[k]}
        for s in out:
            for e in s["esercizi"]:
                if chiave(e) in nuovi:
                    e[k] = nuovi[chiave(e)]
    return out


def find_ex(eid):
    for s in D["schede"]:
        for e in s["esercizi"]:
            if e["id"] == eid:
                return s, e
    raise Bad("Esercizio non trovato.", 404)


def clean_att():
    """Allineamento dell'allenamento in corso alle schede (se un esercizio è stato tolto o ha meno serie)."""
    a = D["attiva"]
    if not a:
        return
    sc = next((s for s in D["schede"] if s["id"] == a["scheda"]), None)
    if not sc:
        D["attiva"] = None
        return
    ids = {e["id"]: e for e in sc["esercizi"]}
    other = {e["id"]: e for s in D["schede"] if s["id"] != sc["id"] for e in s["esercizi"]}
    a["extra"] = [x for x in a.get("extra", []) if x in other and x not in ids]       # esercizi aggiunti solo a questo allenamento
    ids.update({x: other[x] for x in a["extra"]})
    a["fatte"] = {k: v[:ids[k]["serie"]] for k, v in a["fatte"].items() if k in ids}


class H(BaseHTTPRequestHandler):
    server_version = "Palestra"
    sys_version = ""

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json", extra=None):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; media-src 'self' blob:; style-src 'self'; script-src 'self'; frame-ancestors 'none'")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        p = urlparse(self.path).path
        try:
            if p in STATIC:
                f, ct = STATIC[p]
                with open(os.path.join(HERE, f), "rb") as fh:
                    return self.send(200, fh.read(), ct)
            if p == "/api/archivio":
                return self.send(200, dict(esercizi=[dict(id=e["id"], nome=e["nome"], gruppo=e["gruppo"], serie=e["serie"], ripetute=e["ripetute"], recupero=e["recupero"],
                                                          note=e["note"], consigli=e["consigli"], foto=bool(e.get("img"))) for e in ARCH]))
            m = re.fullmatch(r"/arch/([a-z0-9-]{1,45})\.jpg", p)
            if m:
                e = next((x for x in ARCH if x["id"] == m.group(1)), None)
                if not e or not foto_archivio(e):
                    raise Bad("Non trovato", 404)
                with open(foto_archivio(e), "rb") as fh:
                    return self.send(200, fh.read(), "image/jpeg")
            if p == "/api/state":
                with LOCK:
                    return self.send(200, dict(D, ora=int(time.time())))
            m = re.fullmatch(r"/img/([0-9a-f]{12}\.(?:png|jpg|gif))", p)
            if m:
                with open(os.path.join(IMG, m.group(1)), "rb") as fh:
                    ct = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif"}[m.group(1)[-3:]]
                    return self.send(200, fh.read(), ct)
            self.send(404, dict(error="Non trovato"))
        except OSError:
            self.send(404, dict(error="Non trovato"))
        except Bad as e:
            self.send(e.code, dict(error=str(e)))

    def do_POST(self):
        p = urlparse(self.path).path
        try:
            o = self.headers.get("Origin")
            if o and urlparse(o).netloc != self.headers.get("Host", ""):
                raise Bad("Richiesta non consentita.", 403)
            n = int(self.headers.get("Content-Length") or 0)
            with LOCK:
                m = re.fullmatch(r"/api/img/([A-Za-z0-9_-]{1,40})", p)
                if m:
                    return self.upload(m.group(1), n)
                if n > MAX_JSON:
                    raise Bad("Richiesta troppo grande.", 413)
                try:
                    f = json.loads(self.rfile.read(n) or b"{}")
                except ValueError:
                    raise Bad("Richiesta non valida.")
                self.post(p, f)
        except Bad as e:
            self.send(e.code, dict(error=str(e)))
        except Exception as e:  # noqa: BLE001
            self.send(500, dict(error="Errore interno: " + str(e)[:120]))

    def upload(self, eid, n):
        _, e = find_ex(eid)
        if not 0 < n <= MAX_IMG:
            raise Bad("Immagine vuota o troppo grande (massimo 4 MB).", 413)
        data = self.rfile.read(n)
        kind = next((v for k, v in IMG_TYPES.items() if data.startswith(k)), None)
        if not kind and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            raise Bad("Il formato WebP non è supportato: usa JPG, PNG o GIF.")
        if not kind:
            raise Bad("Immagine non valida: usa JPG, PNG o GIF.")
        os.makedirs(IMG, exist_ok=True)
        name = secrets.token_hex(6) + "." + kind[0]
        with open(os.path.join(IMG, name), "wb") as fh:
            fh.write(data)
        if e.get("img"):
            try:
                os.remove(os.path.join(IMG, e["img"]))
            except OSError:
                pass
        e["img"] = name
        save()
        self.send(200, dict(ok=True, img=name))

    def post(self, p, f):
        now = int(time.time())
        if p == "/api/schede":                    # salva (o importa) tutte le schede
            D["schede"] = clean_plan(f.get("schede"))
            used = {e["img"] for s in D["schede"] for e in s["esercizi"] if e.get("img")}
            if os.path.isdir(IMG):
                for fn in os.listdir(IMG):
                    if fn not in used:
                        try:
                            os.remove(os.path.join(IMG, fn))
                        except OSError:
                            pass
            if isinstance(f.get("legenda"), list):
                D["legenda"] = [dict(titolo=txt(x.get("titolo"), 80), testo=str(x.get("testo") or "").strip()[:800]) for x in f["legenda"][:30] if isinstance(x, dict)]
            if "obiettivo" in f:
                D["obiettivo"] = num(f["obiettivo"], 1, 7, "Obiettivo", True)
            clean_att()
        elif p == "/api/daarchivio":
            da_archivio(f)
        elif p == "/api/start":
            if D["attiva"]:
                raise Bad("C'è già un allenamento in corso.")
            sc = next((s for s in D["schede"] if s["id"] == f.get("scheda")), None)
            if not sc:
                raise Bad("Scheda non trovata.", 404)
            D["attiva"] = dict(id=secrets.token_hex(4), scheda=sc["id"], start=now, fatte={e["id"]: [False] * e["serie"] for e in sc["esercizi"]})
        elif p == "/api/set":                     # spunta o toglie una serie
            a = D["attiva"]
            if not a:
                raise Bad("Nessun allenamento in corso.")
            _, e = find_ex(str(f.get("ex")))
            i = num(f.get("i"), 0, 19, "Serie", True)
            row = a["fatte"].get(e["id"])
            if row is None or i >= len(row):
                raise Bad("Serie non valida.")
            row[i] = bool(f.get("done"))
        elif p in ("/api/aggiungi", "/api/togli"):  # aggiunge/toglie un esercizio dell'altra scheda, solo per questo allenamento
            a = D["attiva"]
            if not a:
                raise Bad("Nessun allenamento in corso.")
            sc2, e = find_ex(str(f.get("ex")))
            extra = a.setdefault("extra", [])
            if p == "/api/aggiungi":
                if sc2["id"] == a["scheda"] or e["id"] in a["fatte"]:
                    raise Bad("Questo esercizio è già nell'allenamento.")
                extra.append(e["id"]); a["fatte"][e["id"]] = [False] * e["serie"]
            else:
                if e["id"] not in extra:
                    raise Bad("Si possono togliere solo gli esercizi aggiunti.")
                extra.remove(e["id"]); a["fatte"].pop(e["id"], None)
        elif p == "/api/carico":                  # aggiorna il carico di un esercizio (vale anche per i prossimi allenamenti)
            _, e = find_ex(str(f.get("ex")))
            kg = num(f.get("kg"), 0, 1000, "Carico")
            k = "carico2" if f.get("quale") == 2 else "carico"
            if e.get(k) != kg:
                for x in [x for s in D["schede"] for x in s["esercizi"] if chiave(x) == chiave(e)]:
                    x[k] = kg
                    D["carichi"].append(dict(ex=x["id"], kg=kg, t=now, quale=2 if k == "carico2" else 1))
                D["carichi"] = D["carichi"][-2000:]
        elif p == "/api/finish":
            a = D["attiva"]
            if not a:
                raise Bad("Nessun allenamento in corso.")
            sc = next(s for s in D["schede"] if s["id"] == a["scheda"])
            ex = [dict(id=e["id"], nome=e["nome"], carico=e["carico"], carico2=e.get("carico2"), serie=e["serie"], fatte=sum(a["fatte"].get(e["id"], [])))
                  for e in sc["esercizi"]]
            for x in a.get("extra", []):
                try:
                    _, e = find_ex(x)
                except Bad:
                    continue
                ex.append(dict(id=e["id"], nome=e["nome"] + " (aggiunto)", carico=e["carico"], carico2=e.get("carico2"), serie=e["serie"], fatte=sum(a["fatte"].get(e["id"], []))))
            D["sessioni"].append(dict(id=a["id"], scheda=sc["id"], nome=sc["nome"], start=a["start"], end=now, esercizi=ex))
            D["attiva"] = None
        elif p == "/api/discard":
            D["attiva"] = None
        elif p == "/api/delsession":
            D["sessioni"] = [s for s in D["sessioni"] if s["id"] != f.get("id")]
        elif p == "/api/addsession":              # per registrare a mano un allenamento dimenticato
            sc = next((s for s in D["schede"] if s["id"] == f.get("scheda")), None)
            if not sc:
                raise Bad("Scheda non trovata.", 404)
            start, end = num(f.get("start"), 1e9, 5e9, "Inizio", True), num(f.get("end"), 1e9, 5e9, "Fine", True)
            if end < start or end - start > 86400:
                raise Bad("Orari non validi.")
            ex = [dict(id=e["id"], nome=e["nome"], carico=e["carico"], carico2=e.get("carico2"), serie=e["serie"], fatte=e["serie"]) for e in sc["esercizi"]]
            D["sessioni"].append(dict(id=secrets.token_hex(4), scheda=sc["id"], nome=sc["nome"], start=start, end=end, esercizi=ex))
            D["sessioni"].sort(key=lambda s: s["start"])
        else:
            raise Bad("Operazione sconosciuta.", 404)
        save()
        self.send(200, dict(ok=True))


def main():
    if not os.path.exists(FILE):
        save()
    port = int(os.environ.get("PORT", "8768"))
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()


if __name__ == "__main__":
    add_mix()
    add_lombari()
    main()
