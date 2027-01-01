"""I testi del pannello, in inglese, senza Qt: cosi' si provano fuori da Maya (`tests/test_ui_text.py`).

Il pannello non compone frasi: passa i fatti (in ascolto, guasto, Hz, hold) e riceve testo e colore. Un testo che
decide qualcosa (prima: `startswith("registro")`) non esiste piu': lo stato sta in un flag del pannello.
"""

from __future__ import annotations

from collections.abc import Sequence

from magicam.session import Hold

# colori della spia: un solo posto, letti anche dallo stile del pannello
GREY, AMBER, GREEN, RED, TEAL = "#6b7280", "#f2a33a", "#3ccf6e", "#ff4d3d", "#1fd8c9"

WINDOW_TITLE = "MagiCAM"

# --- collegamento ---
GROUP_CONNECTION = "Phone connection"
LABEL_CAMERA = "Camera"
TIP_CAMERA = (
    "The LIVE camera the phone moves: it must have no keyframes. Each take is baked onto a new camera in the "
    "magicam_takes_grp group."
)
BTN_NEW_CAMERA = "New"
TIP_NEW_CAMERA = "Create a MagiCAM camera 1.6 m above the ground"
BTN_LOOK = "Look through"
TIP_LOOK = "Look through this camera in the active viewport"
LABEL_IP = "PC address"
NO_NETWORK = "no network"
TIP_IP = "Type it in the app, Host field (the first one is the local network)"
PORT_PREFIX = "port "
LABEL_CODE = "Code"
BTN_NEW_CODE = "New"
CHK_PAIRING = "Required"
TIP_PAIRING = "Off = any phone on the network can move the camera"
PAIRING_OPEN = "open to the whole network"
PAIRING_MODES = ("6-digit code", "QR key")
TIP_PAIRING_MODE = "QR key: every message is signed. The phone scans the QR once. Older apps are refused."
BTN_SHOW_QR = "Show QR"
BTN_NEW_KEY = "New key"
QR_ON = "QR key"  # corto: nel riquadro del codice (caratteri grandi) la frase di prima usciva tagliata
CONFIRM_NEW_KEY = "Make a new key? Every phone paired so far will disconnect and must scan the new QR."


def qr_caption(key_text: str) -> str:
    return f"Scan this with the MagiCAM app, or type the key by hand:\n{key_text}\nAnyone who sees it can connect."


BTN_START = "Start"
BTN_STOP = "Stop"

# --- camera ---
GROUP_CAMERA = "Camera"
BTN_CALIBRATE = "Calibrate"
TIP_CALIBRATE = "Ties the phone's position and heading right now to the camera's; the tilt is the phone's own"
BTN_RECENTER = "Recenter"
TIP_RECENTER = "Restarts from the current position, without a jump"
BTN_FREEZE = "Freeze"
BTN_RELEASE = "Release"
TIP_FREEZE = "Holds the camera still; releasing resumes without a jump"
LABEL_SCALE = "Motion scale"
TIP_SCALE = "0.1 = miniature, 10 = crane; changes without a jump"
CHK_FILTER = "Jitter filter"
CHK_LOCK_HEIGHT = "Lock height"
CHK_LOCK_DOLLY = "Lock dolly"
CHK_VIEWFINDER = "Viewfinder on the phone"
TIP_VIEWFINDER = (
    "Sends what this camera sees to the iPhone, a few times a second. "
    "A viewport must be looking through the camera. Not tested in Maya yet."
)
LABEL_LENS = "Lens"
LENS_FROM_MAYA = "from Maya"
LENS_FROM_PHONE = "from the phone"
TIP_LENS = (
    "from Maya: the focal length you set on the camera is kept, live and in the keys. "
    "from the phone: it follows the iPhone's lens"
)

# --- take ---
GROUP_TAKE = "Take"
TAKE_NAME_PLACEHOLDER = "take name (empty = date and time)"
SCENE_PLACEHOLDER = "scene (empty = no slate)"
BTN_GOOD = "Good"
BTN_DISCARD = "Discard"
TIP_DISCARD = "Marks the last take as discarded. The file stays where it is."
BTN_REC = "● Rec"
CHK_TIMELINE = "Rec plays the timeline (from the start, real time)"
TIP_TIMELINE = "Keys land on the frames you watched go by; the take ends with the timeline or with Stop"
CHK_BAKE = "Bake keys onto a new camera on stop"
CHK_REFINE = "Refine the take on stop"
TIP_REFINE = (
    "Recomputes the camera knowing what came next: no filter delay, Wi-Fi gaps filled with a curve. "
    "The live camera stays in the take file. Off = keys as seen live"
)
CHK_BLACKBOX = "Record raw phone data"
TIP_BLACKBOX = (
    "Writes every pose the phone sends to a file next to the takes, to study tracking and Wi-Fi later. "
    "No images, no network addresses, no codes"
)

# --- numeri dal telefono ---
GROUP_STATS = "From the phone"
STAT_NAMES: tuple[tuple[str, str], ...] = (
    ("rate", "Poses per second"),
    ("received", "Received"),
    ("lost", "Lost"),
    ("tracking", "Tracking"),
    ("rejected", "Rejected"),
    ("unpaired", "Not paired"),
    ("tick", "Cost in Maya"),
    ("reanchors", "Re-anchors"),
)

# --- messaggi ---
MSG_NO_POSE = "No pose from the phone yet: press Start in the app and try again."
MSG_BAD_TRACKING = "The phone's tracking is not stable right now: move it slowly until it recovers, then calibrate."
DASH = "—"

_TRACKING = {"NORMAL": "normal", "LIMITED": "limited", "NOT_AVAILABLE": "not available"}


def camera_not_created(error: object) -> str:
    return f"Camera not created: {error}"


def cannot_look_through(error: object) -> str:
    return f"Cannot look through the camera: {error}"


def take_not_saved(error: object) -> str:
    return f"Take not saved: {error}"


def take_error(error: str) -> str:
    return f"ERROR {error}"


def rec_button(recording: bool, samples: int) -> str:
    return f"■ Stop · {samples}" if recording else BTN_REC


def recording_take(name: str, from_phone: bool = False) -> str:
    return f"recording “{name}”…" + (" (started from the phone)" if from_phone else "")


def take_summary(path: object, baked: bool, keys: int, mode: str, camera: str | None) -> str:
    """Dove sta la take salvata e, se cotta, quante chiavi su quale camera e contate come."""
    if baked and camera:
        how = "on the frames you watched" if mode == "timeline" else "from the frame where Rec was pressed"
        return f"saved: {path} · {keys} keys {how} on {camera}"
    return f"saved: {path}"


def tracking_label(state_name: str, reason_name: str) -> str:
    """Stato del tracking ARKit dai NOMI degli enum del protocollo (es. LIMITED, EXCESSIVE_MOTION)."""
    text = _TRACKING.get(state_name, state_name.lower().replace("_", " "))
    if reason_name != "NONE":
        text += f" ({reason_name.lower().replace('_', ' ')})"
    return text


def pill(
    *,
    running: bool,
    fault: str | None,
    link_lost: bool,
    silence_s: float,
    received: int,
    rate_hz: float,
    hold: Hold,
    frozen: bool,
) -> tuple[str, str]:
    """La spia: (testo, colore). E' lo stato del collegamento visto dal PC, non quello che il telefono crede.

    L'ordine e' la regola: un guasto batte tutto, il silenzio batte «in attesa», calibrare viene prima del freeze.
    """
    if not running:
        return ("STOPPED: " + fault, RED) if fault else ("stopped", GREY)
    if link_lost:
        return f"CONNECTION LOST · {silence_s:.0f} s", RED
    if received == 0 or rate_hz < 1.0:
        return "waiting for the phone", AMBER
    if hold is Hold.NOT_CALIBRATED:
        return f"connected · press Calibrate · {rate_hz:.0f} Hz", AMBER
    if frozen:
        return "FREEZE", AMBER
    if hold is Hold.TRACKING:
        return "phone tracking is not normal", AMBER
    return f"live · {rate_hz:.0f} Hz", GREEN


def status_line(
    *,
    running: bool,
    fault: str | None,
    link_lost: bool,
    silence_s: float,
    bonjour: bool,
    hold: Hold,
    received: int,
    lost: int,
    reordered: int,
    rejected: int,
    unpaired: int,
    reanchors: int,
    applied_hz: float,
    last_cost_ms: float,
    max_cost_ms: float,
    unread_dropped: int = 0,
    jumps: int = 0,
) -> str:
    """La riga di stato completa in fondo al pannello (selezionabile; la leggono anche i banchi in Maya)."""
    if running and link_lost:
        state = f"CONNECTION LOST for {silence_s:.1f} s"
    elif running:
        state = "listening"
    else:
        state = "STOPPED: " + fault if fault else "stopped"
    return (
        f"{state} · Bonjour {'on' if bonjour else 'off'} · {hold.value} · received {received} · lost {lost} · "
        f"reordered {reordered} · rejected {rejected} · not paired {unpaired} · "
        f"re-anchors {reanchors} · applied {applied_hz:.0f} Hz · "
        f"tick {last_cost_ms:.2f} ms (max {max_cost_ms:.2f}) · dropped unread {unread_dropped} · jumps {jumps}"
    )


def notices(
    *,
    unread_dropped: int,
    jumps: int,
    recovered: Sequence[object],
    unrecovered: Sequence[object],
    old_app: int = 0,
    keyed_phone: int = 0,
    wrong_key: bool = False,
    absorbed: int = 0,
) -> list[str]:
    """Cio' che prima stava solo nel registro, che il regista non legge. Lista vuota = niente da dire."""
    out: list[str] = []
    if unread_dropped:
        out.append(f"Maya was busy: {unread_dropped} poses were dropped and are missing from the take")
    if jumps > absorbed:
        out.append(f"{jumps} sudden jumps in the tracking: check the camera position, calibrate again if needed")
    if absorbed:
        out.append(f"{absorbed} tracking jumps absorbed: the shot went on, calibrate again when you can")
    if recovered:
        out.append("Recovered from an interrupted recording: " + ", ".join(str(p) for p in recovered))
    if old_app:
        out.append("An older app, or one without the QR key, is trying to connect: update it and scan the QR")
    if wrong_key:
        out.append("A phone is using a different QR key: scan the QR shown here again")
    if keyed_phone:
        out.append("A phone is using a QR key: choose QR key here, or remove the key on the phone")
    if unrecovered:
        out.append("Could not be recovered, left in the takes folder: " + ", ".join(str(p) for p in unrecovered))
    return out


def take_list_line(name: str, scene: str, take_number: int, verdict: str, duration_s: float) -> str:
    """Una riga della lista delle take: scena, numero, giudizio, durata."""
    head = f"{scene} · take {take_number}" if scene else name
    mark = {"good": " · GOOD", "discard": " · DISCARD"}.get(verdict, "")
    return f"{head}{mark} · {duration_s:.1f} s"
