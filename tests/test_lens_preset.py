"""Obiettivi scelti dal telefono (24, 35, 50, 85 mm): solo se il regista ha messo «Lens: from the phone».

La regola R5 resta: l'obiettivo lo decide Maya. Contrasto: con «da Maya» il comando si rifiuta e si dice.
"""

import types

import pytest
from linkhelp import IDENTITY, A, command

from magicam import maya_bridge, protocol
from magicam.math3d import Transform
from magicam.protocol import Command, PoseMessage, StatsFlag, TrackingReason, TrackingState
from magicam.receiver import Receiver
from magicam.session import Session

HERE = Transform((0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0))
HFA_IN = 1.417  # dorso di Maya in pollici: 36 mm


def pose(seq: int, t: float) -> PoseMessage:
    return PoseMessage(seq, t, TrackingState.NORMAL, TrackingReason.NONE, HERE.pos, HERE.quat, 1500.0, 1920, 1440)


@pytest.fixture
def rig(monkeypatch):
    focal: list[float] = []
    cmds = types.SimpleNamespace(
        objExists=lambda *_a, **_k: True,
        undoInfo=lambda *_a, **_k: None,
        listRelatives=lambda *_a, **_k: ["camShape"],
        getAttr=lambda plug: 0 if plug.endswith("rotateOrder") else HFA_IN,
        setAttr=lambda plug, *a, **_k: focal.append(a[0]) if plug.endswith("focalLength") else None,
        xform=lambda *_a, **k: list(IDENTITY) if k.get("q") else None,
        currentTime=lambda *_a, **_k: 1.0,
    )
    monkeypatch.setattr(maya_bridge, "_cmds", lambda: cmds)
    b = maya_bridge.MayaCameraBridge(Session(), Receiver(port=0, host="127.0.0.1"), "camera1")
    return b, focal


def test_with_lens_from_the_phone_a_preset_drives_the_camera_and_the_take(rig):
    b, focal = rig
    b.lens_source = maya_bridge.LENS_FROM_PHONE
    b._apply(HERE, b._with_lens(pose(1, 1.0)))
    own = focal[-1]
    assert own == pytest.approx(1500.0 * HFA_IN * 25.4 / 1920)  # l'obiettivo vero del telefono, circa 28 mm
    for mm in (24.0, 35.0, 50.0, 85.0):
        b.handle_command(Command.LENS_SET, mm)
        seen = b._with_lens(pose(2, 2.0))
        b._apply(HERE, seen)
        assert focal[-1] == pytest.approx(mm)
        # la take registra la stessa focale: e' quella che finisce nelle chiavi
        assert seen.focal_px * HFA_IN * 25.4 / seen.image_w == pytest.approx(mm)
    b.handle_command(Command.LENS_SET, 0.0)  # 0 = torna all'obiettivo del telefono
    b._apply(HERE, b._with_lens(pose(3, 3.0)))
    assert focal[-1] == pytest.approx(own) and b.lens_preset_mm is None
    assert b.rejected_commands == 0


def test_with_lens_from_maya_the_phone_cannot_change_it_and_is_told(rig):
    b, focal = rig
    assert b.lens_source == maya_bridge.LENS_FROM_MAYA
    b.handle_command(Command.LENS_SET, 50.0)
    b._apply(HERE, b._with_lens(pose(1, 1.0)))
    assert focal == [] and b.lens_preset_mm is None and b.rejected_commands == 1
    assert b._stats_flags() & StatsFlag.LENS_REFUSED
    # contrasto: scelto «dal telefono», lo stesso comando passa e l'avviso non c'e'
    b.lens_source = maya_bridge.LENS_FROM_PHONE
    b.handle_command(Command.LENS_SET, 50.0)
    assert b.lens_preset_mm == 50.0 and not b._stats_flags() & StatsFlag.LENS_REFUSED


def test_a_focal_length_that_makes_no_sense_is_refused(rig):
    b, _focal = rig
    b.lens_source = maya_bridge.LENS_FROM_PHONE
    for bad in (-35.0, 2.0, 5000.0, float("nan")):
        b.handle_command(Command.LENS_SET, bad)
    assert b.lens_preset_mm is None and b.rejected_commands == 4


def test_back_to_lens_from_maya_forgets_the_preset(rig):
    b, focal = rig
    b.lens_source = maya_bridge.LENS_FROM_PHONE
    b.handle_command(Command.LENS_SET, 85.0)
    b.lens_source = maya_bridge.LENS_FROM_MAYA
    b._apply(HERE, b._with_lens(pose(1, 1.0)))
    assert focal == [] and b.lens_preset_mm is None


def test_the_command_on_the_wire_and_an_unknown_one():
    data = command(Command.LENS_SET, 123456, 35.0, seq=7)
    assert data.hex() == VETTORE_LENS and len(data) == 30
    msg = protocol.unpack(data)
    assert (msg.cmd, msg.value, msg.token) == (Command.LENS_SET, 35.0, 123456)
    # un PC di prima davanti a un comando che non conosce: lo rifiuta, non si rompe (il 99 fa da comando nuovo)
    unknown = bytearray(data)
    unknown[20:22] = (99).to_bytes(2, "little")
    r = Receiver(port=0, host="127.0.0.1")
    r._handle(bytes(unknown), A, 0.0)
    assert r.stats.rejected == 1 and r.stats.internal_errors == 0


def test_the_tick_gives_the_live_camera_the_same_lens_as_the_take(rig, monkeypatch):
    """Trovato in Maya 2026: la take a 50 mm, la camera dal vivo a 27,06. Le prove qui sopra saltavano il tick."""
    b, focal = rig
    b.lens_source = maya_bridge.LENS_FROM_PHONE
    waiting = [pose(1, 1.0), pose(2, 1.02)]
    monkeypatch.setattr(b.receiver, "drain_recent", lambda: waiting)
    b.session.calibrate(HERE, HERE)
    b.tick()
    assert b.fault is None and focal[-1] == pytest.approx(1500.0 * HFA_IN * 25.4 / 1920)  # senza scelta: il telefono
    b.handle_command(Command.LENS_SET, 50.0)
    waiting[:] = [pose(3, 1.04), pose(4, 1.06)]
    b.tick()
    assert b.fault is None and focal[-1] == pytest.approx(50.0)


VETTORE_LENS = "4d474332020002000700000000000000000000000a0040e2010000000c42"
