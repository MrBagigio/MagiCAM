"""`latency_ms` non e' una latenza: e' il ritardo sopra il minimo della finestra. Un ritardo fisso da' 0."""

from linkhelp import A, pose

from magicam.receiver import Receiver


def test_a_constant_delay_of_two_seconds_reads_zero():
    r = Receiver(port=0)
    for i in range(120):
        r._handle(pose(i, 100.0 + i / 60.0), A, 102.0 + i / 60.0)  # ogni posa arriva 2 s «dopo»
    assert abs(r.stats.latency_ms) < 1e-6
    assert r.stats.delay_over_min_ms == r.stats.latency_ms


def test_only_the_extra_delay_of_a_late_pose_shows():
    r = Receiver(port=0)
    for i in range(60):
        r._handle(pose(i, 100.0 + i / 60.0), A, 102.0 + i / 60.0)
    r._handle(pose(60, 101.0), A, 103.0 + 0.040)  # questa arriva 40 ms piu' tardi delle altre
    assert abs(r.stats.delay_over_min_ms - 40.0) < 1e-6
