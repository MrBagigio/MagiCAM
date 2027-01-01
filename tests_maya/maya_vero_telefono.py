"""Punto 12, la meta' DENTRO Maya: pannello vero, camera vera, take vera. La lancia `run_maya_vero.py`.

Il telefono finto sta in un altro processo e comanda lui (Calibrate, obiettivo, REC); qui si prepara, si dice a che
fase si e' (`fase.json`) e si guarda cos'e' successo nella scena. `MAGICAM_BENCH_MODE`:
"prova", "muori", "recupera" o "cammina".
"""

import json
import os
import sys
import time
import traceback
from itertools import pairwise
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import maya.cmds as cmds  # noqa: E402
import maya.utils  # noqa: E402

WORK = Path(os.environ["MAGICAM_BENCH_WORK"])
MODE = os.environ["MAGICAM_BENCH_MODE"]
PORT = 9017
R = {"mode": MODE, "errors": [], "boxes": []}
S = {}


def phase(name, **facts):
    tmp = WORK / "fase.tmp"
    tmp.write_text(json.dumps({"phase": name, **facts}), encoding="utf-8")
    os.replace(tmp, WORK / "fase.json")


def phone_done(name):
    return (WORK / f"telefono_{name}.json").is_file()


def look(name):
    p = S["panel"]
    R[name] = {
        "pill": p.pill.text(),
        "notice": p.notice.text(),
        "take_status": p.take_status.text(),
        "pairing": p.token_label.text(),
        "stats": {k: v.text() for k, v in p._stat.items()},
        "fault": p.bridge.fault,
        "last_error": p.bridge.last_error,
        "tick_max_ms": round(p.bridge.stats.max_cost_ms, 2),
        "tick_last_ms": round(p.bridge.stats.last_cost_ms, 2),
        "viewfinder_ms": round(p.bridge.viewfinder.last_cost_ms, 1),
        "viewfinder_fault": p.bridge.viewfinder.fault,
        "received": p.receiver.stats.received,
        "unsigned": p.receiver.stats.unsigned,
        "bad_signature": p.receiver.stats.bad_signature,
        "camera_t": cmds.xform(S["cam"], q=True, ws=True, t=True),
        "focal": cmds.getAttr(S["cam"] + ".focalLength"),
    }
    p.grab().save(str(WORK / f"pannello_{MODE}_{name}.png"))


def take(name):
    b = S["panel"].bridge
    cam, path = b.last_take_camera, b.last_take_path
    keys = cmds.keyframe(cam + ".translateX", q=True, vc=True) if cam and cmds.objExists(cam) else None
    R[name] = {
        "file": path.name if path else None,
        "exists": bool(path and path.is_file()),
        "camera": cam,
        "keys_tx": len(keys or []),
        "travel_tx": (max(keys) - min(keys)) if keys else None,
        "focal": cmds.getAttr(cam + ".focalLength") if cam and cmds.objExists(cam) else None,
        "journals_left": [p.name for p in (WORK / "takes").glob("*.magicam.rec*")],
    }


def open_panel():
    from magicam import secret_store
    from magicam.ui import panel

    # la chiave della prova sta nella cartella di lavoro: quella vera dell'utente non si tocca
    secret_store.default_path = lambda: WORK / "chiave" / "secret.key"
    box = panel.QtWidgets.QMessageBox
    yes = box.StandardButton.Yes
    box.critical = staticmethod(lambda _p, _t, m, *_a: R["boxes"].append(str(m)))
    box.warning = staticmethod(lambda _p, _t, m, *_a: R["boxes"].append(str(m)))
    box.question = staticmethod(lambda _p, _t, m, *_a: (R["boxes"].append(str(m)), yes)[1])
    S["ui"] = panel
    for i in range(12):
        cube = cmds.polyCube(w=60, h=60 + 25 * (i % 4), d=60)[0]
        cmds.move(-330 + 60 * i, 30, -500 - 80 * (i % 3), cube)
    p = S["panel"] = panel.show(port=PORT)
    p._new_camera()
    S["cam"] = p.camera_edit.text()
    p._look_through()
    p.bridge.take_folder = WORK / "takes"
    p.scene_edit.setText("12A")
    p.viewfinder_chk.setChecked(True)
    p.lens_combo.setCurrentIndex(p.lens_combo.findData("phone"))


# --- fasi ----------------------------------------------------------------------------------------------------
# ogni passo: (funzione, attesa massima in s). La funzione torna False finche' non ha finito.


def s_open():
    R["maya"] = cmds.about(version=True)
    R["python"] = sys.version.split()[0]
    open_panel()


def s_code():
    p = S["panel"]
    p._toggle()
    look("fermo")
    phase("code", port=PORT, token=p._token if p.pair_chk.isChecked() else 0)


def s_code_wait():
    if not phone_done("code"):
        return False
    look("dopo_code")
    take("take_code")
    S["panel"]._mark_last("good")
    R["ciak_good"] = S["panel"].take_status.text()


def s_qr():
    p, qt = S["panel"], S["ui"].QtWidgets
    p.pair_mode.setCurrentIndex(1)

    def shoot():
        dlg = qt.QApplication.activeModalWidget()
        R["qr_window"] = dlg is not None
        if dlg is not None:
            dlg.grab().save(str(WORK / "qr_schermo.png"))
            dlg.accept()

    S["ui"].QtCore.QTimer.singleShot(700, shoot)
    p._show_qr()
    phase("qr", port=PORT, token=p._token)


def s_qr_wait():
    p = S["panel"]
    if p.notice.text() and "avviso_app_vecchia" not in R and p.receiver.stats.unsigned:
        R["avviso_app_vecchia"] = p.notice.text()
    if not phone_done("qr"):
        return False
    look("dopo_qr")
    take("take_qr")
    p._new_key()
    phase("newkey", port=PORT)


def s_newkey_wait():
    if not phone_done("newkey"):
        return False
    look("dopo_chiave_nuova")


def s_die():
    S["panel"].pair_chk.setChecked(False)
    S["panel"]._toggle()
    phase("die", port=PORT, token=0)


def s_die_wait():
    return False  # si aspetta di essere chiusi di colpo dal lanciatore


def s_recover():
    from magicam.takes import load_take

    p = S["panel"]
    R["prima"] = sorted(x.name for x in (WORK / "takes").iterdir())
    p._toggle()
    p.refresh()
    look("recupero")
    R["dopo"] = sorted(x.name for x in (WORK / "takes").iterdir())
    new = [x for x in R["dopo"] if x not in R["prima"] and x.endswith(".json")]
    R["recuperate"] = {
        n: {"samples": len(t.samples), "meta": {k: t.metadata.get(k) for k in ("scene", "take_number")}}
        for n in new
        for t in [load_take(WORK / "takes" / n)]
    }


def s_walk():
    """Una camminata intera (`run_camminata.py`): timeline lunga, cosi' la take non finisce prima della corsa."""
    cmds.playbackOptions(minTime=1, maxTime=720, animationStartTime=1, animationEndTime=720)
    S["panel"].pair_chk.setChecked(False)
    S["panel"]._toggle()
    S["panel"].blackbox_chk.setChecked(True)  # la scatola nera accesa per tutte e due le take
    R["blackbox_on"] = S["panel"].bridge.blackbox is not None
    phase("walk", port=PORT)


def _walk_wait(name, then):
    p = S["panel"]
    ses = p.bridge.session
    if ses.calib is not None and p.bridge.recorder.recording:  # l'ancora si legge mentre gira: poi puo' cambiare
        S["anchor"] = [list(x) for x in (ses.anchor.pos, ses.anchor.quat, ses.calib.pos, ses.calib.quat)]
        S.setdefault("reanchors", ses.state().reanchors)
        S["reanchors_end"] = ses.state().reanchors
    if not phone_done(name):
        return False
    look(name)
    take(f"take_{name}")
    cam = p.bridge.last_take_camera
    frames = cmds.keyframe(cam + ".translateX", q=True, tc=True) or []
    R[f"walk_{name}"] = {
        "anchor": S.pop("anchor", None),
        "reanchors": S.pop("reanchors_end", 0) - S.pop("reanchors", 0),
        "mode": p.bridge.last_bake_mode,
        "keys": [[f, cmds.getAttr(cam + ".worldMatrix[0]", time=f)] for f in frames],
    }
    phase(then, port=PORT)


def s_walk_good():
    return _walk_wait("good", "walk2")


def s_walk_far():
    done = _walk_wait("far", "end")
    if done is not False:
        box = S["panel"].bridge.stop_blackbox()
        R["blackbox"] = str(box) if box else None
    return done


def _stages(width):
    """Un'immagine del mirino, passo per passo, in ms: lettura del buffer, poi due strade per farne un JPEG."""
    import ctypes

    from maya.api import OpenMaya, OpenMayaUI
    from PySide6 import QtCore, QtGui

    panel = next(p for p in cmds.getPanel(visiblePanels=True) if cmds.getPanel(typeOf=p) == "modelPanel")
    view = OpenMayaUI.M3dView.getM3dViewFromModelPanel(panel)
    clock = time.perf_counter
    rows = []
    for i in range(12):
        cmds.setAttr(S["cam"] + ".rotateY", 0.2 * i)
        t = [clock()]
        view.refresh(False, True)
        t.append(clock())
        img = OpenMaya.MImage()
        view.readColorBuffer(img, True)
        t.append(clock())
        w, h = img.getSize()
        raw = ctypes.string_at(img.pixels(), w * h * 4)
        q = QtGui.QImage(raw, w, h, w * 4, QtGui.QImage.Format.Format_RGBX8888)
        q = q.scaledToWidth(min(w, width), QtCore.Qt.TransformationMode.SmoothTransformation).mirrored(False, True)
        t.append(clock())
        buf = QtCore.QBuffer()
        buf.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
        q.save(buf, "JPEG", 70)
        data = bytes(buf.data())
        t.append(clock())
        img.resize(min(w, width), round(h * min(w, width) / w), False)
        t.append(clock())
        path = WORK / "vecchio.jpg"
        img.writeToFile(str(path), "jpg")
        old = path.read_bytes()
        t.append(clock())
        rows.append([1000 * (b - a) for a, b in pairwise(t)])
    (WORK / f"qt_{width}.jpg").write_bytes(data)
    (WORK / f"maya_{width}.jpg").write_bytes(old)
    names = ["disegno", "lettura", "qt_scala", "qt_jpeg", "maya_scala", "maya_jpeg"]
    med = {n: round(sorted(c)[len(c) // 2], 1) for n, c in zip(names, zip(*rows, strict=True), strict=True)}
    return {"panel": [w, h], **med, "qt_kB": round(len(data) / 1e3), "maya_kB": round(len(old) / 1e3)}


def _costs(name, widths):
    R[name] = {w: _stages(w) for w in widths}
    (WORK / "costi_parziali.json").write_text(json.dumps(R, indent=1, default=str), "utf-8")


def s_costs():
    _costs("leggera", (480, 960, 1280))


def s_costs_heavy():
    for i in range(20):  # 20 cubi da 120 mila triangoli
        cube = cmds.polyCube(w=60, h=60, d=60, sx=100, sy=100, sz=100, ch=False)[0]
        cmds.move(-330 + 60 * (i % 12), 100 + 70 * (i // 12), -450, cube)
    _costs("2,4 milioni di triangoli", (960,))


STEPS = {
    "costi": [s_open, s_costs, s_costs_heavy],
    "cammina": [s_open, s_walk, s_walk_good, s_walk_far],
    "prova": [s_open, s_code, s_code_wait, s_qr, s_qr_wait, s_newkey_wait],
    "muori": [s_open, s_die, s_die_wait],
    "recupera": [s_open, s_recover],
}[MODE]


def finish(reason):
    if S.get("done"):
        return
    S["done"] = True
    R["finished"] = reason
    try:
        if "panel" in S:
            S["panel"].close()
    except Exception:  # noqa: BLE001
        R["errors"].append(traceback.format_exc())
    (WORK / f"esito_{MODE}.json").write_text(json.dumps(R, indent=1, ensure_ascii=False, default=str), "utf-8")
    # Maya a volte non esce: se dopo 15 s e' ancora vivo, qui resta scritto dove sono fermi i suoi thread Python
    import faulthandler

    S["stacks"] = (WORK / f"fermo_{MODE}.txt").open("w", encoding="utf-8")
    faulthandler.dump_traceback_later(15, repeat=False, file=S["stacks"], exit=False)
    cmds.evalDeferred("import maya.cmds as c; c.quit(force=True)", lowestPriority=True)


def main():
    from PySide6.QtCore import QTimer

    def run(i, since):
        if S.get("done"):
            return
        if i >= len(STEPS):
            finish("tutti i passi")
            return
        try:
            waiting = STEPS[i]() is False
        except Exception:  # noqa: BLE001 - un passo caduto si scrive e si va avanti
            R["errors"].append(f"{STEPS[i].__name__}: {traceback.format_exc()}")
            waiting = False
        if waiting and time.perf_counter() - since > 40:
            R["errors"].append(f"{STEPS[i].__name__}: tempo scaduto")
            waiting = False
        if waiting:
            QTimer.singleShot(200, lambda: run(i, since))
        else:
            QTimer.singleShot(1000, lambda: run(i + 1, time.perf_counter()))

    QTimer.singleShot(2000, lambda: run(0, time.perf_counter()))


maya.utils.executeDeferred(main)
