# CHANGELOG — MagiCAM

Una voce per commit che cambia comportamento, in testa: cosa, perche', cosa e' stato misurato, cosa resta aperto.
«Misurato» vuol dire eseguito, con il numero in `docs/MISURE.md`; altrimenti la voce dice «scritto, non misurato».

### v3 — Release alpha 2.0.0-alpha.2 — 2027-01-02

Pubblica il solver della take, la scatola nera e i salti di ARKit (voce sotto). La versione del pacchetto passa da
2.0.0a0 a 2.0.0a2, uguale alla release. L'app per iPhone e' la stessa `.ipa` dell'alpha 1: `ios/` non e' cambiata.
Aperto: la versione non e' mai girata su un iPhone vero.

### v3 — Solver della take, scatola nera e salti di ARKit — 2027-01-01

Solver (`magicam/solver.py`): allo stop la camera si ricalcola conoscendo anche il dopo di ogni istante. Il filtro dal
vivo ritarda di circa 10 ms e smussa i passi; a ripresa finita non serve. Parabola pesata sui campioni prima e dopo,
finestra stretta in movimento e larga a camera ferma, decisa dal rumore della take stessa; un buco della rete sopra
0,1 s si riempie con una curva. La take salva anche la posa prima del filtro (formato 3; 1 e 2 si leggono ancora, e
quelle take restano come prima). Casella «Refine the take on stop», accesa; Freeze resta fermo, Recenter resta un taglio.

- Prima stesura sbagliata, presa dai test: in un buco di 0,4 s durante la panoramica a schiaffo errore 7,1 gradi contro
  3,1 della retta, e a camera ferma tremava piu' che dal vivo (1,32 mm contro 0,98). Curati tutti e due (0,56 mm).

Costo, solo allo stop: 53 ms in piu' per 14 s di take, circa 1 s per 9 minuti (misurato fuori da Maya). E' il tick
piu' lungo delle corse in Maya (111-124 ms, prima 47-54); dal vivo non cambia niente.

Scatola nera (`magicam/blackbox.py`): casella «Record raw phone data», spenta. Scrive ogni posa con l'ora d'arrivo,
senza indirizzi, codici o immagini. `python -m magicam.blackbox` fa il rapporto, `replay` la ripassa dal ricevitore e
dalla sessione veri e da' la stessa camera (`tests/test_blackbox.py`).

Salti (`session.py`): se ARKit sposta il mondo di colpo col tracking buono, prima si contava soltanto. Ora la camera
continua il suo moto e riparte da li'. Contrasto nei test: senza la regola lo scatto passa. Una mano scossa a 4 Hz per
15 cm non scatta. Curato per strada: due pose con lo stesso istante davano una divisione per zero (codice nuovo).

Misurato in Maya 2026 col telefono finto: vedi `docs/MISURE.md`. Non misurato: un iPhone vero. Le soglie dei salti e il
rumore di prova (2 mm, 0,2 gradi) sono ipotesi. Aperto: un salto piccolo o una correzione lenta di ARKit non si vede;
dopo un salto il punto di partenza nella stanza e' cambiato, quindi si ricalibra fra due riprese.

### v3 — Release alpha 2.0.0-alpha.1 — 2027-01-01

Solo documenti: il README manda alla pagina delle release per il sorgente e per la `.ipa` non firmata, e dice di non
usare le release di gennaio 2026 (app vecchia). Perche': finora la versione pubblicata piu' recente era quella di
gennaio. Nessun cambio di codice. Aperto: la versione non e' mai girata su un iPhone vero.

### v3 — App: la vista da regia in orizzontale, e gli avvisi di ARKit — 2026-12-31

Col telefono in orizzontale l'app diventa la vista da regia: l'immagine di Maya grande quanto lo schermo permette,
con le bande del formato e il margine, e sopra solo REC, Calibrate, Freeze, obiettivi, stato e avvisi; i comandi ai
lati, dentro l'area sicura. Connessione, chiave e numeri stanno in «Settings». In verticale non cambia niente.

- Avvisi prima e durante la ripresa: «LOW LIGHT» (dalla stima di luce di ARKit), «FEW DETAILS IN VIEW» e «MOVING
  TOO FAST» (dal motivo del tracking). La regola e' in `MagiCAMCore/Director.swift` coi test, compreso il caso sano
  in cui non scatta. Le soglie della luce (150 e 250 lumen) sono IPOTESI, mai misurate su un iPhone.
- Curato il difetto aperto: lo stop e il rilascio chiesti senza risposta di Maya tornavano a «REC» e «Freeze». Ora
  dicono «STOP ASKED · NO REPLY» e «Release asked». Una richiesta resta in attesa finche' Maya non dice lo stesso.
- Mirino: il JPEG si apre fuori dal main thread, e le immagini che arrivano mentre una si apre si scartano.

Telefono ruotato dopo Calibrate: Calibrate fissa anche il verso in cui si tiene il telefono, quindi passando da
verticale a orizzontale bisogna calibrare di nuovo. L'app lo dice: «ROTATED · CALIBRATE AGAIN», finche' non si
preme Calibrate (regola in `Director.swift`, col caso sano). Guarda il tocco su Calibrate, non la conferma di
Maya, e non distingue i due orizzontali.

Non misurato: ARKit (nel simulatore non gira: la luce della prova e' finta), un iPhone vero, i pollici veri, la
Dynamic Island vera, il costo della decodifica. Aperto: una richiesta che Maya rifiuta resta in attesa, e se poi
Maya smette di rispondere torna a vedersi «asked». Prossima: la memoria della stanza (ARWorldMap), non cominciata.

ESITO letto su 0588ba0: build, nucleo Swift e Python verdi; lavoro `simulator` ROSSO. La prova in orizzontale
(`testZDirectorLandscape`) e' passata, e le sue 8 schermate sono state guardate una per una: vista ferma, Settings,
collegata con immagine e bande, REC confermato, Freeze confermato, «ROTATED» dopo la rotazione (e non prima), poca luce
senza Maya con «REC ASKED» e «Freeze asked», poi «STOP ASKED» e «Release asked». Rossa la prova di prima
(`testScreens`), nella parte firmata, in due giri su tre: la prova non ritrovava il campo della chiave (riga fuori
schermo), non rimetteva la chiave e l'app parlava senza firma. E' un difetto della prova; la cura (arrivare al
campo scorrendo) e' nel commit dopo, 906470f: CI letta, tutti e sette i lavori verdi, simulatore compreso. Visto e non curato: con «ROTATED» il banner in
verticale resta verde «LIVE»; in orizzontale i bottoni coprono i bordi dell'immagine.

### v3 — Mirino piu' fluido e grande, e l'orizzonte dritto — 2026-12-31

Mirino: il main thread di Maya legge solo i pixel (3,4 ms); riduzione, JPEG (`encode_jpeg`, con Qt) e invio a gruppi di 8
pezzi stanno in un thread, un'immagine alla volta: se e' occupato si salta, niente coda. Tetti da 10 a 25 immagini al
secondo e da 480 a 960 pixel. In Maya 2026: 22,5 al secondo contro circa 8; pausa massima del tick da 97 a 47-54 ms.

Orizzonte, difetto trovato rivedendo la vista da regia: Calibrate legava la posa INTERA, quindi col telefono inclinato di
20 gradi una panoramica di 90 dava un orizzonte storto di 20, e salire muoveva la camera in diagonale. Ora si prendono
posizione e direzione, l'inclinazione e' sempre quella vera. **Cambia**: a Calibrate la camera prende l'inclinazione del
telefono, non tiene quella che aveva in Maya; lo stesso quando si rilascia Freeze. `level_horizon=False` torna a prima.

Aperto: un inciampo di Maya di 0,1 s, fuori dal nostro tick, accorcia la take di 2 fotogrammi (vedi MISURE). NON
misurato: iPhone, Wi-Fi vero, quante immagini si vedono davvero sul telefono, Maya 2024 (ramo PySide2 di `encode_jpeg`).

### v3 — La camminata intera, e le take che scattavano — 2026-12-31

Traiettoria nuova `fake_phone.operator_walk` (20 s: passi, panoramica camminando, frenata, inclinazione, panoramica a
schiaffo, accovacciata, tremore), misura `tests_maya/misura_camminata.py`, banco `tests_maya/run_camminata.py`.

Bene, in Maya 2026: errore massimo 1,8 cm e 1,4 gradi con la rete buona, 2,0 e 1,4 col Wi-Fi «far»; passi all'89 % e 69 %.
Difetto trovato e curato: ogni chiave prendeva il tempo dell'ultima posa ARRIVATA quando il fotogramma era a video,
quindi il ritardo ballerino della rete finiva nella take. Un fotogramma avanzava fino a 1,1 cm oltre il vero (6,5 col
Wi-Fi) su un passo di 4,6. Ora `takes.steady_anchors` tiene il passo regolare della timeline: 0,36 e 0,33 cm. Cambia
il contratto di `test_take_timeline.py`: la chiave e' la posa di quel fotogramma entro una posa, non esatta.
Le take gia' salvate si possono ricuocere: il file grezzo non cambia.

Aperto: se Maya si blocca davvero mentre gira, la take tiene i fotogrammi visti e a 24 fps scorre piu' in fretta del
vero (0,43 s in 14 con altri programmi pesanti accesi). Il Wi-Fi «far» toglie un terzo dei passi. Maya del banco non
si chiude da solo in 4 corse su 7: fra i thread Python rimasti nessuno e' di MagiCAM (ci sono quelli di Flow Retopology e di
Bifrost); che siano loro la causa e' un'ipotesi, manca il contrasto senza pannello. Ampiezze dei passi e tremore sono
ipotesi. NON misurato: ARKit, che qui e' sempre perfetto.

### v3 — App: Freeze dice solo cio' che Maya conferma — 2026-12-31

Senza una risposta fresca di Maya il pulsante diventava «Release» per la sola richiesta: diceva che la camera era ferma
quando nessuno lo sapeva. Ora ha la regola di REC: «Release» solo se lo conferma Maya, «Freeze asked» se la richiesta e'
in attesa. La prova nel simulatore guarda i due casi opposti: col PC che risponde si vede «Release» e poi di nuovo
«Freeze»; su una porta dove non ascolta nessuno si vede «Freeze asked» e mai «Release». Si unisce solo se il lavoro
`simulator` e' verde su questo commit. Aperto: un rilascio chiesto senza risposta mostra «Freeze», come REC mostra «REC».
Non misurato: iPhone vero.

ESITO dell'ottavo giro (f904d1b), letto: ROSSO, 1 fallimento, non su Freeze. Visti «Release» confermato, «Freeze asked»
senza Maya, comandi FREEZE e UNFREEZE arrivati al PC. Il permesso della camera e' comparso dopo i 2 s che la prova
aspettava, e il testo del foglio QR esce solo dopo la risposta. Ora la prova lo aspetta fino a 40 s.

### v3 — Punto 12: il telefono finto comanda Maya vero, e quattro difetti trovati li' — 2026-12-31

Banco nuovo `tests_maya/run_maya_vero.py`: apre Maya 2026 con l'interfaccia e preferenze pulite, e un telefono
finto in un altro processo manda pose, Calibrate, obiettivo e REC, col codice e poi con la chiave letta da OpenCV
dal QR sullo schermo di Maya. Poi Maya viene chiuso di colpo a meta' take e riaperto.

Curati, tutti visti in Maya e non dai test, che saltavano proprio quel passaggio:
- **Col QR il mirino non arrivava mai** (0 immagini in 11 s, contro 47 col codice): il ricevitore pretendeva ancora
  l'abbinamento col codice. Ora 87.
- **L'obiettivo scelto dal telefono non arrivava alla camera dal vivo**: 50 mm nella take, 27,06 a video. Ora 50 e 50.
- Dopo «New key» il telefono di prima era rifiutato in silenzio: ora il pannello dice di rifare il QR.
- Due testi tagliati nel pannello: la riga del QR, e il percorso della take (ora il nome; il percorso sta nel tooltip).

Numeri in `docs/MISURE.md`. Aperto: nella seconda corsa Maya non si e' chiuso da solo entro 40 s a prova finita
(nella prima si'); causa non cercata. Non misurato: iPhone vero, Wi-Fi vero, Maya 2024 e 2025, scene pesanti.

### Punto 10 — L'app vera nel simulatore iOS, nella CI, col ricevitore Python vero — 2026-12-31

Lavoro `simulator` in `ios-build.yml`: l'app (configurazione Debug) gira in un simulatore iPhone, guidata da
una prova XCUITest (`ios/MagiCAMUITests`), e parla con `ios/ci/pc_side.py`, che usa il RICEVITORE VERO di
`magicam` su 127.0.0.1 (porta 9000 col codice, 9001 con una chiave FINTA) e un regista di poche righe al posto
del ponte di Maya. Le pose vengono da `FakePoseSource`, dietro `PoseSource`, compilata solo con
`MAGICAM_UITEST` (solo Debug): la .ipa Release non la contiene. Le schermate sono l'artefatto
`simulator-screens`.

Documentazione Apple letta (isSupported, Verifying Device Support): non nomina il simulatore. Quindi si misura:
la riga «ARKit world tracking here» nella sezione Status della build di prova, nella schermata `status_section`.

Misurato nel secondo giro della CI (a8474e2): col codice 4306 pose ricevute dal ricevitore vero, comandi
CALIBRATE, CALIBRATE, REC_START, REC_STOP, LENS_SET; con la firma 261 pose e REC_START, REC_STOP firmati,
0 firme sbagliate, 0 ripetuti: e' la prima volta che l'app e il ricevitore si parlano, anche in v3. I 26
caratteri scritti a mano e il portachiavi del simulatore funzionano («QR key: set»). 14 schermate.

Difetto VISTO e curato: dopo «Use» la tastiera restava aperta e copriva Start e la conferma. Ora si chiude.
Nel secondo giro mancavano, per colpa della prova: l'immagine del mirino (il regista aspettava una richiesta
che il ricevitore tiene per se') e l'avviso «No signed answer» (Start era sotto la tastiera).

Terzo giro (331de05): il mirino mostra l'immagine mandata dal ricevitore vero (489 immagini), col formato
2,39 scelto. Ma la prova e' ROSSA: col mirino acceso restava in fondo al modulo e non trovava piu' i bottoni,
quindi le schermate della chiave e della sessione firmata in quel giro mancano (ci sono nel secondo). Curata
la prova (trascina nella parte bassa dello schermo); il quarto giro NON e' stato letto: il lavoro `simulator`
e' da considerare rosso finche' qualcuno non lo legge.

Visto nelle schermate e NON curato: (1) nel simulatore «ARKit world tracking here: NOT supported»; (2) il foglio
del QR non ha un bottone per chiudere, solo il gesto verso il basso; (3) col codice, 80-86 pose arrivano «non
abbinate» a meta' sessione e il banner le conta come perse: causa non trovata; (4) col mirino acceso al modulo
resta meno di meta' schermo; (5) nella build di prova «Tracking ARKit: normal» lo dice la sorgente finta.
Mai viste: l'avviso «No signed answer from Maya» e la schermata 2,39 con le bande (non guardata).

Quinto giro, dalla rilettura delle 24 schermate (cure nell'app):
- REC CHE MENTIVA: senza uno stato fresco di Maya il pulsante diventava «STOP TAKE» per la sola richiesta. Ora
  registra solo se lo dice Maya; se la richiesta e' in attesa il pulsante dice «REC ASKED · NO REPLY». La prova
  lo guarda su una porta dove non ascolta nessuno. Il pulsante Freeze ha la stessa regola di prima: NON curato.
- POSE PERSE: il PING partiva ogni 60 pose, non ogni secondo. Dimostrato sul PC (`test_hardening.py`): dopo una
  pausa oltre i 3 s dell'abbinamento, 59 pose su 59 scartate fino al PING; col PING prima, 0. Ora il PING va
  col tempo e prima della posa. Che nel simulatore la pausa ci sia stata davvero resta un'ipotesi: si vede dal
  conto «unpaired» del giro finale.
- Il banner ha altezza fissa (REC non si sposta piu' con l'avviso su due righe); la porta si scrive «9000»,
  non «9,000»; il foglio del QR ha «Close»; la tastiera si chiude dopo «Use».
- La prova scorre il modulo, non il centro dello schermo.

ESITO del quinto giro (0df7b6f), letto: il lavoro `simulator` e' ancora ROSSO, 4 fallimenti. Build, nucleo e
Python verdi. Misurato: col codice 7980 pose, 0 perse, 0 «non abbinate» (prima 80-86: il PING col tempo le ha
tolte), 496 immagini del mirino. La prova pero' non trova il bottone «Stop» col mirino acceso, e da li' in poi
non fa niente di buono: in questo giro NON sono stati provati il foglio del QR con «Close», la chiave a mano,
l'avviso della chiave senza risposta, «REC ASKED · NO REPLY» e la sessione firmata (quella era passata nel
secondo giro, a8474e2). Perche' «Stop» non si trovi non e' stato capito: puo' essere la prova o l'app (col
mirino acceso al modulo resta poco schermo). Quindi REC che non mente, altezza fissa, porta e «Close» sono
SCRITTI e compilano, non visti.

Dopo il quinto giro, letto il registro: «Stop» e' cercato dopo ognuno dei 18 scorrimenti e non si incontra mai. Gli
scorrimenti veloci, col modulo alto un terzo dello schermo, vanno da cima a fondo senza fermarsi a meta'. La prova ora
trascina a passi corti e senza inerzia. 

ESITO del sesto giro (ed3bb3b), letto: 1 fallimento su 4 di prima; era la prova, non l'app, a perdere «Stop». Visti
nelle 15 schermate: «REC ASKED · NO REPLY» senza Maya, «Close», chiave sbagliata e chiave salvata, sessione firmata con
REC e mirino (33 immagini firmate), porta 9000, banner fisso. Pose: 4590 col codice, 450 firmate, 0 perse.
Il fallimento rimasto era un difetto VERO dell'app: «No signed answer from Maya» stava solo in fondo alla sezione
Status, fuori vista, e il banner consigliava di controllare il codice. Ora lo dice il banner. In quel giro il tocco su
2.39 non aveva preso e la prova taceva: ora lo controlla.

ESITO del settimo giro (a29e674), letto: VERDE, `simulator` compreso, 0 fallimenti. 4985 pose col codice e 438 firmate,
0 perse, 0 «non abbinate»; 324 e 35 immagini del mirino. Nelle 16 schermate si vede anche l'avviso della chiave nel
banner. Aperto: il pulsante Freeze segue ancora la regola vecchia di REC. Non misurato: ARKit, camera, iPhone vero.

Non prova: ARKit, la camera, il QR letto davvero, la rete vera, Maya e il suo ponte, un iPhone vero.

### v3 — Firma: l'app iOS prende la chiave dal QR e firma — 2026-12-31

Nell'app, nella sezione Connection e solo a sessione ferma: «Scan the QR from the Maya panel» (la camera si
apre mentre ARKit e' fermo), oppure i 26 caratteri a mano, e «Remove». La chiave sta nel portachiavi (solo
questo dispositivo, niente backup). Con la chiave l'app parla v3: saluto firmato al collegamento e ogni
secondo, pose e comandi solo dopo aver avuto il numero di sessione, e dal PC accetta solo il firmato. Senza
chiave tutto come prima, col codice. A ogni Start una corsa nuova.

Dalla rilettura, tre cure. (1) Modi diversi: se c'e' la chiave e dal PC non arriva il numero di sessione
entro 3 s, il telefono lo scrive («No signed answer from Maya…»); il pannello ha il suo avviso. (2) Ripetuti dal
PC: `openFresh` scarta uno stato col numero non piu' nuovo e i pezzi di un'immagine piu' vecchia, cosi' chi
registra la rete non rimanda «REC acceso». (3) Il numero dei comandi si prende sotto lucchetto. Per (2) c'e' il
test nel nucleo; il rosso prima della cura NON e' stato dimostrato (Swift gira solo nella CI), il contrasto
sta nel test: la firma del ripetuto e' buona. (1) lato telefono e (3) sono solo scritti.

Misurato: SOLO che compila nella CI (build non firmata) e che il nucleo passa i suoi test. NON misurato, ed e'
tanto: la camera che legge il QR, il portachiavi, il permesso della camera, una sessione firmata vera fra
iPhone e Maya. Niente di questo e' mai girato su un telefono ne' nel simulatore. Il codice a 6 cifre resta il
predefinito nel pannello per questo.

### v3 — Firma: il nucleo in Swift, con gli stessi vettori di Python — 2026-12-31

`MagiCAMCore/Signing.swift`: HMAC-SHA256 di CryptoKit, chiavi dei due versi, firma e verifica a tempo costante,
messaggio di sessione, i 26 caratteri, il contenuto del QR, e `SignedSession` (saluto, numero di sessione preso
solo se firmato, per questa corsa e piu' nuovo). `SigningTests.swift` usa gli esadecimali prodotti da
`magicam.signing`, e un test in Python li tiene fermi dall'altro lato; HMAC contro la RFC 4231.
L'app NON lo usa ancora: mancano il collegamento a `UDPLink`, il portachiavi, la camera per il QR e il campo
per i 26 caratteri. Swift si compila e si prova solo nella CI.

### v3 — Firma: quattro difetti della rilettura e la prova del permesso di Windows — 2026-12-31

Dimostrati col test rosso prima della cura (4 rossi su 4), poi sei mutanti, sei uccisi.
- Il permesso di Windows andava all'utente letto dall'ambiente (`getpass`): con LOGNAME o USERNAME sbagliati
  icacls falliva (1332) e il QR non si accendeva. Ora si usa il SID del processo, chiesto a Windows.
- L'avviso «app vecchia» restava acceso per sempre dopo un solo pacchetto non firmato. Ora segue il tempo:
  si spegne 5 s dopo l'ultimo (`old_app_trying`). Il contatore resta.
- Se l'ora di sessione non si salva, la cura dell'orologio spariva in silenzio. Ora una riga nel registro, senza
  segreto, che dice cosa fare.
- Su un disco senza collegamenti fisici il segreto non si creava («not written»). Ora un'altra via che non
  sovrascrive: rinomina su Windows, creazione esclusiva altrove.
- La prova del permesso era rossa nella CI di Windows per colpa della prova: `Get-Acl` la' tornava vuoto, e
  il testo SDDL abbrevia i SID noti. Ora legge le voci una per una coi SID per intero e pretende esattamente
  sistema, amministratori e l'utente detto da `whoami`.

- Modi diversi: un telefono con la chiave mentre il pannello e' su «6-digit code» non si collegava e nessuno
  lo diceva (rosso prima). Ora il ricevitore lo conta e il pannello avvisa finche' il telefono prova: «A phone
  is using a QR key: choose QR key here, or remove the key on the phone».
- Il contrasto della prova sui permessi dipendeva dalla macchina (nella CI la cartella temporanea e' gia'
  chiusa): ora la prova apre la cartella a tutti prima, e pretende che il file normale sia aperto e il segreto no.

Non misurato: un disco vero senza collegamenti fisici (il test finge l'errore di `os.link`); un account di
dominio. Limite: fuori da Windows, senza collegamenti, fra la creazione del file e la scrittura un altro Maya
puo' leggerlo vuoto per un istante (errore detto, non un segreto sbagliato).

### v3 — Firma: il QR come scelta nel pannello, e quattro limiti curati — 2026-12-31

Nel pannello una tendina «6-digit code / QR key». Il codice resta il predefinito; con «QR key» ogni messaggio
e' firmato, compaiono «Show QR» (QR e 26 caratteri solo a richiesta, in una finestra che si chiude) e «New
key» (con conferma: scollega i telefoni di prima), e un'app senza chiave e' rifiutata davvero, anche col
codice giusto; il pannello lo dice. ATTENZIONE: l'app iOS non parla ancora v3, quindi oggi «QR key» lascia
fuori ogni telefono.

Dimostrati con un test rosso e curati (`tests/test_qr_pairing.py`):
- Permesso su Windows, letto davvero dal descrittore di sicurezza: «ereditato dal profilo» era un'ipotesi
  sbagliata, in una cartella aperta il file del segreto nasceva leggibile da tutti. Ora nasce vuoto, gli si
  lasciano solo l'utente, gli amministratori e il sistema (`icacls`), e dopo ci si scrive. Se non riesce, il
  segreto non si scrive.
- Due Maya al primo avvio insieme: l'ultimo scriveva e l'altro teneva in memoria un segreto sparito. Ora chi
  arriva secondo non sovrascrive e legge quello che c'e'.
- Orologio del PC indietro fra due Start: l'ultima ora usata resta scritta accanto al segreto.
- Firma sbagliata = 65 verifiche (224 microsecondi, 4.461 pacchetti falsi al secondo tenevano occupato il
  thread): corse ricordate da 64 a 8, ora 35 microsecondi (28.953 al secondo).
Mutanti rifatti sul codice finale: 11 su 11 fanno cadere un test (ripetuti di pose e di comandi, firma non
confrontata, verso, indirizzo della corsa, sfratto dalla tabella, secondo Maya, permesso di Windows, ora di
sessione, ritorno al codice, numero di sessione vecchio).

Non misurato: il pannello in Maya (tendina, finestra del QR, conferma: scritti e mai aperti); il QR letto da
un iPhone; il permesso di Windows fuori da questo PC e dalla CI. Limite che resta: due telefoni con lo stesso
QR non si distinguono (uno solo muove la camera, come prima). Aperto: l'app iOS.

### v3 — Firma: il codice QR, senza dipendenze (non ancora accesa) — 2026-12-31

`magicam/qr.py`: un codificatore QR di circa 200 righe, solo libreria standard, per portare il segreto al telefono:
`MGC3:` e i 26 caratteri, modo alfanumerico, versione 2 (25 x 25 moduli) con correzione M. Nessuno lo disegna
ancora nel pannello.

Misurato (`tests/test_qr.py`) con un lettore che non e' nostro, OpenCV, installato nella CI solo per i test e
li' obbligatorio: il segreto si rilegge uguale; 50 segreti a caso a tre grandezze; testi da 1 a 61 caratteri
sulle due versioni; 3 moduli rovesciati si correggono; la zona dei dati rovesciata NON si legge uguale; un
altro segreto e' un altro disegno. I bit del formato sono una delle 8 scritture della tabella dello
standard, uguali nelle due copie. Il disegno ha tutto il margine di correzione: con un modulo rovesciato in 8
codeword diversi si legge ancora, con 9 no.
Cinque mutanti del codificatore (campo, formato, coppie, colonna 6, maschera sui moduli fissi). Alla prima
corsa DUE sopravvivevano (formato sbagliato di un bit, colonna 6 non saltata): il lettore li correggeva da
solo, mangiandosi il margine. Le due prove qui sopra sono nate per quello; ora cadono tutti e cinque.

Non misurato: letto dalla camera di un iPhone, su uno schermo vero, in Maya. Limite: la maschera si sceglie
con le regole 1, 2 e 4 dello standard, senza la 3 (ogni maschera resta valida).

### v3 — Firma: il segreto sul PC (non ancora accesa) — 2026-12-31

`magicam/secret_store.py`: il segreto sta in UN file nella cartella di configurazione dell'utente
(`%APPDATA%/MagiCAM/secret.key`, altrove `~/.config/magicam/secret.key`), mai accanto alla scena o alle take.
In chiaro: lo legge chi puo' leggere quel file. Fuori da Windows nasce 0600 in una cartella 0700; su Windows
vale il permesso ereditato dal profilo, e qui non si tocca nessuna ACL. `renew` ne fa uno nuovo al posto di
quello di prima; passato a `Receiver.set_secret`, i telefoni di prima sono rifiutati. Un file rovinato e' un
errore, non si sostituisce da solo. Nessuno lo chiama ancora dal ponte: la firma resta spenta.

Misurato (`tests/test_secret_store.py`, test rossi prima): creato una volta e riletto; file rovinato = errore
che non mostra il contenuto; segreto nuovo = telefono di prima rifiutato, quello nuovo collegato; il segreto,
in otto scritture diverse (byte, esadecimale, i 26 caratteri con e senza trattini...), non sta nel registro a
livello DEBUG, in cio' che si stampa, negli errori, nella take, nel suo diario. Contrasto: la stessa ricerca lo
trova nel file del segreto. Tre perdite rimesse apposta (nel registro, nell'errore, nel diario): ognuna fa
cadere un test. I permessi 0600/0700 li prova solo la CI su Linux (in locale, Windows, il test e' saltato).

Non misurato: il permesso su Windows; niente in Maya. Non scritto: il codificatore QR e il suo lettore
indipendente; la misura dei pacchetti con firma sbagliata; pannello, ponte, app iOS.

### v3 — Firma dei messaggi: libreria, ricevitore e telefono finto (non ancora accesa) — 2026-12-31

L'utente ha scelto il QR. Primo pezzo, che regge da solo: `magicam/signing.py` (solo `hmac` e `hashlib`),
il ricevitore che con `set_secret` accetta solo pacchetti firmati, il telefono finto che parla v3. Il formato
e le regole stanno in `docs/PROTOCOL.md`. Nel prodotto NON e' accesa: nessuno chiama `set_secret`, quindi
senza segreto tutto va come prima (provato: i 409 test di prima restano verdi).

Misurato, fuori da Maya (`tests/test_signing.py`, 20 test): HMAC-SHA256 contro i casi 1 e 2 della RFC 4231;
un bit cambiato in qualunque punto del pacchetto non passa; rifiutati il pacchetto falso, l'alterato, il
ripetuto (anche dopo 60 s di silenzio, dove la v2 lo prendeva per un'app ripartita), quello di un'altra
sessione, quello col verso sbagliato, e l'app di prima non firmata (contata a parte). L'app ripartita da
seq 0 funziona. Stop e Start del PC col telefono acceso: il telefono si riprende da solo al saluto dopo.
Numero di sessione perso una volta: arriva col saluto dopo. 400 pacchetti da un indirizzo falsificato non
tengono piu' fuori il telefono vero (in v2 senza firma il limite resta, e il suo test resta). Verifica di
una posa: 2,3 microsecondi su questo PC, una corsa sola. Batteria: 14 scenari su 14, due firmati.
Quattro mutanti (ripetuti non controllati, firma non confrontata, stessa chiave nei due versi, v2 accettata
col segreto): ognuno fa cadere almeno due test.

Riletta dall'altra chat, quattro difetti, i primi tre dimostrati con un test rosso e poi curati: (1) la
memoria dei ripetuti era per indirizzo, e un saluto registrato rimandato da un altro IP o da un'altra porta
faceva ripassare REC_STOP e pose registrati: ora e' per corsa dell'app; il telefono che cambia indirizzo
davvero, con pacchetti nuovi, passa. (2) 200 saluti di corse di prima sloggiavano il telefono vero dalla
tabella: ora si butta prima una corsa che non ha portato niente. (3) un saluto rimandato diventava «ultimo
mittente»: ora no, e a chi ha solo salutato non si firma niente. (4) tolto un `if True:` rimasto.
Visto e non curato: un pacchetto con una firma sbagliata costa fino a 64 verifiche (una per corsa ricordata).

NON scritto, e serve prima di accenderla: il segreto sul PC (dove sta, chi lo legge) e il pulsante per farne
uno nuovo; il QR in Maya col suo lettore indipendente nella CI; l'app iOS (portachiavi, camera per il QR, i
26 caratteri a mano, CryptoKit, gli stessi vettori in Swift); il pannello che dice «app vecchia»; il ponte che
manda stats e mirino firmati dentro Maya. Non misurato: niente in Maya ne' su iPhone.

### v2 — Ciak: il numero si legge dai nomi, e la take recuperata tiene scena e numero — 2026-12-31

Due difetti visti rileggendo il ciak, dimostrati con un test rosso e poi curati. (1) Per trovare il numero dopo
si caricavano tutte le take: MISURATO 3,8 s con 20 take da 10 minuti (3,4 MiB l'una), sul thread di Maya, prima
che il REC partisse. Ora si leggono i nomi dei file, senza aprirli: stessa libreria, sotto il millesimo (vedi
MISURE). (2) Una take recuperata dal diario perdeva scena e numero, e una take che non si legge non contava: il
numero si poteva riusare. Ora il diario porta scena e numero, e contano anche le take illeggibili, quelle nel
cestino e i diari rimasti.

Non misurato: in Maya. Aperto: due scene i cui nomi diventano lo stesso nome di file («12 A» e «12_A»)
contano insieme: il numero sale, non si riusa.

### v2 — Mirino: formato (16:9, 1,85, 2,39) e margine di sicurezza — 2026-12-31

Sul telefono, sopra l'immagine di Maya, una maschera scura fuori dal formato scelto e una riga tratteggiata al 90%.
Si scelgono nella sezione Camera («Frame» e «Safe margin») e restano salvati. E' solo disegno sul telefono: al PC
non va niente e il protocollo non cambia. La geometria sta in `MagiCAMCore/FrameGuide.swift` con 5 test (dentro
l'immagine, formato giusto, centrato, i quattro formati diversi fra loro).

Non misurato: come si vede su un iPhone (il disegno non e' mai stato guardato). La camera di Maya non cambia
formato: se la sua immagine e' gia' 2,39, la maschera 2,39 non toglie niente.

### v2 — Ciak: scena, numero di take, buona o scarta — 2026-12-31

Nel pannello un campo «scene» e due pulsanti, Good e Discard, sull'ultima take. Con una scena scritta le take si
chiamano `12A_T001`, `12A_T002`... (il numero lo conta la libreria, e un numero non si riusa nemmeno se la take e'
scartata) e portano `scene` e `take_number` nei metadati; un nome scritto a mano vince, senza scena resta il nome a
data e ora. Il giudizio va in `verdict` dentro la take: «scarta» MARCA, non sposta e non cancella niente
(riscrittura atomica, riletta e confrontata coi campioni prima di sostituire). `TakeLibrary.entries()` da' la
lista con scena, numero, giudizio e durata, e dice quali file non si leggono. Test rossi prima (`tests/test_slate.py`).

Non misurato: il pannello in Maya. Aperto: la lista delle take non ha ancora una sua finestra nel pannello (si vede
la riga dell'ultima); il ciak non si comanda dal telefono.

### v2 — Obiettivi dal telefono: 24, 35, 50, 85 mm — 2026-12-31

Comando nuovo `lens_set` (10) e bit nuovo `lens refused` (32) nelle stats, cambiati insieme in Python e Swift con
lo stesso vettore di byte. Sul telefono una riga «Lens» con 24, 35, 50, 85 e «Phone». La regola R5 resta: passa
solo con «Lens: from the phone» nel pannello; altrimenti il PC lo rifiuta e il banner dice «LENS IS SET IN MAYA».
L'obiettivo scelto entra nella posa prima di camera e take, quindi dal vivo e nelle chiavi c'e' la stessa focale.
Tornando a «da Maya» l'obiettivo scelto si dimentica. Focali fuori da 8-400 mm rifiutate. Test rossi prima
(`tests/test_lens_preset.py`); un comando sconosciuto su un PC di prima e' rifiutato senza errori.

Non misurato: in Maya e su iPhone. Aperto: il pannello non mostra quale obiettivo e' scelto.

### v2 — iPhone: al ritorno da una chiamata l'app non manda piu' il Recenter — 2026-12-31

Letto: a `sessionInterruptionEnded` l'app segnava «sta rilocalizzando» e, tornato il tracking, mandava Recenter
«cosi' la camera non salta». Misurato sul PC (`tests/test_hardening.py`): dopo 30 s di chiamata col telefono
spostato di 2 m la camera NON salta (0 m) senza nessun comando, perche' il PC riancora da solo alla prima posa
buona; il Recenter dell'app arriva qualche posa dopo e la riporta indietro (10 cm dopo 10 pose da 1 cm). Tolto.
La logica sta in `MagiCAMCore/Interruption.swift` con 4 test: dice al regista «interrotto», «sto ritrovando la
stanza», «il tracking e' tornato, la camera continua da dov'era» e non manda comandi.

Per il regista: dopo una chiamata o il blocco schermo NON serve ricalibrare. Serve solo se il set deve
coincidere con la stanza, perche' il legame fra stanza e scena si sposta di quanto si e' mosso il telefono.

Non misurato su un iPhone: quanto ci mette ARKit a ritrovare la stanza, se la ritrova, e che cosa succede a una
take aperta durante la chiamata.

### v2 — Telefono finto: profili Wi-Fi con ritardo variabile e perdite a raffica — 2026-12-31

`FakePhone(wifi=WIFI["home" | "crowded" | "far"])`: ogni posa prende un ritardo suo e arriva nell'ordine dei
ritardi; le perdite vengono a raffica (due stati). I NUMERI DEI PROFILI SONO IPOTESI, non misure di una rete. La
batteria ha tre scenari in piu' (12 su 12): l'atteso viene da `expected_counts`, scritto a parte dal ricevitore.
Su 600 pose: casa 599 ricevute, 1 persa; affollato 494 ricevute, 62 in ritardo scartate, 106 contate perse; lontano
345, 140, 255. Test rosso prima (mancava `WIFI`); con un ricevitore che prende i ritardatari per un'app ripartita
lo scenario affollato cade.

Visto e non curato: una posa in ritardo viene scartata anche dalla take (62 su 600 nel profilo affollato, che e'
un'ipotesi), e nel conto `lost` resta anche se poi arriva. Se una rete vera fa cosi' va misurato con un iPhone.
### v2 — Il pannello dice cio' che sapeva solo il registro — 2026-12-31

Pose buttate perche' Maya era fermo, salti del tracking, take recuperate da una ripresa interrotta e diari
lasciati dove sono: stavano nel registro, che il regista non legge. Ora sono righe ambra sotto la riga di stato
(`text.notices`), e la riga di stato porta in fondo `dropped unread N · jumps N`. Il ponte tiene le due liste in
`recovered_takes` e `unrecovered_takes`. Test rossi prima (funzione e campi mancanti). CI su `f285fe4` (primo
gruppo): 392 passed su quattro macchine, nessun salto, i 2 test USD eseguiti con usd-core.

Non misurato: il pannello in Maya (le righe sono provate come testo, il widget no).

### v2 — Robustezza, primo gruppo: sei sospetti messi alla prova — 2026-12-31

Sospetti nati leggendo il codice. Per ognuno il test prima (`tests/test_hardening.py`), poi la cura o «smentito».

- **5, take persa se Maya muore a meta': dimostrato e curato.** La take stava solo in memoria fino allo stop. Ora
  si scrive mentre si gira in un diario accanto alle take (`<nome>.magicam.rec`, una riga per campione, passato al
  sistema ogni 30 campioni); allo stop riuscito il diario si cancella, al prossimo Start un diario rimasto diventa
  una take con `recovered: true`. Si perde al massimo mezzo secondo. Costo misurato su questo PC: 5,5 contro 2,1
  microsecondi per posa (36.000 pose, la migliore di tre corse); 10 minuti di ripresa sono 4,2 MiB.
- **2, freno ai codici e IP falsificato: dimostrato, NON curato.** Dieci codici sbagliati con l'IP del telefono e
  il codice giusto dal telefono vero non passa. Lasciarlo passare in piena raffica riapre la prova dei codici a
  raffica (test E). Senza firma dei messaggi le due cose non stanno insieme: il test resta come limite scritto,
  la cura va con la cifratura (punto 1).
- **3, valori assurdi: dimostrato e curato.** Una posa a 1e9 metri, una focale negativa o di 1e9, un tempo
  negativo passavano `unpack`. Ora: posizione entro 1000 m, focale fra 0 e 100.000 px, tempo non negativo. Il salto
  fra due pose (oltre 50 m/s) si conta in `stats.jumps` e non si scarta: e' la sessione che decide.
- **4, fuzz: smentito.** 20.000 datagrammi a seme fisso (casuali, bit girati, troncati, allungati) su `unpack` e
  20.000 sul ricevitore: solo rifiuti puliti, nessun errore interno, e dopo una posa buona entra ancora. Il test sa
  cadere: tolto il controllo di lunghezza della posa, 2 falliti.
- **8, un'ora di ripresa: smentito, con una correzione al test.** 216.000 pose col contatore che fa il giro dei 32
  bit a meta': nessuna persa, memoria ferma. La prima versione del test non vedeva la maschera a 32 bit (mutante
  sopravvissuto); ora perde apposta la posa sul giro e pretende 1 persa: senza maschera cade.
- **6, pose buttate in silenzio: dimostrato e curato.** 2000 pose senza tick: 976 sparivano senza che niente lo
  dicesse. Ora si contano in `stats.unread_dropped` e il registro avvisa. Il pannello non lo mostra ancora.
- **11, USD aperto con un lettore vero:** `tests/test_usd_reader.py` apre il file con usd-core e confronta
  posizione, direzione, focale, unita' e fotogrammi. Gira solo nella CI, che installa usd-core per i test; sul PC si
  salta. Non e' una dipendenza di `magicam/`.

**Il recupero riletto prima dell'unione (cinque rischi di cancellare materiale buono, tutti dimostrati rossi).**
Un diario illeggibile veniva cancellato senza salvarne niente; un secondo Maya sulla stessa cartella prendeva la
ripresa in corso nel primo; una take salvata al secondo tentativo lasciava il diario e nasceva doppia; una
ripresa con lo stesso nome di un diario rimasto lo cancellava; un salvataggio fallito fermava il recupero degli
altri. Ora: il diario si cancella solo dopo che la sua take e' salvata; chi gira tiene un lucchetto sul diario
(`msvcrt` su Windows, `flock` altrove) che muore col processo e resta fino al salvataggio; il diario nuovo
prende un nome libero; quelli lasciati dove sono stanno in `TakeLibrary.unrecovered` e nel registro. Limite: su
un disco che non sa fare lucchetti il diario non viene mai recuperato da solo (resta li').

pytest locale: 390 verdi, il file dei 2 test USD saltato. Non misurato: il diario con Maya vero che muore; il recupero all'avvio
in Maya; la corrente che salta (il diario passa i dati al sistema, non forza il disco).

**Aperto.** `unread_dropped` e `jumps` non si vedono nel pannello ne' sul telefono. I limiti nuovi non sono
replicati nell'app (che le pose le manda, non le legge).

### v2 — Telefono finto: il protocollo intero senza iPhone — 2026-12-31

**Cosa.** `magicam/fake_phone.py`, profilo «iPhone 13 Pro»: si abbina col codice, manda pose con focale e misura
dell'immagine, PING e richiesta del mirino ogni secondo, comandi; legge le stats e rimette insieme l'immagine con
le regole dell'app; a comando perde pacchetti, resta senza rete, riparte da seq 0. Movimento di una mano con seme
fisso. `python -m magicam.fake_phone --port 9000 --code 123456`. Simula l'uscita di ARKit, non i sensori: l'app
non legge il giroscopio.

**Misurato** (`tests/test_fake_phone.py`, 11 test, contro il ricevitore vero su socket in loopback): abbinamento
e codice sbagliato; flag di Calibrate, Freeze e Calibrate rifiutato che tornano al telefono; immagine del mirino
intera, e niente a chi non la chiede; perdita contata uguale dalle due parti; app ripartita riconosciuta; rete che
cade e torna. Sa fallire: col difetto I rimesso (STALE_AFTER_S = -1) vede piu' di 50 scambi di camera su 60 pose,
contro 0. Tre mutanti del telefono finto: due fermati subito, il terzo («l'app non riparte da 0») passava, test
rinforzato. I test NON sono stati visti rossi prima del codice: scritti insieme. pytest 363 verdi tre volte di
fila, ruff e mypy puliti.

**Non misurato.** Misura dell'immagine (1920x1440) e focale (1443 px) sono IPOTESI, scritte come tali nel profilo;
cosi' ampiezze e frequenze della mano. Tracking di ARKit, Wi-Fi vero, calore, batteria: niente. Un verde qui dice
che il lato PC regge il protocollo, non che un iPhone funziona.

**Aggiunto dopo, stesso giorno.** Riordino dei pacchetti a comando (test rosso prima: mancava l'opzione). Rec dal
telefono: rosso prima, ma per il Maya finto dei test che non ha la timeline; con quello sistemato apre e chiude la
take. Scala dal telefono: il test e' passato subito, la funzione c'era e mancava solo la prova; scala 0 rifiutata.
Misura dell'immagine 1920x1440: ora con la fonte (letta dal telefono dell'utente il 16/10, `VideoFormatPicker.swift`);
che fosse un 13 Pro non e' scritto da nessuna parte, la focale resta ipotesi.
Batteria di simulazioni `python -m magicam.sim_battery`, telefono finto contro ricevitore vero in loopback, 9
scenari su 9 tornano numero per numero: 10 s puliti (600 su 600, ultima posa entro 1e-6 m), perdita 5% e 20%,
riordino 10%, rete giu' 2 s (120 perse, 120 ricevute), app riaperta tre volte, codice sbagliato, codice cambiato
in corsa, due telefoni insieme. Col difetto I rimesso lo scenario dei due telefoni cade (`tests/test_sim_battery.py`).
pytest 369 verdi. La batteria non passa da Maya e non dice niente di un iPhone vero.

**Aperto.** Nel test del Rec le chiavi non si scrivono (serve Maya). L'app nel simulatore iOS non e' cominciata.

### v2 — Mirino: la camera di Maya sullo schermo del telefono — 2026-12-31

**Cosa.** Messaggio nuovo tipo 4 (`frame`): il JPEG di cio' che la camera vede, a pezzi da 1200 byte. Il telefono
lo chiede col comando 9 (`viewfinder`) ogni secondo; Maya lo manda solo al telefono attivo, abbinato, che l'ha
chiesto. Nel pannello «Viewfinder on the phone», spento di default. Sul telefono l'immagine sta sotto lo stato e il
Rec, che restano visibili; se e' ferma da piu' di 1 s lo dice, dopo 5 s sparisce. File: `magicam/viewfinder.py`,
`protocol.py`, `receiver.py`, `maya_bridge.capture_camera_view`, `FrameAssembler.swift`, `docs/PROTOCOL.md` §4.

**Misurato** (fuori da Maya, `tests/test_viewfinder.py`, 18 test, rossi prima del codice): vettore di byte uguale
in Python e Swift; pezzi malformati rifiutati; immagine tagliata e ricomposta; niente immagine a chi non l'ha
chiesta, a chi ha il codice sbagliato, a chi ha solo mandato un comando, a richiesta scaduta o dopo un codice
nuovo; niente cattura a mirino spento o senza richiesta; ritmo limitato (cattura da 50 ms: una ogni 200 ms);
cattura rotta tre volte spegne il mirino e il ponte continua. Due mutanti del destinatario: il primo faceva
fallire 2 test, il secondo («anche a chi ha mandato l'ultimo comando») passava: aggiunto il test che lo ferma.
pytest 351 verdi, ruff e mypy puliti. Swift, letto dalla CI su 00fefe5 (corsa 52952184648): 25 test su 26 verdi, rosso `testFrameChunkMatchesPythonVector` con «badFrame»; build dell'app saltata. Causa dimostrata: il vettore scritto nel test Swift aveva un byte di troppo (40 invece di 39) e anche `magicam.protocol.unpack` lo rifiuta («chunk 256 of 512»): sbagliato il test, non il decodificatore. Vettore rigenerato dai byte di Python. Su 772cbac la CI e' verde: test Swift, build non firmata dell'app (schermo e ricezione compilano) e Python su Linux e Windows, 3.10 e 3.11.

**Non misurato.** La cattura in Maya (`M3dView.readColorBuffer`, `MImage.writeToFile`): scritta sulla
documentazione, mai eseguita; non si sa quanto costa ne' se l'immagine esce dritta. L'immagine su un iPhone vero.
Il peso sulla rete Wi-Fi insieme alle pose. La casella nel pannello dentro Maya.

**Aperto.** L'immagine viaggia in chiaro. Un PC di prima conta il comando 9 fra i rifiutati, una volta al secondo.
Qualita' e misura del JPEG non si regolano dal pannello.

### v2 — iPhone: il collegamento si riapre da solo, il Calibrate rifiutato si vede — 2026-12-31

**Cosa.** (1) Una connessione guasta si riapre da sola dopo 1 s verso lo stesso PC, e ricomincia col PING; dopo uno
Stop non si riapre. (2) Un errore di ricezione non spegne piu' l'ascolto del PC. (3) La chiusura in ritardo della
connessione vecchia non spegne quella nuova. (4) Il banner dice `CALIBRATE REFUSED` quando Maya rifiuta. (5) La
voce «Latency (PC estimate)» diventa «Extra delay (not latency)».

**Misurato, sulla CI (macOS, `swift test`, socket veri in loopback).** Prima della cura, `a1a356b`: dopo un guasto
nessuna connessione nuova in 5 s; dopo un errore di ricezione 1 risposta sola in 3 s; la chiusura in ritardo lasciava
il collegamento «idle»; il rifiuto si leggeva `LIVE` o `CONNECTED`. Dopo, `df6f7a3`: 19 test verdi su 19, app compilata.
Guasto, errore e chiusura in ritardo sono messi a mano dai test: in loopback non capitano da soli.

**Smentito.** Che le risposte si perdessero quando Maya parte dopo il telefono: quel test passava gia' prima.

**Non misurato.** Niente su un iPhone vero ne' su una rete Wi-Fi che cade: quando iOS dia davvero questi errori non
si sa. La voce rinominata e il banner non sono stati visti a video. Il mirino non e' fatto.

### v2 — Lo strumento di stress usa tutte le pose, come il ponte di Maya — 2026-12-31

**Cosa.** `magicam.stress` applicava solo l'ultima posa di ogni giro (`latest()`), mentre `maya_bridge` le prende
tutte (`drain_recent()`) dal 2026-10-15: lo strumento aveva ancora il difetto gia' curato nel prodotto. Ora svuota
la coda come il ponte; `run(tick_s=...)` sceglie la durata del giro. Il test chiede tutte le pose, non il 90%.

**Perche'.** La CI su Windows con Python 3.10 era rossa: 205 pose usate su 240, con 240 ricevute e 0 perse.

**Misurato, sulla CI (Linux e Windows, Python 3.10 e 3.11).** Test nuovo con un giro da 50 ms, prima della cura:
40 pose su 120 su tre macchine e 34 su Windows 3.10, dove cadeva anche il test di prima (213 su 240). Dopo la cura:
331 test verdi su tutte e quattro. Il codice che gira in Maya non cambia.

**Non misurato.** Perche' il test di prima cadesse solo su Windows 3.10: la durata vera di `time.sleep` su quella
macchina non e' stata letta. La cura non ne dipende.

### v2 — L'esportazione USD tiene il drop-frame della take — 2026-12-30

**Cosa.** `usd_export` prende il drop-frame dai metadati della take quando chi esporta non lo dice e la frequenza
e' quella della take; da riga di comando si forza con `--drop-frame` o `--no-drop-frame`. Chiederlo dove non
esiste e' un errore detto.

**Misurato.** Prima della cura: una take a 29,97 drop, esportata senza opzioni, usciva con `00:01:00:00` al
fotogramma 1800 invece di `00:01:00;02`. Dopo: 4 test nuovi coi contrasti (take non drop e take vecchia senza
blocco restano non drop, le due forzature, a 25 fps non si eredita). pytest 330 verdi, ruff e mypy puliti.

**Non misurato.** Come nella voce sotto: il file non e' mai stato aperto in un lettore USD.

### v2 — Timecode, esportazione USD, Windows nella CI, e tre pulizie — 2026-12-30

**Cosa.** (1) Cambio del codice e abbinamento sotto lo stesso lock (`receiver.expected_token`, `_handle`,
`_is_paired`). (2) `latency_ms` chiamata per quello che e': ritardo sopra il minimo della finestra, non una
latenza; il formato non cambia. (3) Timecode: modulo `magicam/timecode.py` e, allo stop, fotogrammi, fps ed
etichetta SMPTE nei metadati della take; riconosciuta l'unita' `59.94df` di Maya. (4) Esportazione della take in
USD testo, `python -m magicam.usd_export take.json shot.usda`: Python puro, nessuna dipendenza nuova. (5) La CI
Python gira anche su `windows-latest`. (6) `CONTRIBUTING.md` e `docs/PROTOCOL.en.md`. (7) Via `AxisLocks.roll`:
era un flag che nessuno leggeva, e toglierlo e' piu' semplice e piu' onesto che tenerlo.

**Misurato.** (1) Con una corsa costruita, prima della cura: un PING col codice vecchio preso in mano mentre il
codice cambiava restava abbinato; la stessa corsa sulle pose NON si e' riprodotta (test verde anche prima), resa
atomica lo stesso. (2) Un ritardo fisso di 2 s da' 0, una posa 40 ms piu' tarda da' 40. (3) Risposte note
calcolate dalla definizione a 23.976, 24, 25, 29.97 drop e non drop, 30 e 59.94 drop (fra le altre: 1800 ->
00:01:00;02, 17982 -> 00:10:00;00, 107892 -> 01:00:00;00 in drop e 00:59:56:12 non drop); andata e ritorno ed
etichette mai ripetute su 40000 fotogrammi per frequenza. (4) Il file riletto con un lettore scritto nei test:
posizione, assi e direzione di sguardo uguali alla take entro 1e-6; scala, matrice trasposta, asse alto e fps
sbagliati non passano; tre mutanti dello scrittore (scala, trasposta, focale) fanno fallire 4, 5 e 2 test.
pytest 326 verdi, ruff e mypy puliti, Python 3.10 su Windows 11 in locale.

**Non misurato.** Il file USD non e' mai stato aperto in un lettore USD (usdview, Maya, Houdini): la grammatica
segue la documentazione, non una prova. Il timecode nei metadati non e' provato in Maya (lo stop della take col
`maya.cmds` vero). La CI modificata non ha ancora girato: e' in coda. Niente col telefono.

**Aperto.** Il timecode deriva dai fotogrammi della timeline di Maya: non e' genlock ne' sincronizzato, e lo
dicono metadati, file USD e README. L'esportazione e' da riga di comando: nel pannello non c'e' ancora un
pulsante. L'etichetta dell'app «Latency (PC estimate)» resta da cambiare col blocco iOS. Maya 2027 e Python piu'
nuovi non sono nella matrice: si aggiungono dopo aver letto la versione nella documentazione di Autodesk.
FBX: no, per ora.

### v2 — Obiettivo da Maya, abbinamento che regge le raffiche, e i resti del collegamento — 2026-12-30

**Cosa.** (R5) L'obiettivo lo decide Maya: tendina «Lens: from Maya / from the phone» nel pannello, predefinito
Maya, conservata nelle preferenze di Maya (`optionVar magicam_lens_source`); con «da Maya» ne' il dal vivo ne' il
bake toccano `focalLength`. (R6) Chi e' abbinato resta abbinato finche' trasmette, anche coi PING persi; scade
dopo 3 s di silenzio vero o quando il codice cambia. (G) Dopo un riavvio dell'app, un ritardatario del flusso
vecchio non passa piu'. (I) Si subentra solo a un telefono che tace: 0,5 s per lo stesso IP su una porta nuova,
3 s per un altro IP. (J) Un Calibrate rifiutato arriva al telefono nel bit 4 dei flag delle stats, per 3 s.
Un commit per punto; regole in `docs/PROTOCOL.md`, limiti nel README.

**Misurato.** Prima della cura, sul codice di 09b45a4: R5 il ponte predefinito scriveva `camShape.focalLength`
(28,12 mm) a ogni posa; R6 300 pose arrivate bene su 480 scartate come non abbinate dopo 3 s senza PING, e un
codice nuovo non sganciava chi era abbinato; G il ritardatario accettato con 594 pose «perse»; I due porte dello
stesso IP si scambiavano il posto 199 volte su 200 pose. J non c'era: nessun modo di dirlo al telefono. Dopo:
15 test nuovi verdi coi loro contrasti (silenzio vero che fa scadere, chi non ha mai avuto il codice non si
abbina trasmettendo, perdita vera ancora contata, focale scritta con «dal telefono»). pytest 270 verdi, ruff e
mypy puliti, Python 3.10 in locale.

**Non misurato.** Niente in Maya ne' col telefono vero. La tendina dell'obiettivo non e' mai stata aperta in Maya
(il pannello qui si compila soltanto); la `optionVar` e' provata con un `maya.cmds` finto. La riga Swift del bit
nuovo non e' compilata: la CI iOS e' in coda. Python 3.11 lo fa la CI.

**Aperto.** L'app non mostra ancora il Calibrate rifiutato (decodifica il bit e basta): blocco 3. Il freno ai
codici resta per IP: chi falsifica l'indirizzo lo aggira, scritto nei limiti del README. Con «da Maya» una take
registrata non ha chiavi di focale anche se il telefono la mandava: i campioni grezzi la tengono, ricuocerla
chiede di scegliere «dal telefono» prima del bake. Il banco `tests_maya/run_bench_bake.py` e' scritto per la
focale dal telefono: va rifatto con la scelta esplicita.

### v2 — Il collegamento che moriva in silenzio: sei difetti dimostrati e curati — 2026-12-30

**Cosa.** Sei sospetti nati dalla lettura del codice, ognuno prima dimostrato con un test rosso e poi curato, un
commit a testa. (A) L'app che riparte da `seq` 0 col pannello aperto restava scartata per sempre: ora un `seq`
indietro col tempo del sensore avanti, o dopo 3 s di silenzio, e' un flusso nuovo; la sessione riparte senza salto
anche se l'orologio del sensore torna indietro. (B) Su Windows le stats mandate a una porta chiusa uccidevano il
thread di ricezione: ora il reset si conta e si va avanti, e un thread che muore davvero lascia un guasto che il
ponte mostra. (C) `SCALE_SET` non valido dalla rete fermava il ponte: ora si rifiuta e si conta. (D) Si calibrava
anche col tracking non buono: ora no, con un messaggio suo. (E) Due telefoni abbinati si scavalcavano e il codice
si poteva provare a raffica: ora un solo telefono attivo e un freno ai tentativi. (F) Un'eccezione su un pacchetto
uccideva il thread: ora si conta e si continua. Regole scritte in `docs/PROTOCOL.md`.

**Misurato.** Prima della cura, sul codice di ece479d: A 600 pose accettate su 660 e salto di 6,75 m col telefono
riavviato; B thread morto con `running` True, 0 pose su 20 (Windows 11, loopback); C «error in the tick: scale
must be > 0», e 1e-9 e 1e9 applicati; D `calibrate()` True su una posa LIMITED; E 1 posa dal primo telefono e 100
dal secondo, e codice giusto accettato dopo 50 sbagliati nello stesso istante; F thread morto, 0 pose su 10. Dopo:
21 test nuovi verdi, ognuno col suo contrasto (ritardatario vero ancora scartato, scala valida applicata, tracking
buono calibra, altro telefono non frenato). pytest 255 verdi, ruff e mypy puliti, Python 3.10 in locale.

**Non misurato.** Niente di questo in Maya ne' col telefono vero: B e F su socket veri in loopback, il resto
chiamando il ricevitore con pacchetti costruiti; il ponte con un `maya.cmds` finto minimo. Il riavvio vero
dell'app (porta nuova o no, tempo del sensore) non e' osservato su un iPhone. Python 3.11, macOS e Linux: li fa la
CI, ferma in coda.

**Aperto.** Il freno ai codici e' per IP e chi falsifica l'indirizzo lo aggira. Senza codice, due mittenti dallo
stesso IP su porte diverse si rubano il posto a ogni pacchetto. Un Calibrate rifiutato partito dal telefono non
torna al telefono come messaggio. `AxisLocks.roll` resta un flag senza effetto (blocco 3).

### v2 — Pronto da pubblicare: licenza MIT, README in inglese, nomi neutri — 2026-12-30

**Cosa.** Licenza MIT (`LICENSE`, dichiarata anche in `pyproject.toml`). README riscritto in inglese: cosa fa, cosa e'
misurato e cosa no, installazione per trascinamento con rimando a `docs/INSTALL.md`, limiti noti; quello di prima
diceva ancora «mai compilata» e «niente eseguito in Maya». Identificativo dell'app da quello dello studio a
`io.github.mrbagigio.magicam`. Via i percorsi personali da README, piano, `legacy/Launcher.py` e banco F1.1.
La CI iOS parte anche sui push a `master`, che e' il ramo predefinito.

**Misurato.** In locale: ruff e mypy puliti, pytest 234 verdi. Niente rifatto in Maya ne' sul telefono.

**Non misurato.** La build iOS col nuovo identificativo (la fa la CI); l'app di oggi su un telefono vero: la prova
col telefono del 16/10 e' sulla build di allora.

**Aperto.** L'app col nuovo identificativo si installa ACCANTO a quella di prima, che va tolta a mano. Una take col
telefono vero resta da provare. I percorsi vecchi restano nella cronologia git.

### v2 — Interfaccia in inglese, installazione in un passo, Maya 2024/2025 scritti e non provati — 2026-12-30

**Cosa.** (1) **Inglese** in tutto cio' che l'utente legge: pannello Maya, messaggi d'errore e di log del pacchetto,
uscita di `magicam-sim` e dello stress, app iOS (viste, banner `LiveStatus`, avvisi, testi dei permessi). I testi del
pannello stanno in `magicam/ui/text.py`, senza Qt: la regola della spia (`pill`) e la riga di stato si provano fuori
da Maya. Tolto un testo che decideva (`take_status.text().startswith("registro")`): ora e' un flag. I valori di
`Hold` sono inglesi (`not calibrated`, `frozen`, `tracking not normal`). Commenti e docstring restano in italiano.
(2) **Installazione in un passo**: si trascina `install_magicam.py` nella finestra di Maya; mette il pulsante sulla
shelf «Custom» o, se non c'e', su quella in vista (`choose_shelf`), e dice dove. Il Python del pulsante porta il
percorso con `repr` (`build_command`): prima una cartella con una virgoletta o una barra finale lo rompeva. Guida
in `docs/INSTALL.md`. (3) **Maya 2024/2025**: la scelta di Qt in un posto solo (`magicam/ui/qt.py`: PySide6, poi
PySide2, mai lo shiboken dell'altro); i comandi Maya usati (`cmds`, `OpenMaya` 2.0, `MFnAnimCurve`) letti uno per
uno: nessuno e' solo del 2026. (4) **Test col contrasto**, 118 nuovi: ogni campo della posa al SUO offset di
`docs/PROTOCOL.md` (un codec con qx/qy scambiati passa vettore noto e roundtrip di prima, e cade qui); vettori,
codici, flag e misure di Python confrontati coi sorgenti Swift (prima li allineava un commento); angoli di Eulero
contro l'ordine rovesciato, calibrazione contro la formula con l'ordine scambiato, scala, matrice per Maya letta a
riga contro a colonna, unita'; testi del pannello stato per stato; nessuna parola italiana nei testi a video.

**Misurato.** In locale, Python 3.10.11: pytest 234 verdi (116 di prima + 118), ruff e mypy puliti. Cercatore di
italiano col contrasto: 167 stringhe con parole italiane nei sorgenti del v2 (9364089), 0 adesso. **In Maya 2026**
(Python 3.11.9, PySide6, preferenze in una cartella a parte, telefono finto a 60 Hz; riga del 30/12 in
`docs/MISURE.md`, banco `tests_maya/punto1_english_ui_install.py`): pulsanti MagiCAM 0 prima del trascinamento, 1
dopo, 1 dopo il secondo; pannello aperto dal Python del pulsante; spia letta in ogni stato (`stopped`, `waiting for
the phone`, `connected · press Calibrate`, `live`, `FREEZE`, `CONNECTION LOST`, `STOPPED: camera … no longer
exists`); take di 2 s con 48 chiavi su una camera nuova; 840 pose, 0 perse; 258 testi letti a video, 0 con parole
italiane.

**Non misurato.** Il trascinamento col mouse (il banco chiama la funzione di Maya che lo gestisce) e le finestre
modali a video (se ne cattura il testo). Maya 2024 (PySide2, Python 3.10) e Maya 2025: mai aperti, il test di `qt.py`
usa moduli finti e prova la SCELTA, non il pannello. Python 3.11 fuori da Maya: lo fa la CI al push, non eseguita
qui. L'app iOS: solo stringhe cambiate, build e 13 test Swift (8 attese di `LiveStatusTests` aggiornate) li fa la CI
al push, non eseguita qui. Niente sul telefono.

**Aperto.** Il README non e' toccato in questo commit: quello nuovo in inglese sta nel lavoro non committato del
ramo `publish/mit-license-readme`, e dice ancora «panel and app are in Italian» e i nomi italiani dei pulsanti; va
allineato quando quel lavoro e' committato. Visto nel banco e non toccato: riavviando senza telefono dopo una
sessione, la spia dice `CONNECTION LOST` contando dall'ultima posa della sessione prima.

### v2 — Regia dal vivo R4: iPhone da ripresa — 2026-10-16

**Cosa.** (1) Mentre trasmette, l'app spegne il blocco automatico dello schermo (`isIdleTimerDisabled`, rimesso
quando si ferma): prima non lo toccava, e tenendo il telefono senza toccarlo l'app andava in sottofondo allo scadere
del blocco. (2) In cima alla vista, un banner grande colorato e un pulsante REC grande (64 pt): il banner lo decide
`LiveStatus` in MagiCAMCore (Swift puro, con test) solo da cio' che il PC CONFERMA con le sue stats — verde «DAL VIVO»
solo con stats fresche (< 3 s), calibrata, tracking normale, senza freeze; rosso «MAYA NON RISPONDE» senza stats,
anche se la rete UDP e' «pronta» (quindi anche quando il ponte in Maya si ferma per un guasto R3). (3) Stato termico:
«caldo» arancio, «critico» rosso con l'invito a fermarsi.

**Misurato.** Niente sul telefono ancora. `LiveStatusTests` (4 test, ogni stato contro il suo opposto) e la build:
vedi il run CI del commit.

**Aperto.** Da provare sul telefono: lo schermo resta acceso oltre il blocco automatico; il banner passa a rosso
quando si ferma il pannello in Maya. Installazione con Sideloadly (PC sull'hotspot, Surfshark spento).

### v2 — Regia dal vivo R1-R3: take sulla timeline, una camera per take, guasti che si dicono — 2026-10-16

**Cosa.** Dai quattro bloccanti misurati in docs/VALUTAZIONE_REGIA_LIVE.md. **R1** il tick scrive nel campione il
fotogramma a video, solo mentre Maya riproduce; Rec (`rec_plays_timeline`, predefinito) fa partire il playback una
volta, a tempo reale, dall'inizio del range, e la take finisce quando il playback finisce; le chiavi vanno sui
fotogrammi visti (`keys_for_take` → `resample_timeline`, formato take 2 col campo `frame`, il formato 1 si legge
ancora), altrimenti «a tempo» dal fotogramma del Rec, mai da quello dello Stop. **R2** la camera dal vivo non deve
avere animazione (`start` rifiuta, con il motivo), e ogni take si cuoce su una camera NUOVA, copia di quella dal vivo,
nel gruppo `magicam_takes_grp` a origine: niente lotta curve/dal vivo, niente coda della take prima, valori nel mondo
anche se la camera dal vivo sta in un rig. **R3** camera sparita, scena nuova o aperta (`deleteAll`), errore nel tick:
il ponte si ferma UNA volta, salva la take e scrive il motivo in `fault`; lo stop (pannello chiuso, telefono, fine
playback) salva sempre la take e mette gli errori in `last_error`. Pannello: casella «Rec fa partire la timeline»,
guasto in rosso, take con camera e modo («sui fotogrammi visti» / «dal fotogramma del Rec»), camera predefinita
`magicam_live`.

**Misurato.** In Maya prima di scrivere: `cmds.play` torna in 2 ms, il timer scatta una volta per fotogramma in
playback. Dopo la cura, stesso banco di prima (docs/MISURE.md): C chiavi 0-74 sui fotogrammi visti; testina spostata a
mano → 37-99 a tempo; camera dal vivo senza curve, 0,0 cm al cambio di fotogramma; camera con chiavi rifiutata; camera
cancellata → 1 errore invece di 59 al secondo. Il primo giro dopo la cura ha trovato due difetti nuovi (chiave del Rec
mancante, scrub preso per playback): curati, con test e rimisurati. Test: 116 verdi (7 nuovi sulla timeline).

**Aperto.** Prova «scena nuova» non fatta (scena dell'utente in uso). Mai provato col telefono vero sopra
un'animazione. Un Rec dal telefono a timeline ferma con Maya che non riproduce va «a tempo» (voluto).

### v2 — Pannello rifatto, icona e pulsante nella shelf — 2026-10-16

**Cosa.** `magicam/ui/panel.py` riscritto: sezioni Collegamento / Camera / Take / Dal telefono, spia colorata dello
stato visto dal PC (fermo, in attesa del telefono, collegato ma da calibrare, dal vivo a N Hz, FREEZE, tracking non
normale, COLLEGAMENTO PERSO), IP del PC da scrivere sull'app, codice grande, elenco delle camere della scena con
«Nuova» e «Guarda», pose al secondo calcolate dai contatori veri, stato del tracking dell'ultima posa, take avviata
dal telefono mostrata anche nel pannello. Stesse funzioni di bridge e sessione di prima. Corretto anche il silenzio
del collegamento: il pannello lo misurava con `time.monotonic` contro un istante del ricevitore preso con
`perf_counter` (orologi diversi, numero senza senso). Nuovi `magicam/ui/icons/magicam_shelf.svg` e
`magicam/ui/shelf.py` (`install("Custom")`: copia l'icona tra le icone di Maya, pulsante idempotente, salva SOLO
quella shelf dopo una copia `shelf_Custom.mel.bak_magicam_<data>`).

**Misurato.** In Maya 2026 dell'utente: pannello aperto, pulsante sulla shelf Custom, file salvato con 6 pulsanti
(i 5 di prima + MagiCAM, diff col backup = solo il blocco nuovo). Difetto trovato rileggendo il file: il pulsante
creato con la scheda non in vista era salvato con `-visible 0` (al riavvio sarebbe sparito); dopo la cura
(`visible=True` e scheda mostrata prima di `saveShelf`) `-visible 1`, e `install` ora rilegge il file e si ferma se
il blocco dice `-visible 0`. Il riavvio di Maya col pulsante non e' ancora stato provato. Il pannello nuovo non e'
ancora stato usato con il telefono collegato.

### v2 — iPhone: formato video a fps massimi e PING alla connessione pronta — 2026-10-16

**Cosa.** Due correzioni nate dal primo collegamento dal vivo (docs/MISURE.md, F2.6). (1) `ARSessionManager.start`
sceglie in `ARWorldTrackingConfiguration.supportedVideoFormats` (fotocamera posteriore) il formato con piu' fps, a
parita' quello con piu' pixel (`VideoFormatPicker` in MagiCAMCore), invece del default, che su quel telefono girava a
30 fps (327 frame in 10,90 s dal t_sensor); la vista mostra il formato scelto e quelli disponibili, e il PING
periodico va agli fps del formato (prima «ogni 60 frame» = ogni 2 s a 30 Hz). (2) `UDPLink` (spostato in MagiCAMCore)
ha un `greeting`: il PING col codice parte quando la connessione passa a `.ready`, a ogni passaggio, sotto lo stesso
lock dei `send`, quindi prima di ogni posa. Prima il PING partiva subito dopo `connect`, a link non pronto, e `send`
lo scartava in silenzio: le pose arrivavano «non abbinate» fino al PING del 60° frame (31 all'avvio il 2026-10-16).

**Misurato.** `swift test` di MagiCAMCore in CI (non c'e' Swift su questo PC): banco su UDP vero in loopback, le
pose spedite da PRIMA che il link sia pronto; il primo datagramma di ogni connessione (anche la seconda) e' il PING,
uno solo. Contrasto nello stesso banco col modo di prima (PING subito dopo `connect`, niente greeting): `send`
restituisce false e il PING non arriva mai, le pose si'. Esito in CI e build dell'.ipa: vedi il run del commit.

**Aperto.** Sul telefono non misurato: quanti fps da' davvero il formato scelto (t_sensor, come F2.6) e che il PC
abbini dalla prima posa (0 «non abbinate»). Lo installa l'utente con Sideloadly. Se il telefono offre solo formati
a 30 fps la vista lo dice («Disponibili: …»).

### v2 — Bake in blocco misurato, undo pulito, il «Maya inchiodato» che non lo era — 2026-10-15

**Pannello in Maya (F1.10), stesso giorno.** Aperto nel Maya dell'utente su una camera nuova, simulatore a 60 Hz:
Calibra → cerchio Ø 99,2 cm; Freeze → 0 movimento con 229 pose in arrivo; Rilascia → prima posa a 1,5 cm dalla
congelata (un passo); scala 0,1 → Ø 10,08 cm, primo passo 0,131 cm; Rec 20,5 s → 492/492 chiavi. La prima misura dei
«salti» (11,7 e 56 cm) era lo strumento (campioni dal PC in ritardo): rifatta dentro Maya posa per posa. Il gateway
dcc-mcp ha perso di nuovo l'istanza: `tests_maya/mcp_gateway.py` ora parla direttamente col server MCP dentro Maya
quando il gateway tace.

**Cosa.** `bake_take` scrive le curve con `MFnAnimCurve.addKeys` (canali da `takes.channel_curves`, Euler XYZ continui
scegliendo la terna piu' vicina alla precedente); le pose dal vivo non entrano nella coda di undo
(`undoInfo(stateWithoutFlush=False)` attorno a xform/setAttr, `live_undo=True` solo per il contrasto); banchi con
guardia sulla scena (nome o oggetti), ripristino dell'unita', `run_bench_bake.py`, `run_stress_maya.py` con parziali.
App iOS (scritta, non compilata): Freeze/Rec a video dai FLAG del PC, slider logaritmico della scala (SCALE_SET),
feedback aptico.

**Misurato (docs/MISURE.md).** Bake API: 14354 chiavi in 0,174 s, lineare, chiave a meta' esatta, 0 salti Euler,
annullabile (4 undo tolgono bake e curve). Bake vecchio: lineare, 0,87 ms/chiave (~12,5 s a 14354): il blocco di 55
minuti NON era il bake. Quel Maya a 85-88% di CPU e 11 GB era il suo stato di RIPOSO: misurato sulla seconda istanza
vuota, 85% di un core sul main thread (native_id 53668) con uno scriptJob `idleEvent` di dcc-mcp, 10,6 GB privati
prima di qualunque cosa di MagiCAM. A cadere fu il ponte main-thread di dcc-mcp dopo il timeout della chiamata lunga
(ipotesi che regge ai dati, non provata). Correzione di cio' che avevo scritto prima: «Maya inchiodato nel bake».
Stress 120 s (undo on / off): 7200/7200, 0 perse, +27% di un core per il live, memoria ±20 MB (rumore), cima
dell'undo dopo il live non piu' un xform. 114 test fuori da Maya.

**Aperto.** Stress 10 min VALIDO (ogni giro di oggi aveva un mayapy di un'altra chat accanto); l'85% di CPU a riposo
del Maya dell'utente e' un fatto da riferire a chi mantiene dcc-mcp, non di MagiCAM; F2.6 iPhone; pannello aperto
in Maya per la prova dell'utente (esito da scrivere).

### v2 — Prime misure nel Maya vero (2026): convenzione, bridge, latenza, take — 2026-10-15

**Cosa.** `tests_maya/`: `mcp_gateway.py` (client MCP streamable-HTTP per il gateway dcc-mcp del Maya aperto),
`f1_1_convenzione_xform.py` (F1.1), `bench_bridge.py` + `run_bench_bridge.py` (F1.8/F1.9/F3: simulatore dal PC,
bridge dentro Maya). Cure nate dalle misure: `Qt.TimerType` (non `QTimer.TimerType`: il bridge non partiva);
matrice di `xform` in cm INTERNI sempre (`INTERNAL_UNITS_PER_METER`); niente `SO_REUSEADDR` sull'UDP (un orfano
rubava i pacchetti in silenzio); `Receiver.drain_recent()` e tick che passa TUTTE le pose a sessione e take;
`perf_counter` al posto di `monotonic` (15,6 ms di passo su Windows); One Euro tarato (beta 10) con velocita'
angolare come vettore firmato; simulatore `--clock host`.

**Misurato (docs/MISURE.md, docs/CONVENZIONI.md).** F1.1: convenzione riga-vettore confermata, contrasto v1 →
yaw −20 e traslazione persa; traslazione della matrice in cm anche a metri. F1.8: 3600/3600, 0 fuori ordine,
tick 17,0 ms, costo max 2,3 ms, fedelta' 0,5 cm / 0,6°; a METRI prima della cura 1/100 del moto. F1.9: latenza
simulatore→xform p50 8,7 ms, p95 16,4, max 18,1. F3: 30,1 s → 723 chiavi, 0 salti Euler. 104 test fuori da Maya.

**Aperto.** F2.6 (iPhone: verso del moto dal vivo, latenza telefono→viewport, rumore vero per min_cutoff), F4.5 in
Maya (10 min), F3.4 (take dal vivo), pannello PySide6 non ancora aperto in Maya (F1.10), Swift non compilato.

### v2 — F4: pairing, Bonjour, tracking perso, Wi-Fi caduto, stress — 2026-10-15

**Cosa.** `receiver`: abbinamento del mittente con PING/comando col token (TTL 3 s), pose non abbinate contate in
`unpaired`; `session`: ri-ancoraggio senza salto quando il tracking torna normale o fra due pose passa piu' di
`gap_threshold_s` (0,5 s), contatore `reanchors`; `discovery.Advertiser` (zeroconf, opzionale);
`stress` (receiver → session → recorder a 60 Hz, tracemalloc, costo per posa). Bridge: `new_token`,
`require_token`, Bonjour all'avvio, `link_lost` dal silenzio del receiver. Pannello: codice, «Richiedi codice»,
«COLLEGAMENTO PERSO da N s», non abbinate, ri-ancoraggi. App iOS (scritta, non compilata): campo codice,
PING al secondo, `PCBrowser` (NWBrowser `_magicam._udp`), connessione all'endpoint Bonjour, `NSBonjourServices`.

**Perche'.** PIANO §2.3 R3 (tracking ignorato), R5 (rete aperta, Bonjour dichiarato e mai fatto), §0.3 (Wi-Fi che
cade senza salti).

**Misurato (fuori da Maya).** 13 test nuovi: pose non abbinate = 0 effetto e contate (anche un secondo dispositivo
che spara pose a 5 m: l'ultima posa resta quella del telefono abbinato); abbinamento scaduto dopo 3 s; tracking
limited per 2 s con pose che saltano → camera ferma, al ritorno 0 salto (contrasto: con la vecchia calib > 3 m)
e il passo dopo vale 10 cm; buco di 0,8 s → riparte da dov'era; buco di 0,4 s → nessun ri-ancoraggio; Bonjour
visto da un browser mDNS sulla stessa macchina. Stress 20 s a 60 Hz in loopback: 1200/1200 accettate, 0 perse,
update medio 98 us (max 485), memoria +1,24 MiB (la take: ~1 KiB per campione → ~36 MiB per 10 minuti).

**Aperto.** Stress DENTRO Maya (F4.5: CPU e memoria del processo Maya, 10 min); Bonjour col telefono vero;
il peso della take in memoria (1 KiB/campione: da stringere se le take lunghe pesano).

### v2 — F3: take per timestamp, chiavi agli fps della scena — 2026-10-15

**Cosa.** `magicam/takes.py`: `TakeRecorder` (un campione per posa applicata, col `t_sensor`; in hold tiene l'ultima
posa; scarta tempo che non avanza), `resample` (una chiave per fotogramma, lerp posizione e slerp rotazione per
TEMPO; floor(durata·fps)+1 chiavi), `save_take`/`load_take` (JSON grezzo, tmp + `os.replace`, mai sovrascrive,
rifiuti tipizzati), `TakeLibrary` (accanto alla scena; `discard` sposta in `_cestino/`), `fps_from_maya_time_unit`.
`maya_bridge`: `start_take`/`stop_take` (anche dai comandi del telefono), `bake_take` (xform + setKeyframe per
fotogramma dal fotogramma corrente, focale, `filterCurve` sugli Euler, un solo blocco di undo). Pannello: Rec/Stop,
nome take, «chiavi allo stop».

**Perche'.** PIANO §2.2 T1: il v1 scriveva una chiave per PACCHETTO e avanzava la timeline di un fotogramma: 60
pacchetti/s su 24 fps = take 2,5x veloce, buchi dove l'operatore stava fermo.

**Misurato (fuori da Maya, `tests/test_takes.py`, 19 test).** 600 campioni a 60 Hz → 240 chiavi a 24 fps, durata
9,96 s (contrasto v1: 600 chiavi = 25 s); 10% di campioni persi → ancora 240 chiavi contigue, posizioni esatte sul
moto lineare; operatore fermo 3 s → camera ferma 3 s; hold registra l'ultima posa; file corrotti rifiutati.

**Aperto.** `bake_take` e il pannello in Maya (F3.4: take dal vivo di 20 s, playblast, confronto col video del
telefono). Ricuocere con altra scala dal `phone` grezzo (campo salvato, funzione non scritta). Lista take nella UI.

### v2 — F2: app iOS scritta, non compilata — 2026-10-15

**Cosa.** `ios/Packages/MagiCAMCore`: il protocollo in Swift puro (`Protocol.swift`, `PoseEncoder.swift`, byte per
byte little-endian, niente `withUnsafeBytes` di struct) con XCTest sugli STESSI tre vettori esadecimali di
`tests/test_protocol.py` (pose, command, stats: ora fissati anche lato Python). App `ios/MagiCAM`: `UDPLink`
(Network.framework, riceve le stats del PC), `ARSessionManager` (OGNI frame, `frame.timestamp`, stato e ragione del
tracking, intrinseche, esposizione; ricentra da solo quando il tracking riprende dopo una rilocalizzazione),
`ContentView` (Avvia, Calibra, Ricentra, Freeze, Rec; a video solo i numeri del PC piu' i pacchetti spediti).
Progetto da `ios/project.yml` (XcodeGen), Info.plist generato. CI: `swift test` del pacchetto, poi XcodeGen e build
non firmata per `generic/platform=iOS` → `.ipa`.

**Perche'.** PIANO §2: il v1 inviava solo se il telefono si muoveva (buchi), ignorava il tracking, mentiva a video
(contatore a timer), aveva un pbxproj a mano e tre formati.

**Misurato.** Niente: su questa macchina non c'e' Swift. I vettori Python sono verdi; quelli Swift li prova la CI
(ferma: account GitHub Actions bloccato). Il codice Swift e' «scritto», non «compilato».

**Aperto.** Compilazione e `swift test` in CI (F2.5); installazione con AltStore e prova dal vivo delle 6 righe della
tabella + latenza telefono→viewport (F2.6); Bonjour (F4.2); token di pairing lato app (campo presente, sempre 0).

### v2 — F0+F1: fondamenta e lato Maya senza Maya — 2026-10-15

**Cosa.** Il POC di gennaio va in `legacy/` (storia conservata, tag `legacy-2026-01`); nasce il pacchetto `magicam`:
`protocol` (datagramma binario versionato), `math3d` (quaternioni, trasformazioni, ancora e scala relativa, con la
convenzione di Maya dichiarata in un solo punto), `filters` (One Euro), `receiver` (thread UDP che tiene l'ultima posa
e conta persi/riordinati/latenza), `simulator` (telefono finto con traiettorie note, perdita e riordino), `session`
(ancora, scala, freeze, recenter), `maya_bridge` (l'unico modulo che importa `maya`), `ui` (pannello PySide6).
CI: ruff, mypy strict, pytest su 3.10 e 3.11; workflow iOS pronto ma fermo fino a `ios/project.yml` (F2).

**Perche'.** `docs/PIANO_DI_LAVORO.md` §2: moto invertito, calibrazione che perde la posizione, comandi del telefono
mai recapitati, tempo legato alla rete, test che codificavano il difetto.

**Misurato.** Solo fuori da Maya: i test di `math3d` contro le risposte note della tabella §2.1 (6 casi + ancora fuori
dall'origine + scala), con numpy come oracolo indipendente e un killer rosso che ripercorre la convenzione di v1;
`receiver` contro il simulatore con perdita e riordino noti (conteggi esatti); `filters` su gradino e rumore.

**Aperto.** La convenzione di `xform -matrix` e' DICHIARATA in `magicam/math3d.py` e `docs/CONVENZIONI.md`, non
misurata in Maya (F1.1, aspetta il si' dell'utente con la farm ferma). `maya_bridge` e `ui` sono scritti e non
eseguiti in Maya (F1.8-F1.10). Nessuna misura dal vivo di latenza (F1.9). Il ramo `v2` parte da `1c3ad1b` (punta
del ramo feature) e non da `master`, diversamente dal piano F0.2: cosi' `legacy/` tiene anche i 32 commit del lavoro
vero. Licenza da decidere (repo pubblico senza LICENSE). La CI su GitHub NON e' girata al primo push (2026-10-15 09:11 UTC, run 38711072226/537): «account locked due to a billing issue» su GitHub Actions; i quattro controlli (ruff, format, mypy, pytest) sono verdi solo in locale.
