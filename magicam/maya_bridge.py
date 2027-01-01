"""L'UNICO modulo che importa `maya`. Un timer sul main thread legge l'ultima posa e la applica alla camera.

Niente `evalDeferred` per pacchetto, niente `cmds` da thread di fondo: il receiver riempie, il tick svuota.

Regia dal vivo (2026-10-16, docs/VALUTAZIONE_REGIA_LIVE.md):
- R1 la take si aggancia alla timeline: il tick scrive nel campione il fotogramma a video; con `rec_plays_timeline`
  il Rec fa partire il playback in tempo reale dall'inizio del range e la take si ferma quando il playback finisce.
- R2 la camera dal vivo non ha animazione (se ne ha, `start` rifiuta) e ogni take si cuoce su una camera NUOVA nel
  gruppo `magicam_takes_grp`: niente lotta fra curve e dal vivo, niente coda della take precedente.
- R3 se la camera sparisce, la scena cambia o il tick fallisce, il ponte si ferma UNA volta, salva la take e lo
  dice (`fault`), invece di un errore per tick.
"""

from __future__ import annotations

import ctypes
import logging
import math
import secrets
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from magicam import protocol, qr, secret_store, signing
from magicam.blackbox import BlackBox, new_path
from magicam.discovery import Advertiser
from magicam.math3d import Transform, from_maya_matrix, to_maya_matrix
from magicam.protocol import Command, CommandMessage, PoseMessage, StatsFlag, StatsMessage
from magicam.receiver import Receiver
from magicam.session import Hold, Session
from magicam.takes import (
    JOURNAL_SUFFIX,
    Keyframe,
    Take,
    TakeLibrary,
    TakeRecorder,
    channel_curves,
    default_take_folder,
    drop_frame_from_maya_time_unit,
    fps_from_maya_time_unit,
    keys_for_take,
    next_take_number,
    resample,
    slate_name,
    solver_for,
    stamp_timecode,
)
from magicam.viewfinder import MAX_IMAGE_BYTES, Shot, Viewfinder

log = logging.getLogger("magicam.maya_bridge")

# unita' lineari di Maya -> unita' per metro
UNITS_PER_METER: dict[str, float] = {
    "mm": 1000.0,
    "cm": 100.0,
    "m": 1.0,
    "in": 39.37007874015748,
    "ft": 3.280839895013123,
    "yd": 1.0936132983377078,
}

STATS_PERIOD_S = 0.5
LENS_FROM_MAYA = "maya"  # R5: la focale resta quella messa in Maya (predefinito)
LENS_FROM_PHONE = "phone"  # la focale segue quella dell'iPhone, dal vivo e nelle chiavi
JPEG_QUALITIES = (80, 60, 40)  # la prima che sta nel limite del protocollo
LENS_OPTION_VAR = "magicam_lens_source"  # dove la scelta resta fra una sessione di Maya e l'altra
OLD_APP_NOTICE_S = 5.0  # l'avviso «app vecchia» resta questo tanto dopo l'ultimo pacchetto non firmato
LENS_MM_RANGE = (8.0, 400.0)  # focali che un obiettivo vero puo' avere
CALIBRATE_REFUSAL_SHOWN_S = 3.0  # per quanto le stats dicono al telefono che il Calibrate e' stato rifiutato
TAKES_GROUP = "magicam_takes_grp"
TRANSFORM_CHANNELS = tuple(f"{a}{x}" for a in ("translate", "rotate") for x in "XYZ")
INTERNAL_UNITS_PER_METER = 100.0  # Maya lavora internamente in cm: xform -matrix usa quelli
DEFAULT_TICK_HZ = 60.0


def _cmds() -> Any:
    import maya.cmds as cmds  # import tardivo: il modulo si importa anche fuori da Maya per i test di forma

    return cmds


def load_lens_source() -> str:
    """La scelta salvata nelle preferenze di Maya; «da Maya» se non c'e' o non e' leggibile."""
    value = _cmds().optionVar(q=LENS_OPTION_VAR)  # 0 se la optionVar non esiste
    return LENS_FROM_PHONE if value == LENS_FROM_PHONE else LENS_FROM_MAYA


def save_lens_source(source: str) -> None:
    if source not in (LENS_FROM_MAYA, LENS_FROM_PHONE):
        raise ValueError(f"lens source must be '{LENS_FROM_MAYA}' or '{LENS_FROM_PHONE}', got {source!r}")
    _cmds().optionVar(sv=(LENS_OPTION_VAR, source))


def capture_camera_view(camera: str, max_width: int) -> Callable[[], Shot] | None:
    """Cio' che un pannello visibile mostra guardando da `camera`: qui, nel main thread, si leggono solo i pixel.

    Torna la funzione che ne fa un JPEG largo al massimo `max_width`, da chiamare in un altro thread: usa QImage, che
    non tocca Maya. None se nessun pannello visibile guarda da quella camera."""
    from maya.api import OpenMaya, OpenMayaUI

    cmds = _cmds()
    wanted = (cmds.ls(camera, long=True) or [camera])[0]
    for panel in cmds.getPanel(visiblePanels=True) or []:
        if cmds.getPanel(typeOf=panel) != "modelPanel":
            continue
        cam = cmds.modelPanel(panel, q=True, camera=True)
        nodes = cmds.ls(cam, long=True) or []
        if nodes and cmds.nodeType(nodes[0]) == "camera":
            nodes = cmds.listRelatives(nodes[0], parent=True, fullPath=True) or []
        if not nodes or nodes[0] != wanted:
            continue
        image = OpenMaya.MImage()
        OpenMayaUI.M3dView.getM3dViewFromModelPanel(panel).readColorBuffer(image, True)
        width, height = image.getSize()
        if width <= 0 or height <= 0:
            return None
        rgba = ctypes.string_at(image.pixels(), width * height * 4)  # copia: `image` muore qui
        return lambda: encode_jpeg(rgba, width, height, max_width)
    return None


def encode_jpeg(rgba: bytes, width: int, height: int, max_width: int) -> Shot:
    """Pixel di Maya (RGBA, prima riga in basso) -> JPEG dritto. La qualita' scende finche' l'immagine ci sta."""
    from magicam.ui import qt

    _name, core, gui, _widgets = qt.load()
    image = gui.QImage(rgba, width, height, width * 4, gui.QImage.Format.Format_RGBX8888)
    if width > max_width:
        image = image.scaledToWidth(max_width, core.Qt.TransformationMode.SmoothTransformation)
    image = image.mirrored(False, True)
    data = b""
    for quality in JPEG_QUALITIES:
        buffer = core.QBuffer()
        buffer.open(core.QIODevice.OpenModeFlag.WriteOnly)
        if not image.save(buffer, "JPEG", quality):
            raise RuntimeError("Qt could not write the JPEG")
        data = bytes(buffer.data())
        if len(data) <= MAX_IMAGE_BYTES:
            break
    return data, image.width(), image.height()


def units_per_meter() -> float:
    unit = str(_cmds().currentUnit(q=True, linear=True))
    try:
        return UNITS_PER_METER[unit]
    except KeyError as e:
        raise RuntimeError(f"Maya linear unit not supported: {unit!r}") from e


@dataclass
class TickStats:
    ticks: int = 0
    applied: int = 0  # tick che hanno mosso la camera
    poses: int = 0  # pose passate a sessione e take (tutte quelle accettate)
    last_cost_ms: float = 0.0
    max_cost_ms: float = 0.0
    applied_hz: float = 0.0
    _window: deque[float] = field(default_factory=lambda: deque(maxlen=120), repr=False)

    def note(self, cost_s: float, applied: bool, now: float) -> None:
        self.ticks += 1
        self.last_cost_ms = cost_s * 1000.0
        self.max_cost_ms = max(self.max_cost_ms, self.last_cost_ms)
        if applied:
            self.applied += 1
            self._window.append(now)
            if len(self._window) >= 2:
                span = self._window[-1] - self._window[0]
                self.applied_hz = (len(self._window) - 1) / span if span > 0 else 0.0


class MayaCameraBridge:
    """Collega Receiver -> Session -> camera di Maya, dal main thread."""

    def __init__(
        self,
        session: Session,
        receiver: Receiver,
        camera: str,
        tick_hz: float = DEFAULT_TICK_HZ,
        drive_lens: bool = False,
        on_state_changed: Callable[[], None] | None = None,
    ) -> None:
        self.session = session
        self.receiver = receiver
        self.camera = camera
        self.tick_hz = tick_hz
        # R5. MISURATO prima della cura (test_lens_source): il ponte predefinito scriveva camShape.focalLength a
        # ogni posa, cioe' il telefono decideva l'obiettivo e la focale scelta in Maya dal regista spariva.
        self.drive_lens = drive_lens
        self.on_state_changed = on_state_changed
        self.stats = TickStats()
        self.recorder = TakeRecorder()
        self.take_folder: Path | None = None  # None = accanto alla scena (takes.default_take_folder)
        self.auto_bake = True  # allo stop della take: chiavi sulla camera
        self.refine_take = True  # le chiavi dal solver (solver.py); falso = la camera vista dal vivo
        self.blackbox: BlackBox | None = None  # registrazione grezza, spenta finche' non la si accende dal pannello
        self.last_take_path: Path | None = None
        self.last_bake_keys = 0
        self.advertiser: Advertiser | None = None
        self.advertise = True  # Bonjour, se zeroconf c'e'
        self.link_lost = False  # nessun pacchetto da piu' di STALE_AFTER_S dopo averne ricevuti
        self.live_undo = False  # True = le pose dal vivo entrano nella coda di undo (solo per il contrasto del banco)
        self.rec_plays_timeline = True  # R1: Rec fa partire la timeline (tempo reale, una volta) e lo Stop la ferma
        self.rec_from_range_start = True  # R1: ... dall'inizio del range di playback
        self.fault: str | None = None  # R3: perche' il ponte si e' fermato da solo (None = nessun guasto)
        self.calibrate_refusal = ""  # perche' l'ultimo Calibrate non ha fatto niente: "no_pose", "tracking" o ""
        # mirino sul telefono: spento finche' non lo si accende dal pannello
        self.viewfinder = Viewfinder(lambda width: capture_camera_view(self.camera, width))
        self.rejected_commands = 0  # comandi non validi arrivati al ponte: rifiutati senza fermare niente
        self.last_error: str | None = None  # ultimo errore di una take (salvataggio, bake): lo mostra il pannello
        self.unsaved_take: Take | None = None  # take ferma ma NON salvata (errore): si puo' riprovare
        self.last_take_camera: str | None = None
        self.last_bake_mode = ""
        self._playing_take = False
        self._saved_playback: dict[str, Any] | None = None
        self._unit = INTERNAL_UNITS_PER_METER
        self._ui_unit = 100.0
        self._timer: Any = None
        self._script_job: int | None = None
        self._applied_seq: int | None = None
        self._commands: deque[CommandMessage] = deque()
        self._last_stats_sent = 0.0
        self._calibrate_refused_at: float | None = None
        self.pairing_mode = "code"
        self._secret_path: Path | None = None
        self.slate_scene = ""  # ciak: scena scritta dal regista; vuota = take senza ciak, nome con data e ora
        self._slate: tuple[str, int] | None = None  # scena e numero della take che si sta girando
        self.lens_preset_mm: float | None = None  # obiettivo scelto dal telefono; None = quello vero del telefono
        self._lens_refused_at: float | None = None
        self._stats_seq = 0
        receiver.on_command = self._queue_command  # chiamata nel thread di rete: solo accoda

    # --- ciclo di vita ---------------------------------------------------------------------------------------

    def start(self) -> None:
        cmds = _cmds()
        if not cmds.objExists(self.camera):
            raise RuntimeError(f"camera '{self.camera}' does not exist")
        driven = self.animated_channels(self.camera)
        if driven:
            # R2, MISURATO il 2026-10-16: con le curve sulla camera, +1 fotogramma la riporta sulla curva (32,9 cm)
            raise RuntimeError(
                f"the live camera '{self.camera}' is animated on {', '.join(driven)}: the phone could not drive "
                "it during playback. Use a camera with no keyframes (New button); takes go onto cameras of their own."
            )
        self.fault = None
        self.recover_takes()
        # MISURATO (F1.1-E, Maya 2026): la lista di xform -matrix e' in cm INTERNI qualunque sia l'unita' della
        # scena (-t invece e' in unita' della UI). Il banco a metri lo aveva mostrato: camera mossa di 1/100.
        self._unit = INTERNAL_UNITS_PER_METER
        self._ui_unit = units_per_meter()
        if not self.receiver.running:
            self.receiver.start()
        self._start_timer()
        self._start_scene_watch()
        if self.advertise:
            self.advertiser = Advertiser(self.receiver.port)
            self.advertiser.start()
        log.info("bridge started on %s (%.0f Hz, %s units/m)", self.camera, self.tick_hz, self._unit)

    def stop(self, save_take: bool = True) -> None:
        """Ferma tutto. Una take in corso si salva (e si cuoce se la scena e' sana): chiudere il pannello a meta' take
        prima la perdeva (i campioni restavano in un registratore che nessuno leggeva piu')."""
        self._stop_timer()
        self._stop_scene_watch()
        if save_take and self.recorder.recording:
            self._stop_take_safely(bake=self.fault is None)
        self._end_playback()
        if self.advertiser is not None:
            self.advertiser.stop()
            self.advertiser = None
        self.receiver.stop()
        self.stop_blackbox()

    @property
    def lens_source(self) -> str:
        return LENS_FROM_PHONE if self.drive_lens else LENS_FROM_MAYA

    @lens_source.setter
    def lens_source(self, source: str) -> None:
        if source not in (LENS_FROM_MAYA, LENS_FROM_PHONE):
            raise ValueError(f"lens source must be '{LENS_FROM_MAYA}' or '{LENS_FROM_PHONE}', got {source!r}")
        self.drive_lens = source == LENS_FROM_PHONE
        if not self.drive_lens:
            self.lens_preset_mm = None  # tornati a «da Maya»: il telefono non decide piu' niente

    # --- R3: guasti -------------------------------------------------------------------------------------------

    def _fail(self, reason: str, bake: bool = False) -> None:
        """Ferma il ponte UNA volta, salva la take e lascia scritto perche'. Mai un'eccezione per tick."""
        if self.fault is not None and not self.receiver.running:
            return
        self.fault = reason
        log.error("MagiCAM stopped: %s", reason)
        self._stop_timer()
        self._stop_scene_watch()
        if self.recorder.recording:
            self._stop_take_safely(bake=bake)
        self._end_playback()
        if self.advertiser is not None:
            self.advertiser.stop()
            self.advertiser = None
        self.receiver.stop()
        self.stop_blackbox()
        if self.on_state_changed is not None:
            self.on_state_changed()

    def start_blackbox(self) -> Path:
        """Da qui tutto cio' che il telefono manda finisce in un file accanto alle take."""
        if self.blackbox is None:
            box = BlackBox(new_path(self.take_library().folder))
            self.receiver.on_pose = box.pose
            self.blackbox = box
            log.info("raw recording: %s", box.path)
        return self.blackbox.path

    def stop_blackbox(self) -> Path | None:
        box, self.blackbox = self.blackbox, None
        self.receiver.on_pose = None
        if box is None:
            return None
        try:
            box.close()
        except OSError as e:
            self.last_error = f"raw recording not finished: {e}"
            log.warning(self.last_error)
        return box.path

    def _flush_blackbox(self) -> None:
        """Un disco pieno ferma la scatola nera, mai la ripresa."""
        if self.blackbox is None:
            return
        try:
            self.blackbox.flush()
        except OSError as e:
            self.stop_blackbox()
            self.last_error = f"raw recording stopped: {e}"
            return
        if self.blackbox.full:
            self.stop_blackbox()

    def _start_scene_watch(self) -> None:
        # «deleteAll» scatta prima che una scena nuova o aperta svuoti quella di adesso: la take si salva in tempo
        self._scene_jobs = [
            int(_cmds().scriptJob(event=["deleteAll", self._on_scene_cleared], runOnce=True)),
        ]

    def _stop_scene_watch(self) -> None:
        jobs = getattr(self, "_scene_jobs", [])
        if not jobs:
            return  # niente da togliere: non si interroga Maya (un guasto si deve poter chiudere anche senza)
        cmds = _cmds()
        for job in jobs:
            if cmds.scriptJob(exists=job):
                cmds.scriptJob(kill=job, force=True)
        self._scene_jobs = []

    def _on_scene_cleared(self) -> None:
        self._scene_jobs = []  # runOnce: il job se ne va da solo, non lo si uccide dall'interno della sua chiamata
        self._fail("new scene or scene opened: connection stopped, take saved without keys")

    @staticmethod
    def animated_channels(node: str) -> list[str]:
        """I canali di trasformazione che qualcosa pilota (curve, vincoli, espressioni)."""
        cmds = _cmds()
        out = []
        for ch in TRANSFORM_CHANNELS:
            if cmds.listConnections(f"{node}.{ch}", source=True, destination=False, skipConversionNodes=True):
                out.append(ch)
        return out

    # --- pairing (F4.1) ------------------------------------------------------------------------------------------

    @staticmethod
    def new_token() -> int:
        """Codice a 6 cifre da leggere sul pannello e scrivere sul telefono."""
        return 100000 + secrets.randbelow(900000)

    def require_token(self, token: int | None) -> None:
        """None = chiunque sulla LAN; un intero = solo i mittenti che mandano PING/comandi con quel token."""
        self.receiver.expected_token = token

    # --- abbinamento col QR (firma v3): una scelta; il codice a 6 cifre resta il predefinito --------------------

    def use_qr_pairing(self, path: Path | None = None) -> None:
        """Accende la firma: da qui un'app senza la chiave (anche col codice giusto) e' rifiutata."""
        path = path or secret_store.default_path()
        secret = secret_store.load_or_create(path)
        self.receiver.set_secret(secret, not_before=secret_store.next_session_time(path))
        self._secret_path = path
        self.pairing_mode = "qr"

    def use_code_pairing(self) -> None:
        """Spegne la firma: torna a valere il codice a 6 cifre (o la rete aperta) com'era impostato."""
        self.receiver.set_secret(None)
        self._secret_path = None
        self.pairing_mode = "code"

    def _qr_path(self) -> Path:
        if self._secret_path is None:
            raise RuntimeError("QR pairing is not switched on")
        return self._secret_path

    def pairing_qr(self) -> tuple[list[list[bool]], str]:
        """Il QR e i 26 caratteri, SOLO a richiesta: chi li vede puo' collegarsi. Non si registrano."""
        secret = secret_store.load(self._qr_path())
        if secret is None:
            raise RuntimeError("the key file is gone: make a new key")
        text = signing.secret_to_text(secret)
        return qr.secret_qr(text), text

    def renew_secret(self) -> None:
        """Una chiave nuova: i telefoni collegati con quella di prima vanno ricollegati col QR nuovo."""
        path = self._qr_path()
        self.receiver.set_secret(secret_store.renew(path), not_before=secret_store.next_session_time(path))

    @property
    def old_app_packets(self) -> int:
        """Pacchetti non firmati rifiutati: un'app di prima che prova a collegarsi col QR acceso."""
        return self.receiver.stats.unsigned

    def wrong_key_trying(self, now: float | None = None) -> bool:
        """Un telefono con una chiave che non e' questa (di solito quella di prima di «New key») sta provando ADESSO."""
        last = self.receiver.stats.last_bad_signature_mono
        if self.pairing_mode != "qr" or last is None:
            return False
        return (time.perf_counter() if now is None else now) - last <= OLD_APP_NOTICE_S

    @property
    def keyed_phone_packets(self) -> int:
        """Pacchetti firmati arrivati mentre si abbina col codice: un telefono che ha la chiave del QR."""
        return self.receiver.stats.signed_without_key

    def keyed_phone_trying(self, now: float | None = None) -> bool:
        """Un telefono con la chiave sta provando ADESSO e qui c'e' il codice: i due modi non si parlano."""
        last = self.receiver.stats.last_signed_without_key_mono
        if self.pairing_mode != "code" or last is None:
            return False
        return (time.perf_counter() if now is None else now) - last <= OLD_APP_NOTICE_S

    def old_app_trying(self, now: float | None = None) -> bool:
        """Un'app senza chiave sta provando ADESSO: l'avviso si spegne quando smette. MISURATO prima della cura:
        il contatore non torna a zero, e un solo pacchetto lasciava l'avviso acceso per sempre."""
        last = self.receiver.stats.last_unsigned_mono
        if self.pairing_mode != "qr" or last is None:
            return False
        return (time.perf_counter() if now is None else now) - last <= OLD_APP_NOTICE_S

    def _start_timer(self) -> None:
        try:
            from PySide6.QtCore import Qt, QTimer
        except ImportError:  # Maya 2024
            try:
                from PySide2.QtCore import Qt, QTimer
            except ImportError:
                QTimer = None  # noqa: N806
                Qt = None  # noqa: N806
        if QTimer is not None:
            t = QTimer()
            # MISURATO in Maya 2026 (F1.8): l'enum e' Qt.TimerType, non QTimer.TimerType; PySide2: Qt.PreciseTimer
            precise = getattr(Qt, "TimerType", Qt).PreciseTimer
            t.setTimerType(precise)
            t.timeout.connect(self.tick)
            t.start(round(1000.0 / self.tick_hz))
            self._timer = t
        else:
            # ripiego: idle event. Gira piu' spesso del necessario; il tick scarta le pose gia' applicate.
            self._script_job = int(_cmds().scriptJob(event=["idle", self.tick]))

    def _stop_timer(self) -> None:
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        if self._script_job is not None:
            cmds = _cmds()
            if cmds.scriptJob(exists=self._script_job):
                cmds.scriptJob(kill=self._script_job, force=True)
            self._script_job = None

    # --- il tick (main thread) -------------------------------------------------------------------------------

    def tick(self) -> None:
        t0 = time.perf_counter()
        applied = False
        try:
            cmds = _cmds()
            if not cmds.objExists(self.camera):
                # R3, MISURATO prima della cura: 59 eccezioni in 1 s, una per tick, e il pannello diceva «dal vivo»
                self._fail(f"camera '{self.camera}' no longer exists: take saved without keys")
                return
            if self.receiver.fault is not None:
                # il thread di rete si e' fermato da solo: senza questo il pannello direbbe solo «connessione persa»
                self._fail(f"network receiver stopped: {self.receiver.fault}", bake=True)
                return
            self._drain_commands()
            if self._playing_take and self.recorder.recording and not cmds.play(q=True, state=True):
                # R1: il playback e' finito (fine del range) o il regista l'ha fermato: fine della take
                self._stop_take_safely(bake=True)
            pending = self.receiver.drain_recent()
            if pending:
                # ogni posa passa da sessione (filtro a dt regolare) e take; la camera prende solo l'ultima.
                # R1: il fotogramma a video va all'ULTIMA posa del tick, quella che la camera prende davvero.
                # MISURATO (banco del 2026-10-16): una testina spostata A MANO durante la take (37 -> 100) veniva
                # presa per un playback e 2 s di moto finivano stesi su 64 fotogrammi. Il fotogramma conta solo
                # mentre Maya sta davvero riproducendo.
                playing = self.recorder.recording and bool(cmds.play(q=True, state=True))
                frame = float(cmds.currentTime(q=True)) if playing else None
                last_cam = None
                msg = pending[-1]
                for j, raw in enumerate(pending):
                    msg = self._with_lens(raw)
                    cam = self.session.update(msg)
                    s = self.session
                    shown = frame if j == len(pending) - 1 else None
                    self.recorder.add(msg, cam, shown, s.raw_camera, s.segment, s.cut)
                    if cam is not None:
                        last_cam = cam
                # `msg` e' l'ultima posa CON l'obiettivo scelto. MISURATO in Maya 2026 prima della cura: qui si
                # riprendeva la posa grezza, e con 50 mm scelti la take era a 50 ma la camera dal vivo restava a 27,06.
                self._applied_seq = msg.seq
                self.stats.poses += len(pending)
                if last_cam is not None:
                    self._apply(last_cam, msg)
                    applied = True
            st = self.receiver.stats
            self.link_lost = st.last_recv_mono is not None and st.is_stale(time.perf_counter())
            self._maybe_send_stats()
            self._flush_blackbox()
            self.viewfinder.tick(self.receiver, time.perf_counter())
        except Exception as e:  # R3: un guasto ferma il ponte una volta, non un errore per tick
            log.exception("tick")
            self._fail(f"error in the tick: {e}")
        finally:
            self.stats.note(time.perf_counter() - t0, applied, time.perf_counter())

    def _apply(self, cam: Transform, msg: PoseMessage) -> None:
        cmds = _cmds()
        # Le pose dal vivo NON entrano nella coda di undo (60 al secondo, e con la coda infinita del Maya
        # dell'utente — misurata il 2026-10-15 — erano 36000 voci in dieci minuti): stateWithoutFlush spegne la
        # registrazione senza buttare cio' che l'artista ha gia' in coda. `live_undo=True` solo per il contrasto.
        if not self.live_undo:
            cmds.undoInfo(stateWithoutFlush=False)
        try:
            cmds.xform(self.camera, ws=True, matrix=to_maya_matrix(cam, self._unit))
            if self.drive_lens and msg.focal_px > 0 and msg.image_w > 0:
                shape = self._shape()
                if shape is not None:
                    hfa_in = float(cmds.getAttr(f"{shape}.horizontalFilmAperture"))
                    focal_mm = msg.focal_px * hfa_in * 25.4 / msg.image_w
                    cmds.setAttr(f"{shape}.focalLength", focal_mm)
        finally:
            if not self.live_undo:
                cmds.undoInfo(stateWithoutFlush=True)

    def _shape(self) -> str | None:
        cmds = _cmds()
        shapes = cmds.listRelatives(self.camera, shapes=True, type="camera") or []
        return str(shapes[0]) if shapes else None

    # --- comandi (dal telefono, dalla UI) ----------------------------------------------------------------------

    def _queue_command(self, msg: CommandMessage, addr: tuple[str, int]) -> None:
        self._commands.append(msg)

    def _drain_commands(self) -> None:
        while self._commands:
            msg = self._commands.popleft()
            self.handle_command(msg.cmd, msg.value)

    def handle_command(self, cmd: Command, value: float = 0.0) -> None:
        if cmd is Command.CALIBRATE:
            self.calibrate()
        elif cmd is Command.RECENTER:
            self.session.recenter()
        elif cmd is Command.FREEZE:
            self.session.freeze()
        elif cmd is Command.UNFREEZE:
            self.session.unfreeze()
        elif cmd is Command.LENS_SET:
            self._set_lens_preset(value)
        elif cmd is Command.SCALE_SET:
            try:
                self.session.set_scale(value)
            except ValueError as e:  # un valore sbagliato non ferma il ponte ne' la take
                self.rejected_commands += 1
                log.warning("command refused: %s", e)
        elif cmd is Command.REC_START:
            if not self.recorder.recording:
                self.start_take()
        elif cmd is Command.REC_STOP:
            if self.recorder.recording:
                self._stop_take_safely(bake=True)
        elif cmd is Command.PING:
            pass
        if self.on_state_changed is not None:
            self.on_state_changed()

    def calibrate(self) -> bool:
        """La posa ATTUALE del telefono si lega alla posa ATTUALE della camera di Maya."""
        latest = self.receiver.latest()
        if latest is None:
            self.calibrate_refusal = "no_pose"
            self._calibrate_refused_at = time.perf_counter()
            log.warning("calibrate: no pose from the phone")
            return False
        msg, _ = latest
        if not msg.tracking_ok:
            # MISURATO prima della cura (test D): si calibrava su una posa con tracking LIMITED, cioe' su una
            # posizione del telefono che ARKit stesso dichiara inaffidabile
            self.calibrate_refusal = "tracking"
            self._calibrate_refused_at = time.perf_counter()
            log.warning("calibrate: tracking is %s, not calibrating on it", msg.tracking_state.name)
            return False
        self.calibrate_refusal = ""
        self._calibrate_refused_at = None
        camera = self.camera_world()
        self.session.calibrate(Transform(msg.pos, msg.quat), camera)
        if self.blackbox is not None:
            self.blackbox.calibrated(msg, camera)
        return True

    # --- take (F3) ------------------------------------------------------------------------------------------------

    def scene_fps(self) -> float:
        return fps_from_maya_time_unit(str(_cmds().currentUnit(q=True, time=True)))

    def take_library(self) -> TakeLibrary:
        folder = self.take_folder
        if folder is None:
            scene = _cmds().file(q=True, sceneName=True) or None
            folder = default_take_folder(scene)
        return TakeLibrary(folder)

    def start_take(self, name: str = "") -> None:
        cmds = _cmds()
        self.last_error = None
        if self.rec_plays_timeline:
            self._begin_playback()
        stamp = datetime.now().strftime("take_%Y%m%d_%H%M%S")
        self._slate = None
        scene = self.slate_scene.strip()
        if scene and not name:  # un nome scritto a mano vince sul ciak
            try:
                number = next_take_number(self.take_library(), scene)
                name = slate_name(scene, number)
                self._slate = (scene, number)
            except Exception:  # il ciak e' un di piu': si gira comunque, col nome a data e ora
                log.exception("slate")
        journal = None
        try:  # la take si scrive mentre si gira: se Maya muore, al prossimo Start si ritrova
            journal = self.take_library().folder / f"{name or stamp}{JOURNAL_SUFFIX}"
        except Exception:
            log.exception("take journal")
        slate = {"scene": self._slate[0], "take_number": self._slate[1]} if self._slate else None
        self.recorder.start(name or stamp, frame=float(cmds.currentTime(q=True)), journal=journal, extra=slate)
        log.info("take '%s': recording from frame %s", self.recorder.name, self.recorder.rec_frame)

    def stop_take(self, bake: bool | None = None) -> Path:
        """Ferma, salva la take GREZZA (atomico, mai sovrascrive) e, se auto_bake, la cuoce su una camera NUOVA.

        Il salvataggio viene prima di tutto: se poi il bake fallisce, la take e' gia' su disco. Se fallisce il
        salvataggio, la take resta in `unsaved_take` (si puo' riprovare con `save_unsaved_take`)."""
        cmds = _cmds()
        self._end_playback()
        take = self.recorder.stop(
            {
                "scene": cmds.file(q=True, sceneName=True) or "",
                "scene_fps": self.scene_fps(),
                "units_per_meter": self._unit,
                "camera": self.camera,
                "scale": self.session.scale,
                **({"scene": self._slate[0], "take_number": self._slate[1]} if self._slate else {}),
            }
        )
        self.unsaved_take = take
        try:
            # fotogrammi e timecode delle chiavi: dalla timeline di Maya, non da un timecode di set
            unit = str(cmds.currentUnit(q=True, time=True))
            stamp_timecode(
                take,
                fps_from_maya_time_unit(unit),
                drop_frame_from_maya_time_unit(unit),
                fallback_start=round(float(cmds.currentTime(q=True))),
            )
        except Exception:  # il timecode e' un di piu': la take si salva comunque
            log.exception("timecode of take '%s'", take.name)
        path = self.take_library().save(take)
        self.unsaved_take = None
        self.recorder.discard_journal()
        self.last_take_path = path
        log.info("take '%s': %d samples, %.2f s -> %s", take.name, len(take.samples), take.duration, path)
        if self.auto_bake if bake is None else bake:
            self.last_bake_keys = self.bake_take(take)
        return path

    def mark_last_take(self, verdict: str) -> None:
        """«good», «discard» o «» sull'ultima take salvata. Scartare marca: il file resta dov'e'."""
        if self.last_take_path is None:
            raise RuntimeError("no take has been saved yet")
        self.take_library().mark(self.last_take_path, verdict)

    def recover_takes(self) -> None:
        """Riprese interrotte da un Maya morto: diventano take. Il pannello mostra le due liste."""
        self.recovered_takes: list[Path] = []
        self.unrecovered_takes: list[Path] = []
        try:
            library = self.take_library()
            self.recovered_takes = library.recover_unfinished()
            self.unrecovered_takes = list(library.unrecovered)
            for path in self.recovered_takes:
                log.warning("recovered an unfinished take: %s", path)
        except Exception:
            log.exception("recovering unfinished takes")

    def save_unsaved_take(self) -> Path | None:
        if self.unsaved_take is None:
            return None
        path = self.take_library().save(self.unsaved_take)
        self.unsaved_take = None
        self.recorder.discard_journal()  # MISURATO prima della cura: restava, e allo Start dopo nasceva una take doppia
        self.last_take_path = path
        return path

    def _stop_take_safely(self, bake: bool) -> Path | None:
        """Stop da telefono, da fine playback, da guasto: l'errore si scrive in `last_error`, non si perde nel log."""
        try:
            return self.stop_take(bake=bake and self.auto_bake)
        except Exception as e:  # lo stop non deve mai lasciare una take senza traccia
            self.last_error = f"take: {e}"
            log.exception("stopping the take")
            if self.recorder.recording:
                self.recorder.recording = False
            return None
        finally:
            if self.on_state_changed is not None:
                self.on_state_changed()

    # --- R1: playback durante la take ------------------------------------------------------------------------

    def _begin_playback(self) -> None:
        """Playback in tempo reale, una volta, dall'inizio del range. MISURATO in Maya 2026: `play` torna in 2 ms e
        il timer del ponte scatta una volta per fotogramma; con `playbackSpeed=0` (il «tutti i fotogrammi» della
        scena dell'utente) il playback non e' a tempo reale, quindi si mette 1 e alla fine si rimette com'era."""
        cmds = _cmds()
        self._saved_playback = {
            "loop": cmds.playbackOptions(q=True, loop=True),
            "playbackSpeed": cmds.playbackOptions(q=True, playbackSpeed=True),
        }
        cmds.playbackOptions(loop="once", playbackSpeed=1.0)
        if self.rec_from_range_start:
            cmds.currentTime(cmds.playbackOptions(q=True, minTime=True))
        cmds.play(forward=True, state=True)
        self._playing_take = True

    def _end_playback(self) -> None:
        if not self._playing_take and self._saved_playback is None:
            return
        cmds = _cmds()
        if self._playing_take and cmds.play(q=True, state=True):
            cmds.play(state=False)
        self._playing_take = False
        if self._saved_playback is not None:
            cmds.playbackOptions(**self._saved_playback)
            self._saved_playback = None

    def take_camera(self, take: Take) -> str:
        """R2: una camera NUOVA per la take, copia della camera dal vivo (obiettivo, dorso), figlia del gruppo delle
        take a origine e scala 1: i valori cotti sono nel mondo, e una camera dal vivo dentro un rig non li falsa."""
        cmds = _cmds()
        if not cmds.objExists(TAKES_GROUP):
            cmds.group(empty=True, name=TAKES_GROUP, world=True)
        safe = "".join(c if c.isalnum() or c == "_" else "_" for c in take.name).strip("_") or "take"
        if safe[0].isdigit():
            safe = f"take_{safe}"
        dup = cmds.duplicate(self.camera, name=f"{safe}_cam", returnRootsOnly=True, inputConnections=False)[0]
        for ch in (*TRANSFORM_CHANNELS, "scaleX", "scaleY", "scaleZ"):
            cmds.setAttr(f"{dup}.{ch}", lock=False)
        extra = [
            c for c in (cmds.listRelatives(dup, children=True, fullPath=True) or []) if cmds.nodeType(c) != "camera"
        ]
        if extra:
            cmds.delete(extra)
        dup = cmds.parent(dup, TAKES_GROUP)[0]
        cmds.setAttr(f"{dup}.scale", 1, 1, 1, type="double3")
        return str(dup)

    def bake_take(
        self, take: Take, camera: str | None = None, fps: float | None = None, start_frame: int | None = None
    ) -> int:
        """Una chiave per fotogramma in un solo blocco di undo. Torna quante.

        Senza `camera`, su una camera NUOVA (R2, `take_camera`). Fotogrammi: quelli che la timeline ha mostrato
        durante la take (R1), altrimenti dal fotogramma del Rec; `start_frame` li forza «a tempo» da li'."""
        cmds = _cmds()
        fps = fps or self.scene_fps()
        if start_frame is not None:
            keys, mode = resample(take, fps, start_frame, solver_for(take) if self.refine_take else None), "tempo"
        else:
            start = round(float(cmds.currentTime(q=True)))
            keys, mode = keys_for_take(take, fps, fallback_start=start, refine=self.refine_take)
        if not keys:
            return 0
        cmds.undoInfo(openChunk=True, chunkName="MagiCAM take")
        try:
            cam = camera or self.take_camera(take)
            n = self._bake_keys(take, keys, cam)
        finally:
            cmds.undoInfo(closeChunk=True)
        self.last_take_camera = cam
        self.last_bake_mode = mode
        log.info("take '%s': %d keys (%s) on %s, frames %d-%d", take.name, n, mode, cam, keys[0].frame, keys[-1].frame)
        return n

    def _bake_keys(self, take: Take, keys: list[Keyframe], cam: str) -> int:
        cmds = _cmds()
        if not cmds.objExists(cam):
            raise RuntimeError(f"camera '{cam}' does not exist")
        shapes = cmds.listRelatives(cam, shapes=True, type="camera") or []
        shape = str(shapes[0]) if shapes else None
        hfa_in = float(cmds.getAttr(f"{shape}.horizontalFilmAperture")) if shape else 0.0
        image_w = next((s.image_w for s in take.samples if s.image_w > 0), 0)
        focal_scale = (hfa_in * 25.4 / image_w) if (self.drive_lens and shape and image_w > 0) else None
        rotate_order = int(cmds.getAttr(f"{cam}.rotateOrder"))
        curves = channel_curves(keys, self._unit, focal_scale)
        if rotate_order != 0:
            curves = self._reorder_euler(curves, rotate_order)
        # Le chiavi si scrivono IN BLOCCO con l'API (MFnAnimCurve.addKeys): il primo bake faceva xform + setKeyframe
        # per fotogramma e su 14401 chiavi non finiva piu' (F4.5, 2026-10-15). Le curve NUOVE nascono dentro il
        # blocco di undo del chiamante (createNode + connectAttr), quindi l'undo le toglie con tutte le chiavi; su una
        # curva che esisteva gia' le chiavi aggiunte dall'API NON sono annullabili: lo si dice nel log.
        for attr, values in curves.items():
            node, plug = (shape, "focalLength") if attr == "focalLength" else (cam, attr)
            if node is None:
                continue
            self._write_curve(f"{node}.{plug}", attr, [k.frame for k in keys], values)
        return len(keys)

    @staticmethod
    def _reorder_euler(curves: dict[str, list[float]], rotate_order: int) -> dict[str, list[float]]:
        """Da XYZ (gradi) all'ordine di rotazione della camera, con l'API; poi di nuovo continui."""
        import maya.api.OpenMaya as om  # noqa: N813 - alias di uso comune in Maya

        from magicam.takes import euler_unwrap_deg

        rx, ry, rz = curves["rotateX"], curves["rotateY"], curves["rotateZ"]
        out_x: list[float] = []
        out_y: list[float] = []
        out_z: list[float] = []
        for x, y, z in zip(rx, ry, rz, strict=True):
            e = om.MEulerRotation(math.radians(x), math.radians(y), math.radians(z), om.MEulerRotation.kXYZ)
            r = e.reorder(rotate_order)
            out_x.append(math.degrees(r.x))
            out_y.append(math.degrees(r.y))
            out_z.append(math.degrees(r.z))
        new = dict(curves)
        new["rotateX"], new["rotateY"], new["rotateZ"] = (
            euler_unwrap_deg(out_x),
            euler_unwrap_deg(out_y),
            euler_unwrap_deg(out_z),
        )
        return new

    def _write_curve(self, plug_name: str, attr: str, frames: list[int], values: list[float]) -> None:
        import maya.api.OpenMaya as om  # noqa: N813 - alias di uso comune in Maya
        import maya.api.OpenMayaAnim as oma  # noqa: N813

        cmds = _cmds()
        sel = om.MSelectionList()
        sel.add(plug_name)
        plug = sel.getPlug(0)
        if plug.isDestination:
            src = plug.source().node()
            if not src.hasFn(om.MFn.kAnimCurve):
                raise RuntimeError(
                    f"{plug_name} is driven by a node that is not an animation curve: not baking onto it"
                )
            fn = oma.MFnAnimCurve(src)
            log.warning("%s: existing curve, the keys added to it cannot be undone", plug_name)
        else:
            curve_type = (
                "animCurveTA"
                if attr.startswith("rotate")
                else "animCurveTL"
                if attr.startswith("translate")
                else "animCurveTU"
            )
            node = cmds.createNode(curve_type, name=f"{plug_name.replace('.', '_')}_magicam")
            cmds.connectAttr(f"{node}.output", plug_name)
            sel2 = om.MSelectionList()
            sel2.add(node)
            fn = oma.MFnAnimCurve(sel2.getDependNode(0))
        unit = om.MTime.uiUnit()
        times = om.MTimeArray([om.MTime(float(f), unit) for f in frames])
        if attr.startswith("rotate"):
            vals = om.MDoubleArray([math.radians(v) for v in values])  # animCurveTA: radianti interni
        else:
            vals = om.MDoubleArray(values)
        fn.addKeys(times, vals, oma.MFnAnimCurve.kTangentGlobal, oma.MFnAnimCurve.kTangentGlobal, True)

    def camera_world(self) -> Transform:
        m = list(_cmds().xform(self.camera, q=True, ws=True, matrix=True))
        return from_maya_matrix(m, self._unit)

    # --- stats verso il telefono ---------------------------------------------------------------------------------

    def _set_lens_preset(self, mm: float) -> None:
        """Obiettivo scelto dal telefono. R5 resta: passa solo se il regista ha messo «Lens: from the phone»."""
        lo, hi = LENS_MM_RANGE
        ok = self.drive_lens and (mm == 0.0 or lo <= mm <= hi)  # un NaN non passa nessuno dei due confronti
        if not ok:
            self.rejected_commands += 1
            self._lens_refused_at = time.perf_counter()
            log.warning("lens %r from the phone refused (lens source: %s)", mm, self.lens_source)
            return
        self._lens_refused_at = None
        self.lens_preset_mm = None if mm == 0.0 else float(mm)

    def _with_lens(self, msg: PoseMessage) -> PoseMessage:
        """La posa con la focale dell'obiettivo scelto, se ce n'e' uno: camera dal vivo e take dicono lo stesso."""
        if not self.drive_lens or self.lens_preset_mm is None or msg.image_w <= 0:
            return msg
        shape = self._shape()
        if shape is None:
            return msg
        hfa_in = float(_cmds().getAttr(f"{shape}.horizontalFilmAperture"))
        if hfa_in <= 0.0:
            return msg
        return replace(msg, focal_px=self.lens_preset_mm * msg.image_w / (hfa_in * 25.4))

    def _maybe_send_stats(self) -> None:
        now = time.perf_counter()
        if now - self._last_stats_sent < STATS_PERIOD_S:
            return
        self._last_stats_sent = now
        st = self.receiver.stats
        flags = self._stats_flags(now)
        self._stats_seq += 1
        msg = StatsMessage(self._stats_seq, now, st.received, st.lost, st.latency_ms, flags)
        self.receiver.send_to_sender(protocol.pack_stats(msg))

    def _stats_flags(self, now: float | None = None) -> int:
        now = time.perf_counter() if now is None else now
        s = self.session.state()
        flags = 0
        if s.calibrated:
            flags |= StatsFlag.CALIBRATED
        if s.frozen:
            flags |= StatsFlag.FROZEN
        if self.recorder.recording:
            flags |= StatsFlag.RECORDING
        if s.hold is Hold.TRACKING:
            flags |= StatsFlag.TRACKING_BAD
        if self._calibrate_refused_at is not None and now - self._calibrate_refused_at <= CALIBRATE_REFUSAL_SHOWN_S:
            flags |= StatsFlag.CALIBRATE_REFUSED
        if self._lens_refused_at is not None and now - self._lens_refused_at <= CALIBRATE_REFUSAL_SHOWN_S:
            flags |= StatsFlag.LENS_REFUSED
        return flags
