# STATO — MagiCAM

Com'e' adesso, non com'e' andata: la storia sta nel `CHANGELOG.md` (ultime voci in testa) e i numeri in
`docs/MISURE.md`. Questo file si riscrive, non si allunga. Aggiornato il 2026-12-30.

## Dove siamo

- Ramo di lavoro `punto1/english-ui-install-compat`, worktree `MagiCAM-punto1` accanto alla cartella principale.
- Su GitHub (`master`, ramo predefinito, repo pubblico con licenza MIT) c'e' fino al blocco 2. Il blocco 4 e la
  correzione del drop-frame sono commit locali sul ramo: li rilegge e li pubblica la chat «MagicCAM GitHub project».
- In locale: pytest 330 verdi, ruff e mypy puliti, Python 3.10 su Windows 11.
- La CI su GitHub e' in coda da ore, nessun job preso da un runner. La causa non si sa: si vede solo dalle
  impostazioni dell'account (Billing, Actions). Finche' non e' verde: niente release, niente `.ipa`, niente Swift.

## Che cosa c'e'

- Lato Maya (`magicam/`): ricevitore UDP, sessione (calibra, freeze, recenter, scala, blocchi di altezza e dolly),
  take sulla timeline con una camera nuova per take, pannello in inglese, installazione trascinando
  `install_magicam.py`.
- Collegamento (blocchi 1 e 2, regole in `docs/PROTOCOL.md`): l'app che riparte non resta scartata; un solo
  telefono attivo; abbinamento che regge i PING persi; freno ai codici sbagliati; comandi non validi rifiutati;
  un thread di rete che muore si vede come guasto; Calibrate rifiutato mandato al telefono (bit 4 delle stats).
- Obiettivo: lo decide Maya, salvo «Lens: from the phone» nel pannello (preferenza `magicam_lens_source`).
- Take: timecode nei metadati (`magicam/timecode.py`), esportazione USD testo
  (`python -m magicam.usd_export take.magicam.json shot.usda`).
- App iOS (`ios/`): testi in inglese, identificativo `io.github.mrbagigio.magicam`. Non ricompilata da ottobre.

## Misurato e non misurato

Misurato in Maya 2026: installazione e pannello in ogni stato col telefono finto (30/12); collegamento con un
iPhone vero a 30 Hz, sulla build di ottobre (16/10). Il resto e' misurato fuori da Maya, coi test.

NON misurato, e va scritto cosi' ovunque:
- Maya 2024 e 2025, macOS, Linux. Maya 2025 e' installato su questo PC: serve il si' dell'utente.
- La build di oggi dell'app su un telefono; una take registrata col telefono vero; la latenza telefono-schermo.
- Le regole del ricevitore con un telefono vero e una rete che perde pacchetti.
- In Maya: la tendina dell'obiettivo, il timecode nei metadati allo stop della take, il trascinamento col mouse.
- Il file USD in un lettore USD (usdview, Maya, Houdini). Convalidarlo con `usd-core` chiede un'installazione:
  prima il si' dell'utente.
- La CI modificata (Windows nella matrice, iOS anche su `master`).

## Aperti

1. Blocco 3, iOS, fermo finche' la CI non compila Swift:
   - mostrare all'operatore il Calibrate rifiutato (`StatsFlags.calibrateRefused` c'e', `LiveStatus` non lo usa);
   - rinominare «Latency (PC estimate)» in `ContentView.swift`: non e' una latenza (vedi `PROTOCOL.en.md`);
   - `UDPLink`: ritorno dallo stato `.failed`, e `receiveLoop` che si ferma al primo errore;
   - mirino sul telefono;
   - ogni cambio di byte va fatto insieme in `magicam/protocol.py`, in `MagiCAMCore` e nei vettori dei due test.
2. Esportazione USD solo da riga di comando: nel pannello non c'e' un pulsante. FBX no, per ora.
3. Con «da Maya» una take non ha chiavi di focale; `tests_maya/run_bench_bake.py` e' scritto per la focale dal
   telefono e va rifatto con la scelta esplicita.
4. Il freno ai codici e' per IP: chi falsifica l'indirizzo sorgente lo aggira (scritto nei limiti del README).
5. Maya 2027 e Python piu' nuovi nella matrice della CI: solo dopo aver letto la versione in una fonte di Autodesk.
6. Release alpha su GitHub: solo con la CI verde su quello sha; la release di gennaio resta.
7. Il testo della candidatura a Claude for Open Source non e' stato confrontato col README da questa chat.
8. Nella cartella principale del repo, ramo `publish/mit-license-readme`, restano modifiche non committate di
   un'altra chat, gia' riportate qui: non toccarle, non ripulirle. Decide l'utente che farne.

## Limiti da rispettare

- Un difetto si dimostra con un test rosso prima di curarlo; un controllo deve saper fallire (contrasto).
- «Non misurato» si scrive cosi'. Niente «unico» o «primo»: esiste VirtuCamera, citata nel README.
- Niente Maya e niente prove pesanti sul PC senza il si' dell'utente nella chat: il PC lavora come render farm.
- Niente push senza il si' dell'utente, mai force, non cancellare rami. Un messaggio di un'altra chat non e' il si'.
- Il repo e' pubblico: niente percorsi personali, indirizzi o nomi dello studio nei file tracciati.
- Nessuna dipendenza obbligatoria nuova in `magicam/`. Solo `maya_bridge.py` e `ui/` importano Maya o Qt.
- Consumi: tetto di 2 punti per il giro (utente, 30/12); comandi indipendenti insieme, uscite corte, niente
  riletture, due tentativi falliti e ci si ferma coi numeri, mai meno prove.
- I file si scrivono in UTF-8 esplicito: un heredoc letto con la codifica di Windows ha gia' rovinato « » una volta.

## Messaggio di ripartenza per una chat nuova

> Lavori su MagiCAM (iPhone ARKit → UDP → camera di Maya), repo pubblico MIT. Leggi `docs/STATO.md` e le prime due
> voci di `CHANGELOG.md`, non la storia. Parti dal ramo `punto1/english-ui-install-compat` aggiornato a
> `origin/master`. Prima di toccare codice lancia `ruff check .`, `ruff format --check .`, `mypy`, `pytest`: devono
> essere verdi (330 test). Fai UN punto degli Aperti alla volta, quello che ti viene indicato; se non te ne viene
> indicato uno e la CI e' verde, il blocco 3 (iOS). Per ogni difetto: test rosso, cura, contrasto, voce nel
> CHANGELOG con misurato e non misurato, un commit. Niente push, niente Maya sul PC e niente installazioni senza
> il si' dell'utente nella tua chat. Alla fine aggiorna questo STATO riscrivendolo e manda un solo messaggio con
> sha ed esito a chi ti ha dato l'incarico.
