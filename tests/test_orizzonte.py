"""L'orizzonte resta dritto comunque si tenga il telefono quando si preme Calibrate, e l'alto resta l'alto."""

import math

import pytest

from magicam.math3d import Transform, quat_from_axis_angle, quat_mul, quat_rotate
from magicam.protocol import PoseMessage, TrackingReason, TrackingState
from magicam.session import Session

X, Y, Z = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)
CAMERA = Transform((0.0, 1.5, 0.0), quat_from_axis_angle(Y, math.radians(30)))


def hold(yaw=0.0, pitch=0.0, roll=0.0, pos=(0.0, 1.4, 0.0)) -> Transform:
    q = quat_mul(quat_from_axis_angle(Y, math.radians(yaw)), quat_from_axis_angle(X, math.radians(pitch)))
    return Transform(pos, quat_mul(q, quat_from_axis_angle(Z, math.radians(roll))))


def shoot(start: Transform, end: Transform, level: bool = True) -> Transform:
    s = Session(filter_enabled=False, level_horizon=level)
    s.calibrate(start, CAMERA)
    cam = s.update(PoseMessage(1, 1.0, TrackingState.NORMAL, TrackingReason.NONE, end.pos, end.quat))
    assert cam is not None
    return cam


def tilt(cam: Transform) -> float:
    return math.degrees(math.asin(max(-1.0, min(1.0, quat_rotate(cam.quat, X)[1]))))


@pytest.mark.parametrize("roll", [0.0, 90.0, -90.0, 180.0])  # orizzontale, verticale nei due versi, capovolto
@pytest.mark.parametrize("pitch", [0.0, -20.0, 35.0])
@pytest.mark.parametrize("pan", [0.0, 45.0, 90.0, 180.0])
def test_the_horizon_stays_level_after_a_pan(roll, pitch, pan):
    cam = shoot(hold(0, pitch, roll), hold(pan, pitch, roll))
    assert abs(tilt(cam)) < 1e-6
    ahead = quat_rotate(cam.quat, (0.0, 0.0, -1.0))
    assert math.degrees(math.asin(ahead[1])) == pytest.approx(pitch, abs=1e-6)  # guarda dove guarda il telefono


def test_without_the_rule_the_horizon_tilts():
    """Contrasto: e' il difetto di prima, 20 gradi a Calibrate = 20 gradi di orizzonte storto."""
    assert abs(tilt(shoot(hold(0, -20), hold(90, -20), level=False))) == pytest.approx(20.0, abs=0.01)


def test_up_is_up_and_the_camera_does_not_move_at_calibrate():
    start = hold(0, -30)
    assert shoot(start, start).pos == pytest.approx(CAMERA.pos)
    risen = shoot(start, hold(0, -30, pos=(0.0, 1.9, 0.0)))
    assert risen.pos == pytest.approx((0.0, 2.0, 0.0))  # mezzo metro in su: solo in su


def test_a_wanted_roll_still_reaches_the_camera():
    assert abs(tilt(shoot(hold(), hold(roll=15.0)))) == pytest.approx(15.0, abs=1e-6)
