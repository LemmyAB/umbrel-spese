"""Archivio cifrato delle spese: un solo file, AES-256-GCM, chiave da password con scrypt.
La chiave resta solo in memoria. Il file su disco non e leggibile senza la password."""
import datetime
import glob
import hashlib
import hmac
import json
import os
import secrets
import shutil
import threading
import zlib

MAGIC = b"SPSE1"
SCRYPT = dict(n=2 ** 15, r=8, p=1, maxmem=2 ** 26, dklen=32)

BASE_CATS = ["Assicurazione auto", "Assicurazione casa", "Assicurazione camper", "Assicurazione capofamiglia",
             "Assicurazione medica", "INPS", "Tasse", "Riparazioni casa", "Multe", "Riparazioni veicoli", "Viaggi",
             "Ristoranti", "Spesa", "Carburante", "Abbonamenti", "Salute", "Abbigliamento", "Shopping online", "Altro"]
BASE_PAYS = ["Contanti", "Carta", "Bancomat", "Bonifico", "Satispay", "PayPal"]


def _key(password, salt):
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, **SCRYPT)


def _seal(key, salt, obj):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    header = MAGIC + salt
    nonce = secrets.token_bytes(12)
    raw = zlib.compress(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 9)
    return header + nonce + AESGCM(key).encrypt(nonce, raw, header)


def _open(key, blob):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    header, nonce, ct = blob[:21], blob[21:33], blob[33:]
    return json.loads(zlib.decompress(AESGCM(key).decrypt(nonce, ct, header)).decode("utf-8"))


class WrongPassword(Exception):
    pass


class Vault:
    def __init__(self, path):
        self.path = path
        self.key = None
        self.salt = None
        self.data = None
        self.lock = threading.RLock()

    def exists(self):
        return os.path.exists(self.path)

    def is_open(self):
        return self.data is not None

    def create(self, password):
        with self.lock:
            if self.exists():
                raise ValueError("Esiste gia un archivio.")
            if len(password) < 8:
                raise ValueError("La password deve avere almeno 8 caratteri.")
            self.salt = secrets.token_bytes(16)
            self.key = _key(password, self.salt)
            self.data = {"v": 1, "entries": [], "rules": []}
            self.save()

    def unlock(self, password):
        """True se la password e giusta. Alla prima apertura legge e decifra il file."""
        with self.lock:
            if self.is_open():
                return hmac.compare_digest(_key(password, self.salt), self.key)
            with open(self.path, "rb") as f:
                blob = f.read()
            if blob[:5] != MAGIC:
                raise ValueError("File non riconosciuto.")
            salt = blob[5:21]
            key = _key(password, salt)
            try:
                data = _open(key, blob)
            except Exception:
                return False
            self.salt, self.key, self.data = salt, key, data
            return True

    def change_password(self, old, new):
        with self.lock:
            if not self.unlock(old):
                raise WrongPassword()
            if len(new) < 8:
                raise ValueError("La nuova password deve avere almeno 8 caratteri.")
            self.salt = secrets.token_bytes(16)
            self.key = _key(new, self.salt)
            self.save()

    def lock_now(self):
        with self.lock:
            self.key = self.salt = self.data = None

    def save(self):
        with self.lock:
            blob = _seal(self.key, self.salt, self.data)
            d = os.path.dirname(self.path)
            os.makedirs(d, exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "wb") as f:
                f.write(blob)
                f.flush()
                os.fsync(f.fileno())
            if os.path.exists(self.path):
                shutil.copy2(self.path, self.path + ".bak")           # versione precedente
                self._daily_backup(d)
            os.replace(tmp, self.path)

    def _daily_backup(self, d):
        bdir = os.path.join(d, "backups")
        os.makedirs(bdir, exist_ok=True)
        dest = os.path.join(bdir, "spese-%s.enc" % datetime.date.today().strftime("%Y%m%d"))
        if not os.path.exists(dest):
            shutil.copy2(self.path, dest)
            for old in sorted(glob.glob(os.path.join(bdir, "spese-*.enc")))[:-30]:
                os.remove(old)

    def raw(self):
        with open(self.path, "rb") as f:
            return f.read()
