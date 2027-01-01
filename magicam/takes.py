"""Take: campioni con il timestamp del SENSORE, ricampionati agli fps della scena, poi chiavi. Python puro.

Il v1 scriveva una chiave per pacchetto e avanzava la timeline di un fotogramma: 60 pacchetti/s su una scena a
24 fps = take 2,5x veloce, buchi dove l'operatore stava fermo. Qui il tempo e' quello del sensore; la cottura
(maya_bridge.bake_take) riceve una chiave per fotogramma, nessun buco, durata = durata reale.

Una take grezza si salva in JSON con scrittura atomica (tmp + replace) accanto alla scena: se Maya cade, la take c'e'.
Niente si cancella: `TakeLibrary.discard` sposta in `_cestino/`.

Agganciata alla timeline (R1, 2026-10-16): durante una take il tick del bridge scrive nel campione il fotogramma di
Maya che il regista stava guardando (`Sample.frame`). Se la timeline scorreva, le chiavi vanno su QUEI fotogrammi
(`keys_for_take` -> `resample_timeline`); se era ferma, da `rec_frame` (il fotogramma al Rec), non da quello allo Stop.
MISURATO prima della cura: Rec a 1, testina a 100 durante la take, Stop -> chiavi 100-167.
"""

from __future__ import annotations

import contextlib
import functools
import json
import logging
import math
import os
import re
import shutil
import sys
import time
from bisect import bisect_right
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from itertools import pairwise
from pathlib import Path
from typing import TextIO

from magicam import PROTOCOL_VERSION, __version__, timecode
from magicam.math3d import Transform, quat_slerp, quat_to_euler_xyz_deg, vec_lerp
from magicam.protocol import PoseMessage
from magicam.solver import TakeSolver

log = logging.getLogger("magicam.takes")

# 2: campo `frame` (fotogramma di Maya) in coda al campione. 3: la camera prima del filtro, per il solver.
TAKE_FORMAT = 3
TAKE_SUFFIX = ".magicam.json"
CESTINO = "_cestino"


class TakeError(ValueError):
    """File di take illeggibile o incoerente. Il messaggio dice cosa."""


@dataclass(frozen=True, slots=True)
class Sample:
    t: float  # t_sensor (s, orologio del telefono)
    camera: Transform  # posa della camera applicata (metri, mondo Maya): cio' che l'operatore ha visto
    phone: Transform  # posa grezza del telefono (mondo ARKit), per ricuocere con altra scala/filtro
    focal_px: float = 0.0
    image_w: int = 0
    image_h: int = 0
    tracking_ok: bool = True
    frame: float | None = None  # fotogramma di Maya al tick che ha applicato questa posa (solo l'ultima del tick)
    raw: Transform | None = None  # la camera PRIMA del filtro; None = camera ferma, filtro spento o take vecchia
    segment: int = 0  # cambia a ogni ripartenza della sessione
    cut: bool = False  # questo campione comincia con un taglio voluto (Recenter)


@dataclass(frozen=True, slots=True)
class Keyframe:
    frame: int
    t: float  # secondi dall'inizio della take
    camera: Transform
    focal_px: float


@dataclass
class Take:
    name: str
    samples: tuple[Sample, ...]
    metadata: dict[str, object] = field(default_factory=dict)

    @property
    def duration(self) -> float:
        return 0.0 if len(self.samples) < 2 else self.samples[-1].t - self.samples[0].t

    @property
    def t0(self) -> float:
        return self.samples[0].t if self.samples else 0.0


# --- registrazione -----------------------------------------------------------------------------------------------


JOURNAL_SUFFIX = ".magicam.rec"  # la take mentre si gira: una riga per campione
JOURNAL_EMPTY_AFTER_S = 5.0  # un diario senza campioni si butta solo se e' piu' vecchio di cosi'
JOURNAL_FLUSH_EVERY = 30  # campioni fra due scritture: mezzo secondo a 60 Hz


def recover_journal(path: Path) -> Take | None:
    """La take rimasta in un diario (Maya morto a meta' ripresa). Una riga rotta in fondo si ignora.

    None = diario valido ma senza campioni (niente da perdere). `TakeError` = non si legge o non e' un diario:
    chi chiama NON deve cancellarlo."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        head = json.loads(lines[0])
    except (OSError, IndexError, ValueError) as e:
        raise TakeError(f"{path.name}: journal not readable ({e})") from e
    if not isinstance(head, dict) or head.get("magicam_journal") != 1:
        raise TakeError(f"{path.name}: not a MagiCAM journal")
    samples: list[Sample] = []
    for line in lines[1:]:
        try:
            smp = _row_to_sample(json.loads(line))
        except (json.JSONDecodeError, TakeError, TypeError, ValueError):
            break  # scritta a meta': quello che c'era prima e' buono
        if samples and smp.t <= samples[-1].t:
            break
        samples.append(smp)
    if not samples:
        return None
    meta = {"recovered": True, "samples": len(samples), "rec_frame": head.get("rec_frame")}
    # scena e numero del ciak compresi: senza, il numero di una take recuperata si poteva riusare
    for key in ("scene_fps", "created", "magicam_version", "scene", "take_number"):
        if key in head:
            meta[key] = head[key]
    return Take(str(head.get("name") or path.name[: -len(JOURNAL_SUFFIX)]), tuple(samples), meta)


_LOCK_AT = 1 << 30  # il byte che si blocca: ben oltre la fine di qualunque diario, cosi' leggerlo resta possibile


def _lock_journal(path: Path) -> int | None:
    """Il lucchetto di chi sta scrivendo (o recuperando) un diario: muore col processo che lo tiene.

    Torna il descrittore da chiudere per lasciarlo, o None se lo tiene un altro (un altro Maya sta girando quella
    take). `OSError` se il file non si apre."""
    fd = os.open(path, os.O_RDWR | getattr(os, "O_BINARY", 0))
    try:
        if sys.platform == "win32":
            import msvcrt

            os.lseek(fd, _LOCK_AT, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def _unlock(fd: int | None) -> None:
    if fd is not None:
        with contextlib.suppress(OSError):
            os.close(fd)


class TakeRecorder:
    """Accumula campioni mentre `recording` e' vero. `add` va chiamato a ogni posa applicata (dal tick del bridge)."""

    def __init__(self) -> None:
        self.recording = False
        self.name = ""
        self._samples: list[Sample] = []
        self._last_camera: Transform | None = None
        self._last_t: float | None = None
        self._skipped_no_camera = 0
        self.rec_frame: float | None = None
        self.journal_path: Path | None = None
        self._journal: TextIO | None = None
        self._unflushed = 0
        self._lock_fd: int | None = None

    def start(
        self, name: str, frame: float | None = None, journal: Path | None = None, extra: dict[str, object] | None = None
    ) -> None:
        """`frame` = fotogramma di Maya al Rec: da li' partono le chiavi se la timeline non scorre."""
        if self.recording:
            raise RuntimeError("a take is already being recorded")
        self.name = name or datetime.now().strftime("take_%Y%m%d_%H%M%S")
        self._samples = []
        self._last_t = None
        self._skipped_no_camera = 0
        self.rec_frame = frame
        self.recording = True
        self._open_journal(journal, extra or {})

    def add(
        self,
        msg: PoseMessage,
        camera: Transform | None,
        frame: float | None = None,
        raw: Transform | None = None,
        segment: int = 0,
        cut: bool = False,
    ) -> None:
        """camera=None vuol dire «la camera non si e' mossa» (hold): si registra l'ultima posa applicata.

        `frame`: il fotogramma di Maya mostrato quando questa posa e' stata applicata (il bridge lo passa solo
        all'ultima posa di ogni tick, quella che la camera ha davvero preso)."""
        if camera is not None:
            self._last_camera = camera
        if not self.recording:
            return
        if self._last_camera is None:
            self._skipped_no_camera += 1  # non ancora calibrata: niente da registrare
            return
        if self._last_t is not None and msg.t_sensor <= self._last_t:
            return  # duplicato o riordinato: il tempo deve avanzare
        self._last_t = msg.t_sensor
        self._samples.append(
            Sample(
                msg.t_sensor,
                self._last_camera,
                Transform(msg.pos, msg.quat),
                msg.focal_px,
                msg.image_w,
                msg.image_h,
                msg.tracking_ok,
                frame,
                raw,
                segment,
                cut,
            )
        )
        if self._journal is not None:
            try:
                self._journal.write(json.dumps(_sample_to_row(self._samples[-1])) + "\n")
                self._unflushed += 1
                if self._unflushed >= JOURNAL_FLUSH_EVERY:
                    self._journal.flush()  # al sistema, non al disco: regge Maya che muore, non la corrente
                    self._unflushed = 0
            except OSError as e:
                log.warning("take journal stopped (%s): recording in memory only", e)
                self._close_journal()

    def _open_journal(self, path: Path | None, extra: dict[str, object]) -> None:
        """Il diario: la take scritta mentre si gira. MISURATO prima della cura: stava solo in memoria fino allo
        stop, e con Maya morto a meta' era persa. Se non si puo' aprire si gira lo stesso, senza.

        Non si apre mai sopra un diario che c'e' gia' (una ripresa interrotta non ancora recuperata, con lo stesso
        nome): si prende un nome libero. Il lucchetto dice agli altri Maya che questa take e' viva."""
        self._close_journal()
        self.journal_path = None
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            stem = path.name[: -len(JOURNAL_SUFFIX)] if path.name.endswith(JOURNAL_SUFFIX) else path.name
            candidate, k = path, 1
            while True:
                try:
                    self._journal = candidate.open("x", encoding="utf-8")
                    break
                except FileExistsError:
                    candidate = path.with_name(f"{stem}_{k}{JOURNAL_SUFFIX}")
                    k += 1
            head = {"magicam_journal": 1, "name": self.name, "rec_frame": self.rec_frame, **extra}
            self._journal.write(json.dumps(head) + "\n")
            self._journal.flush()
            self.journal_path = candidate
        except OSError as e:
            log.warning("take journal not written (%s): recording in memory only", e)
            self._journal = None
            return
        try:
            self._lock_fd = _lock_journal(candidate)
        except OSError:
            self._lock_fd = None
        if self._lock_fd is None:
            log.warning("take journal not locked: another MagiCAM on this folder could take it for an interrupted take")

    def _close_journal(self, keep_lock: bool = False) -> None:
        if self._journal is not None:
            with contextlib.suppress(OSError):
                self._journal.close()
            self._journal = None
        if not keep_lock:
            _unlock(self._lock_fd)
            self._lock_fd = None

    def abandon_for_test(self) -> None:
        """Solo per i test: come se il processo fosse morto. Il diario resta com'e', il lucchetto cade."""
        _unlock(self._lock_fd)
        self._lock_fd = None

    def discard_journal(self) -> None:
        """Da chiamare DOPO che la take e' stata salvata: il diario non serve piu'."""
        self._close_journal()
        if self.journal_path is not None:
            with contextlib.suppress(OSError):
                self.journal_path.unlink()
            self.journal_path = None

    def stop(self, metadata: dict[str, object] | None = None) -> Take:
        if not self.recording:
            raise RuntimeError("no take is being recorded")
        self.recording = False
        self._close_journal(keep_lock=True)  # il lucchetto resta finche' la take non e' salvata
        meta: dict[str, object] = {
            "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "magicam_version": __version__,
            "protocol_version": PROTOCOL_VERSION,
            "samples": len(self._samples),
            "skipped_no_camera": self._skipped_no_camera,
            "rec_frame": self.rec_frame,
        }
        if metadata:
            meta.update(metadata)
        return Take(self.name, tuple(self._samples), meta)

    @property
    def sample_count(self) -> int:
        return len(self._samples)


# --- ricampionamento ---------------------------------------------------------------------------------------------


PoseAt = Callable[[float], Transform]


def solver_for(take: Take) -> PoseAt | None:
    """Il solver della take, o None se non ha le pose prima del filtro (take vecchia, filtro spento)."""
    solver = TakeSolver(take.samples)
    return solver if solver.useful else None


def resample(take: Take, fps: float, start_frame: int = 1, pose: PoseAt | None = None) -> list[Keyframe]:
    """Una chiave per fotogramma, da t0 a t0+durata, interpolando per TEMPO (lerp posizione, slerp rotazione).

    Numero di chiavi = floor(durata*fps) + 1: 600 campioni a 60 Hz (9,983 s) su 24 fps -> 240 chiavi.
    """
    if fps <= 0 or math.isnan(fps) or math.isinf(fps):
        raise ValueError(f"fps must be > 0: {fps!r}")
    s = take.samples
    if not s:
        return []
    if len(s) == 1:
        return [Keyframe(start_frame, 0.0, s[0].camera, s[0].focal_px)]
    times = [x.t for x in s]
    t0 = times[0]
    n = math.floor(take.duration * fps + 1e-9) + 1
    return [_key_at(s, times, start_frame + k, t0 + k / fps, t0, pose) for k in range(n)]


def _key_at(
    s: Sequence[Sample], times: Sequence[float], frame: int, t: float, t0: float, pose: PoseAt | None = None
) -> Keyframe:
    """La posa della camera al tempo `t` del sensore: dal solver, o lerp della posizione e slerp della rotazione."""
    i = bisect_right(times, t) - 1
    i = max(0, min(i, len(s) - 2))
    a, b = s[i], s[i + 1]
    span = b.t - a.t
    u = 0.0 if span <= 0 else max(0.0, min(1.0, (t - a.t) / span))
    if pose is not None:
        cam = pose(t)
    else:
        cam = Transform(vec_lerp(a.camera.pos, b.camera.pos, u), quat_slerp(a.camera.quat, b.camera.quat, u))
    focal = a.focal_px + (b.focal_px - a.focal_px) * u
    return Keyframe(frame, t - t0, cam, focal)


def timeline_anchors(take: Take) -> list[tuple[float, float]]:
    """(fotogramma, t_sensor) del PRIMO tick che ha visto ogni fotogramma, in ordine crescente.

    Ci si ferma al primo fotogramma che torna indietro (loop della timeline, o testina spostata a mano): da li' in
    poi il legame tempo -> fotogramma non e' piu' quello di una ripresa continua. Lista vuota = la timeline non
    scorreva (meno di due fotogrammi distinti)."""
    out: list[tuple[float, float]] = []
    for smp in take.samples:
        if smp.frame is None:
            continue
        if out and smp.frame < out[-1][0]:
            break
        if not out or smp.frame > out[-1][0]:
            out.append((smp.frame, smp.t))
    return out if len(out) >= 2 else []


STEADY_WINDOW_S = 1.0  # quanto prima e dopo un fotogramma si guarda per sapere a che passo scorreva la timeline


def steady_anchors(anchors: Sequence[tuple[float, float]]) -> list[tuple[float, float]]:
    """Gli stessi fotogrammi, coi tempi senza il tremolio della rete: retta locale pesata su ±`STEADY_WINDOW_S`.

    Il fotogramma nasce legato all'ultima posa ARRIVATA, che e' vecchia di un tempo ogni volta diverso. MISURATO in
    Maya 2026 (camminata a 1,1 m/s, 2026-12-31): scarto 5,6 ms rms con la rete buona e 17,7 (max 73) col Wi-Fi «far»,
    cioe' fino a 1 e 6,5 cm di scatto fra due fotogrammi su un passo di 4,6. La timeline invece scorre regolare: la
    retta tiene il SUO passo, qualunque sia, e un arresto vero di Maya resta dov'e' (smussato entro la finestra)."""
    out: list[tuple[float, float]] = []
    lo = hi = 0
    for frame, t in anchors:
        while anchors[lo][1] < t - STEADY_WINDOW_S:
            lo += 1
        while hi < len(anchors) and anchors[hi][1] <= t + STEADY_WINDOW_S:
            hi += 1
        near = anchors[lo:hi]
        w = [(1.0 - (abs(x[1] - t) / (STEADY_WINDOW_S * 1.001)) ** 3) ** 3 for x in near]
        total = sum(w)
        mf = sum(k * x[0] for k, x in zip(w, near, strict=True)) / total
        mt = sum(k * x[1] for k, x in zip(w, near, strict=True)) / total
        var = sum(k * (x[0] - mf) ** 2 for k, x in zip(w, near, strict=True))
        cov = sum(k * (x[0] - mf) * (x[1] - mt) for k, x in zip(w, near, strict=True))
        smooth = mt + (cov / var) * (frame - mf) if var > 0.0 else t
        if out and smooth <= out[-1][1]:
            smooth = out[-1][1] + 1e-6  # il tempo non torna mai indietro
        out.append((frame, smooth))
    return out


def resample_timeline(take: Take, anchors: Sequence[tuple[float, float]], pose: PoseAt | None = None) -> list[Keyframe]:
    """Una chiave per OGNI fotogramma intero che la timeline ha attraversato, con la posa di quando era a video.

    Un fotogramma saltato dal playback prende il tempo interpolato fra i due vicini visti."""
    s = take.samples
    if len(s) < 2 or len(anchors) < 2:
        return []
    times = [x.t for x in s]
    fs = [a[0] for a in anchors]
    ts = [a[1] for a in anchors]
    first, last = math.ceil(fs[0] - 1e-9), math.floor(fs[-1] + 1e-9)
    keys: list[Keyframe] = []
    for frame in range(first, last + 1):
        j = bisect_right(fs, frame) - 1
        j = max(0, min(j, len(fs) - 2))
        df = fs[j + 1] - fs[j]
        u = 0.0 if df <= 0 else (frame - fs[j]) / df
        t = ts[j] + (ts[j + 1] - ts[j]) * u
        keys.append(_key_at(s, times, frame, t, s[0].t, pose))
    return keys


def keys_for_take(take: Take, fps: float, fallback_start: int, refine: bool = True) -> tuple[list[Keyframe], str]:
    """Le chiavi di una take e come sono state messe: «timeline» (fotogrammi visti) o «tempo» (dal Rec, agli fps).

    Senza timeline che scorre, la prima chiave e' il fotogramma al Rec (`metadata.rec_frame`); `fallback_start`
    solo per le take vecchie che non lo hanno. `refine`: la camera dal solver; falso = quella vista dal vivo."""
    pose = solver_for(take) if refine else None
    anchors = timeline_anchors(take)
    rec = take.metadata.get("rec_frame")
    if anchors:
        first_seen, anchors = anchors[0], steady_anchors(anchors)
        # MISURATO (banco del 2026-10-16): Rec a 0, il primo tick vede gia' 1 -> mancava la chiave del Rec. Il
        # fotogramma del Rec e' a video dal primo campione fino al primo fotogramma visto dopo.
        # Solo se il playback e' partito DAL Rec (entro 2 fotogrammi): un playback avviato a mano molto dopo
        # stirerebbe il moto sull'intervallo.
        starts = isinstance(rec, (int, float)) and 0 < first_seen[0] - rec <= 2
        if isinstance(rec, (int, float)) and starts and take.samples[0].t < anchors[0][1]:
            anchors = [(float(rec), take.samples[0].t), *anchors]
        return resample_timeline(take, anchors, pose), "timeline"
    start = round(float(rec)) if isinstance(rec, (int, float)) else fallback_start
    return resample(take, fps, start, pose), "tempo"


_FPS_NAMES = {
    "game": 15.0,
    "film": 24.0,
    "pal": 25.0,
    "ntsc": 30.0,
    "show": 48.0,
    "palf": 50.0,
    "ntscf": 60.0,
    "23.976fps": 23.976,
    "29.97fps": 29.97,
    "29.97df": 29.97,
    "47.952fps": 47.952,
    "59.94fps": 59.94,
    "59.94df": 59.94,
}


def drop_frame_from_maya_time_unit(unit: str) -> bool:
    """Maya chiama `29.97df` e `59.94df` le unita' di tempo con timecode drop-frame."""
    return unit.strip().lower().endswith("df")


def stamp_timecode(take: Take, fps: float, drop: bool, fallback_start: int) -> dict[str, object] | None:
    """Scrive in `take.metadata["timecode"]` fotogrammi e timecode delle chiavi che questa take avra'.

    Sono i fotogrammi della timeline di Maya (o dal Rec, se la timeline era ferma), NON un timecode di set.
    Torna None, senza scrivere niente, se la take e' vuota o gli fps non hanno un timecode standard."""
    keys, mode = keys_for_take(take, fps, fallback_start, refine=False)  # qui servono solo i fotogrammi
    if not keys:
        return None
    try:
        block = timecode.describe(keys[0].frame, keys[-1].frame, fps, drop)
    except ValueError as e:
        log.warning("take '%s': no timecode (%s)", take.name, e)
        return None
    block["keys"] = len(keys)
    block["frames_from"] = mode  # «timeline» = fotogrammi visti scorrere, «tempo» = dal fotogramma del Rec
    take.metadata["timecode"] = block
    return block


def fps_from_maya_time_unit(unit: str) -> float:
    """`cmds.currentUnit(q=True, time=True)` -> fps. Nomi storici e la forma `Nfps`."""
    u = unit.strip().lower()
    if u in _FPS_NAMES:
        return _FPS_NAMES[u]
    m = re.fullmatch(r"(\d+(?:\.\d+)?)fps", u)
    if m:
        return float(m.group(1))
    raise ValueError(f"Maya time unit not recognised: {unit!r}")


# --- file --------------------------------------------------------------------------------------------------------


def _sample_to_row(s: Sample) -> list[object]:
    return [
        s.t,
        *s.camera.pos,
        *s.camera.quat,
        *s.phone.pos,
        *s.phone.quat,
        s.focal_px,
        s.image_w,
        s.image_h,
        s.tracking_ok,
        s.frame,
        None if s.raw is None else [*s.raw.pos, *s.raw.quat],
        s.segment,
        s.cut,
    ]


def _row_to_sample(row: Sequence[object]) -> Sample:
    if len(row) not in (19, 20, 23):
        raise TakeError(f"sample with {len(row)} fields, expected 19 (format 1), 20 (format 2) or 23")
    f = [float(x) for x in row[:16]]  # type: ignore[arg-type]
    raw = None
    if len(row) == 23 and row[20] is not None:
        r = [float(x) for x in row[20]]  # type: ignore[attr-defined]
        if len(r) != 7:
            raise TakeError(f"raw camera with {len(r)} numbers, expected 7")
        f += r
        raw = Transform((r[0], r[1], r[2]), (r[3], r[4], r[5], r[6]))
    for v in f:
        if math.isnan(v) or math.isinf(v):
            raise TakeError("sample with a non-finite value")
    return Sample(
        f[0],
        Transform((f[1], f[2], f[3]), (f[4], f[5], f[6], f[7])),
        Transform((f[8], f[9], f[10]), (f[11], f[12], f[13], f[14])),
        f[15],
        int(row[16]),  # type: ignore[call-overload]
        int(row[17]),  # type: ignore[call-overload]
        bool(row[18]),
        None if len(row) == 19 or row[19] is None else float(row[19]),  # type: ignore[arg-type]
        raw,
        int(row[21]) if len(row) == 23 else 0,  # type: ignore[call-overload]
        bool(row[22]) if len(row) == 23 else False,
    )


def take_path(folder: Path, name: str) -> Path:
    safe = re.sub(r"[^\w\-.]+", "_", name).strip("_") or "take"
    return folder / f"{safe}{TAKE_SUFFIX}"


def save_take(take: Take, path: Path) -> Path:
    """Scrittura atomica: file temporaneo accanto, poi `os.replace`. Non sovrascrive: aggiunge un suffisso."""
    path.parent.mkdir(parents=True, exist_ok=True)
    final = path
    k = 1
    while final.exists():
        final = path.with_name(f"{path.name[: -len(TAKE_SUFFIX)]}_{k}{TAKE_SUFFIX}")
        k += 1
    doc = {
        "magicam_take": TAKE_FORMAT,
        "name": take.name,
        "metadata": take.metadata,
        "samples": [_sample_to_row(s) for s in take.samples],
    }
    tmp = final.with_name(final.name + f".tmp{os.getpid()}")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(doc, fh, separators=(",", ":"))
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, final)
    return final


def load_take(path: Path) -> Take:
    try:
        with path.open(encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, json.JSONDecodeError) as e:
        raise TakeError(f"{path.name}: {e}") from e
    if not isinstance(doc, dict) or doc.get("magicam_take") not in range(1, TAKE_FORMAT + 1):
        raise TakeError(f"{path.name}: not a MagiCAM take (formats 1-{TAKE_FORMAT})")
    rows = doc.get("samples")
    if not isinstance(rows, list):
        raise TakeError(f"{path.name}: no samples")
    samples = tuple(_row_to_sample(r) for r in rows)
    for a, b in pairwise(samples):
        if b.t <= a.t:
            raise TakeError(f"{path.name}: time is not increasing at t={b.t}")
    meta = doc.get("metadata") or {}
    if not isinstance(meta, dict):
        raise TakeError(f"{path.name}: metadata is not an object")
    return Take(str(doc.get("name", path.stem)), samples, meta)


VERDICTS = ("", "good", "discard")


@dataclass(frozen=True)
class TakeEntry:
    path: Path
    name: str
    scene: str
    take_number: int
    verdict: str
    duration: float


_Paths = list[Path]  # dentro TakeLibrary `list` e' un metodo
_Entries = list[TakeEntry]


class TakeLibrary:
    """La cartella delle take accanto alla scena. Niente si cancella: `discard` sposta in `_cestino/`."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.unrecovered: _Paths = []  # diari lasciati dove sono dall'ultimo recupero
        self.unreadable: _Paths = []  # take che l'ultima `entries()` non ha potuto leggere

    def list(self) -> list[Path]:
        if not self.folder.is_dir():
            return []
        return sorted(p for p in self.folder.iterdir() if p.name.endswith(TAKE_SUFFIX) and p.is_file())

    def recover_unfinished(self) -> _Paths:
        """Trasforma in take i diari rimasti da una ripresa interrotta.

        Un diario si cancella SOLO dopo che la sua take e' stata salvata. Non si tocca quello che un altro processo
        sta scrivendo (lucchetto), quello che non si legge e quello il cui salvataggio fallisce: restano dove sono,
        elencati in `unrecovered`, e uno che non va non ferma gli altri."""
        saved: _Paths = []
        self.unrecovered = []
        if not self.folder.is_dir():
            return saved
        for journal in sorted(self.folder.glob(f"*{JOURNAL_SUFFIX}")):
            try:
                fd = _lock_journal(journal)
            except OSError as e:
                log.warning("unfinished take %s left where it is: %s", journal.name, e)
                self.unrecovered.append(journal)
                continue
            if fd is None:
                continue  # qualcuno la sta girando adesso
            done = False
            try:
                take = recover_journal(journal)
                if take is None:
                    # vuoto: via, ma non se e' appena nato (un altro Maya che ha premuto Rec in questo istante)
                    done = time.time() - journal.stat().st_mtime > JOURNAL_EMPTY_AFTER_S
                else:
                    saved.append(self.save(take))
                    done = True
            except Exception as e:  # noqa: BLE001  un diario che non va non deve fermare gli altri
                log.warning("unfinished take %s left where it is: %s", journal.name, e)
                self.unrecovered.append(journal)
            finally:
                _unlock(fd)
            if done:
                with contextlib.suppress(OSError):
                    journal.unlink()
        return saved

    def save(self, take: Take) -> Path:
        return save_take(take, take_path(self.folder, take.name))

    def load(self, path: Path) -> Take:
        return load_take(path)

    def mark(self, path: Path, verdict: str) -> None:
        """Scrive il giudizio nei metadati della take: «good», «discard» o «» (nessuno).

        «Scarta» MARCA soltanto: il file resta dov'e', con tutti i suoi campioni. Riscrittura atomica, e prima di
        sostituire si rilegge il file nuovo e si confronta coi campioni di prima."""
        if verdict not in VERDICTS:
            raise ValueError(f"verdict must be one of {VERDICTS}, got {verdict!r}")
        if path.parent != self.folder:
            raise TakeError(f"{path} is not inside the take library {self.folder}")
        take = load_take(path)
        if verdict:
            take.metadata["verdict"] = verdict
        else:
            take.metadata.pop("verdict", None)
        doc = {
            "magicam_take": TAKE_FORMAT,
            "name": take.name,
            "metadata": take.metadata,
            "samples": [_sample_to_row(s) for s in take.samples],
        }
        tmp = path.with_name(path.name + f".tmp{os.getpid()}")
        try:
            with tmp.open("w", encoding="utf-8") as fh:
                json.dump(doc, fh, separators=(",", ":"))
                fh.flush()
                os.fsync(fh.fileno())
            if load_take(tmp).samples != take.samples:
                raise TakeError(f"{path.name}: the rewritten take does not match, nothing was changed")
            os.replace(tmp, path)
        finally:
            with contextlib.suppress(OSError):
                tmp.unlink()

    def entries(self) -> _Entries:
        """Le take con scena, numero e giudizio, in ordine di scena e numero; quelle senza ciak in fondo, per nome."""
        out: _Entries = []
        self.unreadable = []
        for path in self.list():
            try:
                take = load_take(path)
            except TakeError:
                self.unreadable.append(path)
                continue
            meta = take.metadata
            number = meta.get("take_number")
            out.append(
                TakeEntry(
                    path,
                    take.name,
                    str(meta.get("scene") or ""),
                    number if isinstance(number, int) else 0,
                    str(meta.get("verdict") or ""),
                    take.duration,
                )
            )
        out.sort(key=lambda e: (e.scene == "", e.scene, e.take_number, e.name))
        return out

    def discard(self, path: Path) -> Path:
        if path.parent != self.folder:
            raise TakeError(f"{path} is not inside the take library {self.folder}")
        cestino = self.folder / CESTINO
        cestino.mkdir(exist_ok=True)
        dest = cestino / f"{int(time.time())}_{path.name}"
        shutil.move(str(path), str(dest))
        return dest


def default_take_folder(scene_path: str | None, home: Path | None = None) -> Path:
    """Accanto alla scena salvata (`<cartella>/magicam_takes`), altrimenti `~/Documents/magicam_takes`."""
    if scene_path:
        return Path(scene_path).resolve().parent / "magicam_takes"
    return (home or Path.home()) / "Documents" / "magicam_takes"


def _nearest_turn(a: float, prev: float) -> float:
    """`a` spostato di multipli di 360 per stare entro 180 da `prev`."""
    return a - 360.0 * round((a - prev) / 360.0)


def _euler_distance(c: tuple[float, float, float], prev: tuple[float, float, float]) -> float:
    """Somma dei salti (gradi) fra una terna candidata e la precedente, ogni asse al giro piu' vicino."""
    return sum(abs(_nearest_turn(v, p) - p) for v, p in zip(c, prev, strict=True))


def euler_unwrap_deg(angles: Sequence[float]) -> list[float]:
    """Angoli in gradi resi CONTINUI: ogni valore si sposta di multipli di 360 per stare entro 180 dal precedente.

    Le curve di Maya interpolano i numeri, non le rotazioni: −179 → +179 sarebbe un giro intero in un fotogramma.
    """
    out: list[float] = []
    for a in angles:
        if out:
            prev = out[-1]
            a = a - 360.0 * round((a - prev) / 360.0)
        out.append(a)
    return out


def channel_curves(
    keys: Sequence[Keyframe], unit_per_meter: float, focal_scale_mm_per_px: float | None = None
) -> dict[str, list[float]]:
    """Dalle chiavi ai valori per canale di Maya: translate (unita' interne), rotate XYZ (gradi, continui),
    focalLength (mm) se c'e' la scala focale. Python puro: la scrittura in blocco la fa maya_bridge."""
    tx: list[float] = []
    ty: list[float] = []
    tz: list[float] = []
    rx: list[float] = []
    ry: list[float] = []
    rz: list[float] = []
    focal: list[float] = []
    for k in keys:
        px, py, pz = k.camera.pos
        tx.append(px * unit_per_meter)
        ty.append(py * unit_per_meter)
        tz.append(pz * unit_per_meter)
        # Due terne XYZ danno la stessa rotazione: (x, y, z) e (x+180, 180−y, z+180). Si sceglie quella piu' vicina
        # alla chiave precedente (come l'Euler filter di Maya), altrimenti uno yaw che passa 90° fa saltare x e z a 180.
        ex, ey, ez = quat_to_euler_xyz_deg(k.camera.quat)
        candidates = ((ex, ey, ez), (ex + 180.0, 180.0 - ey, ez + 180.0))
        if rx:
            prev = (rx[-1], ry[-1], rz[-1])
            ex, ey, ez = min(candidates, key=functools.partial(_euler_distance, prev=prev))
            ex, ey, ez = _nearest_turn(ex, prev[0]), _nearest_turn(ey, prev[1]), _nearest_turn(ez, prev[2])
        rx.append(ex)
        ry.append(ey)
        rz.append(ez)
        if focal_scale_mm_per_px is not None:
            focal.append(k.focal_px * focal_scale_mm_per_px)
    curves = {
        "translateX": tx,
        "translateY": ty,
        "translateZ": tz,
        "rotateX": rx,  # gia' continui: scelta del candidato + giro piu' vicino, chiave per chiave
        "rotateY": ry,
        "rotateZ": rz,
    }
    if focal_scale_mm_per_px is not None and any(f > 0 for f in focal):
        curves["focalLength"] = focal
    return curves


def iter_frames(keys: Iterable[Keyframe]) -> Iterable[int]:
    for k in keys:
        yield k.frame


def slate_name(scene: str, number: int) -> str:
    """Il nome di una take dal ciak: `12A_T003`. I caratteri che un file non regge diventano `_`."""
    safe = re.sub(r"[^\w\-.]+", "_", scene).strip("_")
    if not safe:
        raise ValueError(f"scene name is empty: {scene!r}")
    return f"{safe}_T{number:03d}"


def next_take_number(library: TakeLibrary, scene: str) -> int:
    """Il numero dopo l'ultimo gia' usato per questa scena: un numero non si riusa.

    Si legge dai NOMI dei file (`12A_T003...`), senza aprirli: take buone, scartate, finite nel cestino, che non
    si leggono, e diari rimasti da un crash contano tutti. MISURATO prima della cura: caricando le take, con 20
    take da 10 minuti (3,4 MiB l'una) il REC aspettava 3,8 s sul thread di Maya."""
    prefix = slate_name(scene, 0)[:-3]  # "12A_T"
    number = re.compile(
        re.escape(prefix) + r"(\d+)(?:_\d+)?(?:" + re.escape(TAKE_SUFFIX) + "|" + re.escape(JOURNAL_SUFFIX) + ")$"
    )
    used = [0]
    for folder in (library.folder, library.folder / CESTINO):
        try:
            names = [entry.name for entry in os.scandir(folder)]
        except OSError:
            continue
        if folder.name == CESTINO:  # nel cestino il nome ha davanti l'ora dello scarto: `1767200000_12A_T004...`
            names = [re.sub(r"^\d+_", "", name, count=1) for name in names]
        used += [int(m.group(1)) for m in map(number.match, names) if m]
    return max(used) + 1
