"""Quanto la camera segue una camminata: errore per fase, ritardo, passi, tremore. Python puro, niente Maya.

`compare` prende coppie (tempo del sensore, posa della camera) e la verita' (la traiettoria del telefono finto
portata nel mondo di Maya con la stessa ancora della sessione).
"""

from __future__ import annotations

import math
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from magicam.fake_phone import WALK_PHASES
from magicam.math3d import Transform, quat_angle

Truth = Callable[[float], Transform]
Track = Sequence[tuple[float, Transform]]


def errors(track: Track, truth: Truth, delay: float = 0.0) -> list[tuple[float, float, float]]:
    """(tempo, errore in cm, errore in gradi) contro la verita' di `delay` secondi prima."""
    out = []
    for t, cam in track:
        want = truth(t - delay)
        out.append((t, 100.0 * math.dist(cam.pos, want.pos), math.degrees(quat_angle(cam.quat, want.quat))))
    return out


def rms(values: Sequence[float]) -> float:
    return math.sqrt(sum(v * v for v in values) / len(values)) if values else float("nan")


def best_delay_ms(track: Track, truth: Truth, which: int) -> int:
    """Il ritardo intero in ms che rende minimo l'errore: `which` 1 = posizione, 2 = rotazione."""
    return min(range(-40, 121, 2), key=lambda ms: rms([e[which] for e in errors(track, truth, ms / 1000.0)]))


def amplitude(track: Track, value: Callable[[Transform], float], hz: float, t0: float, t1: float) -> float:
    """Ampiezza a `hz` fra t0 e t1, tolta la retta: quanto di quel movimento c'e' nella camera."""
    pts = [(t, value(c)) for t, c in track if t0 <= t <= t1]
    n = len(pts)
    mt, mv = sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n
    slope = sum((t - mt) * (v - mv) for t, v in pts) / sum((t - mt) ** 2 for t, _v in pts)
    c = sum((v - mv - slope * (t - mt)) * math.cos(math.tau * hz * t) for t, v in pts)
    s = sum((v - mv - slope * (t - mt)) * math.sin(math.tau * hz * t) for t, v in pts)
    return 2.0 * math.hypot(c, s) / n


def compare(track: Track, truth: Truth) -> dict[str, object]:
    errs = errors(track, truth)
    same_times = [(t, truth(t)) for t, _c in track]

    def height(c: Transform) -> float:
        return c.pos[1]

    phases = {}
    for name, (a, b) in WALK_PHASES.items():
        part = [e for e in errs if a <= e[0] < b]
        if part:
            phases[name] = {"cm": round(max(e[1] for e in part), 2), "deg": round(max(e[2] for e in part), 2)}
    return {
        "poses": len(track),
        "max_cm": round(max(e[1] for e in errs), 2),
        "max_deg": round(max(e[2] for e in errs), 2),
        "rms_cm": round(rms([e[1] for e in errs]), 2),
        "rms_deg": round(rms([e[2] for e in errs]), 2),
        "end_cm": round(errs[-1][1], 2),
        "delay_pos_ms": best_delay_ms(track, truth, 1),
        "delay_rot_ms": best_delay_ms(track, truth, 2),
        "step_kept": round(amplitude(track, height, 1.9, 7.4, 11.3) / amplitude(same_times, height, 1.9, 7.4, 11.3), 2),
        "phases": phases,
    }
