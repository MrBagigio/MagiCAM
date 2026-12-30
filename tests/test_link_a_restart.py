"""A: l'app si ferma e riparte col pannello aperto. Il telefono ricomincia da seq 0: le pose nuove devono passare.

Contrasto: un pacchetto davvero vecchio (seq E tempo del sensore indietro) resta scartato.
"""

from linkhelp import A, pose

from magicam.protocol import PoseMessage, TrackingReason, TrackingState
from magicam.receiver import Receiver
from magicam.session import Session


def stream(r: Receiver, first_seq: int, n: int, t0: float, now0: float) -> None:
    for i in range(n):
        r._handle(pose(first_seq + i, t0 + i / 60.0), A, now0 + i / 60.0)


def test_restart_from_seq_zero_is_accepted_and_not_counted_as_loss():
    r = Receiver(port=0)
    stream(r, 0, 600, t0=100.0, now0=0.0)
    assert r.stats.received == 600
    # l'app riparte 1 s dopo: seq da 0, l'orologio del sensore (tempo dall'accensione) va avanti
    stream(r, 0, 60, t0=111.0, now0=11.0)
    assert r.stats.received == 660
    assert r.stats.reordered == 0
    assert r.stats.lost == 0
    assert r.stats.restarts == 1
    latest = r.latest()
    assert latest is not None and latest[0].seq == 59


def test_a_really_old_packet_is_still_dropped():
    r = Receiver(port=0)
    stream(r, 0, 600, t0=100.0, now0=0.0)
    r._handle(pose(300, 105.0), A, 10.01)  # seq vecchio E tempo vecchio: un ritardatario
    r._handle(pose(599, 100.0 + 599 / 60.0), A, 10.02)  # duplicato esatto
    assert r.stats.received == 600 and r.stats.reordered == 2 and r.stats.restarts == 0
    latest = r.latest()
    assert latest is not None and latest[0].seq == 599


def test_restart_after_a_phone_reboot_is_accepted_after_silence():
    # telefono riavviato: seq da 0 e tempo del sensore da quasi 0. Lo si riconosce dal silenzio che c'e' stato.
    r = Receiver(port=0)
    stream(r, 0, 600, t0=5000.0, now0=0.0)
    stream(r, 0, 30, t0=12.0, now0=70.0)
    assert r.stats.received == 630 and r.stats.reordered == 0 and r.stats.restarts == 1


def test_session_does_not_jump_when_the_sensor_clock_goes_back():
    # dopo un riavvio del telefono il mondo ARKit e' nuovo: la camera deve ripartire da dov'e', non saltare
    from magicam.math3d import Transform

    def msg(seq, t, x):
        return PoseMessage(seq, t, TrackingState.NORMAL, TrackingReason.NONE, (x, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0))

    s = Session(filter_enabled=False)
    s.update(msg(0, 5000.0, 0.0))
    s.calibrate(Transform((0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0)), Transform((1.0, 2.0, 3.0), (0.0, 0.0, 0.0, 1.0)))
    cam = s.update(msg(1, 5000.1, 0.25))
    assert cam is not None and abs(cam.pos[0] - 1.25) < 1e-9
    cam2 = s.update(msg(0, 12.0, 7.0))  # mondo nuovo: il telefono «e'» a 7 m
    assert cam2 is not None and abs(cam2.pos[0] - 1.25) < 1e-9
    assert s.state().reanchors == 1
