"""B: su Windows una risposta a una porta chiusa torna come ConnectionResetError al recvfrom successivo.

Il thread non deve morire; e se muore per un errore vero, deve vedersi come guasto.
"""

import socket

from linkhelp import bridge, command, pose, wait_until

from magicam.protocol import Command
from magicam.receiver import Receiver


def test_reply_to_a_closed_port_does_not_kill_the_receiver():
    r = Receiver(port=0, host="127.0.0.1")
    r.start()
    try:
        phone = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        phone.sendto(command(Command.PING), ("127.0.0.1", r.port))
        assert wait_until(lambda: r.stats.commands == 1)
        phone.close()  # l'app ha chiuso la porta
        for _ in range(5):
            r.send_to_sender(b"stats")  # il ponte manda le stats: su Windows torna WSAECONNRESET
        phone2 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        for i in range(20):
            phone2.sendto(pose(i, 1.0 + i / 60.0), ("127.0.0.1", r.port))
        assert wait_until(lambda: r.stats.received == 20), (r.stats.received, r.alive)
        assert r.alive and r.fault is None
        phone2.close()
    finally:
        r.stop()


class BrokenSocket:
    """Un socket il cui recvfrom fallisce con un errore vero (non un reset)."""

    def __init__(self, real: socket.socket) -> None:
        self.real = real

    def fileno(self) -> int:
        return self.real.fileno()

    def recvfrom(self, _n: int):
        raise OSError(10050, "network is down")

    def close(self) -> None:
        self.real.close()


def test_a_dead_receiver_thread_shows_as_a_fault(monkeypatch):
    b, r, _calls = bridge(monkeypatch)
    r.start()
    try:
        assert r.alive and r.fault is None  # contrasto: sano
        real = r._sock
        assert real is not None
        r._sock = BrokenSocket(real)  # type: ignore[assignment]
        r._thread.join(timeout=0.2)  # il loop tiene il socket vecchio: lo sveglio con un pacchetto
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.sendto(b"x", ("127.0.0.1", r.port))
        s.close()
        # il loop legge self._sock a ogni giro: al prossimo pacchetto trova il socket rotto
        assert wait_until(lambda: r.fault is not None), "receiver thread died without a fault"
        assert not r.alive
        b.tick()
        assert b.fault is not None and "network" in b.fault
    finally:
        r.stop()
