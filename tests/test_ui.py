import base64, os, subprocess, sys, tempfile, time, http.client
from playwright.sync_api import sync_playwright
here = os.path.dirname(os.path.abspath(__file__)); APP = os.path.join(here, "..", "home-spese", "app")
port = 8798; dd = tempfile.mkdtemp()
srv = subprocess.Popen([sys.executable, os.path.join(APP, "server.py")], env=dict(os.environ, PORT=str(port), DATA_DIR=dd), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
csvp = os.path.join(dd, "estratto.csv")
open(csvp, "w", encoding="cp1252").write("Data operazione;Data contabile;Descrizione;Importo in euro\n"
  "03/11/2026;04/11/2026;ACQUISTO POS CONAD CITY BRUSNENGO;-23,40\n05/11/2026;06/11/2026;Q8 BIELLA 0123;-61,00\n"
  "07/11/2026;08/11/2026;MERCATO XYZ 99;-10,00\n08/11/2026;08/11/2026;MERCATO XYZ 12;-7,50\n10/11/2026;10/11/2026;PAGAMENTO RICEVUTO;300,00\n"
  "02/01/2025;02/01/2025;VECCHIA SPESA;-5,00\n")
def waitt(pg, sel, text, t=8):
    end = time.time() + t
    while time.time() < end:
        if text in (pg.text_content(sel) or ""): return
        time.sleep(.05)
    raise AssertionError("atteso %r in %s, trovato %r" % (text, sel, pg.text_content(sel)))
try:
    for _ in range(50):
        try: http.client.HTTPConnection("127.0.0.1", port, timeout=1).request("GET", "/api/status"); break
        except OSError: time.sleep(.1)
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--no-sandbox"])
        ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2); pg = ctx.new_page()
        errs = []; pg.on("pageerror", lambda e: errs.append(str(e))); pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
        base = "http://127.0.0.1:%d/" % port
        pg.goto(base); pg.wait_for_selector("#gate:not([hidden])")
        assert pg.text_content("#gate-title") == "Scegli una password"
        pg.fill("#pw", "password-prova"); pg.fill("#pw2", "diversa"); pg.click("#gate-btn"); assert "non coincidono" in pg.inner_text("#gate-msg")
        pg.fill("#pw2", "password-prova"); pg.click("#gate-btn"); pg.wait_for_selector("#app:not([hidden])")
        # nuova spesa
        pg.fill("#amount", "12,50"); pg.click("#add"); assert "categoria" in pg.inner_text("#msg").lower()
        pg.click("#chips >> text=Ristoranti"); pg.click("#add"); assert "pagato" in pg.inner_text("#msg").lower()
        pg.click("#paychips >> text=Contanti"); pg.click("#add"); waitt(pg, "#msg", "aggiunti")
        assert "12,50" in pg.inner_text("#total") and "Contanti" in pg.inner_text("#list")
        # nuova categoria e metodo, data futura (previsto)
        pg.fill("#amount", "900"); pg.click("#chips >> text=+ Nuova"); pg.fill("#newcat", "assicurazione furgone"); pg.click("#paychips >> text=+ Nuovo"); pg.fill("#newpay", "RID")
        pg.fill("#date", "2027-02-10"); pg.click("#add"); waitt(pg, "#msg", "aggiunti")
        pg.click("#m-year"); assert "2027" in pg.inner_text("#mlabel") and "Riepilogo previsto" in pg.text_content("#h-month") and "900,00" in pg.inner_text("#total")
        assert "Assicurazione furgone" in pg.inner_text("#bars") and "RID" in pg.inner_text("#paybars") and "Prevista" in pg.inner_text("#list")
        pg.click("#m-month")
        # modifica
        pg.goto(base); pg.wait_for_selector("#app:not([hidden])")
        pg.click("#list >> text=Modifica"); assert pg.input_value("#amount") == "12,5" and pg.inner_text("#add") == "Salva modifica"
        pg.fill("#amount", "13,00"); pg.click("#add"); waitt(pg, "#msg", "Modifica salvata"); assert "13,00" in pg.inner_text("#total")
        # importazione
        pg.click("#t-importa"); pg.set_input_files("#imp-file", csvp); pg.wait_for_selector("#imp-prev:not([hidden])")
        s = pg.inner_text("#imp-sum"); assert "accrediti ignorati" in s and "da classificare: 2" in s, s     # anno 2026: 4 spese, MERCATO x2 da classificare
        assert pg.is_disabled("#imp-go") and "Classifica ancora 2" in pg.inner_text("#imp-go")
        pg.locator("#imp-list input[type=text]").first.fill("Spesa"); pg.locator("#imp-list input[type=text]").first.dispatch_event("change")
        waitt(pg, "#imp-sum", "da classificare: 0")      # la scelta si applica agli esercenti uguali
        pg.screenshot(path="/tmp/imp.png", full_page=True)
        pg.click("#imp-go"); pg.wait_for_selector("#v-spese:not([hidden])"); waitt(pg, "#msg", "Importate 4")
        assert "Novembre 2026".lower() in pg.inner_text("#mlabel").lower() and "Carburante" in pg.inner_text("#bars") and "Spesa" in pg.inner_text("#bars")
        # secondo import: tutti doppioni, regola ricordata
        pg.click("#t-importa"); pg.set_input_files("#imp-file", csvp); pg.wait_for_selector("#imp-prev:not([hidden])")
        s = pg.inner_text("#imp-sum"); assert "4 già presenti" in s and "da classificare: 0" in s, s
        assert pg.is_disabled("#imp-go")
        pg.select_option("#imp-year", "all"); assert "5 spese nel file" in pg.inner_text("#imp-sum")
        pg.click("#t-altro"); assert "MERCATO XYZ → Spesa" in pg.inner_text("#rules")
        pg.screenshot(path="/tmp/altro.png", full_page=True)
        # eliminazione con doppio tocco e blocco
        pg.click("#t-spese"); n = pg.locator("#list li").count()
        pg.locator("#list li .acts button >> text=Elimina").first.click(); pg.locator("#list li .acts button.sure").first.click()
        waitt(pg, "#msg", "eliminata"); assert pg.locator("#list li").count() == n - 1
        pg.screenshot(path="/tmp/spese.png", full_page=True)
        pg.click("#t-altro"); pg.click("#lock"); pg.wait_for_selector("#gate:not([hidden])"); assert pg.text_content("#gate-title") == "Sblocca"
        pg.fill("#pw", "sbagliata"); pg.click("#gate-btn"); waitt(pg, "#gate-msg", "sbagliata")
        pg.fill("#pw", "password-prova"); pg.click("#gate-btn"); pg.wait_for_selector("#app:not([hidden])")
        bb = pg.locator("main").bounding_box(); assert bb["x"] >= 0 and bb["x"] + bb["width"] <= 390, bb
        # tema scuro
        pg2 = b.new_context(viewport={"width": 390, "height": 844}, color_scheme="dark").new_page(); pg2.goto(base); pg2.wait_for_selector("#gate:not([hidden])"); pg2.screenshot(path="/tmp/dark.png")
        errs = [e for e in errs if "403" not in e]; assert not errs, errs
        print("OK interfaccia: password, spesa, nuova categoria/metodo, previste, modifica, import con regole e doppioni, eliminazione, blocco")
        b.close()
finally:
    srv.terminate()
