"""La scatola nera: cio' che si registra e' cio' che il ricevitore ha visto, e ripassarlo da' la stessa camera."""

import json
import math

import pytest

from magicam import blackbox, protocol
from magicam.blackbox import BlackBox, BlackBoxError, load, replay, report
from magicam.fake_phone import WIFI, FakePhone, operator_walk
from magicam.math3d import Transform
from magicam.receiver import Receiver
from magicam.session import Session

ANCHOR = Transform((0.0, 1.6, 4.0), (0.0, 0.0, 0.0, 1.0))
ADDR = ("192.0.2.7", 50000)


def record(path, wifi="far"):
    rx, box, session = Receiver(), BlackBox(path), Session()
    rx.on_pose = box.pose
    phone = FakePhone(("127.0.0.1", 9), trajectory=operator_walk(), wifi=WIFI[wifi])
    clock, live = [0.0], []
    arrived = []
    phone._send = lambda data: (arrived.append((clock[0], data)), True)[1]
    phone.send = lambda *_a, **_k: True
    for i in range(1200):
        clock[0] = i / 60.0
        phone.step(clock[0])
    phone.flush()
    for now, data in arrived:
        rx._accept_pose(protocol.unpack(data), ADDR, 100.0 + now)
        for msg in rx.drain_recent():
            cam = session.update(msg)
            if session.anchor is None:
                session.calibrate(Transform(msg.pos, msg.quat), ANCHOR)
                box.calibrated(msg, ANCHOR)
                cam = ANCHOR
            live.append((msg.t_sensor, cam))
        box.flush()
    box.close()
    return rx, live


def test_replaying_gives_the_same_camera(tmp_path):
    path = tmp_path / "a.magicam.raw"
    rx, live = record(path)
    rec = load(path)
    assert replay(rec, Session()) == live
    got = report(rec)
    assert (got["received"], got["lost"], got["reordered"]) == (rx.stats.received, rx.stats.lost, rx.stats.reordered)
    assert got["lost"] > 0 and got["still_noise_mm"] is not None
    # contrasto: un altro filtro da' un'altra camera
    assert replay(rec, Session(filter_enabled=False)) != live


def test_the_file_says_nothing_about_the_network(tmp_path):
    path = tmp_path / "a.magicam.raw"
    record(path)
    text = path.read_text(encoding="utf-8")
    assert ADDR[0] not in text
    assert {len(json.loads(x)) for x in text.splitlines()[1:]} == {18, 9}  # posa (17 numeri) e calibrazione (8)
    assert set(json.loads(text.splitlines()[0])) == {"magicam_raw", "magicam_version"}


def test_a_broken_last_line_is_ignored_and_a_wrong_file_is_refused(tmp_path):
    path = tmp_path / "a.magicam.raw"
    record(path, "home")
    whole = len(load(path).poses)
    with path.open("a", encoding="utf-8") as fh:
        fh.write('["p",1.0,2')
    assert len(load(path).poses) == whole
    wrong = tmp_path / "b.magicam.raw"
    wrong.write_text('{"magicam_take": 3}\n', encoding="utf-8")
    with pytest.raises(BlackBoxError):
        load(wrong)
    assert blackbox.main([str(wrong)]) == 1 and blackbox.main([str(path)]) == 0


def test_a_second_phone_is_replayed_too(tmp_path):
    """Come in Maya: due telefoni finti uno dopo l'altro, tutti e due con seq e tempo che ripartono."""
    rx, box = Receiver(), BlackBox(tmp_path / "a.magicam.raw")
    rx.on_pose = box.pose
    ok = protocol.TrackingState.NORMAL, protocol.TrackingReason.NONE
    for k in range(2):
        for i in range(60):
            msg = protocol.PoseMessage(i, 1000.0 + i / 60.0, *ok, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0))
            rx._accept_pose(msg, ("192.0.2.7", 50000 + k), 3.0 * k + i / 60.0)
    box.close()
    got = report(load(tmp_path / "a.magicam.raw"))
    assert got["rate_hz"] == 60.0 and got["late_ms_p95"] < 1.0, got
    kept, again = blackbox.accepted(load(tmp_path / "a.magicam.raw"))
    assert len(kept) == rx.stats.received == 120 and again.stats.takeovers == 1


def test_it_stops_by_itself_when_full(tmp_path, monkeypatch):
    monkeypatch.setattr(blackbox, "MAX_POSES", 100)
    record(tmp_path / "a.magicam.raw", "home")
    assert len(load(tmp_path / "a.magicam.raw").poses) == 100


def test_the_noise_estimate_finds_the_noise(tmp_path):
    import random

    rng, box = random.Random(1), BlackBox(tmp_path / "a.magicam.raw")
    ok = protocol.TrackingState.NORMAL, protocol.TrackingReason.NONE
    for i in range(300):
        pos = tuple(rng.gauss(0.0, 0.002) for _ in range(3))
        box.pose(protocol.PoseMessage(i, i / 60.0, *ok, pos, (0.0, 0.0, 0.0, 1.0)), i / 60.0)
    box.close()
    got = report(load(tmp_path / "a.magicam.raw"))["still_noise_mm"]
    assert math.isclose(got, 2.0, rel_tol=0.35), got
