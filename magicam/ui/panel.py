"""Pannello MagiCAM dentro Maya.

Uso in Maya (o dal pulsante della shelf, vedi `magicam.ui.shelf`):
    from magicam.ui.panel import show
    panel = show(camera="magicam_cam1", port=9000)
Ogni pulsante chiama una funzione di `MayaCameraBridge`/`Session` che ha il suo test fuori da Maya: il pannello
non decide niente, mostra lo stato VERO (contatori del ricevitore, flag della sessione, tick del bridge).
"""

from __future__ import annotations

import contextlib
import logging
import socket
import time
from collections import deque
from typing import Any

from magicam.maya_bridge import (
    LENS_FROM_MAYA,
    LENS_FROM_PHONE,
    MayaCameraBridge,
    load_lens_source,
    save_lens_source,
)
from magicam.receiver import Receiver
from magicam.session import Session
from magicam.ui import qt
from magicam.ui import text as T  # noqa: N812 - i testi del pannello, in inglese, provati fuori da Maya
from magicam.ui.text import AMBER, RED, TEAL

log = logging.getLogger("magicam.ui")

# PySide6 in Maya 2025/2026, PySide2 in Maya 2024 (scritto, NON provato in un 2024 vero): vedi magicam/ui/qt.py
_QT = qt.load()
QT_BINDING: str = _QT[0]
QtCore: Any = _QT[1]
QtGui: Any = _QT[2]
QtWidgets: Any = _QT[3]

_PANEL: MagiCamPanel | None = None

DEFAULT_CAMERA = "magicam_live"  # R2: la camera che il telefono muove; le take vanno su camere loro
_BUILTIN_CAMERAS = {"persp", "top", "front", "side"}

_STYLE = f"""
QDialog#MagiCamPanel {{ background: #23272c; }}
QLabel {{ color: #d6dade; }}
QGroupBox {{
    color: #9aa3ad; font-weight: bold; border: 1px solid #3a4048; border-radius: 6px;
    margin-top: 14px; padding: 10px 8px 8px 8px;
}}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; }}
QPushButton {{
    background: #353b42; color: #e6e9ec; border: 1px solid #454c55; border-radius: 5px; padding: 6px 10px;
}}
QPushButton:hover {{ background: #3f464e; }}
QPushButton:disabled {{ color: #6b7280; background: #2c3136; }}
QPushButton#primary {{ background: #17736c; border-color: {TEAL}; font-weight: bold; padding: 8px; }}
QPushButton#primary:hover {{ background: #1b8a81; }}
QPushButton#danger {{ background: #7a2a24; border-color: {RED}; font-weight: bold; padding: 8px; }}
QPushButton#rec {{ background: #3a2b2b; border-color: #6e3a36; font-weight: bold; }}
QPushButton#recOn {{ background: {RED}; border-color: #ff8a7f; color: white; font-weight: bold; }}
QPushButton#frozen {{ background: #6b4a16; border-color: {AMBER}; }}
QLabel#title {{ color: white; font-size: 17px; font-weight: bold; }}
QLabel#pill {{ border-radius: 9px; padding: 3px 10px; font-weight: bold; color: #111; }}
QLabel#code {{
    color: {TEAL}; font-family: Consolas, monospace; font-size: 20px; font-weight: bold; letter-spacing: 2px;
}}
QLabel#ip {{ color: white; font-family: Consolas, monospace; font-size: 14px; }}
QLabel#statValue {{ color: white; font-family: Consolas, monospace; font-size: 13px; }}
QLabel#statName {{ color: #8b949e; }}
QLabel#hint {{ color: #8b949e; }}
"""


def _maya_main_window() -> Any:
    try:
        from maya import OpenMayaUI

        ptr = OpenMayaUI.MQtUtil.mainWindow()
        return qt.wrap_instance(QT_BINDING)(int(ptr), QtWidgets.QWidget) if ptr else None
    except ImportError:
        return None


def local_ipv4() -> list[str]:
    """Gli IPv4 di questo PC da scrivere sul telefono: prima le reti di casa (192.168/10/172.16-31), mai il loopback.

    La via che il sistema usa davvero verso la LAN viene per prima (socket UDP «connesso», nessun pacchetto spedito).
    """
    found: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.168.1.1", 9))
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = str(info[4][0])
            if ip not in found:
                found.append(ip)
    except OSError:
        pass

    def rank(ip: str) -> int:
        if ip.startswith("192.168."):
            return 0
        if ip.startswith("10."):
            return 1
        if ip.startswith("172."):
            return 2
        return 3

    out = [ip for ip in found if not ip.startswith("127.") and not ip.startswith("169.254.")]
    return sorted(out, key=lambda ip: (rank(ip), out.index(ip)))


def scene_cameras() -> list[str]:
    """Le camere della scena (transform), quelle di MagiCAM prima, senza le quattro di sistema."""
    try:
        import maya.cmds as cmds
    except ImportError:
        return []
    shapes = cmds.ls(type="camera", long=False) or []
    names: list[str] = []
    for sh in shapes:
        parents = cmds.listRelatives(sh, parent=True) or []
        if parents and parents[0] not in _BUILTIN_CAMERAS and parents[0] not in names:
            names.append(parents[0])
    return sorted(names, key=lambda n: (not n.startswith("magicam"), n.lower()))


def create_camera(name: str = DEFAULT_CAMERA) -> str:
    """Crea una camera MagiCAM a 1,6 m d'altezza (unita' della scena) e restituisce il nome del transform."""
    import maya.cmds as cmds

    from magicam.maya_bridge import units_per_meter

    cam = cmds.camera(name=name)[0]
    if cam != name and not cmds.objExists(name):
        cam = cmds.rename(cam, name)
    upm = units_per_meter()
    cmds.xform(cam, ws=True, t=(0.0, 1.6 * upm, 4.0 * upm))
    return str(cam)


class MagiCamPanel(QtWidgets.QDialog):  # type: ignore[misc]
    def __init__(self, camera: str, port: int, parent: Any = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(T.WINDOW_TITLE)
        self.setObjectName("MagiCamPanel")
        self.setStyleSheet(_STYLE)
        self.setMinimumWidth(420)
        self.session = Session()
        self.receiver = Receiver(port=port)
        self.bridge = MayaCameraBridge(self.session, self.receiver, camera, on_state_changed=self.refresh)
        self._rate: deque[tuple[float, int]] = deque(maxlen=8)  # (perf_counter, ricevute) per i Hz veri
        self._showing_recording = False  # la riga della take dice «recording…»: un flag, non il testo a video
        self._build(camera, port)
        self._poll = QtCore.QTimer(self)
        self._poll.timeout.connect(self.refresh)
        self._poll.timeout.connect(self._show_viewfinder_fault)
        self._poll.start(250)
        self.refresh()

    # --- costruzione -------------------------------------------------------------------------------------------

    def _build(self, camera: str, port: int) -> None:
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(6)

        head = QtWidgets.QHBoxLayout()
        icon = QtWidgets.QLabel()
        icon_path = _icon_path()
        if icon_path:
            icon.setPixmap(QtGui.QIcon(icon_path).pixmap(28, 28))
        head.addWidget(icon)
        title = QtWidgets.QLabel(T.WINDOW_TITLE)
        title.setObjectName("title")
        head.addWidget(title)
        head.addStretch(1)
        self.pill = QtWidgets.QLabel("")
        self.pill.setWordWrap(True)  # un guasto lungo va a capo invece di allargare la finestra
        self.pill.setMaximumWidth(300)
        self.pill.setObjectName("pill")
        head.addWidget(self.pill)
        lay.addLayout(head)

        # --- collegamento ---
        box = QtWidgets.QGroupBox(T.GROUP_CONNECTION)
        form = QtWidgets.QGridLayout(box)
        form.setColumnStretch(1, 1)

        form.addWidget(QtWidgets.QLabel(T.LABEL_CAMERA), 0, 0)
        self.camera_combo = QtWidgets.QComboBox()
        self.camera_combo.setEditable(True)
        self.camera_combo.setToolTip(T.TIP_CAMERA)
        form.addWidget(self.camera_combo, 0, 1)
        cam_btns = QtWidgets.QHBoxLayout()
        self.new_cam_btn = QtWidgets.QPushButton(T.BTN_NEW_CAMERA)
        self.new_cam_btn.setToolTip(T.TIP_NEW_CAMERA)
        self.new_cam_btn.clicked.connect(self._new_camera)
        self.look_btn = QtWidgets.QPushButton(T.BTN_LOOK)
        self.look_btn.setToolTip(T.TIP_LOOK)
        self.look_btn.clicked.connect(self._look_through)
        cam_btns.addWidget(self.new_cam_btn)
        cam_btns.addWidget(self.look_btn)
        form.addLayout(cam_btns, 0, 2)
        self._fill_cameras(camera)

        form.addWidget(QtWidgets.QLabel(T.LABEL_IP), 1, 0)
        ips = local_ipv4()
        self.ip_label = QtWidgets.QLabel("  ·  ".join(ips) if ips else T.NO_NETWORK)
        self.ip_label.setObjectName("ip")
        self.ip_label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        self.ip_label.setToolTip(T.TIP_IP)
        form.addWidget(self.ip_label, 1, 1)
        self.port_spin = QtWidgets.QSpinBox()
        self.port_spin.setRange(1024, 65535)
        self.port_spin.setValue(port)
        self.port_spin.setPrefix(T.PORT_PREFIX)
        form.addWidget(self.port_spin, 1, 2)

        form.addWidget(QtWidgets.QLabel(T.LABEL_CODE), 2, 0)
        self.token_label = QtWidgets.QLabel("")
        self.token_label.setObjectName("code")
        self.token_label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addWidget(self.token_label, 2, 1)
        code_btns = QtWidgets.QHBoxLayout()
        self.token_btn = QtWidgets.QPushButton(T.BTN_NEW_CODE)
        self.token_btn.clicked.connect(self._new_token)
        self.pair_chk = QtWidgets.QCheckBox(T.CHK_PAIRING)
        self.pair_chk.setChecked(True)
        self.pair_chk.setToolTip(T.TIP_PAIRING)
        self.pair_chk.toggled.connect(self._apply_pairing)
        code_btns.addWidget(self.pair_chk)
        code_btns.addWidget(self.token_btn)
        form.addLayout(code_btns, 2, 2)
        # firma v3: una scelta. Il codice a 6 cifre resta il predefinito finche' il QR non e' provato su un iPhone.
        qr_row = QtWidgets.QHBoxLayout()
        self.pair_mode = QtWidgets.QComboBox()
        self.pair_mode.addItems(list(T.PAIRING_MODES))
        self.pair_mode.setToolTip(T.TIP_PAIRING_MODE)
        self.pair_mode.currentIndexChanged.connect(self._set_pairing_mode)
        qr_row.addWidget(self.pair_mode, 1)
        self.qr_btn = QtWidgets.QPushButton(T.BTN_SHOW_QR)
        self.qr_btn.clicked.connect(self._show_qr)
        self.new_key_btn = QtWidgets.QPushButton(T.BTN_NEW_KEY)
        self.new_key_btn.clicked.connect(self._new_key)
        for btn in (self.qr_btn, self.new_key_btn):
            btn.setVisible(False)
            qr_row.addWidget(btn)
        form.addLayout(qr_row, 3, 1, 1, 2)
        self._token = MayaCameraBridge.new_token()
        self._apply_pairing(True)

        self.start_btn = QtWidgets.QPushButton(T.BTN_START)
        self.start_btn.setObjectName("primary")
        self.start_btn.clicked.connect(self._toggle)
        form.addWidget(self.start_btn, 3, 0, 1, 3)
        lay.addWidget(box)

        # --- camera ---
        box = QtWidgets.QGroupBox(T.GROUP_CAMERA)
        grid = QtWidgets.QGridLayout(box)
        self.calib_btn = QtWidgets.QPushButton(T.BTN_CALIBRATE)
        self.calib_btn.setToolTip(T.TIP_CALIBRATE)
        self.calib_btn.clicked.connect(self._calibrate)
        self.recenter_btn = QtWidgets.QPushButton(T.BTN_RECENTER)
        self.recenter_btn.setToolTip(T.TIP_RECENTER)
        self.recenter_btn.clicked.connect(self._recenter)
        self.freeze_btn = QtWidgets.QPushButton(T.BTN_FREEZE)
        self.freeze_btn.setToolTip(T.TIP_FREEZE)
        self.freeze_btn.clicked.connect(self._toggle_freeze)
        grid.addWidget(self.calib_btn, 0, 0)
        grid.addWidget(self.recenter_btn, 0, 1)
        grid.addWidget(self.freeze_btn, 0, 2)

        grid.addWidget(QtWidgets.QLabel(T.LABEL_SCALE), 1, 0)
        self.scale_spin = QtWidgets.QDoubleSpinBox()
        self.scale_spin.setRange(0.01, 100.0)
        self.scale_spin.setDecimals(2)
        self.scale_spin.setSingleStep(0.1)
        self.scale_spin.setValue(1.0)
        self.scale_spin.setSuffix(" ×")
        self.scale_spin.setToolTip(T.TIP_SCALE)
        self.scale_spin.valueChanged.connect(self._set_scale)
        grid.addWidget(self.scale_spin, 1, 1)
        self.filter_chk = QtWidgets.QCheckBox(T.CHK_FILTER)
        self.filter_chk.setChecked(True)
        self.filter_chk.toggled.connect(self._set_filter)
        grid.addWidget(self.filter_chk, 1, 2)
        self.lock_h = QtWidgets.QCheckBox(T.CHK_LOCK_HEIGHT)
        self.lock_h.toggled.connect(lambda v: setattr(self.session.locks, "height", bool(v)))
        self.lock_d = QtWidgets.QCheckBox(T.CHK_LOCK_DOLLY)
        self.lock_d.toggled.connect(lambda v: setattr(self.session.locks, "dolly", bool(v)))
        grid.addWidget(self.lock_h, 2, 1)
        grid.addWidget(self.lock_d, 2, 2)
        grid.addWidget(QtWidgets.QLabel(T.LABEL_LENS), 3, 0)
        self.lens_combo = QtWidgets.QComboBox()
        self.lens_combo.addItem(T.LENS_FROM_MAYA, LENS_FROM_MAYA)
        self.lens_combo.addItem(T.LENS_FROM_PHONE, LENS_FROM_PHONE)
        self.lens_combo.setToolTip(T.TIP_LENS)
        try:
            self.bridge.lens_source = load_lens_source()
        except Exception:  # preferenze illeggibili: resta «da Maya»
            log.exception("reading the saved lens choice")
        self.lens_combo.setCurrentIndex(self.lens_combo.findData(self.bridge.lens_source))
        self.lens_combo.currentIndexChanged.connect(self._set_lens_source)
        grid.addWidget(self.lens_combo, 3, 1, 1, 2)
        self.viewfinder_chk = QtWidgets.QCheckBox(T.CHK_VIEWFINDER)
        self.viewfinder_chk.setToolTip(T.TIP_VIEWFINDER)
        self.viewfinder_chk.toggled.connect(self._set_viewfinder)
        grid.addWidget(self.viewfinder_chk, 4, 0, 1, 3)
        lay.addWidget(box)

        # --- take ---
        box = QtWidgets.QGroupBox(T.GROUP_TAKE)
        tl = QtWidgets.QGridLayout(box)
        tl.setColumnStretch(0, 1)
        self.take_name = QtWidgets.QLineEdit()
        self.take_name.setPlaceholderText(T.TAKE_NAME_PLACEHOLDER)
        tl.addWidget(self.take_name, 0, 0)
        self.rec_btn = QtWidgets.QPushButton(T.BTN_REC)
        self.rec_btn.setObjectName("rec")
        self.rec_btn.setMinimumWidth(110)
        self.rec_btn.clicked.connect(self._toggle_rec)
        tl.addWidget(self.rec_btn, 0, 1)
        self.timeline_chk = QtWidgets.QCheckBox(T.CHK_TIMELINE)
        self.timeline_chk.setChecked(True)
        self.timeline_chk.setToolTip(T.TIP_TIMELINE)
        self.timeline_chk.toggled.connect(lambda v: setattr(self.bridge, "rec_plays_timeline", bool(v)))
        tl.addWidget(self.timeline_chk, 1, 0, 1, 2)
        self.bake_chk = QtWidgets.QCheckBox(T.CHK_BAKE)
        self.bake_chk.setChecked(True)
        self.bake_chk.toggled.connect(lambda v: setattr(self.bridge, "auto_bake", bool(v)))
        tl.addWidget(self.bake_chk, 2, 0, 1, 2)
        self.refine_chk = QtWidgets.QCheckBox(T.CHK_REFINE)
        self.refine_chk.setChecked(True)
        self.refine_chk.setToolTip(T.TIP_REFINE)
        self.refine_chk.toggled.connect(lambda v: setattr(self.bridge, "refine_take", bool(v)))
        # ciak: scena (il numero di take lo conta la libreria) e giudizio sull'ultima take
        slate = QtWidgets.QHBoxLayout()
        self.scene_edit = QtWidgets.QLineEdit()
        self.scene_edit.setPlaceholderText(T.SCENE_PLACEHOLDER)
        self.scene_edit.textChanged.connect(lambda v: setattr(self.bridge, "slate_scene", str(v)))
        slate.addWidget(self.scene_edit, 1)
        for label, verdict in ((T.BTN_GOOD, "good"), (T.BTN_DISCARD, "discard")):
            btn = QtWidgets.QPushButton(label)
            btn.clicked.connect(lambda _=False, v=verdict: self._mark_last(v))
            if verdict == "discard":
                btn.setToolTip(T.TIP_DISCARD)
            slate.addWidget(btn)
        tl.addLayout(slate, 4, 0, 1, 2)
        tl.addWidget(self.refine_chk, 5, 0, 1, 2)
        self.blackbox_chk = QtWidgets.QCheckBox(T.CHK_BLACKBOX)
        self.blackbox_chk.setToolTip(T.TIP_BLACKBOX)
        self.blackbox_chk.toggled.connect(self._set_blackbox)
        tl.addWidget(self.blackbox_chk, 6, 0, 1, 2)
        self.take_status = QtWidgets.QLabel("")
        self.take_status.setObjectName("hint")
        self.take_status.setWordWrap(True)
        self.take_status.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        tl.addWidget(self.take_status, 3, 0, 1, 2)
        lay.addWidget(box)

        # --- numeri veri ---
        box = QtWidgets.QGroupBox(T.GROUP_STATS)
        sg = QtWidgets.QGridLayout(box)
        self._stat: dict[str, Any] = {}
        for i, (key, label) in enumerate(T.STAT_NAMES):
            r, c = divmod(i, 2)
            n = QtWidgets.QLabel(label)
            n.setObjectName("statName")
            v = QtWidgets.QLabel(T.DASH)
            v.setObjectName("statValue")
            sg.addWidget(n, r, c * 2)
            sg.addWidget(v, r, c * 2 + 1)
            self._stat[key] = v
        lay.addWidget(box)

        # riga di stato completa, selezionabile (la leggono anche i banchi)
        self.status = QtWidgets.QLabel("")
        self.status.setObjectName("hint")
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.status)
        # avvisi che prima stavano solo nel registro: pose buttate, salti, take recuperate o lasciate
        self.notice = QtWidgets.QLabel("")
        self.notice.setWordWrap(True)
        self.notice.setStyleSheet(f"color: {AMBER};")
        self.notice.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        self.notice.setVisible(False)
        lay.addWidget(self.notice)

    # --- camere ------------------------------------------------------------------------------------------------

    @property
    def camera_edit(self) -> Any:
        """Il campo di testo della camera (compatibilita' coi banchi che leggevano `camera_edit.text()`)."""
        return self.camera_combo.lineEdit()

    def _fill_cameras(self, wanted: str) -> None:
        self.camera_combo.clear()
        cams = scene_cameras()
        self.camera_combo.addItems(cams)
        self.camera_combo.setEditText(wanted if wanted else (cams[0] if cams else DEFAULT_CAMERA))

    def _new_camera(self) -> None:
        try:
            name = create_camera(DEFAULT_CAMERA)
        except (RuntimeError, ImportError) as e:
            QtWidgets.QMessageBox.critical(self, T.WINDOW_TITLE, T.camera_not_created(e))
            return
        self._fill_cameras(name)
        self._look_through()

    def _look_through(self) -> None:
        try:
            import maya.cmds as cmds

            cam = self.camera_edit.text().strip()
            panel = cmds.getPanel(withFocus=True)
            if cmds.getPanel(typeOf=panel) != "modelPanel":
                panels = cmds.getPanel(visiblePanels=True) or []
                models = [p for p in panels if cmds.getPanel(typeOf=p) == "modelPanel"]
                if not models:
                    return
                panel = models[0]
            cmds.lookThru(panel, cam)
        except (RuntimeError, ImportError) as e:
            QtWidgets.QMessageBox.warning(self, T.WINDOW_TITLE, T.cannot_look_through(e))

    # --- azioni --------------------------------------------------------------------------------------------------

    def _toggle(self) -> None:
        if self.receiver.running:
            self.bridge.stop()
        else:
            self.bridge.camera = self.camera_edit.text().strip()
            self.receiver.port = int(self.port_spin.value())
            try:
                self.bridge.start()
            except (RuntimeError, OSError) as e:
                QtWidgets.QMessageBox.critical(self, T.WINDOW_TITLE, str(e))
                return
            self._rate.clear()
        self.refresh()

    def _calibrate(self) -> None:
        if not self.bridge.calibrate():
            bad_tracking = self.bridge.calibrate_refusal == "tracking"
            QtWidgets.QMessageBox.warning(self, T.WINDOW_TITLE, T.MSG_BAD_TRACKING if bad_tracking else T.MSG_NO_POSE)
        self.refresh()

    def _set_viewfinder(self, on: bool) -> None:
        self.bridge.viewfinder.fault = ""
        self.bridge.viewfinder.enabled = bool(on)
        self.viewfinder_chk.setToolTip(T.TIP_VIEWFINDER)

    def _show_viewfinder_fault(self) -> None:
        """Se il mirino si e' spento da solo il segno di spunta non deve restare: toglilo e di' perche'."""
        vf = self.bridge.viewfinder
        if self.viewfinder_chk.isChecked() and not vf.enabled:
            self.viewfinder_chk.blockSignals(True)
            self.viewfinder_chk.setChecked(False)
            self.viewfinder_chk.blockSignals(False)
            self.viewfinder_chk.setToolTip(vf.fault or T.TIP_VIEWFINDER)

    def _set_lens_source(self, _index: int) -> None:
        source = str(self.lens_combo.currentData())
        self.bridge.lens_source = source
        try:
            save_lens_source(source)
        except Exception:  # la scelta vale lo stesso per questa sessione
            log.exception("saving the lens choice")

    def _recenter(self) -> None:
        self.session.recenter()
        self.refresh()

    def _toggle_freeze(self) -> None:
        if self.session.state().frozen:
            self.session.unfreeze()
        else:
            self.session.freeze()
        self.refresh()

    def _set_scale(self, v: float) -> None:
        self.session.set_scale(float(v))

    def _new_token(self) -> None:
        self._token = MayaCameraBridge.new_token()
        self._apply_pairing(self.pair_chk.isChecked())

    def _set_pairing_mode(self, index: int) -> None:
        try:
            if index == 1:
                self.bridge.use_qr_pairing()
            else:
                self.bridge.use_code_pairing()
        except Exception as e:  # noqa: BLE001  il file della chiave non si legge o non si scrive: si resta col codice
            QtWidgets.QMessageBox.critical(self, T.WINDOW_TITLE, str(e))
            self.bridge.use_code_pairing()
            self.pair_mode.blockSignals(True)
            self.pair_mode.setCurrentIndex(0)
            self.pair_mode.blockSignals(False)
        signed = self.bridge.pairing_mode == "qr"
        for btn in (self.qr_btn, self.new_key_btn):
            btn.setVisible(signed)
        for widget in (self.pair_chk, self.token_btn):
            widget.setVisible(not signed)
        if signed:
            self.token_label.setText(T.QR_ON)
        else:
            self._apply_pairing(self.pair_chk.isChecked())

    def _show_qr(self) -> None:
        """Il QR e i 26 caratteri solo a richiesta, in una finestra che si chiude: chi li vede puo' collegarsi."""
        try:
            matrix, key_text = self.bridge.pairing_qr()
        except Exception as e:  # noqa: BLE001
            QtWidgets.QMessageBox.critical(self, T.WINDOW_TITLE, str(e))
            return
        scale, border = 8, 4
        side = (len(matrix) + 2 * border) * scale
        pixmap = QtGui.QPixmap(side, side)
        pixmap.fill(QtGui.QColor("white"))
        painter = QtGui.QPainter(pixmap)
        black = QtGui.QColor("black")
        for y, row in enumerate(matrix):
            for x, dark in enumerate(row):
                if dark:
                    painter.fillRect((x + border) * scale, (y + border) * scale, scale, scale, black)
        painter.end()
        box = QtWidgets.QDialog(self)
        box.setWindowTitle(T.WINDOW_TITLE)
        lay = QtWidgets.QVBoxLayout(box)
        picture = QtWidgets.QLabel()
        picture.setPixmap(pixmap)
        lay.addWidget(picture)
        caption = QtWidgets.QLabel(T.qr_caption(key_text))
        caption.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(caption)
        box.exec() if hasattr(box, "exec") else box.exec_()

    def _new_key(self) -> None:
        buttons = QtWidgets.QMessageBox.StandardButton
        answer = QtWidgets.QMessageBox.question(
            self, T.WINDOW_TITLE, T.CONFIRM_NEW_KEY, buttons.Yes | buttons.No, buttons.No
        )
        if answer != buttons.Yes:
            return
        try:
            self.bridge.renew_secret()
        except Exception as e:  # noqa: BLE001
            QtWidgets.QMessageBox.critical(self, T.WINDOW_TITLE, str(e))

    def _apply_pairing(self, on: bool) -> None:
        self.bridge.require_token(self._token if on else None)
        self.token_label.setText(f"{self._token:06d}" if on else T.PAIRING_OPEN)
        self.token_btn.setEnabled(on)

    def _toggle_rec(self) -> None:
        if self.bridge.recorder.recording:
            try:
                path = self.bridge.stop_take()
            except (RuntimeError, OSError, ValueError) as e:
                QtWidgets.QMessageBox.critical(self, T.WINDOW_TITLE, T.take_not_saved(e))
                return
            self._showing_recording = False
            self.take_status.setText(self._take_summary(path))
        else:
            self.bridge.start_take(self.take_name.text().strip())
            self._showing_recording = True
            self.take_status.setText(T.recording_take(self.bridge.recorder.name))
        self.refresh()

    def _mark_last(self, verdict: str) -> None:
        try:
            self.bridge.mark_last_take(verdict)
        except Exception as e:  # noqa: BLE001  un giudizio non scritto non deve fermare il pannello
            self.take_status.setText(T.take_error(str(e)))
            return
        entry = next((x for x in self.bridge.take_library().entries() if x.path == self.bridge.last_take_path), None)
        if entry is not None:
            self.take_status.setText(
                T.take_list_line(entry.name, entry.scene, entry.take_number, entry.verdict, entry.duration)
            )

    def _take_summary(self, path: Any) -> str:
        b = self.bridge
        self.take_status.setToolTip(str(path))  # il percorso intero qui: nella riga veniva tagliato
        name = getattr(path, "name", path)
        return T.take_summary(name, b.auto_bake, b.last_bake_keys, b.last_bake_mode, b.last_take_camera)

    def _set_blackbox(self, on: bool) -> None:
        if not on:
            self.bridge.stop_blackbox()
            return
        try:
            self.blackbox_chk.setToolTip(str(self.bridge.start_blackbox()))
        except OSError as e:
            self.blackbox_chk.setChecked(False)
            QtWidgets.QMessageBox.warning(self, T.WINDOW_TITLE, str(e))

    def _set_filter(self, on: bool) -> None:
        self.session.filter_enabled = bool(on)

    # --- stato ---------------------------------------------------------------------------------------------------

    def _pose_rate(self, received: int) -> float:
        now = time.perf_counter()
        self._rate.append((now, received))
        (t0, r0), (t1, r1) = self._rate[0], self._rate[-1]
        return (r1 - r0) / (t1 - t0) if t1 - t0 > 0.5 else 0.0

    def _set_pill(self, text: str, color: str) -> None:
        self.pill.setText(text)
        self.pill.setStyleSheet(f"background: {color};")

    def refresh(self) -> None:
        s = self.session.state()
        st = self.receiver.stats
        ts = self.bridge.stats
        running = self.receiver.running
        rate = self._pose_rate(st.received) if running else 0.0

        link_lost = bool(running and self.bridge.link_lost)
        silence = (st.silence_s(time.perf_counter()) or 0.0) if link_lost else 0.0
        # spia: lo stato del collegamento visto dal PC, non quello che il telefono crede (la regola sta in text.pill)
        self._set_pill(
            *T.pill(
                running=running,
                fault=self.bridge.fault,
                link_lost=link_lost,
                silence_s=silence,
                received=st.received,
                rate_hz=rate,
                hold=s.hold,
                frozen=s.frozen,
            )
        )

        self.start_btn.setText(T.BTN_STOP if running else T.BTN_START)
        self.start_btn.setObjectName("danger" if running else "primary")
        self.camera_combo.setEnabled(not running)
        self.port_spin.setEnabled(not running)
        self.new_cam_btn.setEnabled(not running)
        for b in (self.calib_btn, self.recenter_btn, self.freeze_btn, self.rec_btn):
            b.setEnabled(running)

        self.freeze_btn.setText(T.BTN_RELEASE if s.frozen else T.BTN_FREEZE)
        self.freeze_btn.setObjectName("frozen" if s.frozen else "")
        rec = self.bridge.recorder
        self.rec_btn.setText(T.rec_button(rec.recording, rec.sample_count))
        self.rec_btn.setObjectName("recOn" if rec.recording else "rec")
        if rec.recording and not self._showing_recording:
            self._showing_recording = True
            self.take_status.setText(T.recording_take(rec.name, from_phone=True))
        elif not rec.recording and self._showing_recording and self.bridge.last_take_path:
            self._showing_recording = False
            self.take_status.setText(self._take_summary(self.bridge.last_take_path))
        if self.bridge.last_error:
            self.take_status.setText(T.take_error(self.bridge.last_error))
            self.take_status.setStyleSheet(f"color: {RED};")
        else:
            self.take_status.setStyleSheet("")
        for w in (self.start_btn, self.freeze_btn, self.rec_btn):
            w.style().unpolish(w)
            w.style().polish(w)

        latest = self.receiver.latest()
        tracking = T.DASH
        if latest is not None:
            m = latest[0]
            tracking = T.tracking_label(m.tracking_state.name, m.tracking_reason.name)
        values = {
            "rate": f"{rate:.1f}" if running else T.DASH,
            "received": str(st.received),
            "lost": str(st.lost),
            "tracking": tracking,
            "rejected": str(st.rejected),
            "unpaired": str(st.unpaired),
            "tick": f"{ts.last_cost_ms:.2f} ms (max {ts.max_cost_ms:.2f})",
            "reanchors": str(s.reanchors),
        }
        for k, v in values.items():
            self._stat[k].setText(v)

        self.status.setText(
            T.status_line(
                running=running,
                fault=self.bridge.fault,
                link_lost=link_lost,
                silence_s=silence,
                bonjour=self.bridge.advertiser is not None and self.bridge.advertiser.running,
                hold=s.hold,
                received=st.received,
                lost=st.lost,
                reordered=st.reordered,
                rejected=st.rejected,
                unpaired=st.unpaired,
                reanchors=s.reanchors,
                applied_hz=ts.applied_hz,
                last_cost_ms=ts.last_cost_ms,
                max_cost_ms=ts.max_cost_ms,
                unread_dropped=st.unread_dropped,
                jumps=st.jumps,
            )
        )
        notices = T.notices(
            unread_dropped=st.unread_dropped,
            jumps=st.jumps,
            absorbed=s.jumps,
            recovered=[p.name for p in getattr(self.bridge, "recovered_takes", [])],
            unrecovered=[p.name for p in getattr(self.bridge, "unrecovered_takes", [])],
            wrong_key=self.bridge.wrong_key_trying(),
            old_app=self.bridge.old_app_packets if self.bridge.old_app_trying() else 0,
            keyed_phone=self.bridge.keyed_phone_packets if self.bridge.keyed_phone_trying() else 0,
        )
        self.blackbox_chk.blockSignals(True)  # lo Stop la chiude da solo: la spunta dice se sta scrivendo davvero
        self.blackbox_chk.setChecked(self.bridge.blackbox is not None)
        self.blackbox_chk.blockSignals(False)
        self.notice.setText("\n".join(notices))
        self.notice.setVisible(bool(notices))

    def closeEvent(self, event: Any) -> None:  # noqa: N802 - firma Qt
        self._poll.stop()
        self.bridge.stop()
        super().closeEvent(event)


def _icon_path() -> str | None:
    from pathlib import Path

    p = Path(__file__).with_name("icons") / "magicam_shelf.svg"
    return str(p) if p.is_file() else None


def show(camera: str = DEFAULT_CAMERA, port: int = 9000) -> MagiCamPanel:
    """Apre (o riapre) il pannello e lo RESTITUISCE. Se la camera chiesta non c'e', propone la prima della scena."""
    global _PANEL
    if _PANEL is not None:
        with contextlib.suppress(RuntimeError):  # oggetto Qt gia' distrutto (finestra chiusa da Maya)
            _PANEL.close()
    _PANEL = MagiCamPanel(camera, port, parent=_maya_main_window())
    _PANEL.show()
    return _PANEL
