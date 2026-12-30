"""D: non si calibra su una posa con tracking non buono. Contrasto: con tracking buono si calibra."""

from linkhelp import A, bridge, pose


def test_calibrate_refuses_a_pose_with_bad_tracking(monkeypatch):
    b, r, _calls = bridge(monkeypatch)
    r._handle(pose(1, 1.0, ok=False), A, 0.0)
    assert b.calibrate() is False
    assert not b.session.state().calibrated


def test_calibrate_accepts_a_pose_with_good_tracking(monkeypatch):
    b, r, _calls = bridge(monkeypatch)
    r._handle(pose(1, 1.0, ok=True), A, 0.0)
    assert b.calibrate() is True
    assert b.session.state().calibrated
