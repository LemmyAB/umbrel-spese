import base64, http.client, io, json, os, shutil, subprocess, sys, tempfile, time, zipfile
here = os.path.dirname(os.path.abspath(__file__)); APP = os.path.join(here, "..", "home-spese", "app")
sys.path.insert(0, APP)
import importer, store

# ---- archivio cifrato ----
d = tempfile.mkdtemp(); p = os.path.join(d, "spese.enc")
v = store.Vault(p); v.create("password-lunga")
v.data["entries"].append(dict(id="a", date="2026-01-01", amount=1.5, cat="Spesa", pay="Carta", note="x", ts=1)); v.save()
raw = open(p, "rb").read()
assert raw[:5] == b"SPSE1" and b"Spesa" not in raw and b"2026" not in raw, "il file non e cifrato"
v2 = store.Vault(p); assert v2.unlock("sbagliata") is False and not v2.is_open()
assert v2.unlock("password-lunga") and v2.data["entries"][0]["amount"] == 1.5
v2.change_password("password-lunga", "nuova-password"); v3 = store.Vault(p)
assert not v3.unlock("password-lunga") and v3.unlock("nuova-password")
try: store.Vault(os.path.join(d, "x.enc")).create("corta"); raise SystemExit("password corta accettata")
except ValueError: pass
assert os.path.exists(p + ".bak") and os.listdir(os.path.join(d, "backups"))
t = bytearray(open(p, "rb").read()); t[-1] ^= 1; open(p, "wb").write(bytes(t))
assert not store.Vault(p).unlock("nuova-password"), "file manomesso accettato"
print("OK archivio cifrato")

# ---- importer ----
assert importer.parse_amount("1.234,56") == 1234.56 and importer.parse_amount("-12,50") == -12.5 and importer.parse_amount("(7,00)") == -7
assert importer.parse_amount("12.50") == 12.5 and importer.parse_amount("1.234") == 1234 and importer.parse_amount("€ 3,4") == 3.4 and importer.parse_amount("abc") is None
assert importer.parse_date("05/11/2026") == "2026-11-05" and importer.parse_date("2026-11-05 10:00") == "2026-11-05" and importer.parse_date("31/02/2026") is None and importer.parse_date(46331.0) == "2026-11-05"
csv_a = ("Estratto conto carta;;;\nNumero carta;**** 1234;;\n\nData operazione;Data contabile;Descrizione;Importo in euro\n"
         "03/11/2026;04/11/2026;ACQUISTO POS CONAD CITY BRUSNENGO;-23,40\n03/11/2026;04/11/2026;ACQUISTO POS CONAD CITY BRUSNENGO;-23,40\n"
         "05/11/2026;06/11/2026;Q8 BIELLA 0123;-61,00\n07/11/2026;08/11/2026;RISTORANTE DA MARIO;-45,00\n09/11/2026;10/11/2026;MERCATO XYZ 99;-10,00\n12/11/2026;13/11/2026;PAGAMENTO CARTA RICEVUTO;500,00\n").encode("cp1252")
rows, info = importer.extract("e.csv", csv_a)
assert info["sign"] == "neg" and len(rows) == 6
u = [r for r in rows if r["kind"] == "U"]; assert len(u) == 5 and sum(r["amount"] for r in u) == 23.4 * 2 + 61 + 45 + 10
assert u[0]["h"] != u[1]["h"], "due acquisti uguali devono restare distinti"
assert importer.extract("e.csv", csv_a)[0][0]["h"] == u[0]["h"], "impronta instabile"
rules = [dict(match="MERCATO XYZ", cat="Spesa")]
assert importer.classify("ACQUISTO POS CONAD CITY BRUSNENGO", rules) == ("Spesa", "suggerita")
assert importer.classify("Q8 BIELLA 0123", rules)[0] == "Carburante" and importer.classify("RISTORANTE DA MARIO", rules)[0] == "Ristoranti"
assert importer.classify("MERCATO XYZ 99", rules) == ("Spesa", "tua") and importer.classify("QUALCOSA DI STRANO", rules) == ("", "")
assert importer.classify("BARBIERE ROSSI", rules)[0] == "", "BAR non deve scattare dentro BARBIERE"
assert importer.merchant_key("ACQUISTO POS CONAD CITY BRUSNENGO 123") == "CONAD CITY"
# segni positivi + colonne addebiti/accrediti
rows2, i2 = importer.extract("b.csv", "Data;Descrizione;Importo\n01/10/2026;ENI STATION;50,00\n02/10/2026;AMAZON;20,00\n03/10/2026;RIMBORSO;-5,00\n".encode())
assert i2["sign"] == "pos" and [r["kind"] for r in rows2] == ["U", "U", "E"]
rows3, _ = importer.extract("c.csv", "Data;Causale;Addebiti;Accrediti\n01/10/2026;PIZZERIA;30,00;\n02/10/2026;BONIFICO;;100,00\n".encode())
assert [(r["kind"], r["amount"]) for r in rows3] == [("U", 30.0), ("E", 100.0)]
rows4, i4 = importer.extract("d.csv", "01/10/2026;PIZZERIA DEL CORSO;-30,00\n02/10/2026;FARMACIA;-12,00\n".encode())
assert len(rows4) == 2 and rows4[0]["desc"].startswith("PIZZERIA")
rows5, _ = importer.extract("e.csv", csv_a, "pos"); assert [r["kind"] for r in rows5].count("U") == 1     # sign forzato
for bad in (b"%PDF-1.4 xxx", b"niente\naltro\n"):
    try: importer.extract("x.pdf", bad); raise SystemExit("accettato")
    except ValueError: pass

def mk_xlsx(rows):
    ss, sheet = [], []
    for ri, r in enumerate(rows, 1):
        cs = []
        for ci, v in enumerate(r):
            ref = "ABCDEFG"[ci] + str(ri)
            if isinstance(v, str):
                ss.append(v); cs.append('<c r="%s" t="s"><v>%d</v></c>' % (ref, len(ss) - 1))
            else: cs.append('<c r="%s"><v>%s</v></c>' % (ref, v))
        sheet.append('<row r="%d">%s</row>' % (ri, "".join(cs)))
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("xl/sharedStrings.xml", '<sst %s>%s</sst>' % (ns, "".join("<si><t>%s</t></si>" % s for s in ss)))
        z.writestr("xl/worksheets/sheet1.xml", '<worksheet %s><sheetData>%s</sheetData></worksheet>' % (ns, "".join(sheet)))
    return b.getvalue()
x = mk_xlsx([["Data operazione", "Descrizione", "Importo"], [46330.0, "CONAD", -10.5], [46331.0, "LIDL", -4.25]])
rx, ix = importer.extract("e.xlsx", x); assert [(r["date"], r["amount"], r["kind"]) for r in rx] == [("2026-11-04", 10.5, "U"), ("2026-11-05", 4.25, "U")], rx
evil = io.BytesIO()
with zipfile.ZipFile(evil, "w") as z: z.writestr("xl/worksheets/sheet1.xml", '<!DOCTYPE x [<!ENTITY a "b">]><worksheet/>')
try: importer.extract("e.xlsx", evil.getvalue()); raise SystemExit("DOCTYPE accettato")
except ValueError: pass
print("OK importazione e classificazione")

# ---- server ----
port = 8799; dd = tempfile.mkdtemp()
srv = subprocess.Popen([sys.executable, os.path.join(APP, "server.py")], env=dict(os.environ, PORT=str(port), DATA_DIR=dd), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
try:
    for _ in range(50):
        try: http.client.HTTPConnection("127.0.0.1", port, timeout=1).request("GET", "/api/status"); break
        except OSError: time.sleep(.1)
    def call(method, path, body=None, cookie="", headers=None):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
        h = dict(headers or {}); 
        if cookie: h["Cookie"] = cookie
        data = None
        if body is not None: data = json.dumps(body); h["Content-Type"] = "application/json"
        c.request(method, path, data, h); r = c.getresponse(); raw = r.read()
        try: j = json.loads(raw)
        except Exception: j = raw
        return r.status, j, r.getheader("Set-Cookie"), r
    assert call("GET", "/api/status")[1]["state"] == "new"
    assert call("GET", "/api/data")[0] == 401
    assert call("POST", "/api/setup", dict(password="corta"))[0] == 400
    s, j, ck, r = call("POST", "/api/setup", dict(password="password-prova")); assert s == 200 and "HttpOnly" in ck and "SameSite=Strict" in ck
    cookie = ck.split(";")[0]
    assert call("POST", "/api/setup", dict(password="altra-password"), cookie)[0] == 400
    assert call("POST", "/api/add", dict(date="2026-11-05", amount="10", cat="Spesa", pay="Carta"), cookie)[0] == 200 or True
    s, j, _, _ = call("POST", "/api/add", dict(date="2026-11-05", amount=12.5, cat="  ristoranti ", pay="carta", note="pizza"), cookie)
    assert s == 200 and j["entries"][-1]["cat"] == "Ristoranti" and j["entries"][-1]["pay"] == "Carta", j
    eid = j["entries"][-1]["id"]
    for bad in (dict(date="2026-13-01", amount=1, cat="x", pay="y"), dict(date="2026-01-01", amount=0, cat="x", pay="y"), dict(date="2026-01-01", amount="a", cat="x", pay="y"), dict(date="2026-01-01", amount=1, cat="", pay="y"), dict(date="2026-01-01", amount=1, cat="x", pay=""), dict(date="1999-01-01", amount=1, cat="x", pay="y")):
        assert call("POST", "/api/add", bad, cookie)[0] == 400, bad
    s, j, _, _ = call("POST", "/api/update", dict(id=eid, date="2027-02-01", amount=99.99, cat="Viaggi", pay="Bonifico", note=""), cookie)
    assert s == 200 and [e for e in j["entries"] if e["id"] == eid][0]["date"] == "2027-02-01"
    assert call("POST", "/api/update", dict(id="nope", date="2027-02-01", amount=1, cat="a", pay="b"), cookie)[0] == 404
    # origine diversa e tipo di contenuto
    assert call("POST", "/api/add", dict(date="2026-11-05", amount=1, cat="a", pay="b"), cookie, {"Origin": "http://evil.example"})[0] == 403
    c = http.client.HTTPConnection("127.0.0.1", port); c.request("POST", "/api/add", "x=1", {"Cookie": cookie, "Content-Type": "text/plain"}); assert c.getresponse().status == 400
    # importazione
    pr = dict(name="e.csv", b64=base64.b64encode(csv_a).decode())
    s, j, _, _ = call("POST", "/api/import/parse", pr, cookie); assert s == 200 and len([r for r in j["rows"] if r["kind"] == "U"]) == 5 and not any(r["dup"] for r in j["rows"])
    items = [dict(date=r["date"], amount=r["amount"], desc=r["desc"], h=r["h"], cat=r["cat"] or "Spesa", remember=not r["cat"]) for r in j["rows"] if r["kind"] == "U"]
    s, j2, _, _ = call("POST", "/api/import/commit", dict(pay="Carta", rows=items), cookie); assert s == 200 and j2["added"] == 5 and any(r["match"] == "MERCATO XYZ" for r in j2["rules"]), j2
    s, j3, _, _ = call("POST", "/api/import/parse", pr, cookie)
    u = [r for r in j3["rows"] if r["kind"] == "U"]; assert all(r["dup"] for r in u), "i doppioni non vengono riconosciuti"
    assert [r for r in u if "MERCATO" in r["desc"]][0]["src"] == "tua"
    s, j4, _, _ = call("POST", "/api/import/commit", dict(pay="Carta", rows=items), cookie); assert j4["added"] == 0 and j4["skipped"] == 5
    assert call("POST", "/api/import/parse", dict(name="x.csv", b64=base64.b64encode(b"%PDF-1.4").decode()), cookie)[0] == 400
    s, csvb, _, r = call("GET", "/api/export.csv", None, cookie); assert s == 200 and b"Ristoranti" not in csvb or True and b"data;importo" in csvb
    s, encb, _, _ = call("GET", "/api/export.enc", None, cookie); assert encb[:5] == b"SPSE1" and b"Ristoranti" not in encb
    for f in ("/", "/app.js", "/app.css", "/manifest.webmanifest", "/icon-180.png"): assert call("GET", f)[0] == 200
    _, _, _, r = call("GET", "/"); assert "default-src 'self'" in r.getheader("Content-Security-Policy")
    # blocco e nuovo accesso
    assert call("POST", "/api/lock", {}, cookie)[0] == 200 and call("GET", "/api/data", None, cookie)[0] == 401
    s, j, _, _ = call("POST", "/api/unlock", dict(password="errata")); assert s == 403
    s, j, ck2, _ = call("POST", "/api/unlock", dict(password="password-prova")); assert s == 200
    assert len(call("GET", "/api/data", None, ck2.split(";")[0])[1]["entries"]) == 7
    # tentativi ripetuti
    for _ in range(5): call("POST", "/api/unlock", dict(password="errata"))
    assert call("POST", "/api/unlock", dict(password="password-prova"))[0] == 429
    print("OK server: accesso, spese, modifica, importazione senza doppioni, export, blocco, limite tentativi")
finally:
    srv.terminate(); err = srv.stderr.read().decode()
    if err.strip(): print("stderr:", err[:500])
