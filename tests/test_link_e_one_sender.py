"""E: un solo telefono muove la camera, e il codice non si indovina a raffica."""

from linkhelp import A, B, command, pose

from magicam.protocol import Command
from magicam.receiver import PAIR_TTL_S, Receiver

TOKEN = 123456


def paired(r: Receiver, addr, now: float) -> None:
    r._handle(command(Command.PING, token=TOKEN), addr, now)


def test_two_paired_phones_do_not_mix_their_poses():
    r = Receiver(port=0, expected_token=TOKEN)
    paired(r, A, 0.0)
    paired(r, B, 0.0)
    for i in range(100):
        now = 0.1 + i / 60.0
        r._handle(pose(i, 50.0 + i / 60.0, x=1.0), A, now)
        r._handle(pose(i + 1, 900.0 + i / 60.0, x=-5.0), B, now)  # seq vicini: il secondo scavalcava il primo
    assert r.stats.received == 100  # solo il primo arrivato
    assert r.stats.other_sender == 100
    assert r.stats.lost == 0 and r.stats.reordered == 0
    assert all(m.pos[0] == 1.0 for m in r.drain_recent())


def test_the_second_phone_takes_over_when_the_first_goes_silent():
    r = Receiver(port=0, expected_token=TOKEN)
    paired(r, A, 0.0)
    for i in range(10):
        r._handle(pose(1000 + i, 50.0 + i / 60.0), A, 0.1 + i / 60.0)
    later = 0.3 + PAIR_TTL_S + 0.5
    paired(r, B, later)
    for i in range(10):
        r._handle(pose(i, 900.0 + i / 60.0), B, later + i / 60.0)
    assert r.stats.received == 20 and r.stats.lost == 0 and r.stats.reordered == 0
    assert r.stats.other_sender == 0


def test_same_phone_on_a_new_port_takes_over_without_waiting_for_the_long_silence():
    # l'app riavviata apre una connessione nuova: stesso IP, porta diversa. Subentra dopo STALE_AFTER_S di
    # silenzio della porta vecchia, non dopo i PAIR_TTL_S che servono a un altro telefono.
    r = Receiver(port=0, expected_token=TOKEN)
    paired(r, A, 0.0)
    for i in range(10):
        r._handle(pose(1000 + i, 50.0 + i / 60.0), A, 0.1 + i / 60.0)
    a2 = (A[0], A[1] + 1)
    paired(r, a2, 1.0)
    for i in range(10):
        r._handle(pose(i, 51.0 + i / 60.0), a2, 1.0 + i / 60.0)
    assert r.stats.received == 20 and r.stats.reordered == 0 and r.stats.lost == 0
    assert r.stats.takeovers == 1 and PAIR_TTL_S > 1.0


def test_guessing_the_code_is_slowed_down():
    r = Receiver(port=0, expected_token=TOKEN)
    for guess in range(50):  # raffica di tentativi nello stesso istante
        r._handle(command(Command.PING, token=guess), B, 1.0)
    r._handle(command(Command.PING, token=TOKEN), B, 1.0)  # anche il codice giusto, in piena raffica, non passa
    assert r.paired_senders(now=1.0) == []
    assert r.stats.throttled > 0
    # contrasto 1: un altro telefono non e' frenato
    r._handle(command(Command.PING, token=TOKEN), A, 1.0)
    assert r.paired_senders(now=1.0) == [A]
    # contrasto 2: passata la raffica, chi ha sbagliato puo' abbinarsi
    r._handle(command(Command.PING, token=TOKEN), B, 20.0)
    assert B in r.paired_senders(now=20.0)


def test_a_few_wrong_codes_do_not_lock_out_the_right_one():
    # chi ha scritto il codice sbagliato e lo corregge non deve aspettare
    r = Receiver(port=0, expected_token=TOKEN)
    for i in range(3):
        r._handle(command(Command.PING, token=1), A, float(i))
    r._handle(command(Command.PING, token=TOKEN), A, 3.0)
    assert r.paired_senders(now=3.0) == [A] and r.stats.throttled == 0
