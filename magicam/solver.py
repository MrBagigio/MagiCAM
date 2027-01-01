"""Solver della take: a ripresa finita ricalcola la camera conoscendo anche il DOPO di ogni istante. Python puro.

Dal vivo il filtro (`filters.py`) conosce solo il passato: o trema o ritarda. Qui la posa a un istante si ricava da una
parabola pesata sui campioni prima e dopo (regressione locale), quindi senza ritardo; un buco della rete si riempie
con una curva invece che con una retta. Due finestre: stretta quando la camera si muove davvero, larga quando la
differenza fra le due e' solo rumore. Il rumore si stima dalla take stessa, non c'e' una manopola.

Parte dalla posa PRIMA del filtro (`Sample.raw`). Dove non c'e' (take vecchie, filtro spento, camera ferma per freeze
o tracking) resta la camera vista dal vivo. Ai confini fra due tratti la differenza si scioglie in `BLEND_S`; un
Recenter e' un taglio voluto e resta un taglio.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from magicam.math3d import (
    Quat,
    Transform,
    Vec3,
    quat_angle,
    quat_conj,
    quat_from_axis_angle,
    quat_mul,
    quat_normalize,
    quat_slerp,
    vec_add,
    vec_lerp,
    vec_scale,
    vec_sub,
)

if TYPE_CHECKING:
    from magicam.takes import Sample

NARROW_S = 0.10  # mezza finestra quando la camera si muove
WIDE_S = 0.30  # mezza finestra quando e' ferma
MIN_SIDE = 3  # campioni per lato: la finestra si allarga finche' li ha (rete scarsa, buchi)
BLEND_S = 0.25
NOISE_PROBES = 300
GAP_S = 0.1  # oltre, fra due campioni vicini, e' un buco: una curva che riparte con la velocita' dei due bordi
EDGE_S = 0.15  # quanto si guarda da un lato solo per la velocita' al bordo di un buco
GRID_S = 0.05  # ogni quanto si confrontano le due finestre


def rotation_vector(q: Quat) -> Vec3:
    """Asse per angolo (rad), dalla parte corta."""
    x, y, z, w = q if q[3] >= 0.0 else (-q[0], -q[1], -q[2], -q[3])
    s = math.sqrt(x * x + y * y + z * z)
    k = 2.0 if s < 1e-9 else 2.0 * math.atan2(s, w) / s
    return (k * x, k * y, k * z)


def from_rotation_vector(v: Vec3) -> Quat:
    a = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if a < 1e-12:
        return (0.0, 0.0, 0.0, 1.0)
    return quat_from_axis_angle((v[0] / a, v[1] / a, v[2] / a), a)


def _kernel(u: Sequence[float], h: float, quadratic: bool) -> list[float]:
    """I pesi che, sommati sui campioni a distanza `u`, danno il valore in 0 della parabola (o retta) pesata."""
    w = [(1.0 - min(1.0, abs(x) / h) ** 3) ** 3 for x in u]
    v = [x / h for x in u]  # adimensionale: le matrici restano ben condizionate
    s0 = sum(w)
    s1 = sum(k * x for k, x in zip(w, v, strict=True))
    s2 = sum(k * x * x for k, x in zip(w, v, strict=True))
    if quadratic:
        s3 = sum(k * x**3 for k, x in zip(w, v, strict=True))
        s4 = sum(k * x**4 for k, x in zip(w, v, strict=True))
        a, b, c = s2 * s4 - s3 * s3, s2 * s3 - s1 * s4, s1 * s3 - s2 * s2
        det = s0 * a + s1 * b + s2 * c
        if abs(det) > 1e-9 * max(s0, 1e-9) ** 3:
            return [k * (a + b * x + c * x * x) / det for k, x in zip(w, v, strict=True)]
    det = s0 * s2 - s1 * s1
    if abs(det) > 1e-9 * max(s0, 1e-9) ** 2:
        return [k * (s2 - s1 * x) / det for k, x in zip(w, v, strict=True)]
    return [k / s0 for k in w]


@dataclass
class _Piece:
    """Un tratto senza interruzioni. `solved` = c'e' la posa prima del filtro; altrimenti vale la camera dal vivo."""

    t: list[float]
    poses: list[Transform]
    solved: bool
    cut: bool  # comincia con un taglio voluto (Recenter)
    noise_m: float = 0.0
    noise_rad: float = 0.0
    shift: Vec3 = (0.0, 0.0, 0.0)  # da sciogliere all'inizio del tratto, per attaccarsi a quello prima
    twist: Quat = (0.0, 0.0, 0.0, 1.0)
    mix: list[tuple[float, float]] = field(default_factory=list)  # per istante: quanto conta la stretta (pos, rot)

    def _block(self, k: int) -> tuple[int, int]:
        """I campioni attorno a `k` senza un buco in mezzo, fin dove serve alla finestra larga."""
        ts, lo, hi = self.t, k, k + 1
        while lo > 0 and ts[lo] - ts[lo - 1] <= GAP_S and ts[k] - ts[lo] <= 2.0 * WIDE_S:
            lo -= 1
        while hi < len(ts) and ts[hi] - ts[hi - 1] <= GAP_S and ts[hi - 1] - ts[k] <= 2.0 * WIDE_S:
            hi += 1
        return lo, hi

    def _fit(self, t: float, half: float) -> Transform:
        first = max(0, bisect_right(self.t, t) - 1)
        b0, b1 = self._block(first)
        ts = self.t[b0:b1]
        n = len(ts)
        k = bisect_left(ts, t)
        left, right = k, n - k  # campioni prima, e da t in poi
        h = half
        if left:
            h = max(h, (t - ts[max(0, k - MIN_SIDE)]) * 1.01)
        if right:
            h = max(h, (ts[min(n - 1, k + MIN_SIDE - 1)] - t) * 1.01)
        lo, hi = bisect_left(ts, t - h), bisect_right(ts, t + h)
        kern = _kernel([x - t for x in ts[lo:hi]], h, left >= MIN_SIDE and right >= MIN_SIDE)
        ref = self.poses[b0 + min(k, n - 1)]
        pos, turn = self._weigh(kern, ref, b0 + lo, b0 + hi)
        return Transform(vec_add(ref.pos, pos), quat_normalize(quat_mul(ref.quat, from_rotation_vector(turn))))

    def _weigh(self, kern: Sequence[float], ref: Transform, lo: int, hi: int) -> tuple[Vec3, Vec3]:
        back = quat_conj(ref.quat)
        px = py = pz = rx = ry = rz = 0.0
        for c, p in zip(kern, self.poses[lo:hi], strict=True):
            px += c * (p.pos[0] - ref.pos[0])
            py += c * (p.pos[1] - ref.pos[1])
            pz += c * (p.pos[2] - ref.pos[2])
            v = rotation_vector(quat_mul(back, p.quat))
            rx += c * v[0]
            ry += c * v[1]
            rz += c * v[2]
        return (px, py, pz), (rx, ry, rz)

    def _edge(self, i: int, side: int) -> tuple[Vec3, Vec3] | None:
        """Velocita' (m/s, rad/s nel telaio della posa) al bordo `i` di un buco, dai campioni di un lato solo."""
        b0, b1 = self._block(i)
        lo, hi = (b0, i + 1) if side < 0 else (i, b1)
        lo = max(lo, bisect_left(self.t, self.t[i] - EDGE_S))
        hi = min(hi, bisect_right(self.t, self.t[i] + EDGE_S))
        if hi - lo < 2 * MIN_SIDE:
            return None
        u = [(x - self.t[i]) / EDGE_S for x in self.t[lo:hi]]
        # pendenza in 0 della parabola ai minimi quadrati: il nucleo del termine di primo grado
        s = [sum(x**k for x in u) for k in range(5)]
        a = s[2] * s[3] - s[1] * s[4]
        b = s[0] * s[4] - s[2] * s[2]
        c = s[1] * s[2] - s[0] * s[3]
        det = s[1] * a + s[2] * b + s[3] * c
        if abs(det) < 1e-9:
            return None
        kern = [(a + b * x + c * x * x) / det / EDGE_S for x in u]
        return self._weigh(kern, self.poses[i], lo, hi)

    def _across(self, i: int, t: float) -> Transform:
        """Dentro un buco: curva di Hermite fra i due bordi, con la velocita' che la camera aveva ai due capi."""
        a, b = self._inside(self.t[i]), self._inside(self.t[i + 1])
        span = self.t[i + 1] - self.t[i]
        u = (t - self.t[i]) / span
        before, after = self._edge(i, -1), self._edge(i + 1, 1)
        if before is None or after is None:
            return Transform(vec_lerp(a.pos, b.pos, u), quat_slerp(a.quat, b.quat, u))
        ha = u * (1.0 - u) ** 2 * span
        hb = -u * u * (1.0 - u) * span
        k = u * u * (3.0 - 2.0 * u)
        turned = rotation_vector(quat_mul(quat_conj(a.quat), b.quat))  # telaio del bordo di sinistra
        pos = [
            (1.0 - k) * p + k * q + ha * v + hb * w
            for p, q, v, w in zip(a.pos, b.pos, before[0], after[0], strict=True)
        ]
        rot = [k * r + ha * v + hb * w for r, v, w in zip(turned, before[1], after[1], strict=True)]
        quat = quat_normalize(quat_mul(a.quat, from_rotation_vector((rot[0], rot[1], rot[2]))))
        return Transform((pos[0], pos[1], pos[2]), quat)

    def estimate_noise(self) -> None:
        """Quanto i campioni ballano attorno alla parabola stretta: mediana, cosi' un campione sbagliato non conta."""
        if not self.solved or len(self.t) < 4 * MIN_SIDE:
            return
        inner = range(MIN_SIDE, len(self.t) - MIN_SIDE)
        probes = list(inner)[:: max(1, len(inner) // NOISE_PROBES)]
        dp, dr = [], []
        for i in probes:
            fit = self._fit(self.t[i], NARROW_S)
            dp.append(math.dist(fit.pos, self.poses[i].pos))
            dr.append(math.hypot(*rotation_vector(quat_mul(quat_conj(fit.quat), self.poses[i].quat))))
        self.noise_m = sorted(dp)[len(dp) // 2] / 1.54  # 1,54: mediana della norma di tre gaussiane unitarie
        self.noise_rad = sorted(dr)[len(dr) // 2] / 1.54

    def compare_windows(self) -> None:
        """Dove le due finestre si scostano, e' moto o rumore? Lo dice la media su ±4 passi, non l'istante: uno scarto
        di rumore cambia a ogni chiave, e la camera ferma tremava piu' che dal vivo (misurato: 1,32 contro 0,98 mm)."""
        n = int((self.t[-1] - self.t[0]) / GRID_S) + 2
        dp, dr = [], []
        for i in range(n):
            t = min(self.t[-1], self.t[0] + i * GRID_S)
            a, b = self._fit(t, NARROW_S), self._fit(t, WIDE_S)
            dp.append(math.dist(a.pos, b.pos) ** 2)
            dr.append(quat_angle(a.quat, b.quat) ** 2)
        for i in range(n):
            lo, hi = max(0, i - 4), min(n, i + 5)
            m = hi - lo
            self.mix.append(
                (
                    _real_motion(math.sqrt(sum(dp[lo:hi]) / m), self.noise_m),
                    _real_motion(math.sqrt(sum(dr[lo:hi]) / m), self.noise_rad),
                )
            )

    def _inside(self, t: float) -> Transform:
        g = (t - self.t[0]) / GRID_S
        i = min(int(g), len(self.mix) - 2)
        f = min(1.0, g - i)
        u = self.mix[i][0] + (self.mix[i + 1][0] - self.mix[i][0]) * f
        v = self.mix[i][1] + (self.mix[i + 1][1] - self.mix[i][1]) * f
        narrow = self._fit(t, NARROW_S)
        if u >= 1.0 and v >= 1.0:
            return narrow
        wide = self._fit(t, WIDE_S)
        return Transform(vec_lerp(wide.pos, narrow.pos, u), quat_slerp(wide.quat, narrow.quat, v))

    def bare(self, t: float) -> Transform:
        """La posa al tempo `t` senza l'attacco col tratto prima."""
        t = max(self.t[0], min(self.t[-1], t))
        if not self.solved or len(self.t) < 2 * MIN_SIDE:
            i = max(0, min(bisect_right(self.t, t) - 1, len(self.t) - 2))
            if len(self.t) == 1:
                return self.poses[0]
            a, b = self.poses[i], self.poses[i + 1]
            u = (t - self.t[i]) / (self.t[i + 1] - self.t[i])
            return Transform(vec_lerp(a.pos, b.pos, u), quat_slerp(a.quat, b.quat, u))
        i = min(bisect_right(self.t, t) - 1, len(self.t) - 2)
        if self.t[i] < t < self.t[i + 1] and self.t[i + 1] - self.t[i] > GAP_S:
            return self._across(i, t)
        return self._inside(t)

    def at(self, t: float) -> Transform:
        cam = self.bare(t)
        left = 1.0 - min(1.0, max(0.0, (t - self.t[0]) / BLEND_S))
        if left <= 0.0:
            return cam
        k = left * left * (3.0 - 2.0 * left)
        turn = from_rotation_vector(vec_scale(rotation_vector(self.twist), k))
        return Transform(vec_add(cam.pos, vec_scale(self.shift, k)), quat_normalize(quat_mul(turn, cam.quat)))


def _real_motion(d: float, noise: float) -> float:
    """0 = la differenza fra le due finestre e' rumore (vale la larga), 1 = e' movimento (vale la stretta)."""
    if noise <= 0.0:
        return 1.0
    u = min(1.0, max(0.0, (d / noise - 0.9) / 0.6))  # il solo rumore bianco da' circa 0,7 volte il rumore
    return u * u * (3.0 - 2.0 * u)


class TakeSolver:
    """`solver(t)` = la camera al tempo `t` del sensore."""

    def __init__(self, samples: Sequence[Sample]) -> None:
        self.pieces: list[_Piece] = []
        key: tuple[bool, int] | None = None
        for s in samples:
            k = (s.raw is not None, s.segment)
            if k != key or s.cut:
                self.pieces.append(_Piece([], [], s.raw is not None, s.cut))
                key = k
            self.pieces[-1].t.append(s.t)
            self.pieces[-1].poses.append(s.raw if s.raw is not None else s.camera)
        before: Transform | None = None
        for p in self.pieces:
            p.estimate_noise()
            if p.solved and len(p.t) >= 2 * MIN_SIDE:
                p.compare_windows()
            if before is not None and not p.cut:
                first = p.bare(p.t[0])
                p.shift = vec_sub(before.pos, first.pos)
                p.twist = quat_mul(before.quat, quat_conj(first.quat))
            before = p.at(p.t[-1])
        self._starts = [p.t[0] for p in self.pieces]

    @property
    def useful(self) -> bool:
        """Falso = nessuna posa prima del filtro (take vecchia o filtro spento): non c'e' niente da ricalcolare."""
        return any(p.solved for p in self.pieces)

    def __call__(self, t: float) -> Transform:
        i = max(0, bisect_right(self._starts, t) - 1)
        p = self.pieces[i]
        if t <= p.t[-1] or i + 1 == len(self.pieces):
            return p.at(min(t, p.t[-1]))
        nxt = self.pieces[i + 1]  # fra due tratti (un buco della rete): dall'ultima posa di uno alla prima dell'altro
        u = (t - p.t[-1]) / (nxt.t[0] - p.t[-1])
        a, b = p.at(p.t[-1]), nxt.at(nxt.t[0])
        return Transform(vec_lerp(a.pos, b.pos, u), quat_slerp(a.quat, b.quat, u))
