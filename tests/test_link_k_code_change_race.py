"""Il cambio del codice e l'abbinamento non devono incrociarsi: chi ha il codice vecchio non resta abbinato.

La corsa fra thread si costruisce a mano: un lock finto fa cambiare il codice dal «pannello» proprio mentre il
thread di rete sta per prenderlo.
"""

from linkhelp import A, command, pose

from magicam.protocol import Command
from magicam.receiver import Receiver

OLD, NEW = 111111, 222222


class LockThatLetsThePanelIn:
    """Alla prima presa del lock, prima di concederlo, il pannello cambia il codice."""

    def __init__(self, receiver: Receiver) -> None:
        import threading

        self.real = threading.Lock()
        self.receiver = receiver
        self.armed = False

    def __enter__(self):
        if self.armed:
            self.armed = False
            self.receiver.expected_token = NEW
        self.real.acquire()
        return self

    def __exit__(self, *exc):
        self.real.release()
        return False


def racing_receiver() -> tuple[Receiver, LockThatLetsThePanelIn]:
    r = Receiver(port=0, expected_token=OLD)
    lock = LockThatLetsThePanelIn(r)
    r._lock = lock  # type: ignore[assignment]
    return r, lock


def test_a_ping_with_the_old_code_racing_the_change_does_not_stay_paired():
    r, lock = racing_receiver()
    lock.armed = True
    r._handle(command(Command.PING, token=OLD), A, 0.0)  # il codice cambia mentre questo PING e' in mano
    assert r.expected_token == NEW
    r._handle(pose(0, 1.0), A, 0.1)
    assert r.paired_senders(now=0.1) == []
    assert r.stats.received == 0 and r.stats.unpaired == 1


def test_a_pose_racing_the_change_does_not_pair_the_phone_again():
    r, lock = racing_receiver()
    r._handle(command(Command.PING, token=OLD), A, 0.0)
    lock.armed = True
    r._handle(pose(0, 1.0), A, 0.1)  # il codice cambia mentre questa posa e' in mano
    r._handle(pose(1, 1.1), A, 0.2)
    assert r.paired_senders(now=0.2) == []
    assert r.stats.received == 0


def test_without_a_race_the_old_code_pairs_and_the_new_one_is_needed_after():
    # contrasto: lo stesso giro senza corsa si comporta come sempre
    r, _lock = racing_receiver()
    r._handle(command(Command.PING, token=OLD), A, 0.0)
    r._handle(pose(0, 1.0), A, 0.1)
    assert r.stats.received == 1
    r.expected_token = NEW
    r._handle(pose(1, 1.1), A, 0.2)
    assert r.stats.received == 1 and r.stats.unpaired == 1
    r._handle(command(Command.PING, token=NEW), A, 0.3)
    r._handle(pose(2, 1.2), A, 0.4)
    assert r.stats.received == 2
