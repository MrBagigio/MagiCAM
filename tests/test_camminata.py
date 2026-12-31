"""Una camminata intera attraverso la sessione: la camera resta vicina alla verita', i passi restano, senza scatti.

I limiti sono quelli di test_filter_tuning.py (2 cm, 2 gradi). La posa del telefono e' sempre giusta: non e' ARKit.
"""

import importlib.util
import math
from itertools import pairwise
from pathlib import Path

import pytest

from magicam import protocol
from magicam.fake_phone import WIFI, FakePhone, operator_walk
from magicam.filters import OneEuroQuat, OneEuroVec3
from magicam.math3d import Transform, apply_anchor, quat_angle
from magicam.session import Session

_FILE = Path(__file__).resolve().parents[1] / "tests_maya" / "misura_camminata.py"
_spec = importlib.util.spec_from_file_location("misura_camminata", _FILE)
misura = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(misura)

ANCHOR = Transform((0.0, 1.6, 4.0), (0.0, 0.0, 0.0, 1.0))


def walked(session: Session, wifi: str | None = None) -> tuple[dict, Session]:
    traj = operator_walk()
    session.calibrate(traj(2.0), ANCHOR)
    calib, anchor = session.calib, session.anchor  # raddrizzati: l'orizzonte e' quello vero
    assert calib is not None and anchor is not None
    phone = FakePhone(("127.0.0.1", 9), trajectory=traj, wifi=WIFI[wifi] if wifi else None)
    arrived: list[bytes] = []
    phone._send = lambda data: (arrived.append(data), True)[1]  # niente rete: in ordine d'arrivo
    phone.send = lambda *_a, **_k: True
    for i in range(20 * 60):
        phone.step(i / 60.0)
    phone.flush()
    track, last = [], -1
    for data in arrived:
        msg = protocol.unpack(data)
        t = msg.t_sensor - phone.t0
        if msg.seq <= last or t < 2.0:  # il ricevitore butta le pose vecchie
            continue
        last = msg.seq
        cam = session.update(msg)
        if cam is not None:
            track.append((t, cam))
    return misura.compare(track, lambda t: apply_anchor(anchor, 1.0, calib, traj(t))), session


@pytest.mark.parametrize("wifi", [None, "home", "crowded", "far"])
def test_the_camera_follows_a_whole_walk(wifi):
    got, session = walked(Session(), wifi)
    assert got["max_cm"] <= 2.0 and got["max_deg"] <= 2.0, got
    assert got["end_cm"] <= 0.5 and session.state().reanchors == 0, got


def test_the_steps_stay_in_the_shot():
    got, _s = walked(Session())
    assert got["step_kept"] >= 0.8, got


def test_the_measure_sees_a_filter_that_is_too_slow():
    """Contrasto: coi valori del paper (beta 0,05) la stessa misura deve diventare rossa."""
    slow = Session(pos_filter=OneEuroVec3(1.0, 0.05), rot_filter=OneEuroQuat(1.0, 0.05))
    got, _s = walked(slow)
    assert got["max_cm"] > 5.0 and got["max_deg"] > 5.0 and got["step_kept"] < 0.8, got


def test_the_walk_has_no_jumps_and_moves_like_a_person():
    f, dt = operator_walk(), 1.0 / 240.0
    speed = [math.dist(f((i + 1) * dt).pos, f(i * dt).pos) / dt for i in range(20 * 240)]
    turn = [math.degrees(quat_angle(f(i * dt).quat, f((i + 1) * dt).quat)) / dt for i in range(20 * 240)]
    assert 1.0 < max(speed) < 1.6 and 150.0 < max(turn) < 260.0
    assert max(abs(b - a) for a, b in pairwise(speed)) < 0.1  # niente scatti fra due istanti
