# STATO — MagiCAM

Com'e' adesso, non com'e' andata: la storia sta nel `CHANGELOG.md` (ultime voci in testa) e i numeri in
`docs/MISURE.md`. Questo file si riscrive, non si allunga. Aggiornato il 2026-12-31.

## Dove siamo

- Ramo di lavoro `punto1/english-ui-install-compat`, worktree `MagiCAM-punto1` accanto alla cartella principale.
- Su GitHub (`master`, ramo predefinito, repo pubblico con licenza MIT) ci sono i blocchi 1, 2 e 4, compresa la
  correzione del drop-frame. Il mirino e' scritto e provato (31/12): provato in Maya il 31/12, manca la prova su un iPhone.
- La CI su GitHub e' ripartita il 30/12 dopo ore in coda (causa non nota). Python: 369 test verdi su Linux e Windows fino a `61d101f`; 392 su `f285fe4` col primo gruppo di robustezza, compresi i 2 sul file USD che girano solo nella CI (eseguiti, non saltati);
  3.10 e 3.11. iOS: verde su `772cbac`, col mirino: test Swift e build non firmata dell'app (rosso su `00fefe5` per un vettore
  sbagliato nel test, vedi CHANGELOG).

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
- App iOS (`ios/`): testi in inglese, identificativo `io.github.mrbagigio.magicam`. Compilata dalla CI, mai provata oggi su un telefono.

## Misurato e non misurato

Punto 12, 31/12, telefono finto e Maya 2026 vero (`tests_maya/run_maya_vero.py`): pannello, camera, obiettivo,
ciak, take, mirino, QR letto dallo schermo, chiave nuova e recupero dopo un Maya ucciso. Mancano iPhone e Wi-Fi veri.
Camminata intera (`tests_maya/run_camminata.py`), 01/01/2027: le chiavi della take escono dal solver (`solver.py`), entro
0,1 cm con la rete buona e 0,5 col Wi-Fi «far»; la camera dal vivo resta entro 2 cm e 2 gradi.
Scatola nera (`blackbox.py`, «Record raw phone data»): tutte le pose ricevute, da ripassare con `replay`. Nella prova con
l'iPhone va ACCESA: serve a tarare filtro, solver e soglie dei salti, che oggi sono ipotesi.
Salti di ARKit col tracking buono: assorbiti dalla sessione (a 60 Hz sopra circa 7 cm o 10 gradi; a 30 Hz 15 e 29). Sotto, o se ARKit corregge
piano, non si vedono. Dopo un salto il punto di partenza non e' piu' lo stesso nella stanza: ricalibrare fra due riprese.
Dopo la prova: dividere `maya_bridge.py` (una classe di oltre 700 righe) e `_build` del pannello, senza cambiare niente.
Aperto: a fine banco Maya spesso non si chiude da solo (nessun thread rimasto e' di MagiCAM); se Maya si blocca mentre
gira, la take scorre piu' in fretta del vero.
Mirino: 22-23 immagini al secondo a 960 pixel in Maya 2026, telefono finto sullo stesso PC. Orizzonte dritto comunque
si tenga il telefono a Calibrate (`tests/test_orizzonte.py`).
App in orizzontale: vista da regia e avvisi (poca luce, pochi dettagli, troppo veloce, ruotato dopo Calibrate), provata nel
simulatore in CI con pose e luce finte. Le soglie della luce (150 e 250 lumen) sono ipotesi. Visto e non curato: con
«ROTATED» il banner in verticale resta verde; i comandi coprono i bordi dell'immagine.
Prossimo (chiesto dall'utente): memoria della stanza (ARWorldMap), altezza vera dal pavimento, poi LiDAR.

Misurato in Maya 2026: installazione e pannello in ogni stato col telefono finto (30/12); collegamento con un
iPhone vero a 30 Hz, sulla build di ottobre (16/10). Il resto e' misurato fuori da Maya, coi test.

NON misurato, e va scritto cosi' ovunque:
- Maya 2024 e 2025, macOS, Linux. Maya 2025 e' installato su questo PC: serve il si' dell'utente.
- La build di oggi dell'app su un telefono; una take registrata col telefono vero; la latenza telefono-schermo.
- Le regole del ricevitore con un telefono vero e una rete che perde pacchetti.
- In Maya: la tendina dell'obiettivo, il timecode nei metadati allo stop della take, il trascinamento col mouse.
- Il file USD in un lettore USD (usdview, Maya, Houdini). Convalidarlo con `usd-core` chiede un'installazione:
  prima il si' dell'utente.

## Aperti

1. iOS (Swift si compila solo sulla CI):
   - mirino: da provare in Maya e su un iPhone vero, coi numeri da scrivere in `docs/MISURE.md`;
   - riconnessione e Calibrate rifiutato da provare su un iPhone vero, spegnendo e riaccendendo il Wi-Fi;
   - ogni cambio di byte va fatto insieme in `magicam/protocol.py`, in `MagiCAMCore` e nei vettori dei due test.
1b. Telefono simulato (utente, 31/12). Il pezzo Python c'e': `magicam/fake_phone.py` e la batteria
   `python -m magicam.sim_battery` (9 scenari su 9); manca la focale vera al posto dell'ipotesi. L'app nel simulatore iOS e' fatta (punto 10). Appunti:
   - telefono finto in Python, profilo «iPhone 13 Pro», estendendo `magicam/simulator.py`: codice e PING, comandi,
     lettura delle stats, richiesta e ricomposizione del mirino, focale e misura dell'immagine, mano che trema,
     buchi di rete, app che riparte; contro il ricevitore vero in loopback. Deve saper fallire: provarlo contro
     un difetto gia' curato (per esempio il test A, tolta la cura);
   - l'app vera nel simulatore iOS sulla CI, con una sorgente di pose finta al posto di ARKit e schermate salvate.
     Prima va letto sulla documentazione Apple se ARKit gira nel simulatore: per ora e' un'ipotesi che non giri;
   - l'app non legge il giroscopio: prende da ARKit la posa gia' fusa. Si simula l'uscita di ARKit;
   - le misure del telefono da una fonte Apple o da `docs/MISURE.md`, con la fonte scritta; il resto e' ipotesi;
   - tutto cio' che e' simulato resta «non misurato su un iPhone vero».
2. Esportazione USD solo da riga di comando: nel pannello non c'e' un pulsante. FBX no, per ora.
3. Con «da Maya» una take non ha chiavi di focale; `tests_maya/run_bench_bake.py` e' scritto per la focale dal
   telefono e va rifatto con la scelta esplicita.
4. Il freno ai codici e' per IP: chi falsifica l'indirizzo sorgente lo aggira (scritto nei limiti del README).
5. Maya 2027 e Python piu' nuovi nella matrice della CI: solo dopo aver letto la versione in una fonte di Autodesk.
6. Release alpha `v2.0.0-alpha.2` (02/01/2027, con solver, scatola nera e salti; dopo la alpha.1): sorgente e `.ipa` non firmata della CI (906470f, `ios/` uguale a
   master). Le release di gennaio restano. Non provata su un iPhone: la prossima si fa dopo quella prova.
7. Il testo della candidatura a Claude for Open Source non e' stato confrontato col README da questa chat.
8. Nella cartella principale del repo, ramo `publish/mit-license-readme`, restano modifiche non committate di
   un'altra chat, gia' riportate qui: non toccarle, non ripulirle. Decide l'utente che farne.

9. Robustezza, primo gruppo (31/12): chiusi 3, 5, 6, 11; smentiti 4 e 8; il 2 (IP falsificato che blocca il
   telefono vero) e' dimostrato e resta aperto fino alla firma dei messaggi. Dettaglio nel CHANGELOG.
10. Approvati dall'utente il 31/12 e NON cominciati: 1 cifratura e firma dei messaggi; 7 ripresa dell'app dopo
    una chiamata o il blocco schermo; 9 Wi-Fi realistico; 10 app nel simulatore iOS con schermate; 12 telefono
    finto con Maya vero (usa Maya sul PC: serve il si' dell'utente per quella corsa); 13 obiettivi dal telefono;
    14 ciak e buona/scarta; 15 rivedere la take; 16 formato e margini nel mirino; 17 fuoco e diaframma.
11. `unread_dropped`, `jumps` e le take recuperate ora si vedono nel pannello (testo provato, widget in Maya no);
    sul telefono no.

12. Firma dei messaggi (punto 1, chiude anche il 2): disegno in `docs/PROTOCOL.md`, NON implementato. Aspetta la
    scelta dell'utente: segreto lungo con codice QR una volta sola (proposta) oppure restare al codice a 6 cifre.
13. Secondo gruppo (31/12): A avvisi nel pannello, B profili Wi-Fi nel telefono finto, C ritorno da una chiamata
    senza Recenter. Non cominciati: 13 obiettivi, 14 ciak, 16 formato nel mirino; fermi 10, 15, 17 e il 12.

14. Punti da regista (31/12): 13 obiettivi dal telefono, 14 ciak con buona/scarta, 16 formato e margini nel
    mirino. Scritti e provati sul PC e nella CI; in Maya e su iPhone non misurati. Aperti: il pannello non mostra
    l'obiettivo scelto, la lista delle take non ha una finestra, il ciak non si comanda dal telefono.

15. Firma dei messaggi (v3), utente: «Sì, col QR» (31/12). Sul PC c'e' tutto, provato fuori da Maya: libreria,
    ricevitore, telefono finto, segreto (`secret_store.py`), QR (`qr.py`, letto da OpenCV nella CI), scelta nel
    pannello «6-digit code / QR key» col codice predefinito, «Show QR», «New key», avviso «app vecchia».
    L'app iOS e' SCRITTA (QR con ARKit fermo, 26 caratteri a mano, portachiavi, CryptoKit coi vettori di
    Python) ma di suo e' provato solo il nucleo e che compila: QR letto dalla camera, portachiavi e una
    sessione firmata vera non sono mai girati. PRIMA di consigliare «QR key»: una prova su un iPhone vero.
    Non misurato: il pannello in Maya. Limite che resta: due telefoni con lo stesso QR non si distinguono.
    Il formato sta in `docs/PROTOCOL.md`.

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
> essere verdi (351 test). Fai UN punto degli Aperti alla volta, quello che ti viene indicato; se non te ne viene
> indicato uno e la CI e' verde, la prova del mirino con l'utente. Per ogni difetto: test rosso, cura, contrasto, voce nel
> CHANGELOG con misurato e non misurato, un commit. Niente push, niente Maya sul PC e niente installazioni senza
> il si' dell'utente nella tua chat. Alla fine aggiorna questo STATO riscrivendolo e manda un solo messaggio con
> sha ed esito a chi ti ha dato l'incarico.

## Punto 10, app nel simulatore in CI

Su master e verde (a29e674, 31/12): l'app vera parla col ricevitore vero, col codice e con la chiave; le schermate sono
l'artefatto `simulator-screens`. REC e Freeze mostrano solo cio' che Maya conferma.
Rimandati dall'utente: app in orizzontale, punti 15 e 17.
Non provati: ARKit, la camera, un iPhone vero.
