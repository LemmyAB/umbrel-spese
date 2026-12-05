#!/usr/bin/env python3
"""Server delle spese: pagina per telefono + API JSON. Dati cifrati in DATA_DIR/spese.enc."""
import base64
import datetime
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import importer  # noqa: E402
import store  # noqa: E402

DATA = os.environ.get("DATA_DIR", "/data")
V = store.Vault(os.path.join(DATA, "spese.enc"))
SESS = {}
FAILS = []
GUARD = threading.Lock()
SESSION_DAYS = 30
MAX_BODY = 8 * 2 ** 20
STATIC = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/app.css": ("app.css", "text/css; charset=utf-8"), "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
          "/icon-180.png": ("icon-180.png", "image/png"), "/icon-512.png": ("icon-512.png", "image/png")}


class Bad(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.code = code


def canon(name, existing, maxlen):
    name = " ".join(str(name or "").split())[:maxlen]
    if not name:
        return ""
    for e in existing:
        if e.lower() == name.lower():
            return e
    return name[0].upper() + name[1:]


def lists():
    ents = V.data["entries"]
    hidden = {h.lower() for h in V.data.get("hidden_cats", [])}
    cats, pays = [c for c in store.BASE_CATS if c.lower() not in hidden], list(store.BASE_PAYS)
    for e in ents:
        for lst, k in ((cats, "cat"), (pays, "pay")):
            if e.get(k) and e[k].lower() not in [x.lower() for x in lst]:
                lst.append(e[k])
    for r in V.data["rules"]:
        if r["cat"] != importer.IGNORE and r["cat"].lower() not in [x.lower() for x in cats]:
            cats.append(r["cat"])
    return cats, pays


def clean_entry(b, keep=None):
    cats, pays = lists()
    date = str(b.get("date") or "")
    try:
        d = datetime.date.fromisoformat(date)
    except ValueError:
        raise Bad("Data non valida.")
    if not 2000 <= d.year <= 2100:
        raise Bad("Data fuori dal periodo consentito.")
    try:
        amount = round(float(b.get("amount")), 2)
    except (TypeError, ValueError):
        raise Bad("Importo non valido.")
    if not 0 < amount < 1e7:
        raise Bad("L'importo deve essere maggiore di zero.")
    cat = canon(b.get("cat"), cats, 60)
    if cat.startswith("__"):
        raise Bad("Nome di categoria non consentito.")
    pay = canon(b.get("pay"), pays, 40)
    if not cat:
        raise Bad("Serve una categoria.")
    if not pay:
        raise Bad("Serve la modalita di pagamento.")
    return dict(date=d.isoformat(), amount=amount, cat=cat, pay=pay, note=str(b.get("note") or "").strip()[:120])


def imports_info():
    """Gruppi di spese importate, con totale reale, per poter annullare una importazione sbagliata."""
    meta = {m["id"]: m for m in V.data.get("imports", [])}
    groups = {}
    for e in V.data["entries"]:
        if e.get("src") != "import":
            continue
        k = e.get("batch") or "__old__"
        g = groups.setdefault(k, dict(id=k, name="", ts=0, pay=e.get("pay", ""), count=0, total=0.0))
        g["count"] += 1
        g["total"] = round(g["total"] + e["amount"], 2)
        if k in meta:
            g["name"], g["ts"] = meta[k].get("name", ""), meta[k].get("ts", 0)
    for g in groups.values():
        if g["id"] == "__old__":
            g["name"] = "Importazioni precedenti"
    return sorted(groups.values(), key=lambda g: -g["ts"])


def state():
    cats, pays = lists()
    return dict(entries=V.data["entries"], rules=V.data["rules"], cats=cats, pays=pays, imports=imports_info())


class H(BaseHTTPRequestHandler):
    server_version = "Spese"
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
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; frame-ancestors 'none'")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        try:
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass  # il telefono ha chiuso la connessione prima della fine

    def token(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "sp":
                return v
        return ""

    def authed(self):
        t = self.token()
        with GUARD:
            exp = SESS.get(t)
            if exp and exp > time.time() and V.is_open():
                return True
            SESS.pop(t, None)
        return False

    def new_session(self):
        t = secrets.token_urlsafe(32)
        with GUARD:
            SESS[t] = time.time() + SESSION_DAYS * 86400
        return {"Set-Cookie": "sp=%s; Path=/; HttpOnly; SameSite=Strict; Max-Age=%d" % (t, SESSION_DAYS * 86400)}

    def same_origin(self):
        o = self.headers.get("Origin")
        if not o:
            return True
        return urlparse(o).netloc == (self.headers.get("Host") or "")

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise Bad("File troppo grande.", 413)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            b = json.loads(raw.decode("utf-8"))
        except ValueError:
            raise Bad("Richiesta non valida.")
        if not isinstance(b, dict):
            raise Bad("Richiesta non valida.")
        return b

    def status(self):
        if self.authed():
            return "open"
        return "locked" if V.exists() else "new"

    # ---- GET ----
    def do_GET(self):
        path = urlparse(self.path).path
        try:
            if path in STATIC:
                fn, ct = STATIC[path]
                with open(os.path.join(HERE, fn), "rb") as f:
                    return self.send(200, f.read(), ct)
            if path == "/api/status":
                return self.send(200, {"state": self.status()})
            if not self.authed():
                return self.send(401, {"error": "Sblocca con la password."})
            if path == "/api/data":
                return self.send(200, state())
            if path == "/api/export.enc":
                return self.send(200, V.raw(), "application/octet-stream", {"Content-Disposition": 'attachment; filename="spese.enc"'})
            if path == "/api/export.csv":
                rows = ["data;importo;categoria;pagamento;nota"]
                for e in sorted(V.data["entries"], key=lambda e: e["date"]):
                    note = e.get("note", "").replace(";", ",").replace("\n", " ")
                    rows.append("%s;%s;%s;%s;%s" % (e["date"], ("%.2f" % e["amount"]).replace(".", ","), e["cat"].replace(";", ","), e["pay"].replace(";", ","), note))
                return self.send(200, ("﻿" + "\n".join(rows) + "\n").encode("utf-8"), "text/csv; charset=utf-8", {"Content-Disposition": 'attachment; filename="spese.csv"'})
            return self.send(404, {"error": "Non trovato."})
        except Bad as e:
            return self.send(e.code, {"error": str(e)})
        except Exception:
            return self.send(500, {"error": "Errore interno."})

    # ---- POST ----
    def do_POST(self):
        path = urlparse(self.path).path
        try:
            if not self.same_origin():
                raise Bad("Origine non consentita.", 403)
            if "application/json" not in (self.headers.get("Content-Type") or ""):
                raise Bad("Richiesta non valida.")
            b = self.body()
            if path in ("/api/setup", "/api/unlock"):
                return self.login(path, b)
            if not self.authed():
                return self.send(401, {"error": "Sblocca con la password."})
            with V.lock:
                return self.send(200, self.act(path, b))
        except Bad as e:
            return self.send(e.code, {"error": str(e)})
        except Exception as e:
            sys.stderr.write("errore: %r\n" % (e,))
            return self.send(500, {"error": "Errore interno."})

    def login(self, path, b):
        pw = str(b.get("password") or "")
        now = time.time()
        with GUARD:
            FAILS[:] = [t for t in FAILS if now - t < 900]
            if len(FAILS) >= 5:
                raise Bad("Troppi tentativi: riprova tra qualche minuto.", 429)
        if path == "/api/setup":
            if V.exists():
                raise Bad("La password e gia impostata.")
            try:
                V.create(pw)
            except ValueError as e:
                raise Bad(str(e))
        else:
            if not V.exists():
                raise Bad("Prima imposta la password.")
            try:
                ok = V.unlock(pw)
            except ValueError as e:
                raise Bad(str(e))
            if not ok:
                with GUARD:
                    FAILS.append(now)
                raise Bad("Password sbagliata.", 403)
        with GUARD:
            FAILS.clear()
        return self.send(200, {"ok": True}, extra=self.new_session())

    def act(self, path, b):
        d = V.data
        if path == "/api/lock":
            with GUARD:
                SESS.clear()
            V.lock_now()
            return {"ok": True}
        if path == "/api/add":
            e = clean_entry(b)
            e.update(id=secrets.token_hex(6), ts=int(time.time() * 1000))
            d["entries"].append(e)
            V.save()
            return state()
        if path in ("/api/update", "/api/delete"):
            i = next((k for k, e in enumerate(d["entries"]) if e["id"] == str(b.get("id"))), None)
            if i is None:
                raise Bad("Spesa non trovata.", 404)
            if path == "/api/delete":
                d["entries"].pop(i)
            else:
                old = d["entries"][i]
                new = clean_entry(b)
                old.update(new)
            V.save()
            return state()
        if path == "/api/cat/merge":
            cats, _ = lists()
            src = canon(b.get("from"), cats, 60)
            dst = canon(b.get("to"), cats, 60)
            if not src or not dst or src.lower() not in [c.lower() for c in cats] or dst.lower() not in [c.lower() for c in cats]:
                raise Bad("Categoria non trovata.", 404)
            if src.lower() == dst.lower():
                raise Bad("Scegli due categorie diverse.")
            n = 0
            for e in d["entries"]:
                if e.get("cat", "").lower() == src.lower():
                    e["cat"] = dst
                    n += 1
            for r in d["rules"]:
                if r["cat"].lower() == src.lower():
                    r["cat"] = dst
            hid = [h for h in d.get("hidden_cats", []) if h.lower() != dst.lower()]
            if src.lower() in [c.lower() for c in store.BASE_CATS]:
                hid.append(src)
            d["hidden_cats"] = hid
            V.save()
            out = state()
            out["merged"] = n
            return out
        if path == "/api/rule/delete":
            m = str(b.get("match") or "")
            d["rules"] = [r for r in d["rules"] if r["match"] != m]
            V.save()
            return state()
        if path == "/api/password":
            try:
                V.change_password(str(b.get("old") or ""), str(b.get("new") or ""))
            except store.WrongPassword:
                raise Bad("La password attuale non e giusta.", 403)
            except ValueError as e:
                raise Bad(str(e))
            return {"ok": True}
        if path == "/api/import/undo":
            k = str(b.get("id") or "")
            keep = [e for e in d["entries"] if not (e.get("src") == "import" and (e.get("batch") or "__old__") == k)]
            if len(keep) == len(d["entries"]):
                raise Bad("Importazione non trovata.", 404)
            d["entries"] = keep
            d["imports"] = [m for m in d.get("imports", []) if m["id"] != k]
            V.save()
            return state()
        if path == "/api/import/parse":
            try:
                raw = base64.b64decode(str(b.get("b64") or ""), validate=False)
                rows, info = importer.extract(str(b.get("name") or ""), raw, b.get("sign"))
            except ValueError as e:
                raise Bad(str(e))
            except Exception:
                raise Bad("Non riesco a leggere questo file.")
            have = {e.get("h") for e in d["entries"] if e.get("h")}
            for r in rows:
                r["dup"] = r["h"] in have
                r["cat"], r["src"] = importer.classify(r["desc"], d["rules"])
            return dict(rows=rows, info=info, cats=lists()[0], pays=lists()[1])
        if path == "/api/import/commit":
            items = b.get("rows")
            if not isinstance(items, list) or len(items) > 5000 or (not items and not b.get("ignore")):
                raise Bad("Niente da importare.")
            have = {e.get("h") for e in d["entries"] if e.get("h")}
            added = skipped = 0
            new_entries, new_rules = [], []
            batch = secrets.token_hex(4)
            for it in items:
                h = str(it.get("h") or "")
                if not re.fullmatch(r"[0-9a-f]{16}", h) or h in have:
                    skipped += 1
                    continue
                e = clean_entry(dict(date=it.get("date"), amount=it.get("amount"), cat=it.get("cat"), pay=b.get("pay"),
                                     note=it.get("desc")))
                e.update(id=secrets.token_hex(6), ts=int(time.time() * 1000), h=h, src="import", batch=batch)
                new_entries.append(e)
                have.add(h)
                if it.get("remember"):
                    key = importer.merchant_key(str(it.get("desc") or ""))
                    if key and not any(r["match"] == key for r in d["rules"] + new_rules):
                        new_rules.append(dict(match=key, cat=e["cat"]))
                    elif key:
                        for r in d["rules"] + new_rules:
                            if r["match"] == key:
                                r["cat"] = e["cat"]
                added += 1
            for desc in (b.get("ignore") or [])[:500]:
                key = importer.merchant_key(str(desc))
                if key and not any(r["match"] == key for r in d["rules"] + new_rules):
                    new_rules.append(dict(match=key, cat=importer.IGNORE))
            d["entries"].extend(new_entries)
            d["rules"].extend(new_rules)
            if new_entries:
                d.setdefault("imports", []).append(dict(id=batch, ts=int(time.time() * 1000), name=str(b.get("name") or "")[:80],
                                                        pay=new_entries[0]["pay"], count=len(new_entries)))
            V.save()
            st = state()
            st.update(added=added, skipped=skipped)
            return st
        raise Bad("Non trovato.", 404)


def main():
    port = int(os.environ.get("PORT", "8765"))
    srv = ThreadingHTTPServer(("0.0.0.0", port), H)
    print("Spese in ascolto sulla porta %d, dati in %s" % (port, DATA), flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
