"""R6: l'abbinamento regge i PING persi finche' il telefono trasmette; scade col silenzio o col codice nuovo."""

from linkhelp import A, B, command, pose

from magicam.protocol import Command
from magicam.receiver import PAIR_TTL_S, Receiver

TOKEN = 123456


def test_lost_pings_do_not_drop_poses_that_arrived():
    r = Receiver(port=0, expected_token=TOKEN)
    r._handle(command(Command.PING, token=TOKEN), A, 0.0)
    n = int((PAIR_TTL_S + 5.0) * 60)  # 8 s di pose, e nessun PING arriva piu'
    for i in range(n):
        r._handle(pose(i, 10.0 + i / 60.0), A, 0.01 + i / 60.0)
    assert r.stats.unpaired == 0
    assert r.stats.received == n


def test_pairing_expires_after_real_silence():
    # contrasto: zitto del tutto (ne' pose ne' PING) oltre PAIR_TTL_S -> non piu' abbinato
    r = Receiver(port=0, expected_token=TOKEN)
    r._handle(command(Command.PING, token=TOKEN), A, 0.0)
    r._handle(pose(0, 10.0), A, 0.1)
    r._handle(pose(1, 20.0), A, 0.1 + PAIR_TTL_S + 0.5)
    assert r.stats.received == 1 and r.stats.unpaired == 1


def test_a_new_code_unpairs_everybody():
    r = Receiver(port=0, expected_token=TOKEN)
    r._handle(command(Command.PING, token=TOKEN), A, 0.0)
    r._handle(pose(0, 10.0), A, 0.1)
    r.expected_token = 654321
    r._handle(pose(1, 10.1), A, 0.2)
    assert r.stats.received == 1 and r.stats.unpaired == 1
    r._handle(command(Command.PING, token=654321), A, 0.3)
    r._handle(pose(2, 10.2), A, 0.4)
    assert r.stats.received == 2


def test_poses_do_not_pair_a_phone_that_never_had_the_code():
    # contrasto: trasmettere non basta, serve essere stati abbinati
    r = Receiver(port=0, expected_token=TOKEN)
    for i in range(300):
        r._handle(pose(i, 10.0 + i / 60.0), B, i / 60.0)
    assert r.stats.received == 0 and r.stats.unpaired == 300
