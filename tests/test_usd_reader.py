"""Il file USD aperto con un lettore VERO (usd-core, la libreria di Pixar), non con le nostre espressioni regolari.

Gira solo dove usd-core c'e': nella CI (che lo pretende, `MAGICAM_REQUIRE_USD=1`). Sul PC di chi sviluppa si salta:
non e' una dipendenza di `magicam/`.
"""

import os

import pytest
from test_usd_export import keys

from magicam import usd_export
from magicam.math3d import quat_rotate

if os.environ.get("MAGICAM_REQUIRE_USD") == "1":
    from pxr import Gf, Usd, UsdGeom  # senza usd-core qui la CI deve cadere, non saltare
else:
    pxr = pytest.importorskip("pxr", reason="usd-core is installed only in CI")
    from pxr import Gf, Usd, UsdGeom


def open_stage(tmp_path, text: str):
    path = tmp_path / "shot.usda"
    path.write_text(text, encoding="utf-8")
    stage = Usd.Stage.Open(str(path))
    assert stage is not None
    return stage


def test_a_real_usd_reader_sees_the_camera_of_the_take(tmp_path):
    ks = keys()
    stage = open_stage(tmp_path, usd_export.usda_text("shot 01", ks, 24.0, 35.0))
    assert stage.GetTimeCodesPerSecond() == 24.0
    assert UsdGeom.GetStageMetersPerUnit(stage) == pytest.approx(0.01)
    assert UsdGeom.GetStageUpAxis(stage) == "Y"
    assert (stage.GetStartTimeCode(), stage.GetEndTimeCode()) == (ks[0].frame, ks[-1].frame)
    root = stage.GetDefaultPrim()
    assert root.GetName() == "shot_01"
    cam_prim = root.GetChild("camera")
    cam = UsdGeom.Camera(cam_prim)
    assert cam and cam.GetFocalLengthAttr().Get() == pytest.approx(35.0)
    assert cam.GetHorizontalApertureAttr().Get() == pytest.approx(36.0)
    for k in ks:
        m = UsdGeom.Xformable(cam_prim).ComputeLocalToWorldTransform(Usd.TimeCode(k.frame))
        where = m.ExtractTranslation()
        looks = m.TransformDir(Gf.Vec3d(0.0, 0.0, -1.0))
        want = quat_rotate(k.camera.quat, (0.0, 0.0, -1.0))
        for i in range(3):
            assert where[i] == pytest.approx(k.camera.pos[i] * 100.0, abs=1e-6)  # il file e' in centimetri
            assert looks[i] == pytest.approx(want[i], abs=1e-6)


def test_a_real_usd_reader_sees_the_focal_length_change(tmp_path):
    ks = keys()
    focals = [30.0 + i for i in range(len(ks))]
    stage = open_stage(tmp_path, usd_export.usda_text("zoom", ks, 24.0, focals))
    attr = UsdGeom.Camera(stage.GetDefaultPrim().GetChild("camera")).GetFocalLengthAttr()
    assert [attr.Get(Usd.TimeCode(k.frame)) for k in ks] == pytest.approx(focals)
