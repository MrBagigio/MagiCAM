"""R5: l'obiettivo lo decide Maya, a meno che l'operatore non scelga «dal telefono». Vale dal vivo e nel bake.

Contrasto: con «dal telefono» la focale si scrive, dal vivo e nelle chiavi.
"""

import types

import pytest
from linkhelp import IDENTITY

from magicam import maya_bridge
from magicam.math3d import Transform
from magicam.protocol import PoseMessage, TrackingReason, TrackingState
from magicam.receiver import Receiver
from magicam.session import Session
from magicam.takes import Keyframe, Sample, Take

HERE = Transform((0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0))
POSE = PoseMessage(
    1, 1.0, TrackingState.NORMAL, TrackingReason.NONE, HERE.pos, HERE.quat, focal_px=1500.0, image_w=1920, image_h=1440
)


@pytest.fixture
def maya(monkeypatch):
    """maya.cmds finto: registra ogni setAttr e tiene le optionVar in un dizionario."""
    log = types.SimpleNamespace(set_attr=[], option_vars={})

    def option_var(**k):
        if "q" in k:
            return log.option_vars.get(k["q"], 0)  # Maya torna 0 per una optionVar che non esiste
        name, value = k["sv"]
        log.option_vars[name] = value
        return None

    cmds = types.SimpleNamespace(
        objExists=lambda *_a, **_k: True,
        undoInfo=lambda *_a, **_k: None,
        listRelatives=lambda *_a, **_k: ["camShape"],
        getAttr=lambda plug: 0 if plug.endswith("rotateOrder") else 1.417,
        setAttr=lambda plug, *a, **_k: log.set_attr.append(plug),
        xform=lambda *_a, **k: list(IDENTITY) if k.get("q") else None,
        optionVar=option_var,
    )
    monkeypatch.setattr(maya_bridge, "_cmds", lambda: cmds)
    return log


def new_bridge() -> maya_bridge.MayaCameraBridge:
    return maya_bridge.MayaCameraBridge(Session(), Receiver(port=0), "camera1")


def baked_attrs(b: maya_bridge.MayaCameraBridge, monkeypatch) -> list[str]:
    written: list[str] = []
    monkeypatch.setattr(b, "_write_curve", lambda plug, attr, frames, values: written.append(attr))
    take = Take("t", (Sample(0.0, HERE, HERE, 1500.0, 1920, 1440), Sample(0.1, HERE, HERE, 1500.0, 1920, 1440)))
    b._bake_keys(take, [Keyframe(1, 0.0, HERE, 1500.0), Keyframe(2, 0.04, HERE, 1500.0)], "camera1")
    return written


def test_by_default_the_live_camera_keeps_the_focal_length_set_in_maya(maya):
    b = new_bridge()
    assert b.lens_source == maya_bridge.LENS_FROM_MAYA
    b._apply(HERE, POSE)
    assert maya.set_attr == []


def test_by_default_the_bake_writes_no_focal_length_keys(maya, monkeypatch):
    attrs = baked_attrs(new_bridge(), monkeypatch)
    assert "translateX" in attrs and "focalLength" not in attrs


def test_from_the_phone_the_focal_length_is_driven_live_and_baked(maya, monkeypatch):
    b = new_bridge()
    b.lens_source = maya_bridge.LENS_FROM_PHONE
    b._apply(HERE, POSE)
    assert maya.set_attr == ["camShape.focalLength"]
    assert "focalLength" in baked_attrs(b, monkeypatch)


def test_the_choice_is_kept_in_the_maya_preferences(maya):
    assert maya_bridge.load_lens_source() == maya_bridge.LENS_FROM_MAYA  # mai scelta: Maya
    maya_bridge.save_lens_source(maya_bridge.LENS_FROM_PHONE)
    assert maya.option_vars == {maya_bridge.LENS_OPTION_VAR: "phone"}
    assert maya_bridge.load_lens_source() == maya_bridge.LENS_FROM_PHONE
    maya.option_vars[maya_bridge.LENS_OPTION_VAR] = "nonsense"  # preferenza rovinata: si torna a Maya
    assert maya_bridge.load_lens_source() == maya_bridge.LENS_FROM_MAYA
    with pytest.raises(ValueError):
        maya_bridge.save_lens_source("zoom")
