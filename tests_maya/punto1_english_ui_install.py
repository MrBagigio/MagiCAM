"""Banco del punto 1, DENTRO un Maya con interfaccia: installazione per trascinamento e pannello coi testi inglesi.

Si lancia con `tests_maya/run_punto1.py` (Maya suo, preferenze in una cartella a parte: le shelf dell'utente non si
toccano). Scrive un JSON in MAGICAM_BENCH_OUT e chiude Maya. Non giudica: raccoglie cio' che si legge a video, stato
per stato, col suo opposto (prima del trascinamento / dopo, prima del telefono finto / dopo, ...).

Limiti dichiarati: il trascinamento NON e' fatto col mouse, si chiama la funzione di Maya che lo gestisce
(`maya.app.general.executeDroppedPythonFile`); le finestre modali (conferma, errori) non compaiono, se ne cattura
il testo; il telefono e' quello finto, sulla stessa macchina.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import traceback
from pathlib import Path

import maya.cmds as cmds
import maya.mel as mel
import maya.utils

REPO = Path(__file__).resolve().parents[1]
OUT = Path(os.environ["MAGICAM_BENCH_OUT"])
PORT = int(os.environ.get("MAGICAM_BENCH_PORT", "9017"))
R: dict[str, object] = {"steps": [], "errors": [], "dialogs": [], "message_boxes": []}
STATE: dict[str, object] = {}


def note(name: str, **facts: object) -> None:
    R["steps"].append({"step": name, **facts})  # type: ignore[union-attr]


def magicam_buttons() -> list[dict[str, str]]:
    top = mel.eval("$tmp = $gShelfTopLevel")
    found = []
    for shelf in cmds.shelfTabLayout(top, q=True, childArray=True) or []:
        for b in cmds.shelfLayout(shelf, q=True, childArray=True) or []:
            if cmds.objectTypeUI(b) == "shelfButton" and cmds.shelfButton(b, q=True, label=True) == "MagiCAM":
                found.append(
                    {
                        "shelf": str(shelf),
                        "annotation": str(cmds.shelfButton(b, q=True, annotation=True)),
                        "command": str(cmds.shelfButton(b, q=True, command=True)),
                    }
                )
    return found


def snapshot(name: str) -> None:
    p = STATE["panel"]
    note(
        name,
        pill=p.pill.text(),
        status=p.status.text(),
        take_status=p.take_status.text(),
        start_btn=p.start_btn.text(),
        freeze_btn=p.freeze_btn.text(),
        rec_btn=p.rec_btn.text(),
        stats={k: v.text() for k, v in p._stat.items()},
        fault=p.bridge.fault,
        last_error=p.bridge.last_error,
    )


# --- passi -----------------------------------------------------------------------------------------------------------


def step_info() -> None:
    R["maya"] = cmds.about(version=True)
    R["maya_api"] = cmds.about(apiVersion=True)
    R["python"] = sys.version.split()[0]
    R["os"] = cmds.about(operatingSystem=True)
    R["repo"] = str(REPO)
    R["prefs"] = cmds.internalVar(userAppDir=True)


def step_drop() -> None:
    def fake_dialog(*_a: object, **kw: object) -> str:
        R["dialogs"].append({"message": kw.get("message"), "icon": kw.get("icon")})  # type: ignore[union-attr]
        return "OK"

    cmds.confirmDialog = fake_dialog  # la finestra modale fermerebbe il banco: se ne tiene il testo
    before = magicam_buttons()
    from maya.app.general import executeDroppedPythonFile as dropper  # noqa: N813

    first = dropper.executeDroppedPythonFile(str(REPO / "install_magicam.py"), "")
    after_one = magicam_buttons()
    second = dropper.executeDroppedPythonFile(str(REPO / "install_magicam.py"), "")
    after_two = magicam_buttons()
    shelf_dir = Path(cmds.internalVar(userShelfDir=True))
    saved = sorted(p.name for p in shelf_dir.glob("shelf_*.mel*"))
    in_file = [p.name for p in shelf_dir.glob("shelf_*.mel") if '-label "MagiCAM"' in p.read_text("utf-8", "replace")]
    icon = Path(cmds.internalVar(userBitmapsDir=True)) / "magicam_shelf.svg"
    note(
        "drop",
        buttons_before=len(before),
        returned=[bool(first), bool(second)],
        buttons_after_first=len(after_one),
        buttons_after_second=len(after_two),
        button=after_two[0] if after_two else None,
        shelf_files=saved,
        shelf_files_with_button=in_file,
        icon_copied=icon.is_file(),
    )


def step_panel() -> None:
    from magicam.ui import panel

    def record(kind: str):
        def f(_parent: object, _title: object, message: object, *_a: object) -> None:
            R["message_boxes"].append({"kind": kind, "message": str(message)})  # type: ignore[union-attr]

        return f

    panel.QtWidgets.QMessageBox.critical = staticmethod(record("critical"))
    panel.QtWidgets.QMessageBox.warning = staticmethod(record("warning"))
    # il pannello si apre col Python del PULSANTE installato, non con una chiamata nostra
    button = magicam_buttons()[0]
    exec(compile(button["command"], "<MagiCAM shelf button>", "exec"), {})
    p = panel._PANEL
    STATE["panel"] = p
    w = panel.QtWidgets
    texts: list[str] = [p.windowTitle()]
    tips: list[str] = []
    for cls in (w.QLabel, w.QPushButton, w.QCheckBox, w.QGroupBox):
        for child in p.findChildren(cls):
            texts.append(child.title() if cls is w.QGroupBox else child.text())
    for child in p.findChildren(w.QWidget):
        if child.toolTip():
            tips.append(child.toolTip())
    texts += [p.take_name.placeholderText(), p.port_spin.prefix(), p.scale_spin.suffix()]
    note(
        "panel_open",
        qt_binding=panel.QT_BINDING,
        visible=bool(p.isVisible()),
        module_file=str(panel.__file__),
        texts=[t for t in texts if t],
        tooltips=sorted(set(tips)),
    )
    snapshot("stopped_at_open")


def step_start() -> None:
    p = STATE["panel"]
    p.port_spin.setValue(PORT)
    p._new_camera()
    STATE["camera"] = p.camera_edit.text()
    p.pair_chk.setChecked(False)  # il telefono finto non manda il codice
    p.timeline_chk.setChecked(False)  # R1 (take sulla timeline) e' misurato a parte: qui si leggono i testi
    p.take_name.setText("bench_en")
    p.bridge.take_folder = OUT.parent / "takes"
    p._calibrate()  # prima di ogni posa: deve dire che non c'e' niente da calibrare
    p._toggle()
    note("camera_created", camera=STATE["camera"], exists=bool(cmds.objExists(STATE["camera"])))
    snapshot("started_no_phone")


def step_phone() -> None:
    from magicam.simulator import SimulatorConfig, circle, run

    cfg = SimulatorConfig(60.0, 14.0, 0.0, 0.0, None, 0.0, sensor_clock="host")
    t = threading.Thread(target=run, args=(circle(), cfg, "127.0.0.1", PORT), daemon=True)
    t.start()
    STATE["phone"] = t


def step_connected() -> None:
    snapshot("phone_sending_not_calibrated")
    p = STATE["panel"]
    STATE["pos_before"] = cmds.xform(STATE["camera"], q=True, ws=True, t=True)
    p._calibrate()


def step_live() -> None:
    snapshot("live")
    note("camera_moved", before=STATE["pos_before"], after=cmds.xform(STATE["camera"], q=True, ws=True, t=True))
    STATE["panel"]._toggle_freeze()


def step_frozen() -> None:
    snapshot("frozen")
    STATE["panel"]._toggle_freeze()


def step_rec() -> None:
    snapshot("released")
    STATE["panel"]._toggle_rec()


def step_recording() -> None:
    snapshot("recording")
    STATE["panel"]._toggle_rec()


def step_saved() -> None:
    p = STATE["panel"]
    snapshot("take_saved")
    cam = p.bridge.last_take_camera
    keys = cmds.keyframe(cam, q=True, keyframeCount=True) if cam and cmds.objExists(cam) else None
    path = p.bridge.last_take_path
    note("take", camera=cam, keys_on_camera=keys, file=str(path), file_exists=bool(path and Path(path).is_file()))


def step_link_lost() -> None:
    snapshot("phone_silent")
    STATE["panel"]._toggle()


def step_stopped() -> None:
    snapshot("stopped_by_user")
    STATE["panel"]._toggle()  # riparte, per il guasto


def step_delete_camera() -> None:
    snapshot("restarted")
    cmds.delete(STATE["camera"])


def step_fault() -> None:
    snapshot("camera_deleted")


STEPS = [
    (2.0, step_info),
    (0.5, step_drop),
    (1.0, step_panel),
    (1.0, step_start),
    (1.5, step_phone),
    (2.5, step_connected),
    (1.5, step_live),
    (1.0, step_frozen),
    (1.0, step_rec),
    (2.0, step_recording),
    (1.0, step_saved),
    (10.0, step_link_lost),  # il telefono finto finisce a 14 s: qui tace da qualche secondo
    (1.0, step_stopped),
    (1.0, step_delete_camera),
    (1.5, step_fault),
]


def finish(reason: str) -> None:
    if STATE.get("done"):
        return
    STATE["done"] = True
    R["finished"] = reason
    try:
        p = STATE.get("panel")
        if p is not None:
            p.close()
    except Exception:  # noqa: BLE001 - si chiude comunque: l'esito va scritto
        R["errors"].append(traceback.format_exc())  # type: ignore[union-attr]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(R, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    if os.environ.get("MAGICAM_BENCH_QUIT", "1") == "1":
        cmds.evalDeferred("import maya.cmds as c; c.quit(force=True)", lowestPriority=True)


def main() -> None:
    try:
        from PySide6.QtCore import QTimer
    except ImportError:
        from PySide2.QtCore import QTimer

    def run_from(i: int) -> None:
        if i >= len(STEPS):
            finish("all steps")
            return
        delay, fn = STEPS[i]

        def go() -> None:
            try:
                fn()
            except Exception:  # noqa: BLE001 - un passo caduto si scrive e si va avanti: gli altri testi servono lo stesso
                R["errors"].append(f"{fn.__name__}: {traceback.format_exc()}")  # type: ignore[union-attr]
            run_from(i + 1)

        QTimer.singleShot(int(delay * 1000), go)

    QTimer.singleShot(90_000, lambda: finish("watchdog 90 s"))
    run_from(0)


maya.utils.executeDeferred(main)
