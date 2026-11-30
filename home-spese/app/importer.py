"""Lettura di estratti conto (CSV o XLSX) e classificazione delle spese a regole."""
import datetime
import hashlib
import io
import re
import zipfile
import xml.etree.ElementTree as ET

M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"

# ---------- lettura file ----------

def decode_text(raw):
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1", "replace")


def read_csv(raw):
    text = decode_text(raw)
    lines = [l for l in text.splitlines() if l.strip()]
    if not lines:
        return []
    sample = "\n".join(lines[:30])
    delim = max(";\t,|", key=lambda c: sample.count(c))
    import csv
    return [[c.strip() for c in r] for r in csv.reader(lines, delimiter=delim, quotechar='"')]


def _col(ref):
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def read_xlsx(raw):
    z = zipfile.ZipFile(io.BytesIO(raw))
    if sum(i.file_size for i in z.infolist()) > 60 * 2 ** 20:
        raise ValueError("File troppo grande.")

    def load(name):
        b = z.read(name)
        if b"<!DOCTYPE" in b or b"<!ENTITY" in b:
            raise ValueError("File non valido.")
        return ET.fromstring(b)
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in load("xl/sharedStrings.xml").findall(M + "si"):
            shared.append("".join(t.text or "" for t in si.iter(M + "t")))
    best = []
    for name in sorted(n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n)):
        rows = []
        for r in load(name).iter(M + "row"):
            cells = {}
            for c in r.findall(M + "c"):
                t = c.get("t")
                v = c.find(M + "v")
                if t == "s" and v is not None:
                    val = shared[int(v.text)]
                elif t == "inlineStr":
                    val = "".join(x.text or "" for x in c.iter(M + "t"))
                elif v is not None and v.text is not None:
                    try:
                        val = float(v.text) if t in (None, "n") else v.text
                    except ValueError:
                        val = v.text
                else:
                    continue
                cells[_col(c.get("r"))] = val
            if cells:
                rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
        if len(rows) > len(best):
            best = rows
    return best


def read_rows(name, raw):
    if raw[:2] == b"PK":
        return read_xlsx(raw)
    if raw[:4] == b"%PDF":
        raise ValueError("I PDF non si leggono: dal sito della banca scarica l'estratto in CSV o Excel.")
    if name.lower().endswith((".numbers", ".xls")):
        raise ValueError("Formato non supportato: esporta il file in CSV o Excel (.xlsx).")
    return read_csv(raw)

# ---------- date e importi ----------

def parse_date(v, order="dmy"):
    if isinstance(v, float):
        if 36526 <= v <= 73050:
            return (datetime.date(1899, 12, 30) + datetime.timedelta(days=int(v))).isoformat()
        return None
    s = str(v).strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.match(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})", s)
        if not m:
            return None
        d, mo, y = map(int, m.groups())
        if order == "mdy":
            d, mo = mo, d
        if y < 100:
            y += 2000
    try:
        dt = datetime.date(y, mo, d)
    except ValueError:
        return None
    return dt.isoformat() if 2000 <= y <= 2100 else None


def parse_amount(v):
    if isinstance(v, float):
        return v
    s = str(v).strip()
    if not s:
        return None
    neg = s.startswith("(") and s.endswith(")") or s.endswith("-") or s.startswith("-") or s.startswith("−")
    s = re.sub(r"[^\d.,]", "", s)
    if not s or not re.search(r"\d", s):
        return None
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", s):
        s = s.replace(".", "")
    try:
        x = float(s)
    except ValueError:
        return None
    return -x if neg else x

# ---------- individuazione delle colonne ----------

def _norm_head(s):
    return re.sub(r"\s+", " ", str(s).strip().lower())

DATE_PRI = ["data operazione", "data transazione", "data movimento", "data contabile", "data acquisto", "data", "date", "data valuta", "data di inizio", "data inizio", "started date", "data di completamento", "completed date"]
DESC_KEYS = ["descrizione", "causale", "dettagli", "dettaglio", "esercente", "description", "merchant", "controparte", "beneficiario", "operazione", "movimento"]
AMT_KEYS = ["importo in euro", "importo eur", "importo", "amount", "ammontare", "valore", "euro"]
DEB_KEYS = ["addebiti", "addebito", "dare", "uscite", "uscita", "debit"]
STATE_KEYS = ["state", "stato", "status"]
PROD_KEYS = ["prodotto", "product"]
FEE_KEYS = ["costo", "commissioni", "commissione", "fee", "spese"]
BAD_STATE = ("ANNULL", "RIFIUT", "FALLIT", "REVERT", "DECLIN", "CANCEL", "FAILED", "REJECT", "STORNAT")
SKIP_PROD = ("RISPARM", "SAVING", "POCKET", "VAULT", "SALVADANAI")
CRE_KEYS = ["accrediti", "accredito", "avere", "entrate", "entrata", "credit"]


def _find(head, keys, exclude=()):
    for k in keys:
        for i, h in enumerate(head):
            if i in exclude:
                continue
            if h == k or (len(k) > 4 and k in h):
                return i
    return None


def date_order(values):
    """'mdy' (all'americana, es. 11/27/2026) se il file lo mostra, altrimenti 'dmy'."""
    first_big = second_big = False
    for v in values:
        m = re.match(r"^\s*(\d{1,2})[/\-.](\d{1,2})[/\-.]\d{2,4}", str(v))
        if m:
            first_big |= int(m.group(1)) > 12
            second_big |= int(m.group(2)) > 12
    return "mdy" if second_big and not first_big else "dmy"


def find_columns(rows):
    for idx, r in enumerate(rows[:40]):
        head = [_norm_head(c) for c in r]
        di = _find(head, DATE_PRI)
        if di is None:
            continue
        deb = _find(head, DEB_KEYS, (di,))
        cre = _find(head, CRE_KEYS, (di,))
        am = _find(head, AMT_KEYS, (di,))
        if am is None and deb is None:
            continue
        ds = _find(head, DESC_KEYS, (di, am, deb, cre))
        st = _find(head, STATE_KEYS, (di, am, deb, cre))
        pr = _find(head, PROD_KEYS, (di, am, deb, cre))
        fe = _find(head, FEE_KEYS, (di, am, deb, cre, ds))
        used = {x for x in (di, am, deb, cre) if x is not None}
        more = [i for i, h in enumerate(head) if i not in used and any(h == k or (len(k) > 4 and k in h) for k in DESC_KEYS)]
        if ds is not None:
            more = [ds] + [i for i in more if i != ds]
        return dict(header=idx, date=di, desc=ds, descs=more, state=st, prod=pr, fee=fe, amount=am, debit=deb, credit=cre)
    # senza intestazione: si indovina dal contenuto
    for idx, r in enumerate(rows[:40]):
        dcols = [i for i, c in enumerate(r) if parse_date(c)]
        if not dcols:
            continue
        nums = [i for i, c in enumerate(r) if i not in dcols and parse_amount(c) is not None and re.search(r"[,.]\d{1,2}\b", str(c))]
        txt = [i for i, c in enumerate(r) if isinstance(c, str) and len(c) > 3 and parse_amount(c) is None]
        if nums and txt:
            return dict(header=idx - 1, date=dcols[0], desc=max(txt, key=lambda i: len(str(r[i]))), amount=nums[-1], debit=None, credit=None)
    return None

# ---------- parole chiave e classificazione ----------

NOISE = {"ACQUISTO", "PAGAMENTO", "POS", "CARTA", "CARD", "SU", "DEL", "IL", "LA", "DI", "DA", "ITA", "IT", "EUR", "PURCHASE", "COMPRA",
         "ADDEBITO", "SEPA", "DD", "SDD", "PER", "FATTURA", "A", "VOSTRO", "CARICO", "INCASSO", "BONIFICO", "CIRCUITO", "VISA", "MASTERCARD", "PRESSO", "TRANSAZIONE", "OPERAZIONE", "N", "NR", "SRL", "SPA", "SNC", "SAS", "E"}


def norm_desc(s):
    s = re.sub(r"[^A-Z0-9 ]+", " ", str(s).upper())
    return " ".join(s.split())


def merchant_key(desc):
    toks = [t for t in norm_desc(desc).split() if not t.isdigit() and t not in NOISE and len(t) > 1]
    clean = [t for t in toks if not re.search(r"\d", t)]
    toks = clean if len(clean) >= 2 else [re.sub(r"\d+", "", t) or t for t in toks]
    return " ".join(toks[:2])


DEFAULT_RULES = {
    "Carburante": ["ENI", "ENI STATION", "Q8", "TAMOIL", "ESSO", "IP STATION", "SHELL", "AREA DI SERVIZIO", "DISTRIBUTORE", "CARBURANT", "KUWAIT", "AGIP", "ERG"],
    "Spesa": ["CONAD", "COOP", "ESSELUNGA", "LIDL", "EUROSPIN", "CARREFOUR", "MD", "PAM", "IPER", "FAMILA", "DESPAR", "ALDI", "SUPERMERCAT", "BENNET", "TIGROS", "PENNY", "SIGMA", "PRIX", "NATURASI"],
    "Ristoranti": ["RISTORANT", "PIZZERIA", "TRATTORIA", "OSTERIA", "MCDONALD", "BURGER", "KFC", "SUSHI", "GELATERIA", "PASTICCERIA", "CAFFE", "BIRRERIA", "PANINOTECA", "AUTOGRILL", "JUST EAT", "DELIVEROO", "GLOVO", "BAR"],
    "Viaggi": ["UBER", "BOLT", "FREE NOW", "BOOKING", "AIRBNB", "RYANAIR", "EASYJET", "ITA AIRWAYS", "ALITALIA", "TRENITALIA", "ITALO", "FLIXBUS", "HOTEL", "ALBERGO", "AUTOSTRAD", "TELEPASS", "EXPEDIA", "CAMPING", "AREA SOSTA", "PARCHEGGIO"],
    "Abbonamenti": ["UBER ONE", "NETFLIX", "SPOTIFY", "PRIME VIDEO", "DISNEY", "DAZN", "APPLE COM BILL", "GOOGLE ONE", "YOUTUBE", "ICLOUD", "NOW TV"],
    "Salute": ["FARMACIA", "PARAFARM", "OSPEDALE", "CLINICA", "OCULIST", "DENTIST", "LABORATORIO ANALISI", "POLIAMBULATORIO"],
    "Shopping online": ["AMAZON", "AMZN", "EBAY", "ZALANDO", "ALIEXPRESS", "SHEIN"],
    "Multe": ["MULTA", "POLIZIA LOCALE", "COMANDO POLIZIA", "VERBALE"],
    "Riparazioni veicoli": ["OFFICINA", "GOMMIST", "CARROZZERIA", "AUTORICAMBI", "REVISIONE"],
    "Riparazioni casa": ["LEROY MERLIN", "BRICO", "OBI", "FERRAMENTA", "IDRAULIC", "ELETTRICIST", "BRICOMAN"],
    "Tasse": ["AGENZIA ENTRATE", "AGENZIA DELLE ENTRATE", "F24"],
    "Abbigliamento": ["H M", "ZARA", "DECATHLON", "OVS", "UNIQLO", "CALZEDONIA", "INTIMISSIMI"],
}


IGNORE = "__ignora__"
# Addebiti cumulativi di carta sul conto: il dettaglio sta nell'estratto della carta, quindi non vanno contati due volte.
DEFAULT_IGNORE = ["PRELIEVO DA POCKET", "ACCREDITA EUR", "CONVERSIONE IN", "CAMBIA VALUTA", "AMERICAN EXP", "AMERICANEXP", "AMEX", "AMEXCO", "AM EX"]


def _hit(padded, kw):
    kw = norm_desc(kw)
    return (" %s " % kw in padded) if len(kw) <= 4 else (kw in padded)


def classify(desc, user_rules):
    """(categoria, 'tua'|'suggerita'|'') secondo le regole imparate e quelle predefinite.
    Vince la parola chiave piu lunga, cosi \"UBER ONE\" batte \"UBER\"."""
    padded = " %s " % norm_desc(desc)
    for r in sorted(user_rules, key=lambda r: -len(r["match"])):
        if r["match"] and " %s " % r["match"] in padded:
            return r["cat"], "tua"
    if any(_hit(padded, kw) for kw in DEFAULT_IGNORE):
        return IGNORE, "suggerita"
    best = ("", 0)
    for cat, kws in DEFAULT_RULES.items():
        for kw in kws:
            if _hit(padded, kw) and len(kw) > best[1]:
                best = (cat, len(kw))
    return (best[0], "suggerita") if best[0] else ("", "")

# ---------- estrazione delle righe ----------

def extract(name, raw, sign=None):
    """Legge il file e restituisce (righe, informazioni). Riga: data, desc, amount (sempre positivo),
    kind 'U' (spesa) o 'E' (accredito), h (impronta per riconoscere i doppioni)."""
    rows = read_rows(name, raw)
    cols = find_columns(rows)
    if not cols:
        raise ValueError("Non trovo le colonne data e importo. Scrivimi com'e fatto il file e lo adatto.")
    parsed = []
    body = rows[cols["header"] + 1:]
    order = date_order([r[cols["date"]] for r in body if cols["date"] < len(r)])
    for r in body:
        get = lambda i: r[i] if i is not None and i < len(r) else ""
        d = parse_date(get(cols["date"]), order)
        if not d:
            continue
        stv = str(get(cols.get("state"))).upper()
        if stv and any(b in stv for b in BAD_STATE):
            continue
        prv = str(get(cols.get("prod"))).upper()
        if prv and any(b in prv for b in SKIP_PROD):
            continue
        fee = abs(parse_amount(get(cols.get("fee"))) or 0)
        parts = []
        for ci in (cols.get("descs") or ([cols["desc"]] if cols["desc"] is not None else [])):
            t = " ".join(str(get(ci)).split())
            if t and t not in parts and not any(t in p for p in parts):
                parts.append(t)
        desc = " ".join(parts)
        if cols["amount"] is not None:
            a = parse_amount(get(cols["amount"]))
            if a is None or a == 0:
                continue
            parsed.append([d, desc, a, None, fee])
        else:
            deb, cre = parse_amount(get(cols["debit"])), parse_amount(get(cols["credit"]))
            if deb:
                parsed.append([d, desc, abs(deb), "U", 0])
            elif cre:
                parsed.append([d, desc, abs(cre), "E", 0])
    if sign not in ("neg", "pos"):
        signed = [p for p in parsed if p[3] is None]
        sign = "neg" if sum(1 for p in signed if p[2] < 0) > sum(1 for p in signed if p[2] > 0) else "pos"
    out, seen = [], {}
    for d, desc, a, kind, fee in parsed:
        if kind is None:
            kind = ("U" if a < 0 else "E") if sign == "neg" else ("U" if a > 0 else "E")
        cents = int(round((abs(a) + (fee if kind == "U" else 0)) * 100))
        base = "%s|%d|%s|%s" % (d, cents, kind, norm_desc(desc))
        seen[base] = seen.get(base, 0) + 1
        out.append(dict(date=d, desc=desc, amount=cents / 100, kind=kind,
                        h=hashlib.sha1(("%s|%d" % (base, seen[base])).encode()).hexdigest()[:16], key=merchant_key(desc)))
    return out, dict(sign=sign, found=len(out))
