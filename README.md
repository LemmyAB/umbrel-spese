# Spese per Umbrel

App personale per le spese: importo, categoria, modalità di pagamento, data (anche future, per le spese previste),
riepiloghi per mese e per anno, importazione degli estratti conto (CSV o Excel) con classificazione.
I dati stanno in un solo file cifrato (AES-256-GCM, chiave da password con scrypt) in `~/umbrel/app-data/home-spese/data/spese.enc`.

## Installazione (negozio di app personale)
1. Crea su GitHub un repository **pubblico** (per esempio `umbrel-spese`) e carica il contenuto di questa cartella
   (`umbrel-app-store.yml` e la cartella `home-spese/`). Nel repository ci sono solo programmi, nessun dato.
2. Su Umbrel: App Store, menu in alto a destra (tre puntini), «Community App Stores», incolla l'indirizzo del repository, Aggiungi.
3. Apri il negozio «Home», scegli «Spese» e premi Installa. Al primo avvio scarica la libreria di cifratura (circa un minuto).
4. Apri l'app, scegli la password. Dopo ogni riavvio di Umbrel la digiti una volta sola.

Dal telefono, con Tailscale attivo: `http://<nome-o-IP-tailscale-di-umbrel>:8765`. In Safari: Condividi, Aggiungi alla schermata Home.

## Copie e recupero
- `spese.enc.bak` è la versione precedente, `backups/` contiene una copia al giorno (ultimi 30 giorni).
- Dall'app: Altro, «Scarica copia cifrata». Senza la password il file non si apre: non esiste recupero.

## Prove
    python3 -I tests/test_backend.py
    python3 -I tests/test_ui.py     # richiede playwright
