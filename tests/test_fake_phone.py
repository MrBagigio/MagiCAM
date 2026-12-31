"""Il telefono finto parla il protocollo intero col ricevitore VERO, su socket in loopback.

Prima di fidarsi dello strumento lo si passa su casi di cui si sa l'esito, e su un difetto gia' curato rimesso
apposta: se il telefono finto non lo vede, non serve a niente. Niente qui dice qualcosa di un iPhone vero.
"""

import pytest
from linkhelp import bridge, wait_until

from magicam import fake_phone, receiver
from magicam.fake_phone import IPHONE_13_PRO, FakePhone, FrameAssembler, hand
from magicam.protocol import Command, FrameChunk, StatsFlag
from magicam.simulator import still

CODE = 123456


@pytest.fixture
def rig(monkeypatch):
    b, r, _calls = bridge(monkeypatch)
    r.start()
    phones: list[FakePhone] = []

    def phone(**kw) -> FakePhone:
        p = FakePhone(("127.0.0.1", r.port), **kw)
        phones.append(p)
        p.connect()
        return p

    yield b, r, phone
    for p in phones:
        p.close()
    r.stop()


def stats_reach_the_phone(b, p: FakePhone, want) -> bool:
    def once() -> bool:
        b._last_stats_sent = 0.0  # forza l'invio: le stats vanno ogni mezzo secondo
        b.tick()
        p.poll()
        return p.stats is not None and want(p)

    return wait_until(once)


def test_the_phone_pairs_with_the_code_and_sends_its_lens(rig):
    _b, r, phone = rig
    r.expected_token = CODE
    p = phone(token=CODE)
    p.run(0.5)
    assert wait_until(lambda: r.stats.received == 30)
    msg = r.latest()[0]
    assert (msg.image_w, msg.image_h) == (IPHONE_13_PRO.image_w, IPHONE_13_PRO.image_h)
    assert msg.focal_px == pytest.approx(IPHONE_13_PRO.focal_px)
    # contrasto: col codice sbagliato le stesse pose non entrano
    wrong = phone(token=111111)
    wrong.run(0.5)
    assert wait_until(lambda: r.stats.unpaired == 30) and r.stats.received == 30


def test_commands_go_out_and_the_stats_come_back(rig):
    b, r, phone = rig
    p = phone()
    p.run(0.2)
    assert wait_until(lambda: r.stats.received == 12)
    assert stats_reach_the_phone(b, p, lambda p: p.stats.received == 12)
    assert not p.flag(StatsFlag.CALIBRATED) and not p.flag(StatsFlag.FROZEN)
    p.send(Command.CALIBRATE)
    p.send(Command.FREEZE)
    assert stats_reach_the_phone(b, p, lambda p: p.flag(StatsFlag.CALIBRATED) and p.flag(StatsFlag.FROZEN))
    assert not p.flag(StatsFlag.CALIBRATE_REFUSED)


def test_a_calibrate_with_bad_tracking_is_shown_as_refused(rig):
    b, r, phone = rig
    p = phone()
    p.tracking_ok = False
    p.run(0.2)
    assert wait_until(lambda: r.stats.received == 12)
    p.send(Command.CALIBRATE)
    assert stats_reach_the_phone(b, p, lambda p: p.flag(StatsFlag.CALIBRATE_REFUSED))
    assert not p.flag(StatsFlag.CALIBRATED)


def test_the_viewfinder_image_arrives_whole_and_ages(rig):
    b, r, phone = rig
    jpeg = bytes(range(256)) * 12  # 3072 byte: tre pezzi
    b.viewfinder.enabled = True
    b.viewfinder.capture = lambda w: (jpeg, 480, 270)
    quiet = phone(wants_viewfinder=False)
    quiet.run(1.1)
    assert wait_until(lambda: r.stats.received == 66)
    b.tick()
    quiet.poll()
    assert quiet.frame is None  # non l'ha chiesta: niente immagine
    quiet.close()

    p = phone()
    p.t0 = 2000.0  # un'app aperta dopo: il suo orologio e' piu' avanti
    wait_until(lambda: False, timeout=receiver.STALE_AFTER_S + 0.1)  # il primo telefono deve aver taciuto
    p.run(1.1)
    assert wait_until(lambda: r.active_sender() == p.address)

    def got() -> bool:
        b.viewfinder.pacer = fake_phone.viewfinder.Pacer(max_fps=1e9, max_share=1e9)
        b.tick()
        p.poll()
        return p.frame is not None

    assert wait_until(got)
    assert p.frame == (jpeg, 480, 270)
    at = p.frame_at
    assert p.viewfinder_state(at + 0.5) == "live"
    assert p.viewfinder_state(at + fake_phone.LIVE_FOR_S + 0.5) == "frozen"
    assert p.viewfinder_state(at + fake_phone.SHOWN_FOR_S + 0.5) == "none"


def chunk(frame: int, index: int, count: int, fill: int) -> FrameChunk:
    size = fake_phone.protocol.FRAME_CHUNK_SIZE
    length = size if index < count - 1 else 10
    return FrameChunk(0, 0.0, frame, index, count, (count - 1) * size + 10, 480, 270, bytes([fill]) * length)


def test_the_assembler_follows_the_same_rules_as_the_app():
    a = FrameAssembler()
    assert a.add(chunk(1, 0, 2, 1), 0.0) is None
    assert a.add(chunk(2, 0, 2, 5), 0.1) is None and a.abandoned == 1  # la 1 resta a meta'
    assert a.add(chunk(1, 1, 2, 1), 0.11) is None and a.late == 1  # il pezzo tardivo non sporca la 2
    jpeg, _w, _h = a.add(chunk(2, 1, 2, 6), 0.12)
    assert jpeg[0] == 5 and jpeg[-1] == 6
    assert a.add(chunk(1, 0, 1, 9), 0.5) is None  # numero piu' basso subito dopo: ritardatario
    assert (
        a.add(chunk(1, 0, 1, 9), 0.5 + fake_phone.RESET_AFTER_S + 0.1) is not None
    )  # dopo il silenzio: Maya ripartito


def test_loss_is_counted_and_a_restarted_app_is_recognised(rig):
    _b, r, phone = rig
    p = phone(loss=0.2, seed=3)
    p.run(2.0)
    assert 0 < p.dropped < 60
    last_sent = max(i for i, sent in enumerate(p.log) if sent)
    holes = sum(1 for sent in p.log[:last_sent] if not sent)
    assert wait_until(lambda: r.stats.received == 120 - p.dropped)
    assert r.stats.lost == holes
    # l'app riparte: seq da 0, porta nuova, orologio del telefono che continua
    p.loss = 0.0
    wait_until(lambda: False, timeout=receiver.STALE_AFTER_S + 0.1)
    before = r.stats.received
    p.restart_app()
    p.run(0.5, t_from=3.0)
    assert wait_until(lambda: r.stats.received == before + 30)
    assert r.stats.reordered == 0
    assert r.latest()[0].seq == 29  # e' ripartita davvero da 0: l'ultima delle 30 pose nuove


def test_a_network_that_drops_and_comes_back(rig):
    _b, r, phone = rig
    p = phone()
    p.run(0.2)
    assert wait_until(lambda: r.stats.received == 12)
    p.network_up = False
    p.run(0.2, t_from=0.2)
    p.network_up = True
    p.run(0.2, t_from=0.4)
    assert wait_until(lambda: r.stats.received == 24)
    assert r.stats.lost == 12  # il buco si vede come pose perse, e la camera riprende


def two_phones_at_once(r, phone) -> None:
    first, second = phone(), phone()
    second.t0 = 5000.0
    for i in range(60):
        first.step(i / 60.0)
        second.step(i / 60.0)
    assert wait_until(lambda: r.stats.received + r.stats.other_sender == 120)


def test_two_phones_do_not_take_the_camera_from_each_other(rig):
    _b, r, phone = rig
    two_phones_at_once(r, phone)
    assert r.stats.takeovers == 0 and r.stats.received == 60 and r.stats.other_sender == 60


def test_the_fake_phone_sees_a_cured_defect_put_back(rig, monkeypatch):
    # Difetto I, curato il 30/12: sullo stesso IP ogni porta nuova prendeva la camera a ogni posa.
    # Rimesso qui togliendo l'attesa del silenzio: lo stesso controllo del test sopra deve cadere.
    _b, r, phone = rig
    monkeypatch.setattr(receiver, "STALE_AFTER_S", -1.0)
    first, second = phone(), phone()
    second.t0 = 5000.0
    for i in range(60):
        first.step(i / 60.0)
        second.step(i / 60.0)
    assert wait_until(lambda: r.stats.takeovers > 50)
    assert r.stats.other_sender < 60


def test_the_hand_is_repeatable_small_and_not_still():
    a, b, c = hand(seed=1), hand(seed=1), hand(seed=2)
    ts = [i / 60.0 for i in range(600)]
    assert [a(t) for t in ts] == [b(t) for t in ts]  # stesso seme, stesso movimento
    assert [a(t).pos for t in ts] != [c(t).pos for t in ts]
    xs = [a(t).pos[0] for t in ts]
    assert 0.001 < max(xs) - min(xs) < 0.10  # si muove, ma e' una mano che tiene fermo un telefono
    assert all(abs(sum(q * q for q in a(t).quat) - 1.0) < 1e-9 for t in ts)
    assert still()(1.0).pos == (0.0, 0.0, 0.0)


def test_the_profile_says_where_each_number_comes_from():
    for name in ("image_w", "image_h", "focal_px", "rate_hz"):
        assert name in IPHONE_13_PRO.sources, name
    assert "hypothesis" in IPHONE_13_PRO.sources["focal_px"]


def test_reordered_packets_are_counted_and_the_last_pose_stays_the_newest(rig):
    _b, r, phone = rig
    p = phone(reorder=0.2, seed=5)
    p.run(2.0)
    assert p.swapped > 5
    assert wait_until(lambda: r.stats.received + r.stats.reordered == 120)
    assert r.stats.reordered == p.swapped  # ogni posa arrivata dopo la successiva e' scartata e contata
    assert r.latest()[0].seq == 119
    # contrasto: senza riordino lo stesso flusso non ne conta nessuno
    assert phone().swapped == 0


def test_rec_from_the_phone_opens_and_closes_a_take(rig, tmp_path, monkeypatch):
    b, r, phone = rig
    monkeypatch.setattr(b, "take_library", lambda: __import__("magicam.takes", fromlist=["x"]).TakeLibrary(tmp_path))
    b.rec_plays_timeline = False  # il Maya finto dei test non ha la timeline
    monkeypatch.setattr(b, "bake_take", lambda *a, **k: 0)  # le chiavi si scrivono solo in Maya
    p = phone()
    p.run(0.2)
    assert wait_until(lambda: r.stats.received == 12)
    b.tick()
    assert not b.recorder.recording
    p.send(Command.REC_START)
    assert stats_reach_the_phone(b, p, lambda p: p.flag(StatsFlag.RECORDING)) and b.recorder.recording
    p.run(0.5, t_from=0.2)
    assert wait_until(lambda: r.stats.received == 42)
    b.tick()
    p.send(Command.REC_STOP)
    assert stats_reach_the_phone(b, p, lambda p: not p.flag(StatsFlag.RECORDING)) and not b.recorder.recording
    assert b.fault is None


def test_scale_from_the_phone_changes_the_session_and_a_bad_one_is_refused(rig):
    b, r, phone = rig
    p = phone()
    p.run(0.2)
    assert wait_until(lambda: r.stats.received == 12)
    p.send(Command.SCALE_SET, 2.5)
    assert wait_until(lambda: (b.tick(), b.session.scale == pytest.approx(2.5))[1])
    rejected = r.stats.rejected
    p.send(Command.SCALE_SET, 0.0)
    assert wait_until(lambda: r.stats.rejected == rejected + 1)
    b.tick()
    assert b.session.scale == pytest.approx(2.5) and b.fault is None


def test_a_wifi_profile_delays_packets_and_loses_them_in_bursts(rig):
    from itertools import groupby, pairwise

    from magicam.fake_phone import WIFI, expected_counts

    _b, r, phone = rig
    p = phone(wifi=WIFI["crowded"], seed=7)
    p.run(10.0)
    sent = p.delivered
    late = sum(1 for a, b in pairwise(sent) if b < a)
    assert late > 5, "variable delay must put some packets out of order"
    lost = sorted(set(range(600)) - set(sent))
    longest = max(len(list(g)) for _k, g in groupby(enumerate(lost), lambda e: e[1] - e[0]))
    assert longest >= 3 and len(lost) < 180, "losses come in bursts, not one by one"
    want = expected_counts(sent)
    assert wait_until(lambda: r.stats.received == want["received"])
    assert (r.stats.received, r.stats.reordered, r.stats.lost) == (want["received"], want["reordered"], want["lost"])
    assert r.latest()[0].seq == max(sent)
    # contrasto: senza profilo niente di tutto questo
    assert expected_counts(list(range(600))) == {"received": 600, "reordered": 0, "lost": 0}
    assert expected_counts([0, 1, 4, 3, 5]) == {"received": 4, "reordered": 1, "lost": 2}
