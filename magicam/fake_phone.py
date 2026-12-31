"""Un iPhone finto che parla il protocollo INTERO: codice e PING, pose con l'obiettivo, comandi, stats, mirino.

`magicam.simulator` manda solo pose di cui si conosce la risposta. Questo si comporta come l'app: si abbina,
rinnova il PING e la richiesta del mirino ogni secondo, legge le stats, rimette insieme l'immagine, e a comando
perde pacchetti, resta senza rete o riparte da capo. Serve a provare il lato PC senza telefono.

    python -m magicam.fake_phone --host 127.0.0.1 --port 9000 --code 123456 --duration 20

COSA NON E'. L'app non legge giroscopio e accelerometro: prende da ARKit la posa gia' calcolata. Quindi qui si
simula l'USCITA di ARKit, non i sensori. Tracking vero, Wi-Fi vero, calore e batteria restano NON MISURATI: un
esito verde qui dice che il lato PC regge il protocollo, non che un iPhone funziona.
"""

from __future__ import annotations

import argparse
import heapq
import math
import random
import socket
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from magicam import protocol, signing, viewfinder
from magicam.math3d import Transform, quat_from_axis_angle, quat_mul
from magicam.protocol import (
    Command,
    CommandMessage,
    FrameChunk,
    PoseMessage,
    ProtocolError,
    StatsFlag,
    StatsMessage,
    TrackingReason,
    TrackingState,
)
from magicam.simulator import TRAJECTORIES, Trajectory

# Le stesse soglie dell'app (FrameAssembler.swift): se cambiano la', cambiano qui.
RESET_AFTER_S = 1.0
LIVE_FOR_S = 1.0
SHOWN_FOR_S = 5.0


@dataclass(frozen=True)
class PhoneProfile:
    name: str
    image_w: int
    image_h: int
    focal_px: float
    rate_hz: float
    sources: dict[str, str] = field(default_factory=dict)  # da dove viene ogni numero


# Nessuno di questi numeri e' stato letto da un iPhone 13 Pro per questo progetto: in docs/MISURE.md non c'e'
# ne' la misura dell'immagine ne' la focale che l'app ha mandato. Dove non c'e' fonte c'e' scritto «hypothesis».
IPHONE_13_PRO = PhoneProfile(
    name="iPhone 13 Pro",
    image_w=1920,
    image_h=1440,
    focal_px=1443.0,
    rate_hz=60.0,
    sources={
        "image_w": "read from the user's iPhone on 2026-10-16: intrinsics 1920x1440 (VideoFormatPicker.swift, line 2); "
        "the phone model was not written down, so that it was a 13 Pro is a hypothesis",
        "image_h": "as image_w",
        "focal_px": "hypothesis: 26 mm full-frame equivalent on a 4:3 image 1920 px wide = 26 / 34.6 * 1920; "
        "the 26 mm figure is quoted from memory of Apple's specifications, not re-read",
        "rate_hz": "the app asks ARKit for a 60 fps format (VideoFormatPicker.swift); 30 Hz was measured on 2026-10-16 "
        "with an earlier build (docs/MISURE.md)",
    },
)


def hand(seed: int = 0, sway_m: float = 0.01, tremor_m: float = 0.0004) -> Trajectory:
    """Un telefono tenuto fermo a mano: ondeggia piano e trema. Stesso seme, stesso movimento.

    Ampiezze e frequenze sono IPOTESI ragionevoli (ondeggiamento sotto 1 Hz di circa un centimetro e un grado,
    tremore fra 8 e 12 Hz sotto il millimetro), non misure di una mano."""
    rng = random.Random(seed)

    def waves(amp_slow: float, amp_fast: float) -> list[tuple[float, float, float]]:
        slow = [(amp_slow / 2, rng.uniform(0.2, 0.9), rng.uniform(0, math.tau)) for _ in range(2)]
        fast = [(amp_fast, rng.uniform(8.0, 12.0), rng.uniform(0, math.tau))]
        return slow + fast

    pos = [waves(sway_m, tremor_m) for _ in range(3)]
    rot = [waves(math.radians(1.0), math.radians(0.05)) for _ in range(3)]

    def value(parts: list[tuple[float, float, float]], t: float) -> float:
        return sum(a * math.sin(math.tau * f * t + p) for a, f, p in parts)

    def f(t: float) -> Transform:
        q = (0.0, 0.0, 0.0, 1.0)
        for axis, parts in zip(((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)), rot, strict=True):
            q = quat_mul(q, quat_from_axis_angle(axis, value(parts, t)))
        return Transform(pos=(value(pos[0], t), value(pos[1], t), value(pos[2], t)), quat=q)

    return f


def _ease(t: float, start: float, end: float) -> float:
    """Da 0 a 1 fra `start` e `end`, con velocita' e accelerazione nulle ai due capi."""
    u = min(1.0, max(0.0, (t - start) / (end - start)))
    return u * u * u * (u * (6.0 * u - 15.0) + 10.0)


WALK_PHASES: dict[str, tuple[float, float]] = {
    "still": (0.0, 6.0),
    "start": (6.0, 7.2),
    "walk": (7.2, 9.0),
    "walk and pan": (9.0, 11.5),
    "stop": (11.5, 13.0),
    "tilt and roll": (13.0, 15.0),
    "whip pan": (15.0, 15.8),
    "crouch": (16.0, 17.6),
    "end": (17.6, 20.0),
}


def operator_walk(seed: int = 0, speed_m_s: float = 1.1, tremor: bool = True, steps: bool = True) -> Trajectory:
    """Un operatore che cammina con la camera in mano, 20 s: tutto insieme, non un asse alla volta (`WALK_PHASES`).

    Parte, cammina coi passi (su e giu' a ogni passo, dondolio a ogni coppia di passi), gira di 90 gradi mentre
    cammina, frena, inclina e ruota la camera, fa una panoramica a schiaffo di 90 gradi in 0,8 s, si accovaccia.
    Le ampiezze (passo 1,9 Hz, 2 cm in verticale, 1,5 cm di lato, circa 1 grado) sono IPOTESI, non misure di una
    persona; la posa e' sempre quella giusta, cioe' un ARKit perfetto."""
    held = hand(seed) if tremor else (lambda _t: Transform())
    walk_from, up, down, walk_to = 6.0, 7.2, 11.5, 13.0

    def travelled(t: float) -> float:
        # integrale della velocita': rampa morbida, costante, rampa morbida
        def ramp(u: float) -> float:
            return u**6 - 3.0 * u**5 + 2.5 * u**4  # primitiva di 6u^5 - 15u^4 + 10u^3

        a = min(1.0, max(0.0, (t - walk_from) / (up - walk_from)))
        b = min(1.0, max(0.0, (t - down) / (walk_to - down)))
        cruise = min(max(t - up, 0.0), down - up)
        return speed_m_s * ((up - walk_from) * ramp(a) + cruise + (walk_to - down) * (b - ramp(b)))

    def f(t: float) -> Transform:
        gait = (_ease(t, walk_from, up) - _ease(t, down, walk_to)) if steps else 0.0
        step = math.tau * 1.9 * t
        stride = step / 2.0
        h = held(t)
        x = 0.015 * gait * math.sin(stride)
        y = 1.5 + 0.02 * gait * math.sin(step) - 0.45 * _ease(t, 16.0, 17.6)
        z = -travelled(t)
        yaw = 90.0 * _ease(t, 9.0, 11.5) - 90.0 * _ease(t, 15.0, 15.8) + 1.0 * gait * math.sin(stride + 0.4)
        pitch = -20.0 * (_ease(t, 13.0, 13.9) - _ease(t, 14.1, 15.0)) + 0.8 * gait * math.sin(step + 0.7)
        roll = 12.0 * (_ease(t, 13.0, 13.9) - _ease(t, 14.1, 15.0)) + 0.8 * gait * math.sin(stride)
        q = quat_from_axis_angle((0.0, 1.0, 0.0), math.radians(yaw))
        q = quat_mul(q, quat_from_axis_angle((1.0, 0.0, 0.0), math.radians(pitch)))
        q = quat_mul(q, quat_from_axis_angle((0.0, 0.0, 1.0), math.radians(roll)))
        return Transform((x + h.pos[0], y + h.pos[1], z + h.pos[2]), quat_mul(q, h.quat))

    return f


class FrameAssembler:
    """Le stesse regole di FrameAssembler.swift: solo immagini intere, niente pezzi di immagini vecchie."""

    def __init__(self) -> None:
        self.completed = self.abandoned = self.late = 0
        self._newest: int | None = None
        self._parts: list[bytes | None] = []
        self._in_progress = False
        self._last_at = float("-inf")

    def add(self, c: FrameChunk, now: float) -> tuple[bytes, int, int] | None:
        if now - self._last_at > RESET_AFTER_S:
            self.abandoned += self._in_progress
            self._newest, self._in_progress = None, False
        self._last_at = now
        if self._newest is not None:
            delta = (c.frame_id - self._newest + 2**31) % 2**32 - 2**31
            if delta < 0 or (delta == 0 and not self._in_progress):
                self.late += 1
                return None
        if self._newest is None or c.frame_id != self._newest:
            self.abandoned += self._in_progress
            self._newest, self._in_progress, self._parts = c.frame_id, True, [None] * c.count
        if len(self._parts) != c.count:
            return None
        self._parts[c.index] = c.payload
        if any(p is None for p in self._parts):
            return None
        jpeg = b"".join(p for p in self._parts if p is not None)
        self._in_progress, self._parts = False, []
        self.completed += 1
        return jpeg, c.width, c.height


@dataclass(frozen=True)
class WifiProfile:
    """Una rete: ritardo variabile e perdite a raffica (due stati, buono e cattivo).

    IPOTESI DICHIARATE: i numeri dei profili qui sotto non vengono da una misura su una rete vera. Servono a
    mettere il ricevitore davanti a ritardi e raffiche, non a dire come va il Wi-Fi di qualcuno."""

    name: str
    delay_ms: float  # ritardo medio
    jitter_ms: float  # quanto varia (deviazione standard, troncata a zero)
    burst_start: float  # probabilita' per pacchetto di entrare nella raffica
    burst_end: float  # probabilita' per pacchetto di uscirne
    burst_loss: float  # quota persa dentro la raffica


WIFI = {
    "home": WifiProfile("home", 3.0, 2.0, 0.002, 0.5, 0.5),
    "crowded": WifiProfile("crowded", 8.0, 12.0, 0.02, 0.25, 0.8),
    "far": WifiProfile("far", 20.0, 25.0, 0.05, 0.2, 0.9),
}


def expected_counts(delivered: Sequence[int]) -> dict[str, int]:
    """Che cosa deve contare un ricevitore che vede arrivare questi seq in quest'ordine (un solo flusso).

    Scritto a parte dal ricevitore, apposta: in avanti si accetta e i buchi sono persi, indietro e' un ritardatario.
    Un ritardatario era gia' stato contato perso: le due cose si sommano, come fa il ricevitore."""
    received = reordered = lost = 0
    last: int | None = None
    for seq in delivered:
        if last is None or seq > last:
            lost += 0 if last is None else seq - last - 1
            received += 1
            last = seq
        else:
            reordered += 1
    return {"received": received, "reordered": reordered, "lost": lost}


class FakePhone:
    def __init__(
        self,
        dest: tuple[str, int],
        profile: PhoneProfile = IPHONE_13_PRO,
        token: int = 0,
        trajectory: Trajectory | None = None,
        wants_viewfinder: bool = True,
        loss: float = 0.0,
        seed: int = 0,
        reorder: float = 0.0,
        wifi: WifiProfile | None = None,
        clock: Callable[[], float] = time.perf_counter,
        secret: bytes | None = None,
    ) -> None:
        self.secret = secret  # con un segreto il telefono parla v3 firmato, come l'app dopo il QR
        self.run_id = 0  # numero di questa corsa dell'app: nuovo a ogni avvio
        self.nonce = b""  # numero di sessione del PC; vuoto finche' non arriva
        self.waiting = 0  # pose non mandate perche' il numero di sessione non c'era ancora
        self.drop_next_session = False  # per le prove: la prossima risposta del PC si perde
        self._key_out = self._key_in = b""
        self.dest, self.profile, self.token = dest, profile, token
        self.trajectory = trajectory or hand(seed)
        self.wants_viewfinder = wants_viewfinder
        self.loss = loss
        self.reorder = reorder  # frazione di pose mandate DOPO la successiva
        self.swapped = 0  # pose arrivate davvero dopo la successiva
        self._held: bytes | None = None
        self.wifi = wifi
        self.delivered: list[int] = []  # con `wifi`: i seq nell'ordine in cui sono partiti davvero
        self._air: list[tuple[float, int, bytes]] = []  # (quando arriva, seq, pacchetto)
        self._in_burst = False
        self.clock = clock
        self.t0 = 1000.0  # l'orologio del telefono (uptime): continua anche se l'app riparte
        self.tracking_ok = True
        self.network_up = True
        self.stats: StatsMessage | None = None
        self.stats_at = float("-inf")
        self.frame: tuple[bytes, int, int] | None = None
        self.frame_at = float("-inf")
        self.dropped = 0  # pose non partite: perdita a comando o rete giu'
        self.unreadable = 0  # datagrammi arrivati che non sono ne' stats ne' immagine
        self.log: list[bool] = []  # per ogni posa di questa corsa dell'app: partita o no
        self._rng = random.Random(seed)
        self._sock: socket.socket | None = None
        self._seq = self._cmd_seq = self._since_ping = 0
        self._assembler = FrameAssembler()

    # --- collegamento -------------------------------------------------------------------------------------------

    @property
    def address(self) -> tuple[str, int]:
        assert self._sock is not None
        host, port = self._sock.getsockname()[:2]
        return str(host), int(port)

    def connect(self) -> None:
        """Come l'app quando il collegamento e' pronto: socket nuovo, e il PING col codice prima di ogni posa."""
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.bind(("127.0.0.1" if self.dest[0].startswith("127.") else "", 0))
        self._sock.setblocking(False)
        self._seq = self._since_ping = 0
        self.log = []
        self._assembler = FrameAssembler()
        if self.secret is not None:
            self.run_id = int.from_bytes(signing.new_secret()[:4], "little")
            self.nonce = b""
        self.send(Command.PING)
        deadline = time.perf_counter() + 1.0
        while self.secret is not None and not self.session_ready and time.perf_counter() < deadline:
            self.poll()  # la risposta col numero di sessione; se non arriva, la chiede il PING dopo
            time.sleep(0.002)

    @property
    def session_ready(self) -> bool:
        return self.secret is None or bool(self.nonce)

    def offer_session(self, data: bytes) -> bool:
        """Un messaggio di sessione dal PC. Si prende solo se firmato, per QUESTA corsa, e piu' nuovo di quello
        che si ha: uno vecchio rimandato non riporta il telefono indietro."""
        if self.secret is None:
            return False
        got = signing.unpack_session(self.secret, data)
        if got is None or got[1] != self.run_id:
            return False
        nonce = got[0]
        if self.nonce and signing.nonce_time(nonce) <= signing.nonce_time(self.nonce):
            return False
        self.nonce = nonce
        self._key_out = signing.session_key(self.secret, signing.PHONE_TO_PC, nonce, self.run_id)
        self._key_in = signing.session_key(self.secret, signing.PC_TO_PHONE, nonce, self.run_id)
        return True

    def _open(self, data: bytes) -> bytes | None:
        """Cio' che l'app accetta dal PC: senza segreto tutto, col segreto solo il firmato di questa sessione."""
        if self.secret is None:
            return data
        if not self.nonce:
            return None
        return signing.open_sealed(self._key_in, data)

    def accepts(self, data: bytes) -> bool:
        return self._open(data) is not None

    def close(self) -> None:
        if self._sock is not None:
            self._sock.close()
            self._sock = None

    def restart_app(self) -> None:
        """L'app chiusa e riaperta: porta nuova, seq da 0. L'orologio del telefono non torna indietro."""
        self.close()
        self.connect()

    def _send(self, data: bytes) -> bool:
        if self._sock is None or not self.network_up:
            return False
        try:
            self._sock.sendto(data, self.dest)
        except OSError:
            return False
        return True

    # --- cio' che l'app manda -----------------------------------------------------------------------------------

    def send(self, cmd: Command, value: float = 0.0) -> bool:
        self._cmd_seq += 1
        if self.secret is None:
            msg = CommandMessage(self._cmd_seq, self.t0, cmd, self.token, value)
            return self._send(protocol.pack_command(msg))
        if cmd is Command.PING:  # il saluto: chiave fissa, e il numero di corsa al posto del codice
            hello = CommandMessage(self._cmd_seq, self.t0, cmd, self.run_id, value)
            key = signing.static_key(self.secret, signing.PHONE_TO_PC)
            return self._send(signing.seal(key, protocol.pack_command(hello)))
        if not self.nonce:
            return False
        msg = CommandMessage(self._cmd_seq, self.t0, cmd, 0, value)
        return self._send(signing.seal(self._key_out, protocol.pack_command(msg)))

    def step(self, t: float) -> bool:
        """Una posa al tempo `t` (secondi dall'avvio di questa corsa). Ogni secondo: PING e richiesta del mirino."""
        if not self.session_ready:  # senza numero di sessione non c'e' chiave: si aspetta, e si risaluta
            self.waiting += 1
            self._since_ping += 1
            if self._since_ping >= round(self.profile.rate_hz):
                self._since_ping = 0
                self.send(Command.PING)
            return False
        cam = self.trajectory(t)
        state = TrackingState.NORMAL if self.tracking_ok else TrackingState.LIMITED
        reason = TrackingReason.NONE if self.tracking_ok else TrackingReason.EXCESSIVE_MOTION
        p = self.profile
        msg = PoseMessage(self._seq, self.t0 + t, state, reason, cam.pos, cam.quat, p.focal_px, p.image_w, p.image_h)
        self._seq += 1
        lost = self.loss > 0.0 and self._rng.random() < self.loss
        data = protocol.pack_pose(msg)
        if self.secret is not None:
            data = signing.seal(self._key_out, data)
        if self.wifi is not None:
            sent = self._through_wifi(t, msg.seq, data)
        elif lost:
            sent = False
            self.flush()  # niente dopo cui mandarla: parte adesso, in ordine
        elif self.reorder > 0.0 and self._held is None and self._rng.random() < self.reorder:
            self._held, sent = data, True  # parte dopo la prossima
        else:
            sent = self._send(data)
            if self._held is not None and sent:
                self.swapped += self._send(self._held)
                self._held = None
        self.dropped += not sent
        self.log.append(sent)
        self._since_ping += 1
        if self._since_ping >= round(p.rate_hz):
            self._since_ping = 0
            self.send(Command.PING)
            self.send(Command.VIEWFINDER, 1.0 if self.wants_viewfinder else 0.0)
        return sent

    def _through_wifi(self, t: float, seq: int, data: bytes) -> bool:
        w = self.wifi
        assert w is not None
        self._in_burst = self._rng.random() < (1.0 - w.burst_end if self._in_burst else w.burst_start)
        kept = not (self._in_burst and self._rng.random() < w.burst_loss) and self.network_up
        if kept:
            delay = max(0.0, self._rng.gauss(w.delay_ms, w.jitter_ms)) / 1000.0
            heapq.heappush(self._air, (t + delay, seq, data))
        self._land(t)
        return kept

    def _land(self, until: float) -> None:
        while self._air and self._air[0][0] <= until:
            _when, seq, data = heapq.heappop(self._air)
            if self._send(data):
                self.delivered.append(seq)

    def flush(self) -> None:
        """Manda la posa trattenuta per il riordino, se c'e': arriva in ordine, non conta come scambiata."""
        if self._held is not None:
            self._send(self._held)
            self._held = None
        self._land(float("inf"))

    def run(self, duration_s: float, t_from: float = 0.0, realtime: bool = False) -> None:
        dt = 1.0 / self.profile.rate_hz
        start = self.clock()
        for i in range(round(duration_s * self.profile.rate_hz)):
            self.step(t_from + i * dt)
            self.poll()
            if realtime:
                delay = start + (i + 1) * dt - self.clock()
                if delay > 0:
                    time.sleep(delay)
        self.flush()

    # --- cio' che l'app riceve ----------------------------------------------------------------------------------

    def poll(self) -> None:
        """Legge tutto cio' che e' arrivato: le stats, e i pezzi d'immagine da rimettere insieme."""
        while self._sock is not None:
            try:
                data, _addr = self._sock.recvfrom(2048)
            except (BlockingIOError, ConnectionResetError):
                return
            except OSError:
                return
            if not self.network_up:
                continue
            now = self.clock()
            # dal TIPO, non dalla lunghezza: un pezzo del mirino firmato puo' essere lungo uguale
            if self.secret is not None and data[6:8] == bytes((signing.SESSION_TYPE, 0)):
                if self.drop_next_session:
                    self.drop_next_session = False
                else:
                    self.offer_session(data)
                continue
            opened = self._open(data)
            if opened is None:
                self.unreadable += 1
                continue
            data = opened
            try:
                msg = protocol.unpack(data)
            except ProtocolError:
                self.unreadable += 1
                continue
            if isinstance(msg, StatsMessage):
                self.stats, self.stats_at = msg, now
            elif isinstance(msg, FrameChunk):
                whole = self._assembler.add(msg, now)
                if whole is not None:
                    self.frame, self.frame_at = whole, now

    def flag(self, f: StatsFlag) -> bool:
        return self.stats is not None and bool(self.stats.flags & f)

    def viewfinder_state(self, now: float | None = None) -> str:
        """Cio' che lo schermo mostrerebbe: "live", "frozen" (ferma da piu' di un secondo) o "none"."""
        if self.frame is None:
            return "none"
        age = (self.clock() if now is None else now) - self.frame_at
        if age < 0 or age > SHOWN_FOR_S:
            return "none"
        return "live" if age <= LIVE_FOR_S else "frozen"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="A fake iPhone for the PC side of MagiCAM: the whole protocol, no ARKit.")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=9000)
    p.add_argument("--code", type=int, default=0, help="the 6-digit pairing code shown in the Maya panel")
    p.add_argument("--duration", type=float, default=10.0)
    p.add_argument("--traj", choices=["hand", *sorted(TRAJECTORIES)], default="hand")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--loss", type=float, default=0.0)
    p.add_argument("--no-viewfinder", action="store_true")
    p.add_argument("--calibrate", action="store_true", help="send Calibrate after one second")
    a = p.parse_args(argv)
    traj = hand(a.seed) if a.traj == "hand" else TRAJECTORIES[a.traj]()
    phone = FakePhone((a.host, a.port), IPHONE_13_PRO, a.code, traj, not a.no_viewfinder, a.loss, a.seed)
    phone.connect()
    print(f"{phone.profile.name} (simulated) -> {a.host}:{a.port}; image size and focal length are hypotheses")
    phone.run(min(1.0, a.duration), realtime=True)
    if a.calibrate:
        phone.send(Command.CALIBRATE)
    phone.run(max(0.0, a.duration - 1.0), t_from=1.0, realtime=True)
    time.sleep(0.6)
    phone.poll()
    st = phone.stats
    print(f"poses sent: {len(phone.log) - phone.dropped}, dropped: {phone.dropped}")
    print(
        "stats from the PC: none" if st is None else f"PC received {st.received}, lost {st.lost}, flags {st.flags:#04x}"
    )
    print(f"viewfinder: {phone.viewfinder_state()}, images: {phone._assembler.completed}")
    phone.close()
    return 0 if st is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["IPHONE_13_PRO", "FakePhone", "FrameAssembler", "PhoneProfile", "hand", "viewfinder"]
