"""Subito dopo un riavvio dell'app, un ritardatario del flusso vecchio (seq alto, tempo vecchio) non deve passare.

Il suo seq e' «in avanti» rispetto al flusso nuovo: senza guardare il tempo verrebbe accettato e conterebbe
centinaia di pose perse, e la posa dopo sembrerebbe un altro riavvio.
"""

from linkhelp import A, pose

from magicam.receiver import Receiver


def restarted() -> Receiver:
    r = Receiver(port=0)
    for i in range(600):
        r._handle(pose(i, 100.0 + i / 60.0), A, i / 60.0)
    for i in range(5):  # l'app riparte: seq 0..4, tempo avanti
        r._handle(pose(i, 111.0 + i / 60.0), A, 11.0 + i / 60.0)
    assert r.stats.received == 605 and r.stats.restarts == 1
    return r


def test_a_late_packet_of_the_old_stream_is_dropped_after_a_restart():
    r = restarted()
    r._handle(pose(599, 100.0 + 599 / 60.0), A, 11.1)  # il ritardatario
    for i in range(5, 10):
        r._handle(pose(i, 111.0 + i / 60.0), A, 11.1 + i / 60.0)
    assert r.stats.lost == 0
    assert r.stats.restarts == 1
    assert r.stats.reordered == 1
    assert r.stats.received == 610
    latest = r.latest()
    assert latest is not None and latest[0].seq == 9


def test_a_real_gap_in_the_new_stream_still_counts_as_loss():
    # contrasto: seq in avanti col tempo in avanti e' una perdita vera
    r = restarted()
    r._handle(pose(8, 111.0 + 8 / 60.0), A, 11.2)
    assert r.stats.lost == 3 and r.stats.received == 606 and r.stats.reordered == 0
