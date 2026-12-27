#!/usr/bin/env python3
"""Buoni: carichi i buoni PDF e li abbini a un mese; chi li usa vede solo quelli del mese in corso
e conferma quando li ha spesi. Nessuna libreria esterna."""
import datetime
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import store  # noqa: E402

DATA = os.environ.get("DATA_DIR", "/data")
S = store.Store(DATA)
FAILS = []
SESSION_DAYS = 90
MAX_JSON = 64 * 1024
MAX_PDF = 20 * 1024 * 1024
MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
ID_RE = re.compile(r"^[0-9a-f]{16}$")
STATIC = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/app.css": ("app.css", "text/css; charset=utf-8"), "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
          "/icon-180.png": ("icon-180.png", "image/png"), "/icon-512.png": ("icon-512.png", "image/png")}


class Bad(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.code = code


def rome_now(utc=None):
    """Ora italiana (CET/CEST) senza bisogno di database dei fusi orari nel contenitore."""
    u = utc or datetime.datetime.now(datetime.timezone.utc)

    def last_sunday(month):
        d = datetime.datetime(u.year, month, 31, 1, tzinfo=datetime.timezone.utc)
        while d.weekday() != 6:
            d -= datetime.timedelta(days=1)
        return d
    off = 2 if last_sunday(3) <= u < last_sunday(10) else 1
    return (u + datetime.timedelta(hours=off)).replace(tzinfo=None)


def cur_month():
    n = rome_now()
    return "%04d-%02d" % (n.year, n.month)


# ---- codici ----
def _hash(code, salt=None):
    salt = salt or secrets.token_bytes(16)
    return dict(salt=salt.hex(), hash=hashlib.scrypt(code.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32).hex())


def _check(code, rec):
    if not rec:
        return False
    h = hashlib.scrypt(code.encode(), salt=bytes.fromhex(rec["salt"]), n=2 ** 14, r=8, p=1, dklen=32).hex()
    return hmac.compare_digest(h, rec["hash"])


def _sid_key(tok):
    return hashlib.sha256(tok.encode()).hexdigest()


def money(v):
    if v is None or v == "":
        return None
    s = str(v).strip().replace("€", "").replace(" ", "")
    if not s:
        return None
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        c = round(float(s) * 100)
    except ValueError:
        raise Bad("L'importo non è un numero.")
    if not 0 < c < 10 ** 9:
        raise Bad("L'importo deve essere maggiore di zero.")
    return c


def clean_name(n):
    n = re.sub(r"\s+", " ", (n or "").strip())
    if not n:
        raise Bad("Scrivi un nome per il buono.")
    return n[:80]


def clean_month(m):
    m = (m or "").strip()
    if m and not MONTH_RE.match(m):
        raise Bad("Mese non valido.")
    return m


# ---- dati per la pagina ----
def pub(v):
    return dict(id=v["id"], name=v["name"], amount=v["amount"], month=v["month"], spent=bool(v["spent_at"]), spent_at=v["spent_at"], size=v["size"])


def summary(year):
    cm = cur_month()
    months = []
    tot = dict(n=0, spent=0, avail=0, amt=0, amt_spent=0, amt_avail=0)
    for m in range(1, 13):
        key = "%04d-%02d" % (year, m)
        vs = [v for v in S.d["vouchers"] if v["month"] == key]
        r = dict(month=key, n=len(vs), spent=sum(1 for v in vs if v["spent_at"]))
        r["avail"] = r["n"] - r["spent"]
        r["amt"] = sum(v["amount"] or 0 for v in vs)
        r["amt_spent"] = sum(v["amount"] or 0 for v in vs if v["spent_at"])
        r["amt_avail"] = r["amt"] - r["amt_spent"]
        r["late"] = r["avail"] if key < cm else 0            # mesi passati con buoni non spesi
        r["now"] = key == cm
        months.append(r)
        for k in tot:
            tot[k] += r[k]
    return dict(year=year, months=months, total=tot)


def years():
    ys = {rome_now().year, rome_now().year + 1}
    for v in S.d["vouchers"]:
        if v["month"]:
            ys.add(int(v["month"][:4]))
    return sorted(ys)


class H(BaseHTTPRequestHandler):
    server_version = "Buoni"
    sys_version = ""

    def log_message(self, *a):
        pass

    # ---- utilita ----
    def send(self, code, body, ctype="application/json", extra=None):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
                         "frame-src 'self'; object-src 'self'; frame-ancestors 'self'")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def role(self):
        c = self.headers.get("Cookie", "")
        m = re.search(r"(?:^|;\s*)sid=([A-Za-z0-9_\-]+)", c)
        if not m:
            return None
        s = S.d["sessions"].get(_sid_key(m.group(1)))
        if not s or s["exp"] < time.time():
            return None
        return s["role"]

    def need(self, *roles):
        r = self.role()
        if r not in roles:
            raise Bad("Accesso scaduto: ricarica la pagina e inserisci il codice.", 401)
        return r

    def same_origin(self):
        o = self.headers.get("Origin")
        if o and urlparse(o).netloc != self.headers.get("Host", ""):
            raise Bad("Richiesta non consentita.", 403)

    def body_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_JSON:
            raise Bad("Richiesta troppo grande.", 413)
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            raise Bad("Richiesta non valida.")

    def new_session(self, role):
        tok = secrets.token_urlsafe(32)
        now = time.time()
        S.d["sessions"] = {k: v for k, v in S.d["sessions"].items() if v["exp"] > now}
        S.d["sessions"][_sid_key(tok)] = dict(role=role, exp=now + SESSION_DAYS * 86400)
        S.save()
        return {"Set-Cookie": f"sid={tok}; Path=/; HttpOnly; SameSite=Strict; Max-Age={SESSION_DAYS * 86400}"}

    # ---- GET ----
    def do_GET(self):
        p = urlparse(self.path)
        try:
            if p.path in STATIC:
                f, ct = STATIC[p.path]
                with open(os.path.join(HERE, f), "rb") as fh:
                    return self.send(200, fh.read(), ct)
            if p.path == "/api/me":
                return self.send(200, dict(configured=bool(S.d["cfg"].get("admin")), role=self.role()))
            if p.path == "/api/state":
                return self.send(200, self.state(parse_qs(p.query)))
            m = re.fullmatch(r"/api/pdf/([0-9a-f]{16})", p.path)
            if m:
                return self.pdf(m.group(1))
            self.send(404, dict(error="Non trovato"))
        except Bad as e:
            self.send(e.code, dict(error=str(e)))
        except Exception as e:  # noqa: BLE001
            self.send(500, dict(error="Errore interno: " + str(e)[:120]))

    def state(self, q):
        role = self.need("admin", "viewer")
        try:
            year = int(q.get("y", [rome_now().year])[0])
        except ValueError:
            year = rome_now().year
        cm = cur_month()
        out = dict(role=role, month=cm, years=years(), summary=summary(year),
                   now=[pub(v) for v in sorted(S.d["vouchers"], key=lambda v: v["name"].lower()) if v["month"] == cm and not v["spent_at"]])
        if role == "admin":
            out["vouchers"] = [pub(v) for v in sorted(S.d["vouchers"], key=lambda v: (v["month"] or "0000", v["name"].lower()))]
        return out

    def pdf(self, vid):
        role = self.need("admin", "viewer")
        v = S.get(vid)
        if not v:
            raise Bad("Buono non trovato.", 404)
        if role == "viewer" and (v["month"] != cur_month() or v["spent_at"]):
            raise Bad("Questo buono non è utilizzabile.", 403)
        try:
            with open(S.pdf_path(vid), "rb") as f:
                data = f.read()
        except OSError:
            raise Bad("File del buono mancante.", 404)
        self.send(200, data, "application/pdf", {"Content-Disposition": 'inline; filename="buono.pdf"'})

    # ---- POST ----
    def do_POST(self):
        p = urlparse(self.path)
        try:
            self.same_origin()
            with store.LOCK:
                self.post(p)
        except Bad as e:
            self.send(e.code, dict(error=str(e)))
        except Exception as e:  # noqa: BLE001
            self.send(500, dict(error="Errore interno: " + str(e)[:120]))

    def post(self, p):
        path = p.path
        if path == "/api/upload":                 # corpo = il PDF; nome e mese nell'indirizzo
            self.need("admin")
            q = parse_qs(p.query)
            n = int(self.headers.get("Content-Length") or 0)
            if not 0 < n <= MAX_PDF:
                raise Bad("File vuoto o troppo grande (massimo 20 MB).", 413)
            data = self.rfile.read(n)
            if not data.startswith(b"%PDF-"):
                raise Bad("Non è un file PDF.")
            v = S.add_pdf(secrets.token_hex(8), clean_name(q.get("name", [""])[0]), clean_month(q.get("month", [""])[0]),
                          money(q.get("amount", [""])[0]), data)
            return self.send(200, dict(ok=True, voucher=pub(v)))
        f = self.body_json()
        if path == "/api/setup":
            if S.d["cfg"].get("admin"):
                raise Bad("Già configurata.", 403)
            a, v = str(f.get("admin", "")), str(f.get("viewer", ""))
            if len(a) < 8 or len(v) < 4 or a == v:
                raise Bad("La password deve avere almeno 8 caratteri, il codice per chi usa i buoni almeno 4, e devono essere diversi.")
            S.d["cfg"] = dict(admin=_hash(a), viewer=_hash(v))
            return self.send(200, dict(ok=True), extra=self.new_session("admin"))
        if path == "/api/login":
            now = time.time()
            FAILS[:] = [t for t in FAILS if now - t < 300]
            if len(FAILS) >= 8:
                raise Bad("Troppi tentativi: riprova tra qualche minuto.", 429)
            code = str(f.get("code", ""))
            cfg = S.d["cfg"]
            role = "admin" if _check(code, cfg.get("admin")) else "viewer" if _check(code, cfg.get("viewer")) else None
            if not role:
                FAILS.append(now)
                time.sleep(1)
                raise Bad("Codice errato.", 401)
            return self.send(200, dict(ok=True, role=role), extra=self.new_session(role))
        if path == "/api/logout":
            m = re.search(r"sid=([A-Za-z0-9_\-]+)", self.headers.get("Cookie", ""))
            if m:
                S.d["sessions"].pop(_sid_key(m.group(1)), None)
                S.save()
            return self.send(200, dict(ok=True), extra={"Set-Cookie": "sid=; Path=/; Max-Age=0"})
        if path == "/api/spend":
            role = self.need("admin", "viewer")
            v = S.get(str(f.get("id", "")))
            if not v:
                raise Bad("Buono non trovato.", 404)
            if role == "viewer" and v["month"] != cur_month():
                raise Bad("Questo buono non è del mese in corso.", 403)
            if not v["spent_at"]:
                v["spent_at"] = int(time.time())
                S.save()
            return self.send(200, dict(ok=True))
        # da qui solo amministratore
        self.need("admin")
        if path == "/api/unspend":
            v = S.get(str(f.get("id", "")))
            if not v:
                raise Bad("Buono non trovato.", 404)
            v["spent_at"] = None
            S.save()
            return self.send(200, dict(ok=True))
        if path == "/api/update":
            v = S.get(str(f.get("id", "")))
            if not v:
                raise Bad("Buono non trovato.", 404)
            if "name" in f:
                v["name"] = clean_name(f["name"])
            if "month" in f:
                v["month"] = clean_month(f["month"])
            if "amount" in f:
                v["amount"] = money(f["amount"])
            S.save()
            return self.send(200, dict(ok=True, voucher=pub(v)))
        if path == "/api/delete":
            vid = str(f.get("id", ""))
            if not ID_RE.match(vid) or not S.get(vid):
                raise Bad("Buono non trovato.", 404)
            S.delete(vid)
            return self.send(200, dict(ok=True))
        if path == "/api/codes":
            a, v = str(f.get("admin", "")), str(f.get("viewer", ""))
            if a:
                if len(a) < 8:
                    raise Bad("La password deve avere almeno 8 caratteri.")
                S.d["cfg"]["admin"] = _hash(a)
            if v:
                if len(v) < 4:
                    raise Bad("Il codice deve avere almeno 4 caratteri.")
                S.d["cfg"]["viewer"] = _hash(v)
            if a or v:
                S.d["sessions"] = {}                  # tutti devono rientrare con i nuovi codici
                S.save()
                return self.send(200, dict(ok=True), extra=self.new_session("admin"))
            raise Bad("Scrivi almeno un nuovo codice.")
        raise Bad("Operazione sconosciuta.", 404)


def main():
    port = int(os.environ.get("PORT", "8767"))
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()


if __name__ == "__main__":
    main()
