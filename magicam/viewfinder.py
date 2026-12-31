"""Mirino: l'immagine della camera di Maya mandata al telefono, a pezzi (messaggio tipo 4). Python puro.

Chi cattura l'immagine sta fuori di qui (`maya_bridge.capture_camera_view`): questo modulo decide QUANDO catturare,
a chi mandare, e taglia l'immagine in datagrammi. Regole:
- spento finche' non lo si accende dal pannello;
- niente cattura se nessun telefono l'ha chiesta: a Maya non costa niente;
- il main thread legge solo i pixel: riduzione, JPEG e invio stanno in un thread, uno alla volta. Se il thread e'
  ancora occupato l'immagine si salta: meglio una in meno che una coda di immagini vecchie;
- al massimo `MAX_FPS` immagini al secondo e al massimo `MAX_SHARE` del main thread: una cattura lenta si dirada;
- un'immagine troppo grande non parte, e la prossima e' piu' piccola;
- una cattura che fallisce `MAX_FAILURES` volte di fila spegne il mirino e dice perche': non un errore per immagine.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Sequence
from typing import Protocol

from magicam import protocol
from magicam.protocol import FrameChunk

log = logging.getLogger("magicam.viewfinder")

DEFAULT_WIDTH = 960  # pixel: il telefono in orizzontale lo mostra a tutto schermo
MIN_WIDTH = 160
MAX_FPS = 25.0
BURST = 8  # pezzi mandati di fila prima di un respiro: una raffica intera riempie la coda del Wi-Fi
MAX_SHARE = 0.25  # quota del main thread di Maya che la cattura puo' prendersi
MAX_FAILURES = 3
MAX_IMAGE_BYTES = protocol.FRAME_MAX_CHUNKS * protocol.FRAME_CHUNK_SIZE

Shot = tuple[bytes, int, int]  # (jpeg, larghezza, altezza)
# larghezza massima -> l'immagine, oppure una funzione che la finisce FUORI dal main thread di Maya, oppure None
Capture = Callable[[int], "Shot | Callable[[], Shot] | None"]


class FrameSink(Protocol):
    def viewfinder_target(self, now: float | None = None) -> tuple[str, int] | None: ...

    def send_frame(self, datagrams: Sequence[bytes], dest: tuple[str, int]) -> bool: ...


def datagrams(frame_id: int, jpeg: bytes, width: int, height: int, t: float, seq0: int = 0) -> list[bytes]:
    """L'immagine tagliata in pezzi da `FRAME_CHUNK_SIZE` byte, l'ultimo piu' corto: uno per datagramma."""
    if not jpeg:
        raise ValueError("empty image")
    if len(jpeg) > MAX_IMAGE_BYTES:
        raise ValueError(f"image too large: {len(jpeg)} bytes, {MAX_IMAGE_BYTES} at most")
    size = protocol.FRAME_CHUNK_SIZE
    count = (len(jpeg) + size - 1) // size
    return [
        protocol.pack_frame_chunk(
            FrameChunk(
                (seq0 + i) & 0xFFFFFFFF,
                t,
                frame_id & 0xFFFFFFFF,
                i,
                count,
                len(jpeg),
                width,
                height,
                jpeg[i * size : (i + 1) * size],
            )
        )
        for i in range(count)
    ]


class Pacer:
    """Quando tocca alla prossima immagine: non piu' di `max_fps`, e la cattura non oltre `max_share` del tempo."""

    def __init__(self, max_fps: float = MAX_FPS, max_share: float = MAX_SHARE) -> None:
        self.max_fps = max_fps
        self.max_share = max_share
        self._next_at = float("-inf")

    def due(self, now: float) -> bool:
        return now >= self._next_at

    def note(self, cost_s: float, now: float) -> None:
        # il passo si conta dall'appuntamento, non dal tick che lo coglie: a 60 Hz 40 ms diventavano 50, 20 immagini
        period = 1.0 / self.max_fps
        start = self._next_at if now - self._next_at < period else now
        self._next_at = max(start + period, now + cost_s / self.max_share)


class Viewfinder:
    def __init__(self, capture: Capture, clock: Callable[[], float] | None = None) -> None:
        self.capture = capture
        self.clock = clock or time.perf_counter
        self.pacer = Pacer()
        self.enabled = False
        self.width = DEFAULT_WIDTH
        self.fault = ""  # perche' si e' spento da solo
        self.frames_sent = 0
        self.no_view = 0  # nessun pannello visibile guarda dalla camera
        self.too_large = 0
        self.last_cost_ms = 0.0
        self._failures = 0
        self._frame_id = 0
        self._seq = 0
        self._worker: threading.Thread | None = None

    def tick(self, sink: FrameSink, now: float) -> None:
        """Da chiamare a ogni tick del ponte. Non solleva: un mirino rotto non deve fermare la camera."""
        if not self.enabled or not self.pacer.due(now):
            return
        if self._worker is not None and self._worker.is_alive():
            return
        dest = sink.viewfinder_target(now)
        if dest is None:
            return
        t0 = self.clock()
        try:
            shot = self.capture(self.width)
        except Exception as e:  # noqa: BLE001  un mirino rotto non ferma la camera
            self._failed(e)
            self.pacer.note(self.clock() - t0, now)
            return
        cost = self.clock() - t0
        self.last_cost_ms = cost * 1000.0
        self.pacer.note(cost, now)
        if shot is None:
            self._failures = 0
            self.no_view += 1
        elif callable(shot):
            self._worker = threading.Thread(
                target=self._finish, args=(shot, sink, dest, now), name="magicam-viewfinder", daemon=True
            )
            self._worker.start()
        else:
            self._send(shot, sink, dest, now)

    def _failed(self, e: Exception) -> None:
        self._failures += 1
        log.warning("viewfinder capture failed: %s", e)
        if self._failures >= MAX_FAILURES:
            self.enabled = False
            self.fault = f"viewfinder turned off, the capture failed {self._failures} times: {e}"

    def _finish(self, encode: Callable[[], Shot], sink: FrameSink, dest: tuple[str, int], now: float) -> None:
        """Nel thread: finisce l'immagine e la manda. Un errore qui conta come una cattura fallita."""
        try:
            self._send(encode(), sink, dest, now, breathe=True)
        except Exception as e:  # noqa: BLE001  un mirino rotto non ferma la camera
            self._failed(e)

    def _send(self, shot: Shot, sink: FrameSink, dest: tuple[str, int], now: float, breathe: bool = False) -> None:
        self._failures = 0
        jpeg, width, height = shot
        if len(jpeg) > MAX_IMAGE_BYTES:
            self.too_large += 1
            self.width = max(MIN_WIDTH, self.width // 2)
            return
        self._frame_id += 1
        grams = datagrams(self._frame_id, jpeg, width, height, now, self._seq)
        self._seq += len(grams)
        step = BURST if breathe else len(grams)
        for i in range(0, len(grams), step):
            if i:
                time.sleep(0.001)
            if not sink.send_frame(grams[i : i + step], dest):
                return
        self.frames_sent += 1
