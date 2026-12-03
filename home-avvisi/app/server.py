#!/usr/bin/env python3
"""Avvisi Bitcoin: pagina di configurazione + controllo continuo del tuo nodo. Dati cifrati in DATA_DIR/avvisi.enc."""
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
import nodeapi  # noqa: E402
import store  # noqa: E402
import watcher  # noqa: E402

DATA = os.environ.get("DATA_DIR", "/data")
V = store.Vault(os.path.join(DATA, "avvisi.enc"))
W = watcher.Watcher(V)
SESS = {}
FAILS = []
GUARD = threading.Lock()
SESSION_DAYS = 30
MAX_BODY = 64 * 1024
STATIC = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/app.css": ("app.css", "text/css; charset=utf-8"), "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
          "/icon-180.png": ("icon-180.png", "image/png"), "/icon-512.png": ("icon-512.png", "image/png")}


def kick():
    """Un giro di controllo subito (in un thread), senza aspettare il prossimo."""
    def run():
        try:
            W.tick()
        except Exception as e:
            W.status.update(state="errore", detail=str(e)[:200])
    threading.Thread(target=run, daemon=True).start()


class Bad(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.code = code


def state():
    d = V.data
    node = d.get("node") or {}
    tg = d.get("tg") or {}
    return dict(
        node=dict(host=node.get("host", ""), port=node.get("port", 8332), user=node.get("user", ""), has_password=bool(node.get("password")),
                  scheme=node.get("scheme", "http")) if node else None,
        wallets=[dict(name=w["name"], key=w["key"][:6] + "..." + w["key"][-4:]) for w in d["wallets"]],
        tg=dict(has_token=bool(tg.get("token")), has_chat=bool(tg.get("chat")), bot=tg.get("bot", "")),
        status=W.status)


class H(BaseHTTPRequestHandler):
    server_version = "Avvisi"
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
        kick()
        return self.send(200, {"ok": True}, extra=self.new_session())

    def act(self, path, b):
        d = V.data
        if path == "/api/lock":
            with GUARD:
                SESS.clear()
            with W.lock:
                V.lock_now()
            return {"ok": True}
        if path == "/api/node":
            host = str(b.get("host") or "").strip()
            user = str(b.get("user") or "").strip()
            scheme = "https" if b.get("scheme") == "https" else "http"
            if not re.fullmatch(r"[A-Za-z0-9._\-]{1,100}", host):
                raise Bad("Indirizzo del nodo non valido (nome o indirizzo Tailscale, senza http://).")
            try:
                port = int(b.get("port") or 8332)
            except (TypeError, ValueError):
                raise Bad("Porta non valida.")
            if not 1 <= port <= 65535:
                raise Bad("Porta non valida.")
            pw = str(b.get("password") or "") or (d.get("node") or {}).get("password", "")
            if not pw:
                raise Bad("Serve la password RPC.")
            if len(user) > 100 or ":" in user:
                raise Bad("Utente RPC non valido (puo restare vuoto se nel nodo c'e solo la password).")
            node = nodeapi.Node(host, port, user, pw, scheme, timeout=20)
            try:
                info = node.rpc("getblockchaininfo")
            except RuntimeError as e:
                raise Bad(str(e))
            with W.lock:
                d["node"] = dict(host=host, port=port, user=user, password=pw, scheme=scheme)
                V.save()
            kick()
            r = state()
            r["info"] = "Collegato: blocco %s, sincronizzato al %.2f%%." % (info.get("blocks"), info.get("verificationprogress", 0) * 100)
            return r
        if path == "/api/wallet/add":
            name = " ".join(str(b.get("name") or "").split())[:40]
            key = str(b.get("key") or "").strip()
            if not name:
                raise Bad("Dai un nome al wallet.")
            try:
                nodeapi.parse_key(key)
            except ValueError as e:
                raise Bad(str(e))
            if any(w["name"].lower() == name.lower() or w["key"] == key for w in d["wallets"]):
                raise Bad("Esiste gia un wallet con questo nome o questa chiave.")
            with W.lock:
                d["wallets"].append(dict(name=name, key=key))
                V.save()
            W.rescan()
            kick()
            return state()
        if path == "/api/wallet/bulk":
            lines = [l.strip() for l in str(b.get("text") or "").splitlines() if l.strip() and not l.strip().startswith("#")]
            if not lines or len(lines) > 100:
                raise Bad("Incolla da 1 a 100 righe, una per wallet: nome, uno spazio o una tabulazione, poi la chiave.")
            added, skipped, errors = 0, 0, []
            with W.lock:
                for l in lines:
                    parts = l.rsplit(None, 1)
                    if len(parts) != 2:
                        errors.append("riga senza nome o senza chiave"); continue
                    name, key = " ".join(parts[0].split())[:40], parts[1].strip()
                    try:
                        nodeapi.parse_key(key)
                    except ValueError as e:
                        errors.append("%s: %s" % (name, e)); continue
                    if any(w["name"].lower() == name.lower() or w["key"] == key for w in d["wallets"]):
                        skipped += 1; continue
                    d["wallets"].append(dict(name=name, key=key)); added += 1
                if added:
                    V.save()
            if added:
                W.rescan()
                kick()
            r = state()
            r["info"] = "Aggiunti %d wallet, %d gia presenti." % (added, skipped) + ((" Rifiutati: " + "; ".join(errors[:5])) if errors else "")
            return r
        if path == "/api/wallet/delete":
            with W.lock:
                d["wallets"] = [w for w in d["wallets"] if w["name"] != str(b.get("name"))]
                V.save()
            W.rescan()
            kick()
            return state()
        if path == "/api/tg/token":
            token = str(b.get("token") or "").strip()
            if not re.fullmatch(r"\d{5,}:[A-Za-z0-9_\-]{20,}", token):
                raise Bad("Il codice del bot non sembra giusto (e del tipo 123456789:AA...).")
            try:
                me = watcher.tg_call(token, "getMe")
            except RuntimeError as e:
                raise Bad(str(e))
            with W.lock:
                d["tg"] = dict(token=token, chat=None, bot=me.get("username", ""))
                V.save()
            kick()
            return state()
        if path == "/api/tg/chat":
            tg = d.get("tg") or {}
            if not tg.get("token"):
                raise Bad("Prima inserisci il codice del bot.")
            try:
                ups = watcher.tg_call(tg["token"], "getUpdates", dict(timeout=0))
            except RuntimeError as e:
                raise Bad(str(e))
            chats = [u["message"]["chat"]["id"] for u in ups if u.get("message")]
            if not chats:
                raise Bad("Non ho ricevuto messaggi: apri il tuo bot su Telegram, scrivigli /start e riprova.")
            with W.lock:
                tg["chat"] = chats[-1]
                V.save()
            try:
                watcher.tg_call(tg["token"], "sendMessage", dict(chat_id=tg["chat"], text="Collegato: ti scrivero qui se un indirizzo dei tuoi wallet spende."))
            except RuntimeError as e:
                raise Bad(str(e))
            kick()
            return state()
        if path == "/api/tg/test":
            try:
                W.send("Prova: gli avvisi bitcoin ti scrivono qui.")
            except RuntimeError as e:
                raise Bad(str(e))
            return {"ok": True}
        if path == "/api/rescan":
            W.rescan()
            kick()
            return state()
        if path == "/api/password":
            try:
                V.change_password(str(b.get("old") or ""), str(b.get("new") or ""))
            except store.WrongPassword:
                raise Bad("La password attuale non e giusta.", 403)
            except ValueError as e:
                raise Bad(str(e))
            return {"ok": True}
        raise Bad("Non trovato.", 404)


def main():
    port = int(os.environ.get("PORT", "8766"))
    threading.Thread(target=W.loop, daemon=True).start()
    srv = ThreadingHTTPServer(("0.0.0.0", port), H)
    print("Avvisi in ascolto sulla porta %d, dati in %s" % (port, DATA), flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
