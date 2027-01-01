"""Stato della sessione dell'operatore: ancora, scala, freeze, recenter, blocchi d'asse, filtro.

Python puro. `Session.update(pose)` restituisce la posa della camera in metri nel mondo di Maya, o None quando la
camera non deve muoversi (non calibrata, freeze, tracking non normale). Il bridge applica, la UI legge `state()`.

Senza salto (F4.3, F4.4): quando il tracking torna normale dopo un'interruzione, o quando fra due pose passa piu'
di `gap_threshold_s` (Wi-Fi caduto), la camera riparte da dov'e' — ancora = ultima posa applicata, calib = posa
attuale del telefono — perche' nel frattempo il mondo ARKit o l'operatore possono essersi spostati.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from enum import Enum

from magicam.filters import OneEuroQuat, OneEuroVec3
from magicam.math3d import (
    Quat,
    Transform,
    apply_anchor,
    heading,
    quat_angle,
    quat_conj,
    quat_mul,
    quat_slerp,
    upright_mount,
    vec_lerp,
    vec_sub,
)
from magicam.protocol import PoseMessage

log = logging.getLogger("magicam.session")

DEFAULT_GAP_THRESHOLD_S = 0.5
SCALE_MIN = 0.01  # gli stessi limiti del campo del pannello
SCALE_MAX = 100.0
IDENTITY_QUAT: Quat = (0.0, 0.0, 0.0, 1.0)

# Salto di ARKit col tracking dichiarato buono: il telefono non e' dove il suo moto lo portava. Una mano cambia
# velocita' con un'accelerazione finita, quindi lo scarto dalla posa prevista sta sotto base + accelerazione * dt^2.
# 100 m/s2 e 400 rad/s2 sono IPOTESI larghe (scuotere a 4 Hz per 15 cm ne fa 95): da confermare con dati veri.
JUMP_BASE_M, JUMP_ACCEL_M_S2 = 0.04, 100.0
JUMP_BASE_RAD, JUMP_ACCEL_RAD_S2 = math.radians(4.0), 400.0


def scale_is_valid(scale: float) -> bool:
    return SCALE_MIN <= scale <= SCALE_MAX  # False anche per NaN


class Hold(Enum):
    """Perche' la camera non si muove."""

    NONE = "ok"
    NOT_CALIBRATED = "not calibrated"
    FROZEN = "frozen"
    TRACKING = "tracking not normal"


@dataclass
class AxisLocks:
    height: bool = False  # Y della camera fissa all'ancora
    dolly: bool = False  # XZ fissi (solo rotazione)
    # Il blocco del roll non c'e': era un flag che nessuno leggeva (ne' la sessione, ne' il pannello, ne' l'app).
    # Un interruttore che non fa niente e' una promessa falsa; tornera' insieme al codice che azzera il roll.


@dataclass
class SessionState:
    calibrated: bool
    frozen: bool
    scale: float
    hold: Hold
    tracking_ok: bool
    last_camera: Transform | None
    reanchors: int  # quante volte la sessione e' ripartita senza salto (tracking, buchi, unfreeze, scala)
    jumps: int = 0  # salti di ARKit assorbiti: la camera ha continuato il suo moto


@dataclass
class Session:
    scale: float = 1.0
    locks: AxisLocks = field(default_factory=AxisLocks)
    filter_enabled: bool = True
    gap_threshold_s: float = DEFAULT_GAP_THRESHOLD_S
    pos_filter: OneEuroVec3 = field(default_factory=OneEuroVec3)
    rot_filter: OneEuroQuat = field(default_factory=OneEuroQuat)
    # L'orizzonte e' quello vero: dalla calibrazione si prendono posizione e direzione, mai l'inclinazione. MISURATO
    # prima (2026-12-31): Calibrate col telefono inclinato di 20 gradi, panoramica di 90, orizzonte storto di 20.
    level_horizon: bool = True
    _mount: Quat = IDENTITY_QUAT  # telefono in verticale: un quarto di giro, deciso a ogni calibrazione
    _anchor: Transform | None = None
    _calib: Transform | None = None
    _frozen: bool = False
    _last_phone: Transform | None = None
    _last_camera: Transform | None = None
    _last_t: float | None = None
    _tracking_ok: bool = True
    _reanchors: int = 0
    _jumps: int = 0
    _prev: tuple[float, Transform] | None = None  # le due pose prima di questa, per prevedere dove va il telefono
    _prev2: tuple[float, Transform] | None = None
    # Per il solver della take: la camera prima del filtro, il tratto senza interruzioni, e se comincia con un taglio
    raw_camera: Transform | None = None
    segment: int = 0
    _raw_last: tuple[float, Transform] | None = None
    _raw_last2: tuple[float, Transform] | None = None
    _cut: bool = False
    cut: bool = False

    # --- comandi dell'operatore ---------------------------------------------------------------------------------

    def calibrate(self, phone: Transform, camera_now: Transform) -> None:
        """Da qui in avanti il moto del telefono rispetto a `phone` muove la camera a partire da `camera_now`."""
        self._mount = upright_mount(phone.quat) if self.level_horizon else IDENTITY_QUAT
        self._set_reference(phone, camera_now)
        self._cut = self._last_camera is not None and math.dist(self._last_camera.pos, camera_now.pos) > 1e-3
        self._last_camera = camera_now
        self._frozen = False
        self._reset_filters()
        log.info("calibrated: anchor %s", camera_now)

    def recenter(self) -> bool:
        """Riporta la camera sull'ancora senza spostarla: la posa ATTUALE del telefono diventa la nuova calib."""
        if self._anchor is None or self._last_phone is None:
            return False
        self._set_reference(self._last_phone, self._anchor)
        self._reset_filters()
        self._cut = True
        return True

    def freeze(self) -> None:
        self._frozen = True

    def unfreeze(self) -> bool:
        """Rilascia senza salto: la camera dov'e' adesso diventa la nuova ancora, il telefono dov'e' la nuova calib."""
        if not self._frozen:
            return False
        self._frozen = False
        self._reanchor_here()
        return True

    def set_scale(self, scale: float) -> None:
        if not scale_is_valid(scale):
            raise ValueError(f"scale must be between {SCALE_MIN} and {SCALE_MAX}, got {scale!r}")
        self._reanchor_here()  # cambia scala senza salto
        self.scale = scale

    def reset(self) -> None:
        self._anchor = None
        self._calib = None
        self._frozen = False
        self._last_camera = None
        self._last_t = None
        self._reset_filters()

    # --- flusso ------------------------------------------------------------------------------------------------

    def update(self, msg: PoseMessage) -> Transform | None:
        """Posa della camera (metri, mondo Maya) per questa posa del telefono, o None se la camera deve stare ferma."""
        phone = Transform(msg.pos, msg.quat)
        was_ok = self._tracking_ok
        self._tracking_ok = msg.tracking_ok
        gap_s = 0.0 if self._last_t is None else msg.t_sensor - self._last_t
        self._last_t = msg.t_sensor
        # gap_s < 0: l'orologio del sensore e' tornato indietro, cioe' il telefono e' stato riavviato e il mondo
        # ARKit e' nuovo. MISURATO prima della cura (test A): la camera saltava di 6,75 m.
        broken = gap_s > self.gap_threshold_s or gap_s < 0.0
        if self._anchor is not None and msg.tracking_ok and ((not was_ok) or broken):
            # il tracking e' tornato, o c'e' stato un buco: la camera riparte da dov'e', col telefono dov'e' ORA
            self._last_phone = phone
            self._reanchor_here()
            log.info("re-anchored without a jump (%s)", f"gap of {gap_s:.2f} s" if was_ok else "tracking is back")
        elif self._anchor is not None and self._jumped(msg.t_sensor, phone):
            self._absorb_jump(msg.t_sensor, phone)
        if broken or not msg.tracking_ok:
            self._prev = self._prev2 = None
        if msg.tracking_ok and (self._prev is None or msg.t_sensor > self._prev[0]):
            self._prev2, self._prev = self._prev, (msg.t_sensor, phone)
        self._last_phone = phone
        self.raw_camera, self.cut = None, False
        if self.hold() is not Hold.NONE:
            return None
        assert self._anchor is not None and self._calib is not None
        turned = phone.with_quat(quat_mul(phone.quat, self._mount))
        cam = apply_anchor(self._anchor, self.scale, self._calib, turned)
        if self.filter_enabled:
            self.raw_camera = self._apply_locks(cam)
            if self._raw_last is None or msg.t_sensor > self._raw_last[0]:
                self._raw_last2, self._raw_last = self._raw_last, (msg.t_sensor, self.raw_camera)
            cam = Transform(
                self.pos_filter.filter(cam.pos, msg.t_sensor), self.rot_filter.filter(cam.quat, msg.t_sensor)
            )
        cam = self._apply_locks(cam)
        self._last_camera = cam
        self.cut, self._cut = self._cut, False
        return cam

    def hold(self) -> Hold:
        if self._anchor is None or self._calib is None:
            return Hold.NOT_CALIBRATED
        if self._frozen:
            return Hold.FROZEN
        if not self._tracking_ok:
            return Hold.TRACKING
        return Hold.NONE

    def state(self) -> SessionState:
        return SessionState(
            calibrated=self._anchor is not None,
            frozen=self._frozen,
            scale=self.scale,
            hold=self.hold(),
            tracking_ok=self._tracking_ok,
            last_camera=self._last_camera,
            reanchors=self._reanchors,
            jumps=self._jumps,
        )

    @property
    def last_camera(self) -> Transform | None:
        return self._last_camera

    @property
    def calib(self) -> Transform | None:
        return self._calib

    @property
    def anchor(self) -> Transform | None:
        return self._anchor

    @property
    def last_phone(self) -> Transform | None:
        return self._last_phone

    # --- interni -----------------------------------------------------------------------------------------------

    def _jumped(self, t: float, phone: Transform) -> bool:
        if self._prev is None or self._prev2 is None or not self._tracking_ok:
            return False
        want = _ahead(self._prev2, self._prev, t)
        dt = t - self._prev[0]
        if dt <= 0.0:
            return False
        return (
            math.dist(want.pos, phone.pos) > JUMP_BASE_M + JUMP_ACCEL_M_S2 * dt * dt
            or quat_angle(want.quat, phone.quat) > JUMP_BASE_RAD + JUMP_ACCEL_RAD_S2 * dt * dt
        )

    def _absorb_jump(self, t: float, phone: Transform) -> None:
        """Il mondo di ARKit si e' spostato, non la mano: la camera va dove stava andando, e riparte da li'.

        Il filtro non si azzera: in camera non c'e' stato nessun salto. L'inclinazione resta quella del telefono."""
        self._jumps += 1
        assert self._prev is not None and self._prev2 is not None
        before = self._prev
        want = _ahead(self._prev2, before, t)
        # stessa velocita' nel mondo nuovo: se era una posa sola sbagliata, anche il ritorno si riconosce
        undo = quat_mul(before[1].quat, quat_conj(want.quat))
        moved = vec_sub(want.pos, before[1].pos)
        self._prev = (before[0], Transform(vec_sub(phone.pos, moved), quat_mul(undo, phone.quat)))
        log.warning("the phone jumped while its tracking was normal: absorbed (%d so far)", self._jumps)
        if self._frozen or self._last_camera is None:
            return  # a camera ferma basta: il rilascio riparte comunque da dov'e'
        here = self._last_camera
        if self._raw_last is not None and self._raw_last2 is not None:
            here = _ahead(self._raw_last2, self._raw_last, t)
        self._set_reference(phone, here)

    def _reanchor_here(self) -> None:
        if self._anchor is None or self._last_camera is None or self._last_phone is None:
            return
        self._set_reference(self._last_phone, self._last_camera)
        self._reanchors += 1
        self._reset_filters()

    def _set_reference(self, phone: Transform, camera: Transform) -> None:
        if self.level_horizon:
            phone = phone.with_quat(heading(quat_mul(phone.quat, self._mount)))
            camera = camera.with_quat(heading(camera.quat))
        self._calib, self._anchor = phone, camera

    def _apply_locks(self, cam: Transform) -> Transform:
        if self._anchor is None:
            return cam
        px, py, pz = cam.pos
        if self.locks.height:
            py = self._anchor.pos[1]
        if self.locks.dolly:
            px, pz = self._anchor.pos[0], self._anchor.pos[2]
        return cam.with_pos((px, py, pz))

    def _reset_filters(self) -> None:
        self.segment += 1
        self._raw_last = self._raw_last2 = None
        self.pos_filter.reset()
        self.rot_filter.reset()


def _ahead(a: tuple[float, Transform], b: tuple[float, Transform], t: float) -> Transform:
    """Dove si arriva al tempo `t` continuando da `a` a `b` alla stessa velocita'."""
    k = 1.0 + (t - b[0]) / (b[0] - a[0])
    step = quat_mul(b[1].quat, quat_conj(a[1].quat))
    return Transform(vec_lerp(a[1].pos, b[1].pos, k), quat_mul(quat_slerp(IDENTITY_QUAT, step, k - 1.0), b[1].quat))
