"""Timecode SMPTE dai numeri di fotogramma. Python puro.

Che cosa e' e che cosa NON e': un'etichetta HH:MM:SS:FF calcolata dal numero di fotogramma della timeline di Maya
(fotogramma 0 = 00:00:00:00) e dagli fps della scena. Non viene da un generatore di timecode, non e' genlock e non
e' sincronizzato con nessun altro apparecchio: due macchine coincidono solo se le loro timeline coincidono.

Drop-frame: a 29,97 e 59,94 fps le etichette saltano 2 (o 4) numeri all'inizio di ogni minuto che non sia multiplo
di 10, cosi' l'etichetta segue l'orologio; nessun fotogramma viene buttato. Si scrive col punto e virgola: 00:01:00;02.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

NTSC = 1000.0 / 1001.0
_NOMINALS = (24, 25, 30, 48, 50, 60)
_NTSC_NOMINALS = (24, 30, 48, 60)
_DROPPED_PER_MINUTE = {30: 2, 60: 4}  # solo per le frequenze NTSC (29,97 e 59,94)
_TC = re.compile(r"(-?)(\d+):(\d\d):(\d\d)([:;])(\d\d)")


@dataclass(frozen=True, slots=True)
class FrameRate:
    nominal: int  # fotogrammi contati per secondo di etichetta: 24, 25, 30...
    ntsc: bool  # True = la frequenza vera e' nominal * 1000/1001 (23,976 · 29,97 · 59,94)
    drop: bool = False  # etichette drop-frame (solo 29,97 e 59,94)

    @property
    def fps(self) -> float:
        return self.nominal * NTSC if self.ntsc else float(self.nominal)

    @property
    def label(self) -> str:
        base = f"{self.fps:.3f}".rstrip("0").rstrip(".")
        return f"{base} DF" if self.drop else base


def frame_rate(fps: float, drop: bool = False) -> FrameRate:
    """Gli fps della scena -> frequenza da timecode. Rifiuta cio' che non ha un timecode standard."""
    if not math.isfinite(fps) or fps <= 0:
        raise ValueError(f"fps must be > 0: {fps!r}")
    for nominal in _NOMINALS:
        if abs(fps - nominal) < 1e-6:
            ntsc = False
        elif nominal in _NTSC_NOMINALS and abs(fps - nominal * NTSC) < 0.01:
            ntsc = True
        else:
            continue
        if drop and not (ntsc and nominal in _DROPPED_PER_MINUTE):
            raise ValueError(f"drop-frame exists only at 29.97 and 59.94 fps, not at {fps!r}")
        return FrameRate(nominal, ntsc, drop)
    raise ValueError(f"no standard timecode for {fps!r} fps")


def frame_to_timecode(frame: int, rate: FrameRate) -> str:
    """Fotogramma (0 = 00:00:00:00) -> «HH:MM:SS:FF», o «HH:MM:SS;FF» in drop-frame. Le ore non si azzerano a 24."""
    sign = "-" if frame < 0 else ""
    n = abs(int(frame))
    if rate.drop:
        dropped = _DROPPED_PER_MINUTE[rate.nominal]
        first_minute = rate.nominal * 60  # il primo minuto di ogni blocco di dieci non salta niente
        per_minute = first_minute - dropped
        per_ten = rate.nominal * 600 - dropped * 9
        tens, rest = divmod(n, per_ten)
        n += dropped * 9 * tens
        if rest >= first_minute:
            n += dropped * (1 + (rest - first_minute) // per_minute)
    seconds, ff = divmod(n, rate.nominal)
    minutes, ss = divmod(seconds, 60)
    hh, mm = divmod(minutes, 60)
    return f"{sign}{hh:02d}:{mm:02d}:{ss:02d}{';' if rate.drop else ':'}{ff:02d}"


def timecode_to_frame(text: str, rate: FrameRate) -> int:
    """L'inverso di `frame_to_timecode`. Rifiuta le etichette che in drop-frame non esistono."""
    m = _TC.fullmatch(text.strip())
    if not m:
        raise ValueError(f"not a timecode: {text!r}")
    sign, sep = m.group(1), m.group(5)
    hh, mm, ss, ff = int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(6))
    if (sep == ";") != rate.drop:
        raise ValueError(f"{text!r}: ';' marks drop-frame, and the rate is {rate.label}")
    if mm > 59 or ss > 59 or ff >= rate.nominal:
        raise ValueError(f"{text!r}: out of range at {rate.label} fps")
    n = (hh * 3600 + mm * 60 + ss) * rate.nominal + ff
    if rate.drop:
        dropped = _DROPPED_PER_MINUTE[rate.nominal]
        if ss == 0 and ff < dropped and mm % 10 != 0:
            raise ValueError(f"{text!r} does not exist in drop-frame")
        total_minutes = hh * 60 + mm
        n -= dropped * (total_minutes - total_minutes // 10)
    return -n if sign else n


def describe(first_frame: int, last_frame: int, fps: float, drop: bool = False) -> dict[str, object]:
    """Il blocco `timecode` dei metadati di una take e dell'esportazione."""
    rate = frame_rate(fps, drop)
    return {
        "fps": rate.fps,
        "rate": rate.label,
        "drop_frame": rate.drop,
        "start_frame": int(first_frame),
        "end_frame": int(last_frame),
        "start": frame_to_timecode(first_frame, rate),
        "end": frame_to_timecode(last_frame, rate),
        "source": "Maya timeline frame numbers (frame 0 = 00:00:00:00); not genlock, not synced to any device",
    }
