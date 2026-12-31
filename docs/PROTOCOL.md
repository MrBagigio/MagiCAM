# Protocollo MagiCAM v2 (UDP, binario, little-endian)

Versione del protocollo: **2**. Un datagramma = un messaggio. Il codice di riferimento e' `magicam/protocol.py`;
l'encoder Swift e' `ios/Packages/MagiCAMCore` (`PoseEncoder.swift`) e riproduce byte per byte i tre vettori di
`tests/test_protocol.py` (`VETTORI_NOTI`: pose, command, stats) in `PoseEncoderTests.swift`. Chi cambia un campo
cambia i vettori in TUTTI E DUE i test, nello stesso commit.

## Header (20 byte, comune)

| offset | campo | tipo | valore |
|---|---|---|---|
| 0 | magic | 4 byte | `b"MGC2"` |
| 4 | version | u16 | 2 |
| 6 | type | u16 | 1 pose · 2 command · 3 stats · 4 frame |
| 8 | seq | u32 | progressivo per tipo e per mittente; riparte da 0 a ogni avvio |
| 12 | t_sensor | f64 | secondi, orologio monotono del mittente (`ARFrame.timestamp` per le pose) |

## 1 — pose (telefono → PC), corpo 42 byte, totale 62

| offset | campo | tipo | note |
|---|---|---|---|
| 20 | tracking_state | u8 | 0 normal · 1 limited · 2 notAvailable |
| 21 | tracking_reason | u8 | 0 none · 1 initializing · 2 relocalizing · 3 excessiveMotion · 4 insufficientFeatures |
| 22 | pos | 3 × f32 | metri, mondo ARKit (`.gravity`) |
| 34 | quat | 4 × f32 | x, y, z, w, unitario |
| 50 | focal_px | f32 | `intrinsics[0][0]`; 0 se ignota |
| 54 | image_w | u16 | `imageResolution.width`; 0 se ignota |
| 56 | image_h | u16 | |
| 58 | exposure_offset | f32 | EV, informativo |

Il ricevitore **rifiuta** (eccezione tipizzata, conteggiata): magic o versione diversi, lunghezza diversa, NaN/inf,
quaternione con norma fuori da [0.99, 1.01]. Non c'e' matrice: un quaternione non puo' portare taglio ne' scala.

Limiti alla ricezione (2026-12-31): posizione entro 1000 m per asse, focale fra 0 e 100000 px, `t_sensor` non
negativo. Fuori da questi la posa e' rifiutata, come un numero non finito.

## Pairing (F4.1)

Le pose NON portano il token (62 byte restano 62). Il PC mostra un codice a 6 cifre; il telefono lo manda nel
campo `token` di ogni comando e di un `ping` al secondo. Il PC «abbina» l'indirizzo (IP, porta) del mittente per
`PAIR_TTL_S` = 3 s dall'ultimo comando col token giusto o dall'ultima sua posa (finche' trasmette resta abbinato,
anche se i PING si perdono); un codice nuovo sgancia tutti. Le pose di un mittente non abbinato si scartano e si
contano (`unpaired`), un comando col token sbagliato si conta in `rejected`. Con il codice spento sul pannello
(`expected_token = None`) chiunque sulla LAN muove la camera, come nel v1.

**Regole del ricevitore (2026-12-30), provate in `tests/test_link_*.py`.**

- *Un solo telefono attivo.* Muove la camera il mittente dell'ultima posa accettata. Si subentra solo a un
  telefono che tace: da `STALE_AFTER_S` = 0,5 s se e' lo stesso IP su una porta nuova (l'app riaperta), da
  `PAIR_TTL_S` se e' un altro IP. Le pose di un secondo mittente intanto si contano in `other_sender`.
- *Flusso che riparte.* Un `seq` indietro con `t_sensor` piu' avanti dell'ultimo accettato, o dopo
  `STREAM_RESET_S` = 3 s di silenzio, e' l'app ripartita (`restarts`), non un ritardatario: il conto riparte.
  Una posa con `t_sensor` piu' vecchio dell'ultimo accettato si scarta (`reordered`) qualunque sia il suo `seq`,
  salvo dopo quel silenzio.
- *Freno ai codici.* Dopo `GUESS_BURST` = 5 codici sbagliati di fila da un IP, un comando ogni
  `GUESS_REFILL_S` = 2 s; gli altri non si guardano (`throttled`). Il freno e' per IP: chi falsifica l'indirizzo
  sorgente lo aggira.
- *Comandi non validi.* `scale_set` fuori da 0,01-100 si rifiuta (`rejected`) e non ferma niente.

## 2 — command (telefono → PC, o PC → telefono), corpo 10 byte, totale 30

| offset | campo | tipo | note |
|---|---|---|---|
| 20 | cmd | u16 | 1 calibrate · 2 recenter · 3 freeze · 4 unfreeze · 5 rec_start · 6 rec_stop · 7 scale_set · 8 ping · 9 viewfinder · 10 lens_set |
| 22 | token | u32 | pairing (F4.1); 0 = nessuno |
| 26 | value | f32 | argomento (per `scale_set` la scala) |

`lens_set` (2026-12-31): `value` e' la focale in mm (da 8 a 400), 0 = l'obiettivo vero del telefono. Il PC la
applica solo se il regista ha scelto «Lens: from the phone»; altrimenti alza il bit5 delle stats (`lens refused`)
per 3 s. Un PC di prima rifiuta il comando 10 come sconosciuto e va avanti; un'app di prima non lo manda e
ignora il bit5.

## 3 — stats (PC → telefono, 2 Hz), corpo 13 byte, totale 33

| offset | campo | tipo | note |
|---|---|---|---|
| 20 | received | u32 | pose ricevute dall'avvio |
| 24 | lost | u32 | buchi di `seq` |
| 28 | latency_ms | f32 | NON una latenza: ritardo dell'ultima posa sopra il minimo della finestra (vedi sotto) |
| 32 | flags | u8 | bit0 calibrato · bit1 freeze · bit2 in take · bit3 tracking non normale · bit4 Calibrate rifiutato · bit5 obiettivo rifiutato |

`latency_ms` tiene il nome per non cambiare il formato, ma non misura la latenza telefono→PC: i due orologi non
sono confrontabili. E' di quanto l'ultima posa e' arrivata piu' tardi della piu' puntuale delle ultime 120
(~2 s a 60 Hz). Un ritardo fisso, anche di secondi, da' 0 (`tests/test_latency_name.py`): dice quanto il flusso
e' irregolare, non quanto e' in ritardo.

Il bit4 (dal 2026-12-30) resta alzato per 3 s dopo un Calibrate che non ha fatto niente: tracking non buono, o
nessuna posa. Un'app che non lo conosce lo ignora, perche' i flag sono un insieme di bit: la versione del protocollo
non cambia. Il PC lo manda gia'; l'app lo decodifica ma NON lo mostra ancora (da fare con la CI iOS).

Il telefono mostra SOLO questi numeri: niente contatori locali che somigliano a statistiche.

## 4 — frame (PC → telefono), intestazione 36 byte piu' i byte dell'immagine

Il mirino: cio' che la camera di Maya vede, come JPEG tagliato a pezzi, un pezzo per datagramma (dal 2026-12-31).

| offset | campo | tipo | note |
|---|---|---|---|
| 20 | frame_id | u32 | numero dell'immagine, cresce di 1; riparte quando Maya riparte |
| 24 | chunk_index | u16 | da 0 |
| 26 | chunk_count | u16 | da 1 a 128 |
| 28 | total_len | u32 | byte del JPEG intero |
| 32 | width | u16 | pixel |
| 34 | height | u16 | |
| 36 | payload | byte | 1200 byte per pezzo, l'ultimo piu' corto: `total_len - (chunk_count - 1) * 1200` |

Si rifiuta un pezzo col conto o le lunghezze che non tornano. Datagramma al massimo di 1236 byte.

- *Solo a chi la chiede.* Il telefono manda `viewfinder` (comando 9, `value` 1) ogni secondo; la richiesta vale
  3 s (`VIEWFINDER_TTL_S`), `value` 0 la spegne, un codice nuovo la cancella. Un'app di prima non la chiede e non
  riceve niente; un PC di prima scarta il comando 9 come sconosciuto (lo conta in `rejected`).
- *Solo al telefono attivo e abbinato.* Mai a chi ha soltanto mandato un comando: senza codice chiunque sulla
  LAN puo' mandarne uno. Il JPEG viaggia in chiaro, come tutto il resto.
- *Costo per Maya.* Spento finche' non lo si accende dal pannello; niente cattura se nessuno la chiede; al
  massimo 25 immagini al secondo e un quarto del main thread (una cattura lenta si dirada); larga 960 pixel.
- *Sul telefono.* Si mostra solo un'immagine intera. Un pezzo di un'immagine piu' vecchia si scarta; dopo 1 s di
  silenzio i numeri possono ripartire. Oltre 1 s senza immagini nuove lo schermo dice che e' ferma, oltre 5 s la
  toglie.

Provato in `tests/test_viewfinder.py` e `ViewfinderTests.swift`. NON provato in Maya ne' su un iPhone.

## Firma dei messaggi (v3) — una scelta nel pannello («QR key»); il codice a 6 cifre resta il predefinito

Stato: la libreria (`magicam/signing.py`), il ricevitore e il telefono finto la parlano e sono provati
(`tests/test_signing.py`). Sul PC c'e' tutto: segreto (`secret_store.py`), QR (`qr.py`, contenuto `MGC3:` e i
26 caratteri), scelta nel pannello. NON c'e' ancora l'app iOS: finche' non c'e', scegliere «QR key» lascia fuori
ogni telefono. Con «6-digit code» tutto va come in v2.

Solo autenticita': chi ascolta la rete VEDE il movimento e il mirino, ma non puo' cambiarli ne' fingersi il
telefono o il PC. Niente cifratura. Solo HMAC-SHA256 delle librerie di sistema (`hmac` in Python, CryptoKit
su iOS): nessuna crittografia scritta in casa.

- Segreto: 16 byte a caso scelti dal PC. Il telefono lo prende una volta: QR, o 26 caratteri a mano
  (base32, a gruppi di 4). Non va mai nel registro, nelle take, nei messaggi d'errore.
- Datagramma firmato = quello della v2 col campo `version` a 3, piu' 16 byte in coda:
  `HMAC-SHA256(chiave, tutti i byte prima)[:16]`. Pose 78 byte, comando 46, stats 49.
- Chiavi (H = HMAC-SHA256, segreto come chiave):
  - fissa del verso: `H("magicam v3 phone->pc")` e `H("magicam v3 pc->phone")`;
  - di sessione: `H(verso || numero_di_sessione[8] || numero_di_corsa[4, little endian])`.
- Numero di sessione: 8 byte scelti dal PC a ogni Start (4 di ora unix big endian, 4 a caso).
  Numero di corsa: 4 byte a caso scelti dall'app a ogni avvio.
- Saluto (telefono → PC): un PING firmato con la chiave FISSA, col numero di corsa nel campo `token`.
  E' l'unico messaggio che la chiave fissa firma verso il PC. Parte al collegamento e poi ogni secondo.
- Sessione (PC → telefono), tipo 5, 48 byte: intestazione, numero di sessione (8), numero di corsa (4),
  firma con la chiave fissa. Il PC la manda in risposta a OGNI saluto.
- Tutto il resto (pose, comandi, stats, pezzi del mirino) e' firmato con la chiave di sessione del suo verso.

Cosa ne segue:

- Il primo pacchetto si perde: il telefono non ha il numero di sessione, non manda pose, risaluta dopo un
  secondo e lo riceve. Provato: `test_the_session_number_lost_once_arrives_with_the_next_ping`.
- Il PC fa Stop e Start col telefono acceso: numero di sessione nuovo. Le pose con la chiave vecchia sono
  rifiutate (`bad_signature`) finche' il saluto dopo, entro un secondo, porta il numero nuovo. Il telefono si
  riprende da solo. Il telefono accetta un numero di sessione solo se e' firmato, per la sua corsa, e con
  un'ora piu' nuova di quello che ha: uno vecchio rimandato non lo riporta indietro.
- Pacchetto ripetuto: dentro una corsa il tempo del sensore delle pose va solo avanti e il `seq` dei comandi
  pure, con o senza silenzio. La regola della v2 «seq indietro dopo un silenzio = app ripartita» non si
  applica piu' ai pacchetti firmati: l'app ripartita ha un numero di corsa nuovo, quindi una chiave nuova.
  Contatore `replayed` (ci finiscono anche le pose arrivate in ritardo).
- Pacchetto di un'altra sessione o di un'altra corsa, o col verso sbagliato: la chiave e' diversa, `bad_signature`.
- App di prima (v2, non firmata) col segreto impostato: rifiutata e contata in `unsigned`, cosi' il pannello
  puo' dire «app vecchia» invece di sembrare muta.
- Indirizzo falsificato: non c'e' piu' un freno da esaurire, quindi chi falsifica l'indirizzo del telefono
  non lo tiene fuori.
- La memoria dei ripetuti e' PER CORSA dell'app (una per numero di corsa nella sessione), non per indirizzo:
  un saluto registrato e rimandato da un altro indirizzo ritrova la stessa corsa, con lo stesso ultimo tempo e
  lo stesso ultimo `seq`. Un saluto non rende «mittente» nessuno: stats e mirino firmati vanno solo
  all'indirizzo da cui e' arrivato l'ultimo pacchetto NUOVO e firmato (cosi' il telefono che cambia indirizzo
  davvero continua a funzionare). Si ricordano 8 corse (ogni pacchetto con la firma sbagliata le prova tutte:
  con 64 costava 224 microsecondi, con 8 ne costa 35); a tabella piena si butta prima una che non ha mai
  portato niente di buono.

Limiti noti: due telefoni con lo stesso segreto non si distinguono (vale la regola di prima: uno solo muove la
camera). L'orologio del PC che torna indietro fra uno Start e l'altro non blocca piu' il telefono: l'ultima ora
usata resta scritta accanto al segreto e il numero nuovo parte da li'. Chi ha il segreto puo' tutto: un pulsante per farne uno nuovo e' da scrivere.

Vettore noto (segreto `000102...0f`, verso telefono → PC, sessione `0102030405060708`, corsa `0xCAFEF00D`):
chiave `6bc7d2672678aafd4060adc8f3a4d8fb9fc2966340868043277e9ef2ce602dfc`; CALIBRATE con seq 3 firmato:
`4d47433203000200030000000000000000000000010000000000000000001e3a9190cd011dfdd5470f5dc62b28ce`.
HMAC-SHA256 e' controllato contro i casi 1 e 2 della RFC 4231.

## Perche' non JSON, non OSC

Il v1 aveva tre formati (JSON, OSC float, OSC blob) senza versione; il telefono ne usava uno; `t` era mandato e mai
letto; nessun `seq`, nessuno stato del tracking. 62 byte contro ~450, parse in `struct.unpack` senza allocazioni
intermedie, e ogni campo con un significato misurabile.
