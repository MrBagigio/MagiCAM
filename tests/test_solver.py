"""Il solver della take contro la verita': meglio del filtro dal vivo, senza inventare moto. Con rumore di ARKit finto.

Il rumore (2 mm, 0,2 gradi, bianco) e' un'IPOTESI: quello vero si misura con la scatola nera.
"""

import math
import random
from itertools import pairwise

import pytest
from test_camminata import ANCHOR, misura

from magicam import protocol
from magicam.fake_phone import WIFI, FakePhone, operator_walk
from magicam.math3d import Transform, apply_anchor, quat_angle, quat_from_axis_angle, quat_mul
from magicam.session import Session
from magicam.takes import Take, TakeRecorder, keys_for_take, load_take, resample, save_take, solver_for


def shoot(wifi=None, noise_m=0.0, noise_deg=0.0, hole=None, during=None, **walk):
    """Una take della camminata intera, e la sua verita'."""
    traj, rng = operator_walk(**walk), random.Random(7)
    session, rec = Session(), TakeRecorder()
    session.calibrate(traj(2.0), ANCHOR)
    calib, anchor = session.calib, session.anchor
    phone = FakePhone(("127.0.0.1", 9), trajectory=traj, wifi=WIFI[wifi] if wifi else None)
    arrived = []
    phone._send = lambda data: (arrived.append(data), True)[1]
    phone.send = lambda *_a, **_k: True
    for i in range(20 * 60):
        phone.step(i / 60.0)
    phone.flush()
    rec.start("t")
    last = -1
    for data in arrived:
        msg = protocol.unpack(data)
        t = msg.t_sensor - phone.t0
        if msg.seq <= last or t < 2.0 or (hole and hole[0] < t < hole[1]):
            continue
        last = msg.seq
        pos = tuple(x + rng.gauss(0.0, noise_m) for x in msg.pos)
        quat = msg.quat
        for axis in ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)):
            quat = quat_mul(quat, quat_from_axis_angle(axis, math.radians(rng.gauss(0.0, noise_deg))))
        msg = protocol.PoseMessage(msg.seq, t, msg.tracking_state, msg.tracking_reason, pos, quat)
        if during:
            during(session, t)
        cam = session.update(msg)
        rec.add(msg, cam, None, session.raw_camera, session.segment, session.cut)
    return rec.stop(), lambda t: apply_anchor(anchor, 1.0, calib, traj(t))


def both(take, truth):
    def track(pose):
        return [(k.t + take.t0, k.camera) for k in resample(take, 24.0, 1, pose)]

    return misura.compare(track(None), truth), misura.compare(track(solver_for(take)), truth)


@pytest.mark.parametrize("wifi", [None, "far"])
@pytest.mark.parametrize("noise", [(0.0, 0.0), (0.002, 0.2)])
def test_the_solved_take_is_closer_to_the_truth(wifi, noise):
    live, solved = both(*shoot(wifi, *noise))
    print("live  ", live)
    print("solved", solved)
    assert solved["rms_cm"] < live["rms_cm"] and solved["rms_deg"] < live["rms_deg"]
    assert solved["max_cm"] <= 1.1 * live["max_cm"] and solved["max_deg"] <= 1.1 * live["max_deg"]
    assert abs(solved["delay_pos_ms"]) <= 2 and abs(solved["delay_rot_ms"]) <= 2
    assert solved["step_kept"] >= max(0.9, live["step_kept"])


def test_a_gap_is_filled_with_a_curve():
    """0,4 s senza rete durante la panoramica a schiaffo: la retta taglia la curva, il solver no."""
    live, solved = both(*shoot(hole=(15.2, 15.6)))
    print(live, solved)
    assert solved["max_deg"] < 0.7 * live["max_deg"], (live["max_deg"], solved["max_deg"])


def jitter(track, a, b):
    """Scatto fra chiavi vicine (differenza seconda), in mm."""
    p = [k.camera.pos for k in track if a <= k.t <= b]
    d = [
        math.dist([x + z for x, z in zip(u, w, strict=True)], [2.0 * y for y in v])
        for u, v, w in zip(p, p[1:], p[2:], strict=False)
    ]
    return 1000.0 * math.sqrt(sum(x * x for x in d) / len(d))


def test_still_shots_do_not_shake_more_than_live():
    take, _truth = shoot(None, 0.002, 0.2)
    live, solved = resample(take, 24.0), resample(take, 24.0, 1, solver_for(take))
    print(jitter(live, 0.5, 3.5), jitter(solved, 0.5, 3.5))
    assert jitter(solved, 0.5, 3.5) <= jitter(live, 0.5, 3.5)


def test_freeze_stays_frozen_and_recenter_stays_a_cut():
    def during(session, t):
        if 8.0 <= t < 8.017:
            session.freeze()
        if 9.0 <= t < 9.017:
            session.unfreeze()
        if 10.0 <= t < 10.017:
            session.recenter()

    take, _truth = shoot(during=during)
    solver = solver_for(take)
    frozen = next(s.camera for s in take.samples if s.t > 8.5)
    for t in (8.4, 8.6, 8.9):
        assert math.dist(solver(t).pos, frozen.pos) < 1e-9
    cut = next(i for i, s in enumerate(take.samples) if s.cut)
    a, b = take.samples[cut - 1], take.samples[cut]
    live_step = math.dist(a.camera.pos, b.camera.pos)
    assert live_step > 0.5 and math.dist(solver(a.t).pos, solver(b.t).pos) == pytest.approx(live_step, abs=0.03)
    # altrove nessuno scatto: a 1,1 m/s in 1/240 s si fanno 5 mm
    ts = [take.t0 + i / 240.0 for i in range(int(take.duration * 240))]
    steps = [math.dist(solver(u).pos, solver(v).pos) for u, v in pairwise(ts) if not (a.t - 0.01 < u < b.t + 0.01)]
    assert max(steps) < 0.02, max(steps)


def test_old_takes_and_filter_off_keep_the_live_camera(tmp_path):
    take, _truth = shoot()
    old = Take("old", tuple(type(s)(*[getattr(s, n) for n in s.__slots__[:8]]) for s in take.samples))
    assert solver_for(old) is None
    assert keys_for_take(old, 24.0, 1) == keys_for_take(old, 24.0, 1, refine=False)
    back = load_take(save_take(take, tmp_path / "t.magicam.json"))
    assert back.samples == take.samples
    assert keys_for_take(back, 24.0, 1)[0] != keys_for_take(back, 24.0, 1, refine=False)[0]


# --- salti di ARKit -----------------------------------------------------------------------------------------------


def jumped(jump: Transform, wifi=None, single=False):
    """La camminata con un salto del mondo di ARKit a 8 s, tracking sempre buono. Torna (sessione, scatti in cm)."""
    traj, session = operator_walk(), Session()
    session.calibrate(traj(2.0), ANCHOR)
    out = []
    for i in range(120, 1200):
        t = i / 60.0
        p = traj(t)
        if (i == 480) if single else (i >= 480):
            p = jump.compose(p)
        ok = protocol.TrackingState.NORMAL, protocol.TrackingReason.NONE
        out.append(session.update(protocol.PoseMessage(i, t, *ok, p.pos, p.quat)))
    return session, [100.0 * math.dist(a.pos, b.pos) for a, b in pairwise(out)], out


SHIFT = Transform((0.25, 0.0, -0.1))
TURN = Transform((0.0, 0.0, 0.0), quat_from_axis_angle((0.0, 1.0, 0.0), math.radians(15.0)))


@pytest.mark.parametrize("jump", [SHIFT, TURN])
@pytest.mark.parametrize("single", [False, True])
def test_a_tracking_jump_does_not_reach_the_camera(jump, single, monkeypatch):
    clean = max(jumped(Transform())[1])
    session, steps, out = jumped(jump, single=single)
    assert session.state().jumps == (2 if single else 1)
    assert max(steps) < clean + 0.5, (max(steps), clean)
    turns = [math.degrees(quat_angle(a.quat, b.quat)) for a, b in pairwise(out[355:365])]
    assert max(turns) < 1.5, turns
    # contrasto: senza la regola lo stesso salto si vede
    monkeypatch.setattr(Session, "_jumped", lambda *_a: False)
    assert max(jumped(jump, single=single)[1]) > clean + 5.0


@pytest.mark.parametrize("wifi", [None, "home", "crowded", "far"])
def test_a_fast_hand_is_not_a_jump(wifi):
    take, _truth = shoot(wifi, 0.002, 0.2)
    assert take.samples[-1].segment == take.samples[0].segment
    session = Session()
    session.calibrate(Transform(), ANCHOR)
    for i in range(300):  # scossa: 4 Hz, 15 cm e 20 gradi
        t = i / 60.0
        a = math.sin(math.tau * 4.0 * t)
        q = quat_from_axis_angle((0.0, 1.0, 0.0), math.radians(20.0 * a))
        ok = protocol.TrackingState.NORMAL, protocol.TrackingReason.NONE
        session.update(protocol.PoseMessage(i, t, *ok, (0.15 * a, 0.0, 0.0), q))
    assert session.state().jumps == 0
