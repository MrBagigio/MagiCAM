"""Aiuti dei test del collegamento: pose e comandi impacchettati, un Maya finto minimo per il ponte."""

import time
import types

from magicam import maya_bridge, protocol
from magicam.protocol import Command, CommandMessage, PoseMessage, TrackingReason, TrackingState
from magicam.receiver import Receiver
from magicam.session import Session

A = ("10.0.0.1", 50001)
B = ("10.0.0.2", 50002)
IDENTITY = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]


def pose(seq: int, t: float, ok: bool = True, x: float = 0.0) -> bytes:
    state = TrackingState.NORMAL if ok else TrackingState.LIMITED
    reason = TrackingReason.NONE if ok else TrackingReason.EXCESSIVE_MOTION
    return protocol.pack_pose(PoseMessage(seq, t, state, reason, (x, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0)))


def command(cmd: Command, token: int = 0, value: float = 0.0, seq: int = 1) -> bytes:
    return protocol.pack_command(CommandMessage(seq, 0.0, cmd, token, value))


def wait_until(pred, timeout=3.0):
    t_end = time.perf_counter() + timeout
    while time.perf_counter() < t_end:
        if pred():
            return True
        time.sleep(0.01)
    return pred()


def fake_maya(monkeypatch):
    """Il minimo di maya.cmds che il tick usa: la camera esiste, niente playback, matrice identita'."""
    calls = []
    cmds = types.SimpleNamespace(
        objExists=lambda *_a, **_k: True,
        play=lambda *_a, **_k: False,
        currentTime=lambda *_a, **_k: 1.0,
        undoInfo=lambda *_a, **_k: None,
        listRelatives=lambda *_a, **_k: [],
        xform=lambda *a, **k: list(IDENTITY) if k.get("q") else calls.append((a, k)),
    )
    monkeypatch.setattr(maya_bridge, "_cmds", lambda: cmds)
    return calls


def bridge(monkeypatch) -> tuple[maya_bridge.MayaCameraBridge, Receiver, list]:
    calls = fake_maya(monkeypatch)
    r = Receiver(port=0, host="127.0.0.1")
    return maya_bridge.MayaCameraBridge(Session(), r, "camera1"), r, calls
