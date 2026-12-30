"""F: un'eccezione mentre si tratta un pacchetto non deve uccidere il thread di ricezione in silenzio."""

import socket

from linkhelp import command, pose, wait_until

from magicam.protocol import Command
from magicam.receiver import Receiver


def run(r: Receiver, first: bytes) -> None:
    r.start()
    try:
        phone = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        phone.sendto(first, ("127.0.0.1", r.port))
        assert wait_until(lambda: r.stats.internal_errors == 1 or not r._thread.is_alive(), 2.0)
        for i in range(10):
            phone.sendto(pose(i + 1, 1.0 + i / 60.0), ("127.0.0.1", r.port))
        assert wait_until(lambda: r.stats.received >= 10, 2.0), "the receiver thread died"
        assert r.stats.internal_errors == 1
        phone.close()
    finally:
        r.stop()


def test_an_exception_in_the_command_callback_does_not_kill_the_thread():
    def boom(_msg, _addr):
        raise RuntimeError("callback bug")

    run(Receiver(port=0, host="127.0.0.1", on_command=boom), command(Command.FREEZE))


def test_an_exception_while_handling_a_pose_does_not_kill_the_thread(monkeypatch):
    r = Receiver(port=0, host="127.0.0.1")
    real = r._accept_pose
    state = {"first": True}

    def flaky(msg, addr, now):
        if state["first"]:
            state["first"] = False
            raise RuntimeError("handler bug")
        real(msg, addr, now)

    monkeypatch.setattr(r, "_accept_pose", flaky)
    run(r, pose(0, 0.5))
