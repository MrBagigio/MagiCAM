"""Due porte dello stesso IP non si rubano il posto a ogni pacchetto; l'app riaperta subentra appena la vecchia tace."""

from linkhelp import A, pose

from magicam.receiver import STALE_AFTER_S, Receiver

A2 = (A[0], A[1] + 1)


def test_two_ports_of_one_host_do_not_swap_at_every_packet():
    r = Receiver(port=0)  # senza codice
    for i in range(100):
        now = i / 60.0
        r._handle(pose(i, 50.0 + i / 60.0, x=1.0), A, now)
        r._handle(pose(i, 900.0 + i / 60.0, x=-5.0), A2, now)
    assert r.stats.takeovers == 0
    assert r.stats.received == 100 and r.stats.other_sender == 100
    assert all(m.pos[0] == 1.0 for m in r.drain_recent())


def test_the_reopened_app_takes_over_as_soon_as_the_old_port_is_silent():
    r = Receiver(port=0)
    for i in range(10):
        r._handle(pose(1000 + i, 50.0 + i / 60.0), A, i / 60.0)
    last_old = 9 / 60.0
    start = last_old + STALE_AFTER_S + 0.05
    for i in range(10):
        r._handle(pose(i, 51.0 + i / 60.0), A2, start + i / 60.0)
    assert r.stats.takeovers == 1
    assert r.stats.received == 20 and r.stats.other_sender == 0 and r.stats.lost == 0
