"""Archivio dei buoni: un file JSON (state.json) + i PDF in DATA_DIR/pdf. Scritture atomiche."""
import json
import os
import threading
import time

LOCK = threading.RLock()


class Store:
    def __init__(self, data_dir):
        self.dir = data_dir
        self.pdf_dir = os.path.join(data_dir, "pdf")
        self.path = os.path.join(data_dir, "state.json")
        os.makedirs(self.pdf_dir, exist_ok=True)
        self.d = dict(cfg={}, vouchers=[], sessions={})
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as f:
                self.d.update(json.load(f))

    def save(self):
        with LOCK:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.d, f, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass

    def pdf_path(self, vid):
        return os.path.join(self.pdf_dir, vid + ".pdf")

    def get(self, vid):
        return next((v for v in self.d["vouchers"] if v["id"] == vid), None)

    def add_pdf(self, vid, name, month, amount, data):
        p = self.pdf_path(vid)
        with open(p + ".tmp", "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(p + ".tmp", p)
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
        v = dict(id=vid, name=name, month=month, amount=amount, size=len(data), added=int(time.time()), spent_at=None)
        self.d["vouchers"].append(v)
        self.save()
        return v

    def delete(self, vid):
        self.d["vouchers"] = [v for v in self.d["vouchers"] if v["id"] != vid]
        try:
            os.remove(self.pdf_path(vid))
        except OSError:
            pass
        self.save()
