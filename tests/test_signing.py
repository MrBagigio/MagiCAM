"""Firma dei messaggi (v3). Prima la libreria contro vettori di una fonte esterna, poi il ricevitore vero.

Ogni prova ha il suo contrasto: lo stesso pacchetto con la firma giusta passa.
"""

import hashlib
import hmac
import time

import pytest
from linkhelp import A, B, command, pose, wait_until

from magicam import protocol, receiver, signing
from magicam.fake_phone import FakePhone
from magicam.protocol import Command
from magicam.receiver import Receiver

SECRET = bytes(range(16))
OTHER = bytes(range(1, 17))

# RFC 4231, casi 1 e 2: HMAC-SHA256. Fonte esterna, non il nostro codice.
RFC4231 = [
    (b"\x0b" * 20, b"Hi There", "b0344c61d8db38535ca8afceaf0bf12b881dc200c9833da726e9376c2e32cff7"),
    (b"Jefe", b"what do ya want for nothing?", "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843"),
]


def test_hmac_sha256_matches_the_rfc_4231_vectors():
    for key, data, want in RFC4231:
        assert hmac.new(key, data, hashlib.sha256).hexdigest() == want
        assert signing._mac(key, data).hex() == want


def test_a_sealed_datagram_opens_only_with_its_key_and_untouched():
    key = signing.static_key(SECRET, signing.PHONE_TO_PC)
    plain = pose(7, 1.5)
    sealed = signing.seal(key, plain)
    assert len(sealed) == len(plain) + signing.TAG_SIZE and signing.version_of(sealed) == 3
    assert signing.open_sealed(key, sealed) == plain
    # chiave di un altro segreto, e chiave dell'altro verso
    assert signing.open_sealed(signing.static_key(OTHER, signing.PHONE_TO_PC), sealed) is None
    assert signing.open_sealed(signing.static_key(SECRET, signing.PC_TO_PHONE), sealed) is None
    # un bit cambiato, ovunque: non passa
    for i in range(len(sealed)):
        broken = bytearray(sealed)
        broken[i] ^= 1
        assert signing.open_sealed(key, bytes(broken)) is None, i
    assert signing.open_sealed(key, sealed[:10]) is None and signing.open_sealed(key, b"") is None


def test_known_vector_shared_with_the_app():
    key = signing.session_key(SECRET, signing.PHONE_TO_PC, bytes.fromhex("0102030405060708"), 0xCAFEF00D)
    assert key.hex() == VETTORE_CHIAVE
    assert signing.seal(key, command(Command.CALIBRATE, 0, 0.0, seq=3)).hex() == VETTORE_FIRMATO


def test_the_key_as_text_goes_and_comes_back_and_never_shows_in_an_error():
    text = signing.secret_to_text(SECRET)
    assert len(text.replace("-", "")) == 26
    assert signing.text_to_secret(text) == SECRET == signing.text_to_secret(text.lower().replace("-", " "))
    with pytest.raises(ValueError) as e:
        signing.text_to_secret("AAAA-BBBB")
    assert "AAAA" not in str(e.value)
    assert signing.new_secret() != signing.new_secret() and len(signing.new_secret()) == 16


# --- il ricevitore vero -----------------------------------------------------------------------------------------------


@pytest.fixture
def rig():
    r = Receiver(port=0, host="127.0.0.1")
    r.set_secret(SECRET)
    r.start()
    phones = []

    def phone(**kw) -> FakePhone:
        p = FakePhone(("127.0.0.1", r.port), **{"secret": SECRET, **kw})
        phones.append(p)
        p.connect()
        return p

    yield r, phone
    for p in phones:
        p.close()
    r.stop()


def test_a_signed_phone_moves_the_camera(rig):
    r, phone = rig
    p = phone()
    assert p.session_ready
    p.run(1.0)
    assert wait_until(lambda: r.stats.received == 60)
    assert (r.stats.bad_signature, r.stats.unsigned, r.stats.replayed) == (0, 0, 0)
    assert r.latest()[0].seq == 59


def test_without_the_secret_nothing_passes(rig):
    r, phone = rig
    for bad in (phone(secret=OTHER), phone(secret=None)):  # un altro segreto, e un'app di prima (v2, non firmata)
        bad.run(0.5)
    time.sleep(0.2)
    assert r.stats.received == 0 and r.stats.commands == 0
    assert r.stats.bad_signature >= 1 and r.stats.unsigned >= 30  # l'app vecchia si CONTA: il pannello puo' dirlo
    # contrasto
    good = phone()
    good.run(0.5)
    assert wait_until(lambda: r.stats.received == 30)


def test_an_altered_packet_and_a_repeated_one_are_refused():
    r = Receiver(port=0, host="127.0.0.1")
    r.set_secret(SECRET)
    run = 77
    r._handle(signing.seal(signing.static_key(SECRET, signing.PHONE_TO_PC), command(Command.PING, run)), A, 0.0)
    key = signing.session_key(SECRET, signing.PHONE_TO_PC, r.session_nonce, run)
    first = signing.seal(key, pose(1, 1.0))
    r._handle(first, A, 0.01)
    assert r.stats.received == 1
    altered = bytearray(signing.seal(key, pose(2, 1.1, x=0.5)))
    altered[30] ^= 0x40  # la posizione cambiata in viaggio
    r._handle(bytes(altered), A, 0.02)
    assert r.stats.received == 1 and r.stats.bad_signature == 1
    # lo stesso pacchetto rimandato, subito e dopo un lungo silenzio (dove la v2 lo prendeva per un'app ripartita)
    r._handle(first, A, 0.03)
    r._handle(first, A, 60.0)
    assert r.stats.received == 1 and r.stats.replayed == 2
    # un comando ripetuto
    calibrate = signing.seal(key, command(Command.CALIBRATE, 0, 0.0, seq=5))
    got = []
    r.on_command = lambda m, a: got.append(m.cmd)
    r._handle(calibrate, A, 60.1)
    r._handle(calibrate, A, 60.2)
    assert got == [Command.CALIBRATE] and r.stats.replayed == 3
    # contrasto: il pacchetto dopo, buono, passa
    r._handle(signing.seal(key, pose(2, 1.1)), A, 60.3)
    assert r.stats.received == 2


def test_packets_of_another_session_are_refused_and_the_phone_recovers_by_itself(rig):
    r, phone = rig
    p = phone()
    p.run(0.5)
    assert wait_until(lambda: r.stats.received == 30)
    old = p.nonce
    r.set_secret(SECRET)  # il regista fa Stop e Start: numero di sessione nuovo, telefono acceso
    assert r.session_nonce != old
    p.run(2.0, t_from=0.5)  # le prime pose hanno la chiave vecchia; al PING dopo il telefono prende quella nuova
    # il telefono finto corre piu' veloce della rete: la risposta si legge anche dopo la corsa, come fa l'app
    assert wait_until(lambda: (p.poll(), p.nonce == r.session_nonce)[1])
    assert r.stats.bad_signature >= 1
    # quante pose della corsa di prima siano gia' passate dipende da quando e' arrivata la risposta: si guarda
    # che le 30 nuove arrivino tutte, fino all'ultima mandata
    before = r.stats.received
    p.run(0.5, t_from=2.5)
    assert wait_until(lambda: r.latest()[0].seq == p._seq - 1 and r.stats.received >= before + 30)


def test_the_app_restarted_from_seq_zero_still_works(rig):
    r, phone = rig
    p = phone()
    p.run(0.5)
    assert wait_until(lambda: r.stats.received == 30)
    first_run = p.run_id
    # come in v2: la stessa app su una porta nuova subentra quando la vecchia tace da STALE_AFTER_S
    wait_until(lambda: False, timeout=receiver.STALE_AFTER_S + 0.1)
    p.restart_app()
    assert p.run_id != first_run and p.session_ready
    p.run(0.5, t_from=10.0)
    assert wait_until(lambda: r.stats.received == 60)
    assert r.stats.replayed == 0 and r.latest()[0].seq == 29


def test_a_packet_signed_by_the_pc_does_not_pass_as_one_from_the_phone():
    r = Receiver(port=0, host="127.0.0.1")
    r.set_secret(SECRET)
    run = 5
    r._handle(signing.seal(signing.static_key(SECRET, signing.PHONE_TO_PC), command(Command.PING, run)), A, 0.0)
    wrong_way = signing.session_key(SECRET, signing.PC_TO_PHONE, r.session_nonce, run)
    r._handle(signing.seal(wrong_way, pose(1, 1.0)), A, 0.01)
    assert r.stats.received == 0 and r.stats.bad_signature == 1


def test_a_forged_address_no_longer_keeps_the_real_phone_out():
    """Il limite noto di `test_hardening` ribaltato: con la firma non c'e' un freno da esaurire."""
    r = Receiver(port=0, host="127.0.0.1")
    r.set_secret(SECRET)
    forged = (A[0], 40000)
    for i in range(200):
        r._handle(command(Command.PING, 100000 + i), forged, 0.0)  # v2 col codice sbagliato
        r._handle(signing.seal(signing.static_key(OTHER, signing.PHONE_TO_PC), command(Command.PING, i)), forged, 0.0)
    run = 9
    r._handle(signing.seal(signing.static_key(SECRET, signing.PHONE_TO_PC), command(Command.PING, run)), A, 0.0)
    key = signing.session_key(SECRET, signing.PHONE_TO_PC, r.session_nonce, run)
    r._handle(signing.seal(key, pose(1, 1.0)), A, 0.01)
    assert r.stats.received == 1 and r.stats.throttled == 0
    assert r.stats.unsigned == 200 and r.stats.bad_signature == 200
    # e un saluto vecchio rimandato dall'indirizzo del telefono non lo sgancia
    old = signing.seal(signing.static_key(SECRET, signing.PHONE_TO_PC), command(Command.PING, 1234))
    for _ in range(10):
        r._handle(old, A, 0.02)
    r._handle(signing.seal(key, pose(2, 1.1)), A, 0.03)
    assert r.stats.received == 2


def test_the_session_number_lost_once_arrives_with_the_next_ping(rig):
    r, _phone = rig
    p = FakePhone(("127.0.0.1", r.port), secret=SECRET)
    p.drop_next_session = True  # la prima risposta del PC si perde
    p.connect()
    try:
        assert not p.session_ready
        p.run(0.5)  # senza numero di sessione il telefono non manda pose
        time.sleep(0.1)
        assert r.stats.received == 0 and p.waiting == 30
        p.run(1.5, t_from=0.5)  # al PING dopo arriva (letta anche dopo la corsa: la rete e' piu' lenta del ciclo)
        assert wait_until(lambda: (p.poll(), p.session_ready)[1])
        p.run(0.5, t_from=2.0)  # se la risposta e' arrivata a corsa in piedi, qualche posa e' gia' partita prima
        assert wait_until(lambda: r.stats.received >= 30 and r.latest()[0].seq == p._seq - 1)
    finally:
        p.close()


def test_the_phone_ignores_an_older_session_number(rig):
    _r, phone = rig
    p = phone()
    current = p.nonce
    older = signing.pack_session(SECRET, 1, signing.new_nonce(signing.nonce_time(current) - 100), p.run_id)
    assert p.offer_session(older) is False and p.nonce == current
    forged = signing.pack_session(OTHER, 1, signing.new_nonce(signing.nonce_time(current) + 100), p.run_id)
    assert p.offer_session(forged) is False and p.nonce == current
    # contrasto: uno piu' nuovo, firmato giusto, si prende
    newer = signing.pack_session(SECRET, 1, signing.new_nonce(signing.nonce_time(current) + 100), p.run_id)
    assert p.offer_session(newer) is True and p.nonce != current


def test_stats_reach_the_phone_signed_and_a_forged_one_does_not(rig):
    r, phone = rig
    p = phone()
    p.run(0.2)
    assert wait_until(lambda: r.stats.received == 12)
    r.send_to_sender(protocol.pack_stats(protocol.StatsMessage(1, 1.0, 12, 0, 0.0, 1)))
    assert wait_until(lambda: (p.poll(), p.stats is not None)[1])
    assert p.stats.received == 12
    assert p.accepts(protocol.pack_stats(protocol.StatsMessage(2, 1.0, 999, 0, 0.0, 1))) is False  # non firmato


def test_what_a_signature_costs_per_pose():
    key = signing.session_key(SECRET, signing.PHONE_TO_PC, b"12345678", 1)
    data = signing.seal(key, pose(1, 1.0))
    n = 20000
    t = time.perf_counter()
    for _ in range(n):
        signing.open_sealed(key, data)
    per_pose_us = (time.perf_counter() - t) / n * 1e6
    print(f"\nverify: {per_pose_us:.1f} us per pose")
    assert per_pose_us < 200.0  # a 60 Hz sono meno di 12 ms al secondo anche nel caso peggiore


def test_without_a_secret_everything_is_as_before():
    r = Receiver(port=0, host="127.0.0.1")
    r._handle(pose(1, 1.0), B, 0.0)
    assert r.stats.received == 1 and r.secret_set is False


VETTORE_CHIAVE = "6bc7d2672678aafd4060adc8f3a4d8fb9fc2966340868043277e9ef2ce602dfc"
VETTORE_FIRMATO = "4d47433203000200030000000000000000000000010000000000000000001e3a9190cd011dfdd5470f5dc62b28ce"


# --- riletto dall'altra chat: la memoria dei ripetuti non deve dipendere dall'indirizzo -------------------------------

X_OTHER_IP = ("10.0.0.66", 40001)
X_OTHER_PORT = (A[0], 40002)


def _session(run: int = 7):
    r = Receiver(port=0, host="127.0.0.1")
    r.set_secret(SECRET)
    hello = signing.seal(signing.static_key(SECRET, signing.PHONE_TO_PC), command(Command.PING, run))
    r._handle(hello, A, 0.0)
    key = signing.session_key(SECRET, signing.PHONE_TO_PC, r.session_nonce, run)
    got = []
    r.on_command = lambda m, a: got.append((m.cmd, a))
    return r, hello, key, got


@pytest.mark.parametrize("thief", [X_OTHER_IP, X_OTHER_PORT])
def test_recorded_packets_do_not_pass_from_another_address(thief):
    r, hello, key, got = _session()
    poses = [signing.seal(key, pose(i, 1.0 + i / 60.0)) for i in range(1, 11)]
    for i, p in enumerate(poses):
        r._handle(p, A, 0.01 * i)
    stop = signing.seal(key, command(Command.REC_STOP, 0, 0.0, seq=5))
    r._handle(stop, A, 0.2)
    assert r.stats.received == 10 and [c for c, _ in got] == [Command.REC_STOP]
    # chi ha registrato tutto rimanda il saluto dal SUO indirizzo, poi il resto; il telefono tace da un minuto
    r._handle(hello, thief, 60.0)
    r._handle(stop, thief, 60.1)
    for i, p in enumerate(poses):
        r._handle(p, thief, 60.2 + 0.01 * i)
    assert [c for c, _ in got] == [Command.REC_STOP]
    assert r.stats.received == 10 and r.stats.replayed == 11
    # contrasto: il telefono vero, che ha cambiato indirizzo davvero, con pacchetti nuovi passa
    r._handle(signing.seal(key, pose(11, 70.0)), thief, 120.0)
    r._handle(signing.seal(key, command(Command.CALIBRATE, 0, 0.0, seq=6)), thief, 120.1)
    assert r.stats.received == 11 and [c for c, _ in got][-1] is Command.CALIBRATE


def test_replayed_hellos_from_many_addresses_do_not_evict_the_real_phone():
    r, hello, key, _got = _session()
    r._handle(signing.seal(key, pose(1, 1.0)), A, 0.01)
    old_runs = [
        signing.seal(signing.static_key(SECRET, signing.PHONE_TO_PC), command(Command.PING, 5000 + i))
        for i in range(200)
    ]
    for i in range(200):
        r._handle(hello, (f"10.1.{i // 250}.{i % 250 + 1}", 40000), 0.02)  # lo stesso saluto da 200 indirizzi
        r._handle(old_runs[i], (f"10.2.{i // 250}.{i % 250 + 1}", 40000), 0.02)  # 200 saluti di corse di prima
    r._handle(signing.seal(key, pose(2, 1.1)), A, 0.03)
    assert r.stats.received == 2 and r.stats.bad_signature == 0
    assert len(r._runs) <= receiver.RUN_TABLE_MAX


def test_a_replayed_hello_does_not_become_the_one_we_answer_to():
    r, hello, key, _got = _session()
    r._handle(signing.seal(key, command(Command.CALIBRATE, 0, 0.0, seq=2)), A, 0.01)
    assert r._last_sender == A
    r._handle(hello, X_OTHER_IP, 0.02)
    assert r._last_sender == A
    assert (
        r._seal_for(X_OTHER_IP, b"MGC2" + bytes(29)) is None
    )  # niente stats ne' mirino firmati per chi ha solo salutato
    assert r._seal_for(A, b"MGC2" + bytes(29)) is not None


def test_the_vectors_the_swift_tests_use_are_what_python_produces():
    """`ios/.../SigningTests.swift` ha questi stessi esadecimali: se qui cambiano, la' devono cambiare."""
    nonce, run = bytes.fromhex("0102030405060708"), 0xCAFEF00D
    assert signing.secret_to_text(SECRET) == "AAAQ-EAYE-AUDA-OCAJ-BIFQ-YDIO-B4"
    assert signing.text_to_secret("AAAQ-EAYE-AUDA-OCAJ-BIFQ-YDIO-B5") == SECRET  # i bit che avanzano non si guardano
    assert signing.static_key(SECRET, signing.PHONE_TO_PC).hex().startswith("b6b8b0cbea55039f")
    assert signing.static_key(SECRET, signing.PC_TO_PHONE).hex().startswith("ad3e2932bfe93b4a")
    assert signing.session_key(SECRET, signing.PC_TO_PHONE, nonce, run).hex().startswith("b94b0d0dd233e60d")
    assert signing.pack_session(SECRET, 1, nonce, run).hex().endswith("0df0feca88206c5ce0a94cb5f594515d28475278")
    hello = protocol.pack_command(protocol.CommandMessage(1, 2.0, Command.PING, run, 0.0))
    assert (
        signing.seal(signing.static_key(SECRET, signing.PHONE_TO_PC), hello)
        .hex()
        .endswith("4eff00e50bf0f91883f30f4c19a51cee")
    )
    stats = protocol.pack_stats(protocol.StatsMessage(2, 1.5, 12, 3, 0.25, 5))
    sealed = signing.seal(signing.session_key(SECRET, signing.PC_TO_PHONE, nonce, run), stats)
    assert sealed.hex().endswith("f5f3c46cab99e9e25beafef7e483ee1d")
