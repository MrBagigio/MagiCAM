"""Scatola nera: tutto cio' che il telefono manda, cosi' com'e' arrivato, per ripassarlo nel codice senza telefono.

    python -m magicam.blackbox <file.magicam.raw>      # il rapporto: rete, rumore, salti, tracking

Una riga JSON per posa, con l'ora d'arrivo sul PC, PRIMA di scartare i ritardatari. Non ci sono indirizzi, codici o
chiavi, ne' immagini della stanza: solo pose, obiettivo e stato del tracking. `replay` la ripassa dal ricevitore e dalla
sessione veri: la stessa ripresa, quante volte si vuole, con un filtro o una regola diversi.
"""

from __future__ import annotations

import json
import logging
import math
import sys
import time
from collections import deque
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import TextIO

from magicam import __version__
from magicam.math3d import Transform
from magicam.protocol import PoseMessage, TrackingReason, TrackingState
from magicam.receiver import Receiver
from magicam.session import Session
from magicam.solver import _Piece

log = logging.getLogger("magicam.blackbox")

RAW_SUFFIX = ".magicam.raw"
RAW_FORMAT = 1
FLUSH_EVERY = 60
MAX_POSES = 60 * 3600  # un'ora a 60 Hz: poi si ferma, una scatola dimenticata accesa non riempie il disco


class BlackBoxError(ValueError):
    """File illeggibile. Il messaggio dice cosa."""


class BlackBox:
    """`pose` si chiama dal thread di rete e accoda soltanto; sul disco scrive `flush`, dal tick del ponte."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.poses = 0
        self._queue: deque[list[object]] = deque()
        self._fh: TextIO | None = path.open("x", encoding="utf-8")
        self._fh.write(json.dumps({"magicam_raw": RAW_FORMAT, "magicam_version": __version__}) + "\n")
        self._fh.flush()

    @property
    def full(self) -> bool:
        return self.poses >= MAX_POSES

    def pose(self, msg: PoseMessage, now: float, phone: int = 0) -> None:
        """`phone` cambia quando subentra un altro telefono, o la stessa app riaperta: il seq riparte."""
        if self._fh is None or self.full:
            return
        self.poses += 1
        row = [now, msg.seq, msg.t_sensor, int(msg.tracking_state), int(msg.tracking_reason), *msg.pos, *msg.quat]
        self._queue.append(["p", *row, msg.focal_px, msg.image_w, msg.image_h, msg.exposure_offset, phone])

    def calibrated(self, msg: PoseMessage, camera: Transform) -> None:
        self._queue.append(["c", msg.seq, *camera.pos, *camera.quat])

    def flush(self, force: bool = False) -> None:
        if self._fh is None or (len(self._queue) < FLUSH_EVERY and not force):
            return
        lines = []
        while self._queue:
            lines.append(json.dumps(self._queue.popleft(), separators=(",", ":")) + "\n")
        self._fh.write("".join(lines))
        self._fh.flush()

    def close(self) -> None:
        if self._fh is not None:
            try:
                self.flush(force=True)
            finally:
                self._fh.close()
                self._fh = None


@dataclass
class Recording:
    # (ora d'arrivo, posa, quale telefono), in ordine d'arrivo
    poses: list[tuple[float, PoseMessage, int]] = field(default_factory=list)
    calibrations: dict[int, Transform] = field(default_factory=dict)  # seq della posa -> camera di Maya


def load(path: Path) -> Recording:
    """Una riga rotta in fondo (Maya morto mentre scriveva) si ignora."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        head = json.loads(lines[0])
    except (OSError, IndexError, ValueError) as e:
        raise BlackBoxError(f"{path.name}: not readable ({e})") from e
    if not isinstance(head, dict) or head.get("magicam_raw") != RAW_FORMAT:
        raise BlackBoxError(f"{path.name}: not a MagiCAM raw recording")
    rec = Recording()
    for line in lines[1:]:
        try:
            kind, *r = json.loads(line)
            if kind == "p":
                state, reason = TrackingState(r[3]), TrackingReason(r[4])
                pos, quat = (r[5], r[6], r[7]), (r[8], r[9], r[10], r[11])
                rec.poses.append((r[0], PoseMessage(r[1], r[2], state, reason, pos, quat, *r[12:16]), r[16]))
            elif kind == "c":
                rec.calibrations[r[0]] = Transform((r[1], r[2], r[3]), (r[4], r[5], r[6], r[7]))
        except (ValueError, IndexError, TypeError):
            break
    return rec


def accepted(rec: Recording) -> tuple[list[tuple[float, PoseMessage]], Receiver]:
    """Le pose che il ricevitore vero tiene, e il ricevitore coi suoi contatori."""
    rx = Receiver()
    kept = []
    for now, msg, phone in rec.poses:
        before = rx.stats.received
        rx._accept_pose(msg, ("phone", phone), now)
        if rx.stats.received > before:
            kept.append((now, msg))
        rx.drain_recent()
    return kept, rx


def replay(rec: Recording, session: Session) -> list[tuple[float, Transform]]:
    """La camera che `session` avrebbe fatto. Calibra dove si calibro' allora, o alla prima posa buona."""
    track = []
    for _now, msg in accepted(rec)[0]:
        camera = rec.calibrations.get(msg.seq)
        if camera is None and not rec.calibrations and session.anchor is None and msg.tracking_ok:
            camera = Transform((0.0, 1.6, 0.0), (0.0, 0.0, 0.0, 1.0))
        cam = session.update(msg)
        if camera is not None:
            session.calibrate(Transform(msg.pos, msg.quat), camera)
            cam = camera
        if cam is not None:
            track.append((msg.t_sensor, cam))
    return track


def _still_noise(kept: list[tuple[float, PoseMessage]]) -> tuple[float, float] | None:
    """Rumore (mm, gradi) nei due secondi in cui il telefono si e' mosso meno. Serve a tarare il filtro."""
    best: tuple[float, int, int] | None = None
    j = 0
    for i in range(0, len(kept), 15):
        while j < len(kept) and kept[j][1].t_sensor < kept[i][1].t_sensor + 2.0:
            j += 1
        if j >= len(kept) or j - i < 30:
            continue
        part = [m for _n, m in kept[i:j]]
        size = math.dist(
            [min(m.pos[k] for m in part) for k in range(3)], [max(m.pos[k] for m in part) for k in range(3)]
        )
        if all(m.tracking_ok for m in part) and (best is None or size < best[0]):
            best = (size, i, j)
    if best is None:
        return None
    part = [m for _n, m in kept[best[1] : best[2]]]
    piece = _Piece([m.t_sensor for m in part], [Transform(m.pos, m.quat) for m in part], True, False)
    piece.estimate_noise()
    return piece.noise_m * 1000.0, math.degrees(piece.noise_rad)


def report(rec: Recording) -> dict[str, object]:
    kept, rx = accepted(rec)
    if len(kept) < 2:
        raise BlackBoxError("fewer than two usable poses")
    runs: list[list[tuple[float, float]]] = []  # (arrivo, sensore): un tratto per telefono, gli orologi sono diversi
    for now, m in kept:
        if not runs or m.t_sensor < runs[-1][-1][1]:
            runs.append([])
        runs[-1].append((now, m.t_sensor))
    late = sorted((n - t - min(a - b for a, b in run)) * 1000.0 for run in runs for n, t in run)
    dur = sum(run[-1][1] - run[0][1] for run in runs)
    session = Session()
    replay(rec, session)
    noise = _still_noise(kept)
    return {
        "seconds": round(dur, 1),
        "rate_hz": round((len(kept) - len(runs)) / dur, 1) if dur > 0 else 0.0,
        "received": rx.stats.received,
        "lost": rx.stats.lost,
        "reordered": rx.stats.reordered,
        "longest_gap_ms": round(max(b[1] - a[1] for run in runs for a, b in pairwise(run)) * 1000.0),
        "late_ms_median": round(late[len(late) // 2], 1),
        "late_ms_p95": round(late[int(len(late) * 0.95)], 1),
        "tracking_bad_poses": sum(not m.tracking_ok for _n, m in kept),
        "jumps_absorbed": session.state().jumps,
        "still_noise_mm": None if noise is None else round(noise[0], 3),
        "still_noise_deg": None if noise is None else round(noise[1], 4),
    }


def new_path(folder: Path) -> Path:
    base = folder / f"raw_{time.strftime('%Y%m%d_%H%M%S')}{RAW_SUFFIX}"
    path, k = base, 1
    while path.exists():
        path = base.with_name(f"{base.name[: -len(RAW_SUFFIX)]}_{k}{RAW_SUFFIX}")
        k += 1
    return path


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m magicam.blackbox <file.magicam.raw>")
        return 2
    try:
        for k, v in report(load(Path(args[0]))).items():
            print(f"{k:20} {'not measured' if v is None else v}")
    except BlackBoxError as e:
        print(f"error: {e}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
