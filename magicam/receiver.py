"""Ricezione UDP: un thread tiene l'ULTIMA posa valida, la coda delle pose accettate e le statistiche. Niente maya.

Chi applica (maya_bridge) chiama `drain_recent()` dal main thread alla sua frequenza: ogni posa passa da sessione e
take, la camera prende l'ultima. I comandi arrivano a una callback, chiamata nel thread di ricezione: la callback
deve solo accodare, non toccare Maya.

Pairing (F4.1): con `expected_token` impostato, un mittente e' «abbinato» solo dopo un comando col token giusto
(il telefono manda PING ogni secondo) e lo resta finche' trasmette pose o PING; le pose di mittenti non abbinati,
o zitti da piu' di PAIR_TTL_S, si scartano e si contano in `stats.unpaired`. Un codice nuovo sgancia tutti.
Con `expected_token=None` chiunque sulla LAN muove la camera.

Orologio: `time.perf_counter()`, non `time.monotonic()` (su Windows ha un passo di 15,6 ms: misurato nel banco F1.8).
"""

from __future__ import annotations

import logging
import math
import select
import socket
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from magicam import protocol, signing
from magicam.protocol import Command, CommandMessage, PoseMessage, ProtocolError
from magicam.session import scale_is_valid

log = logging.getLogger("magicam.receiver")

DEFAULT_PORT = 9000
RECV_BUFFER = 256 * 1024
LATENCY_WINDOW = 120  # campioni (~2 s a 60 Hz) per stimare l'offset fra orologi
STALE_AFTER_S = 0.5  # senza pacchetti per piu' di cosi' lo stato e' «perso»
PAIR_TTL_S = 3.0  # un abbinamento vale per cosi' tanto dopo l'ultimo PING col codice giusto O l'ultima posa
RECENT_MAXLEN = 1024  # pose accettate in attesa del tick (~17 s a 60 Hz): la take le vuole TUTTE
JUMP_SPEED_M_S = 50.0  # oltre, fra due pose vicine, non e' una mano: ARKit si e' riposizionato
# Corse dell'app ricordate in una sessione (firma v3). Poche: ogni pacchetto con una firma sbagliata le prova
# tutte. MISURATO con 64: 224 microsecondi a pacchetto falso; l'app che riparte ne usa una per avvio.
RUN_TABLE_MAX = 8
GUESS_BURST = 5  # codici sbagliati che un indirizzo puo' mandare di fila prima del freno
GUESS_REFILL_S = 2.0  # poi un tentativo ogni cosi' tanto (1 milione di codici: ~23 giorni per provarli tutti)
GUESS_TABLE_MAX = 256  # indirizzi ricordati dal freno
VIEWFINDER_TTL_S = 3.0  # la richiesta del mirino vale per cosi' tanto: il telefono la rinnova ogni secondo
STREAM_RESET_S = 3.0  # un seq «vecchio» dopo cosi' tanto silenzio e' un flusso nuovo (telefono riavviato)


@dataclass
class Stats:
    received: int = 0  # pose valide accettate
    lost: int = 0  # buchi di seq (pacchetti mai arrivati)
    reordered: int = 0  # pose arrivate con seq minore dell'ultima accettata: scartate
    rejected: int = 0  # ProtocolError o token sbagliato
    unpaired: int = 0  # pose da mittenti non abbinati (solo con expected_token)
    commands: int = 0
    other_sender: int = 0  # pose di un secondo telefono mentre il primo trasmette: scartate
    throttled: int = 0  # comandi non guardati perche' quell'indirizzo ha sbagliato troppi codici di fila
    takeovers: int = 0  # il telefono attivo e' cambiato (app riaperta su un'altra porta, o primo telefono zitto)
    unsigned: int = 0  # col segreto impostato: pacchetti v2 non firmati (un'app di prima), rifiutati
    last_unsigned_mono: float | None = None  # quando e' arrivato l'ultimo
    signed_without_key: int = 0  # SENZA segreto: pacchetti firmati (v3) di un telefono che ha la chiave
    last_signed_without_key_mono: float | None = None
    bad_signature: int = 0  # firmati con una chiave che non e' la nostra, o alterati in viaggio
    last_bad_signature_mono: float | None = None
    replayed: int = 0  # firmati bene ma gia' visti o piu' vecchi dell'ultimo: ripetuti, o arrivati tardi
    jumps: int = 0  # pose a piu' di JUMP_SPEED_M_S dalla precedente: contate, non scartate
    unread_dropped: int = 0  # pose buttate perche' nessuno le ha prese in tempo (Maya fermo oltre ~17 s)
    internal_errors: int = 0  # eccezioni mentre si trattava un pacchetto: contate, il thread continua
    conn_resets: int = 0  # Windows: risposte a una porta chiusa tornate come errore al recvfrom (ignorate)
    restarts: int = 0  # il telefono e' ripartito da capo (seq indietro, tempo del sensore avanti o lungo silenzio)
    last_seq: int | None = None
    last_t_sensor: float | None = None  # t_sensor dell'ultima posa accettata
    last_recv_mono: float | None = None  # time.perf_counter() dell'ultima posa accettata
    _offsets: deque[float] = field(default_factory=lambda: deque(maxlen=LATENCY_WINDOW), repr=False)
    # NON e' la latenza telefono->PC: gli orologi dei due non sono confrontabili. E' di quanto l'ultima posa e'
    # arrivata piu' tardi della piu' puntuale della finestra: un ritardo fisso, anche di secondi, da' 0.
    # Il nome resta per il campo delle stats (docs/PROTOCOL.md); `delay_over_min_ms` e' il nome giusto.
    latency_ms: float = 0.0

    @property
    def delay_over_min_ms(self) -> float:
        return self.latency_ms

    def note_latency(self, t_sensor: float, t_recv: float) -> None:
        # offset = t_recv - t_sensor; il minimo su una finestra e' la stima dell'offset fra orologi + latenza minima
        d = t_recv - t_sensor
        self._offsets.append(d)
        base = min(self._offsets)
        self.latency_ms = (d - base) * 1000.0

    def is_stale(self, now: float) -> bool:
        return self.last_recv_mono is None or (now - self.last_recv_mono) > STALE_AFTER_S

    def silence_s(self, now: float) -> float | None:
        return None if self.last_recv_mono is None else now - self.last_recv_mono

    def new_stream(self) -> None:
        """Da qui le pose sono di un flusso nuovo: il seq riparte e l'offset fra orologi si ristima."""
        self.last_seq = None
        self.last_t_sensor = None
        self._offsets.clear()


@dataclass
class _Run:
    """Una corsa dell'app (dal suo avvio alla sua chiusura), con le sue due chiavi di sessione."""

    run_id: int
    key_in: bytes
    key_out: bytes
    max_t: float = float("-inf")
    last_cmd_seq: int = -1
    addr: tuple[str, int] | None = None  # da dove e' arrivato l'ultimo pacchetto nuovo e firmato


class Receiver:
    def __init__(
        self,
        port: int = DEFAULT_PORT,
        host: str = "0.0.0.0",
        on_command: Callable[[CommandMessage, tuple[str, int]], None] | None = None,
        expected_token: int | None = None,
    ) -> None:
        self.port = port
        self.host = host
        self.on_command = on_command
        self._expected_token = expected_token
        # scatola nera (blackbox.py): ogni posa del telefono attivo, prima di scartare. Solo accodare: thread di rete
        self.on_pose: Callable[[PoseMessage, float, int], None] | None = None
        self.stats = Stats()
        self._lock = threading.Lock()
        self._latest: tuple[PoseMessage, float] | None = None
        self._recent: deque[PoseMessage] = deque(maxlen=RECENT_MAXLEN)
        self._secret: bytes | None = None
        self._nonce = b""
        self._static_in = b""
        self._session_seq = 0
        self._runs: dict[int, _Run] = {}  # per numero di corsa dell'app, nella sessione in corso
        self._last_sender: tuple[str, int] | None = None
        self._paired: dict[tuple[str, int], float] = {}  # mittente -> perf_counter dell'ultimo token giusto
        self._active: tuple[str, int] | None = None  # l'UNICO mittente le cui pose muovono la camera
        self._viewfinder: dict[tuple[str, int], float] = {}  # chi ha chiesto il mirino -> quando
        self._guesses: dict[str, tuple[float, float]] = {}  # IP -> (tentativi rimasti, perf_counter dell'ultimo conto)
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._running = False
        self.fault: str | None = None  # perche' il thread di ricezione si e' fermato da solo (None = nessun guasto)

    # --- ciclo di vita ---------------------------------------------------------------------------------------

    def start(self) -> None:
        if self._running:
            raise RuntimeError("receiver already started")
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # niente SO_REUSEADDR: su Windows permetterebbe a due receiver di dividersi la porta in silenzio;
        # meglio un OSError chiaro (F1.8: un receiver orfano in Maya sarebbe rimasto a rubare pacchetti)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, RECV_BUFFER)
        sock.bind((self.host, self.port))
        sock.setblocking(False)
        self.port = sock.getsockname()[1]  # utile con port=0
        self._sock = sock
        self.fault = None
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="magicam-receiver", daemon=True)
        self._thread.start()
        log.info("listening on %s:%d", self.host, self.port)

    def stop(self) -> None:
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None
        if self._sock is not None:
            self._sock.close()
            self._sock = None

    @property
    def expected_token(self) -> int | None:
        return self._expected_token

    @expected_token.setter
    def expected_token(self, token: int | None) -> None:
        # Un codice nuovo sgancia tutti. MISURATO prima della cura (test H): chi era abbinato col codice vecchio
        # continuava a muovere la camera finche' il suo abbinamento non scadeva da solo.
        # Codice e abbinamenti cambiano sotto lo stesso lock con cui il thread di rete li legge. MISURATO prima
        # della cura (test K): un PING col codice vecchio arrivato in mezzo restava abbinato col codice nuovo.
        with self._lock:
            if token != self._expected_token:
                self._paired.clear()
                self._viewfinder.clear()
            self._expected_token = token

    @property
    def running(self) -> bool:
        return self._running

    @property
    def alive(self) -> bool:
        """Il thread di ricezione sta davvero girando (running da solo non lo dice: MISURATO, test B)."""
        return self._running and self._thread is not None and self._thread.is_alive()

    # --- lettura dal main thread -------------------------------------------------------------------------------

    def latest(self) -> tuple[PoseMessage, float] | None:
        """Ultima posa accettata e il perf_counter della ricezione; None se nessuna."""
        with self._lock:
            return self._latest

    def drain_recent(self) -> list[PoseMessage]:
        """Tutte le pose accettate dall'ultima chiamata, in ordine di seq: il tick le da' a sessione e take.

        Misurato (F1.8, 2026-10-15): tick e sorgente entrambi a 60 Hz battono; con la sola `latest()` il 19% delle
        pose non arrivava alla take e il filtro vedeva dt irregolari.
        """
        with self._lock:
            items = list(self._recent)
            self._recent.clear()
        return items

    def last_sender(self) -> tuple[str, int] | None:
        with self._lock:
            return self._last_sender

    def paired_senders(self, now: float | None = None) -> list[tuple[str, int]]:
        now = time.perf_counter() if now is None else now
        with self._lock:
            return [a for a, t in self._paired.items() if now - t <= PAIR_TTL_S]

    def active_sender(self) -> tuple[str, int] | None:
        with self._lock:
            return self._active

    def viewfinder_target(self, now: float | None = None) -> tuple[str, int] | None:
        """A chi mandare l'immagine del mirino: al telefono che muove la camera, se l'ha chiesta da poco.

        Mai a chi ha solo mandato un comando: senza codice chiunque sulla LAN puo' mandarne uno, e riceverebbe
        la scena. Un'app che non conosce il mirino non lo chiede e non riceve datagrammi che non capisce."""
        if now is None:
            now = time.perf_counter()
        with self._lock:
            dest = self._active
            if dest is None:
                return None
            asked = self._viewfinder.get(dest)
            if asked is None or now - asked > VIEWFINDER_TTL_S:
                return None
            # Col QR non c'e' un codice da abbinare: `_active` lo diventa solo chi manda pose firmate. MISURATO in Maya
            # 2026 prima della cura: col QR acceso il mirino non partiva mai, 0 immagini in 11 s contro 47 col codice.
            if self._secret is None and self._expected_token is not None:
                paired = self._paired.get(dest)
                if paired is None or now - paired > PAIR_TTL_S:
                    return None
            return dest

    def send_frame(self, datagrams: Sequence[bytes], dest: tuple[str, int]) -> bool:
        """I pezzi di un'immagine a `dest`. False se la rete non li prende: il mirino e' un di piu'."""
        with self._lock:
            sock = self._sock
        if sock is None:
            return False
        try:
            for data in datagrams:
                sealed = self._seal_for(dest, data)
                if sealed is None:
                    return False
                sock.sendto(sealed, dest)
        except OSError as e:
            log.debug("frame not sent to %s: %s", dest, e)
            return False
        return True

    def send_to_sender(self, data: bytes) -> bool:
        """Manda un datagramma al telefono attivo, o a chi ha mandato l'ultimo comando se nessuno trasmette."""
        with self._lock:
            dest = self._active or self._last_sender
            sock = self._sock
        if dest is None or sock is None:
            return False
        sealed = self._seal_for(dest, data)
        if sealed is None:
            return False
        try:
            sock.sendto(sealed, dest)
        except OSError as e:  # rete giu', destinatario irraggiungibile: le stats sono un di piu'
            log.debug("stats not sent to %s: %s", dest, e)
            return False
        return True

    # --- thread ----------------------------------------------------------------------------------------------

    def _die(self, reason: str) -> None:
        """Il thread si ferma da solo: lo scrive in `fault`, cosi' chi guarda `alive` o `fault` lo vede."""
        if self._running:
            self.fault = reason
            self._running = False
            log.error("receiver stopped: %s", reason)

    def _loop(self) -> None:
        while self._running:
            sock = self._sock
            if sock is None:
                break
            try:
                ready, _, _ = select.select([sock], [], [], 0.05)
            except (OSError, ValueError) as e:
                self._die(f"select failed: {e}")  # con stop() _running e' gia' False e non e' un guasto
                break
            if not ready:
                continue
            # svuota la coda del kernel: tiene l'ultima posa, non media niente
            while self._running:
                try:
                    data, addr = sock.recvfrom(2048)
                except BlockingIOError:
                    break
                except ConnectionResetError:
                    # Windows (WSAECONNRESET): le stats mandate a un telefono che ha chiuso la porta tornano qui.
                    # MISURATO prima della cura (test B): il thread usciva, `running` restava True, 0 pose su 20.
                    self.stats.conn_resets += 1
                    continue
                except OSError as e:
                    self._die(f"recvfrom failed: {e}")
                    return
                try:
                    self._handle(data, addr, time.perf_counter())
                except Exception:
                    # MISURATO prima della cura (test F): un'eccezione qui (anche nella callback dei comandi)
                    # finiva il thread, `running` restava True e 0 pose su 10 passavano. Un pacchetto si perde,
                    # il collegamento no. Nel log solo le prime: a 60 Hz un errore fisso lo riempirebbe.
                    self.stats.internal_errors += 1
                    if self.stats.internal_errors <= 3:
                        log.exception("error while handling a packet from %s", addr)

    # --- firma (v3) ---------------------------------------------------------------------------------------------

    def set_secret(self, secret: bytes | None, not_before: int = 0) -> None:
        """Imposta (o toglie) il segreto. Ogni chiamata apre una sessione nuova: chi era collegato deve salutare
        di nuovo, e i pacchetti firmati per la sessione di prima non passano piu'."""
        with self._lock:
            previous = signing.nonce_time(self._nonce) if self._nonce else 0
            self._secret = secret
            # `not_before`: l'ultima ora usata in una corsa di prima di Maya, se chi chiama la ricorda
            self._nonce = b"" if secret is None else signing.new_nonce(max(time.time(), previous + 1, not_before))
            self._static_in = b"" if secret is None else signing.static_key(secret, signing.PHONE_TO_PC)
            self._runs.clear()
            self._paired.clear()
            self._viewfinder.clear()

    @property
    def secret_set(self) -> bool:
        return self._secret is not None

    @property
    def session_nonce(self) -> bytes:
        return self._nonce

    def _run_for(self, run_id: int) -> _Run:
        """La corsa dell'app `run_id` in questa sessione. UNA per numero di corsa, da qualunque indirizzo arrivi:
        la memoria dei ripetuti sta qui. MISURATO prima della cura: tenuta per indirizzo, un saluto registrato e
        rimandato da un altro indirizzo faceva nascere una corsa vergine, e REC_STOP e pose registrati passavano."""
        secret = self._secret
        assert secret is not None
        with self._lock:
            run = self._runs.get(run_id)
            if run is not None:
                return run
            if len(self._runs) >= RUN_TABLE_MAX:
                # Si butta una corsa che non ha mai portato niente di buono (la piu' vecchia); solo se non ce ne
                # sono, la piu' vecchia in assoluto. MISURATO prima della cura: 200 saluti di corse di prima
                # sloggiavano il telefono vero.
                idle = [k for k, x in self._runs.items() if x.addr is None]
                del self._runs[idle[0] if idle else next(iter(self._runs))]
            run = self._runs[run_id] = _Run(
                run_id,
                signing.session_key(secret, signing.PHONE_TO_PC, self._nonce, run_id),
                signing.session_key(secret, signing.PC_TO_PHONE, self._nonce, run_id),
            )
            return run

    def _seal_for(self, dest: tuple[str, int], data: bytes) -> bytes | None:
        """Senza segreto il datagramma com'e'; col segreto firmato per la corsa che da `dest` ha mandato l'ultimo
        pacchetto buono, o None: a chi ha solo salutato non si manda niente di firmato."""
        with self._lock:
            if self._secret is None:
                return data
            key = next((x.key_out for x in reversed(self._runs.values()) if x.addr == dest), None)
        return None if key is None else signing.seal(key, data)

    def _handle_signed(self, data: bytes, addr: tuple[str, int], now: float) -> None:
        st = self.stats
        version = signing.version_of(data)
        if version == signing.PLAIN_VERSION:
            st.unsigned += 1  # un'app di prima: non e' «muta», e' rifiutata, e si conta per dirlo
            st.last_unsigned_mono = now
            return
        if version != signing.SIGNED_VERSION:
            st.rejected += 1
            return
        secret = self._secret
        if secret is None:
            return
        plain = signing.open_sealed(self._static_in, data)
        if plain is not None:  # il saluto: l'unica cosa che la chiave fissa firma
            try:
                hello = protocol.unpack(plain)
            except ProtocolError:
                st.rejected += 1
                return
            if not isinstance(hello, CommandMessage) or hello.cmd is not Command.PING:
                st.rejected += 1
                return
            # Un saluto vale per sempre (chiave fissa), quindi chiunque puo' rimandarne uno registrato: non rende
            # «mittente» nessuno e non tocca la memoria dei ripetuti. Fa solo partire la risposta.
            self._run_for(hello.token)
            st.commands += 1
            with self._lock:
                self._session_seq += 1
                reply = signing.pack_session(secret, self._session_seq, self._nonce, hello.token)
                sock = self._sock
            if sock is not None:
                try:
                    sock.sendto(reply, addr)  # ripetuta a ogni saluto: se una si perde arriva la prossima
                except OSError as e:
                    log.debug("session number not sent to %s: %s", addr, e)
            return
        with self._lock:
            runs = list(self._runs.values())
        runs.sort(key=lambda x: x.addr != addr)  # prima le corse gia' viste da questo indirizzo
        run = None
        for candidate in runs:
            plain = signing.open_sealed(candidate.key_in, data)
            if plain is not None:
                run = candidate
                break
        if run is None or plain is None:
            st.bad_signature += 1
            st.last_bad_signature_mono = now
            return
        try:
            msg = protocol.unpack(plain)
        except ProtocolError as e:
            st.rejected += 1
            log.debug("rejected from %s: %s", addr, e)
            return
        if isinstance(msg, PoseMessage):
            # Un pacchetto vecchio ma firmato non deve passare per «app ripartita»: dentro una corsa il tempo del
            # sensore va solo avanti, silenzio o no. L'app che riparte davvero ha una corsa nuova.
            if msg.t_sensor <= run.max_t:
                st.replayed += 1
                return
            run.max_t = msg.t_sensor
            run.addr = addr  # un pacchetto NUOVO e firmato: il telefono e' qui (anche se ha cambiato indirizzo)
            self._accept_pose(msg, addr, now)
        elif isinstance(msg, CommandMessage):
            if msg.seq <= run.last_cmd_seq:
                st.replayed += 1
                return
            run.last_cmd_seq = msg.seq
            run.addr = addr
            self._dispatch_command(msg, addr, now)

    def _handle(self, data: bytes, addr: tuple[str, int], now: float) -> None:
        if self._secret is not None:
            self._handle_signed(data, addr, now)
            return
        if data[:4] == b"MGC2" and signing.version_of(data) == signing.SIGNED_VERSION:
            # Un telefono con la chiave mentre qui si abbina col codice. MISURATO prima della cura: finiva fra gli
            # scartati come versione sbagliata e nessuno lo diceva; al regista il telefono non si collegava e basta.
            self.stats.signed_without_key += 1
            self.stats.last_signed_without_key_mono = now
        try:
            msg = protocol.unpack(data)
        except ProtocolError as e:
            self.stats.rejected += 1
            log.debug("rejected from %s: %s", addr, e)
            return
        if isinstance(msg, PoseMessage):
            # R6: chi e' abbinato resta abbinato finche' trasmette. MISURATO prima della cura (test H): con i
            # PING persi per piu' di PAIR_TTL_S, 300 pose arrivate bene su 480 venivano scartate.
            if not self._is_paired(addr, now, renew=True):
                self.stats.unpaired += 1
                return
            self._accept_pose(msg, addr, now)
        elif isinstance(msg, CommandMessage):
            with self._lock:  # confronto col codice e abbinamento insieme: il codice non cambia in mezzo
                needs_code = self._expected_token is not None
                throttled = needs_code and not self._guess_allowed(addr[0], now)
                right = not needs_code or (not throttled and msg.token == self._expected_token)
                if needs_code and right:
                    self._paired[addr] = now
            if throttled:
                self.stats.throttled += 1  # in piena raffica nemmeno il codice giusto passa
                return
            if not right:
                self._guess_failed(addr[0], now)
                self.stats.rejected += 1
                log.warning("command %s with the wrong pairing code from %s", msg.cmd.name, addr)
                return
            self._dispatch_command(msg, addr, now)
        # StatsMessage in ingresso: non previsto dal telefono, ignorato ma non contato come errore

    def _dispatch_command(self, msg: CommandMessage, addr: tuple[str, int], now: float) -> None:
        """Un comando gia' autenticato (dal codice in v2, dalla firma in v3)."""
        if msg.cmd is Command.SCALE_SET and not scale_is_valid(msg.value):
            # MISURATO prima della cura (test C): scala 0 dalla rete fermava il ponte, take compresa
            self.stats.rejected += 1
            log.warning("SCALE_SET %r from %s is out of range: ignored", msg.value, addr)
            return
        self.stats.commands += 1
        with self._lock:
            self._last_sender = addr
            if msg.cmd is Command.VIEWFINDER:  # una richiesta al ricevitore, non un comando per il ponte
                if msg.value > 0:
                    if len(self._viewfinder) >= 16:  # senza codice chiunque puo' chiedere: la tabella non cresce
                        self._viewfinder.clear()
                    self._viewfinder[addr] = now
                else:
                    self._viewfinder.pop(addr, None)
        if msg.cmd is Command.VIEWFINDER:
            return
        if self.on_command is not None:
            self.on_command(msg, addr)

    def _is_paired(self, addr: tuple[str, int], now: float, renew: bool = False) -> bool:
        """Abbinato adesso? Con `renew` l'abbinamento si rinnova nella stessa presa del lock che lo legge."""
        with self._lock:
            if self._expected_token is None or self._secret is not None:
                return True  # col segreto l'abbinamento e' la firma, pacchetto per pacchetto
            t = self._paired.get(addr)
            ok = t is not None and now - t <= PAIR_TTL_S
            if ok and renew:
                self._paired[addr] = now
            return ok

    def _guess_tokens(self, ip: str, now: float) -> float:
        left, t = self._guesses.get(ip, (float(GUESS_BURST), now))
        return min(float(GUESS_BURST), left + max(0.0, now - t) / GUESS_REFILL_S)

    def _guess_allowed(self, ip: str, now: float) -> bool:
        return self._guess_tokens(ip, now) >= 1.0

    def _guess_failed(self, ip: str, now: float) -> None:
        # MISURATO prima della cura (test E): 50 codici sbagliati e poi quello giusto nello stesso istante -> abbinato
        if ip not in self._guesses and len(self._guesses) >= GUESS_TABLE_MAX:
            # tabella piena: via chi ha gia' recuperato tutti i tentativi, o il piu' vecchio
            full = [k for k in self._guesses if self._guess_tokens(k, now) >= GUESS_BURST]
            for k in full or [min(self._guesses, key=lambda k: self._guesses[k][1])]:
                del self._guesses[k]
        self._guesses[ip] = (self._guess_tokens(ip, now) - 1.0, now)

    def _accept_pose(self, msg: PoseMessage, addr: tuple[str, int], now: float) -> None:
        st = self.stats
        active = self._active
        if active is not None and addr != active:
            # Un solo telefono muove la camera. MISURATO prima della cura (test E): due telefoni abbinati con seq
            # vicini: il secondo scavalcava il primo (1 posa dal primo, 100 dal secondo, 99 del primo «reordered»).
            # Si subentra solo a un telefono che tace: da STALE_AFTER_S se e' lo stesso IP su una porta nuova (la
            # stessa app riaperta), da PAIR_TTL_S se e' un altro IP. MISURATO prima della cura (test I): senza
            # l'attesa due porte dello stesso IP si scambiavano il posto a ogni pacchetto, 199 volte su 200 pose.
            quiet_for = None if st.last_recv_mono is None else now - st.last_recv_mono
            needed = STALE_AFTER_S if addr[0] == active[0] else PAIR_TTL_S
            if quiet_for is not None and quiet_for <= needed:
                st.other_sender += 1
                return
            st.takeovers += 1
            st.new_stream()
            with self._lock:
                self._paired.pop(active, None)  # la porta di prima, se torna, deve riabbinarsi
            log.info("active phone is now %s (was %s)", addr, active)
        if self.on_pose is not None:
            self.on_pose(msg, now, st.takeovers)
        if st.last_seq is not None:
            gap = (msg.seq - st.last_seq) & 0xFFFFFFFF
            backward = gap == 0 or gap > 0x7FFFFFFF
            # Seq in avanti ma tempo del sensore indietro: un ritardatario del flusso di PRIMA del riavvio.
            # MISURATO prima della cura (test G): veniva accettato, contava 594 pose perse e la posa dopo
            # sembrava un secondo riavvio.
            older = st.last_t_sensor is not None and msg.t_sensor < st.last_t_sensor
            if backward or older:
                # Seq indietro: un ritardatario o l'app ripartita da 0? MISURATO prima della cura (test A): dopo
                # 600 pose, 60 pose nuove da seq 0 erano tutte «reordered» e la camera restava ferma per sempre.
                # Il tempo del sensore e' il tempo dall'accensione del telefono: va avanti anche se l'app riparte,
                # mentre un ritardatario ce l'ha piu' vecchio. Un telefono riavviato (tempo da capo) si riconosce
                # dal silenzio che c'e' stato.
                newer = st.last_t_sensor is not None and msg.t_sensor > st.last_t_sensor
                silent = st.last_recv_mono is not None and now - st.last_recv_mono > STREAM_RESET_S
                if not ((backward and newer) or silent):
                    st.reordered += 1  # duplicato o vecchio: l'ultima posa resta la piu' recente
                    return
                st.restarts += 1
                st.new_stream()
                log.info("the phone restarted its stream (seq %d)", msg.seq)
            elif gap > 1:
                st.lost += gap - 1
        st.last_seq = msg.seq
        st.last_t_sensor = msg.t_sensor
        st.received += 1
        st.last_recv_mono = now
        st.note_latency(msg.t_sensor, now)
        with self._lock:
            prev = self._latest[0] if self._latest is not None else None
            if prev is not None and 0.0 < msg.t_sensor - prev.t_sensor < 1.0:
                moved = math.dist(msg.pos, prev.pos)
                if moved / (msg.t_sensor - prev.t_sensor) > JUMP_SPEED_M_S:
                    st.jumps += 1  # si conta e basta: e' la sessione che decide se riancorare
            if len(self._recent) == RECENT_MAXLEN:
                # MISURATO prima della cura: 2000 pose senza tick, 976 sparite senza che niente lo dicesse
                if st.unread_dropped == 0 or st.unread_dropped % RECENT_MAXLEN == 0:
                    log.warning("Maya is not applying poses: the oldest are being dropped (the take will miss them)")
                st.unread_dropped += 1
            self._latest = (msg, now)
            self._recent.append(msg)
            self._last_sender = addr
            self._active = addr
