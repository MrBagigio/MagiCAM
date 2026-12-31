"""Sospetti nati leggendo il codice (2026-12-31), ognuno col suo test: rosso prima della cura, o smentito.

5 take persa se Maya muore a meta' · 2 freno ai codici e IP falsificato · 3 valori assurdi nelle pose ·
4 fuzz · 8 un'ora di ripresa e giro del seq · 6 pose buttate in silenzio se Maya resta fermo.
"""

import contextlib
import random
import tracemalloc

import pytest
from linkhelp import A, B, bridge, command, pose

from magicam import maya_bridge, protocol, receiver, takes
from magicam.math3d import Transform
from magicam.protocol import Command, PoseMessage, ProtocolError, TrackingReason, TrackingState
from magicam.receiver import GUESS_BURST, RECENT_MAXLEN, Receiver
from magicam.takes import TakeLibrary, TakeRecorder, load_take

HERE = Transform((0.0, 1.6, 0.0), (0.0, 0.0, 0.0, 1.0))


def msg(seq: int, t: float, x: float = 0.0, focal: float = 1500.0) -> PoseMessage:
    return PoseMessage(seq, t, TrackingState.NORMAL, TrackingReason.NONE, (x, 0.0, 0.0), HERE.quat, focal, 1920, 1440)


# --- 5: la take sopravvive a Maya che muore -------------------------------------------------------------------------


def record(n: int, journal) -> TakeRecorder:
    rec = TakeRecorder()
    rec.start("shot", frame=101.0, journal=journal)
    for i in range(n):
        rec.add(msg(i, 10.0 + i / 60.0, x=0.01 * i), Transform((0.01 * i, 1.6, 0.0), HERE.quat))
    return rec


def test_a_take_cut_short_is_recovered_from_its_journal(tmp_path):
    journal = tmp_path / ("shot" + takes.JOURNAL_SUFFIX)
    rec = record(100, journal)  # nessuno stop: Maya e' morto qui
    take = takes.recover_journal(journal)
    assert take is not None and take.name == "shot" and take.metadata["recovered"] is True
    assert 100 - takes.JOURNAL_FLUSH_EVERY <= len(take.samples) <= 100  # al massimo mezzo secondo perso
    assert take.samples[50].camera.pos[0] == pytest.approx(0.5) and take.metadata["rec_frame"] == 101.0
    # una riga scritta a meta' non butta via le altre
    n = len(take.samples)
    with journal.open("a", encoding="utf-8") as fh:
        fh.write("[12.0, 0.1, 1.6")
    again = takes.recover_journal(journal)
    assert again is not None and len(again.samples) == n
    assert rec.recording


def test_the_library_turns_leftover_journals_into_takes_once(tmp_path):
    crashed(100, tmp_path / ("shot" + takes.JOURNAL_SUFFIX))
    lib = TakeLibrary(tmp_path)
    saved = lib.recover_unfinished()
    assert len(saved) == 1 and len(load_take(saved[0]).samples) >= 70
    assert lib.recover_unfinished() == [] and list(tmp_path.glob("*" + takes.JOURNAL_SUFFIX)) == []


def test_a_take_that_ends_well_leaves_no_journal_and_none_is_written_unasked(tmp_path):
    journal = tmp_path / ("shot" + takes.JOURNAL_SUFFIX)
    rec = record(10, journal)
    assert journal.exists()
    assert len(rec.stop().samples) == 10
    rec.discard_journal()
    assert not journal.exists()
    record(10, None)
    assert list(tmp_path.iterdir()) == []


def test_the_bridge_journals_while_recording_and_cleans_up_after_saving(monkeypatch, tmp_path):
    b, r, _calls = bridge(monkeypatch)
    cmds = maya_bridge._cmds()
    cmds.file = lambda *a, **k: ""
    cmds.currentUnit = lambda *a, **k: "film"
    monkeypatch.setattr(b, "take_library", lambda: TakeLibrary(tmp_path))
    monkeypatch.setattr(b, "bake_take", lambda *a, **k: 0)
    b.rec_plays_timeline = False
    r._handle(pose(0, 1.0), A, 0.0)
    b.tick()
    b.handle_command(Command.CALIBRATE)
    b.handle_command(Command.REC_START)
    for i in range(1, 91):
        r._handle(pose(i, 1.0 + i / 60.0), A, i / 60.0)
        b.tick()
    journals = list(tmp_path.glob("*" + takes.JOURNAL_SUFFIX))
    assert len(journals) == 1 and takes.recover_journal(journals[0]) is not None
    b.handle_command(Command.REC_STOP)
    assert b.fault is None and b.last_error is None
    assert list(tmp_path.glob("*" + takes.JOURNAL_SUFFIX)) == []
    assert len(load_take(b.last_take_path).samples) == 90


# --- 2: freno ai codici e IP falsificato ----------------------------------------------------------------------------


def test_known_limit_a_forged_ip_can_keep_the_real_phone_from_pairing():
    """NON e' una cura: e' il limite, scritto come test perche' non passi per risolto.

    Chi manda codici sbagliati con l'IP del telefono esaurisce i tentativi di quell'IP, e in piena raffica non
    passa nemmeno il codice giusto. Lasciarlo passare riaprirebbe la prova dei codici a raffica (test E). Senza
    firma dei messaggi le due cose non stanno insieme: rimandato alla cifratura (punto 1)."""
    r = Receiver(port=0, host="127.0.0.1")
    r.expected_token = 123456
    forged = (A[0], 40000)  # stesso IP del telefono, un'altra porta
    for i in range(GUESS_BURST + 5):
        r._handle(command(Command.PING, 100000 + i), forged, 0.0)
    r._handle(command(Command.PING, 123456), A, 0.0)
    r._handle(pose(1, 1.0), A, 0.01)
    assert r.stats.received == 0 and r.stats.throttled >= 1
    # contrasto: da un altro IP lo stesso codice giusto passa
    r._handle(command(Command.PING, 123456), B, 0.0)
    r._handle(pose(1, 1.0), B, 0.01)
    assert r.stats.received == 1


# --- 3: valori assurdi ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [msg(1, 1.0, x=1e9), msg(1, 1.0, x=-2000.0), msg(1, 1.0, focal=-5.0), msg(1, 1.0, focal=1e9), msg(1, -1.0)],
)
def test_a_pose_with_absurd_values_is_refused(bad):
    with pytest.raises(ProtocolError):
        protocol.unpack(protocol.pack_pose(bad))


def test_ordinary_values_still_pass():
    for ok in (msg(1, 1.0, x=999.0), msg(1, 0.0, focal=0.0), msg(1, 1e7, focal=20000.0)):
        assert protocol.unpack(protocol.pack_pose(ok)) is not None


def test_an_impossible_jump_is_counted_but_the_camera_follows():
    r = Receiver(port=0, host="127.0.0.1")
    r._handle(protocol.pack_pose(msg(1, 1.0, x=0.0)), A, 0.0)
    r._handle(protocol.pack_pose(msg(2, 1.0 + 1 / 60, x=0.01)), A, 0.02)
    assert r.stats.jumps == 0  # 1 cm in un sessantesimo: una mano
    r._handle(protocol.pack_pose(msg(3, 1.0 + 2 / 60, x=5.0)), A, 0.04)
    assert r.stats.jumps == 1  # 5 m in un sessantesimo: ARKit che si e' riposizionato, non una mano
    assert r.stats.received == 3  # non si scarta: e' la sessione a decidere se riancorare


# --- 4: fuzz --------------------------------------------------------------------------------------------------------


def fuzz_datagrams(n: int, seed: int) -> list[bytes]:
    rng = random.Random(seed)
    good = [
        protocol.pack_pose(msg(5, 2.0)),
        command(Command.SCALE_SET, 0, 2.0),
        protocol.pack_stats(protocol.StatsMessage(1, 1.0, 10, 0, 0.0, 3)),
        protocol.pack_frame_chunk(protocol.FrameChunk(1, 1.0, 1, 0, 1, 4, 16, 9, b"abcd")),
    ]
    out = []
    for _ in range(n):
        kind = rng.randrange(4)
        base = bytearray(rng.choice(good))
        if kind == 0:
            out.append(rng.randbytes(rng.randrange(0, 200)))
        elif kind == 1:
            for _ in range(rng.randrange(1, 4)):
                base[rng.randrange(len(base))] ^= 1 << rng.randrange(8)
            out.append(bytes(base))
        elif kind == 2:
            out.append(bytes(base[: rng.randrange(len(base) + 1)]))
        else:
            out.append(bytes(base) + rng.randbytes(rng.randrange(1, 40)))
    return out


def test_fuzz_unpack_only_ever_refuses_politely():
    for data in fuzz_datagrams(20000, seed=1):
        with contextlib.suppress(ProtocolError):  # qualunque altra eccezione fa fallire il test
            protocol.unpack(data)


def test_fuzz_the_receiver_keeps_running_and_counting():
    r = Receiver(port=0, host="127.0.0.1")
    grams = fuzz_datagrams(20000, seed=2)
    for i, data in enumerate(grams):
        r._handle(data, A if i % 2 else B, i * 0.001)
    st = r.stats
    assert st.internal_errors == 0
    assert st.rejected > 10000 and st.rejected + st.received + st.commands <= len(grams)
    # dopo tutto questo una posa buona entra ancora
    before = st.received
    r._handle(protocol.pack_pose(msg(10_000_000, 1e6)), A, 100.0)
    assert r.stats.received == before + 1


# --- 8 e 6: un'ora di ripresa -----------------------------------------------------------------------------------------


def test_an_hour_of_poses_across_the_32_bit_wrap_counts_right_and_does_not_grow():
    r = Receiver(port=0, host="127.0.0.1")
    n = 60 * 60 * 60
    start = 2**32 - n // 2  # il contatore del telefono fa il giro a meta' ripresa
    tracemalloc.start()
    grew_from = 0
    for i in range(n):
        seq = (start + i) & 0xFFFFFFFF
        if seq == 0xFFFFFFFF:
            continue  # una posa persa proprio sul giro: il buco va contato 1, non 4 miliardi e non 0
        data = protocol.pack_pose(msg(seq, 100.0 + i / 60.0))
        r._handle(data, A, i / 60.0)
        if i % 4 == 3:
            r.drain_recent()  # Maya che applica, anche a singhiozzo
        if i == n // 10:
            grew_from = tracemalloc.get_traced_memory()[0]
    grown = tracemalloc.get_traced_memory()[0] - grew_from
    tracemalloc.stop()
    st = r.stats
    assert (st.received, st.lost, st.reordered, st.restarts) == (n - 1, 1, 0, 0)
    assert st.unread_dropped == 0
    assert grown < 1_000_000, f"memory grew by {grown} bytes over the last 54 minutes"


def test_poses_dropped_because_maya_stood_still_are_counted():
    r = Receiver(port=0, host="127.0.0.1")
    for i in range(2000):  # 33 s senza che il tick le prenda: una finestra modale aperta in Maya
        r._handle(pose(i, 1.0 + i / 60.0), A, i / 60.0)
    assert len(r.drain_recent()) == RECENT_MAXLEN
    assert r.stats.unread_dropped == 2000 - RECENT_MAXLEN
    # contrasto: prese in tempo non se ne butta nessuna
    for i in range(2000, 2500):
        r._handle(pose(i, 1.0 + i / 60.0), A, i / 60.0)
    assert len(r.drain_recent()) == 500 and r.stats.unread_dropped == 2000 - RECENT_MAXLEN
    assert receiver.RECENT_MAXLEN == 1024


# --- il recupero non deve mai cancellare materiale buono (lettura della PR 5) ---------------------------------------


def crashed(n: int, journal) -> TakeRecorder:
    """Una ripresa il cui processo e' morto: il diario resta, il lucchetto del processo non c'e' piu'."""
    rec = record(n, journal)
    rec.abandon_for_test()
    return rec


def test_a_journal_that_cannot_be_read_is_left_where_it_is(tmp_path, monkeypatch):
    broken = tmp_path / ("broken" + takes.JOURNAL_SUFFIX)
    broken.write_text("{ not json\n[1, 2, 3]\n", encoding="utf-8")
    lib = TakeLibrary(tmp_path)
    assert lib.recover_unfinished() == [] and broken.exists() and lib.unrecovered == [broken]
    # un diario buono che in quel momento non si legge (file bloccato, disco di rete)
    good = tmp_path / ("good" + takes.JOURNAL_SUFFIX)
    crashed(60, good)
    broken.unlink()
    real = takes.Path.read_text

    def locked(self, *a, **k):
        raise PermissionError("locked")

    monkeypatch.setattr(takes.Path, "read_text", locked)
    assert lib.recover_unfinished() == [] and good.exists()
    monkeypatch.setattr(takes.Path, "read_text", real)
    assert len(lib.recover_unfinished()) == 1 and not good.exists()


def test_a_take_being_recorded_by_someone_else_is_not_touched(tmp_path):
    journal = tmp_path / ("live" + takes.JOURNAL_SUFFIX)
    rec = record(100, journal)  # un altro Maya sta girando, sulla stessa cartella
    assert TakeLibrary(tmp_path).recover_unfinished() == [] and journal.exists()
    for i in range(100, 160):
        rec.add(msg(i, 10.0 + i / 60.0), HERE)
    assert len(rec.stop().samples) == 160
    assert takes.recover_journal(journal) is not None and len(takes.recover_journal(journal).samples) == 160


def test_a_new_take_with_the_name_of_a_leftover_journal_does_not_erase_it(tmp_path):
    journal = tmp_path / ("shot" + takes.JOURNAL_SUFFIX)
    crashed(100, journal)
    rec = record(5, journal)
    assert rec.journal_path != journal and rec.journal_path.exists()
    left = takes.recover_journal(journal)
    assert left is not None and len(left.samples) >= 70


def test_one_journal_that_fails_to_save_does_not_stop_the_others(tmp_path, monkeypatch):
    crashed(60, tmp_path / ("a" + takes.JOURNAL_SUFFIX))
    crashed(60, tmp_path / ("b" + takes.JOURNAL_SUFFIX))
    lib = TakeLibrary(tmp_path)
    real, calls = lib.save, []

    def flaky(take):
        calls.append(take.name)
        if len(calls) == 1:
            raise OSError("disk full")
        return real(take)

    monkeypatch.setattr(lib, "save", flaky)
    saved = lib.recover_unfinished()
    assert len(saved) == 1 and len(calls) == 2
    assert (tmp_path / ("a" + takes.JOURNAL_SUFFIX)).exists() and not (tmp_path / ("b" + takes.JOURNAL_SUFFIX)).exists()
    assert len(lib.recover_unfinished()) == 1  # al giro dopo, quello rimasto si recupera


def test_a_take_saved_at_the_second_try_leaves_no_journal(monkeypatch, tmp_path):
    b, r, _calls = bridge(monkeypatch)
    cmds = maya_bridge._cmds()
    cmds.file = lambda *a, **k: ""
    cmds.currentUnit = lambda *a, **k: "film"
    lib = TakeLibrary(tmp_path)
    real = lib.save
    monkeypatch.setattr(b, "take_library", lambda: lib)
    monkeypatch.setattr(b, "bake_take", lambda *a, **k: 0)
    b.rec_plays_timeline = False
    r._handle(pose(0, 1.0), A, 0.0)
    b.tick()
    b.handle_command(Command.CALIBRATE)
    b.start_take("shot")
    for i in range(1, 31):
        r._handle(pose(i, 1.0 + i / 60.0), A, i / 60.0)
        b.tick()

    def full(take):
        raise OSError("disk full")

    monkeypatch.setattr(lib, "save", full)
    with pytest.raises(OSError):
        b.stop_take(bake=False)
    assert b.unsaved_take is not None and len(list(tmp_path.glob("*" + takes.JOURNAL_SUFFIX))) == 1
    monkeypatch.setattr(lib, "save", real)
    assert b.save_unsaved_take() is not None
    assert list(tmp_path.glob("*" + takes.JOURNAL_SUFFIX)) == [] and lib.recover_unfinished() == []


def test_the_bridge_keeps_what_was_recovered_and_what_was_left_for_the_panel(monkeypatch, tmp_path):
    b, _r, _calls = bridge(monkeypatch)
    crashed(60, tmp_path / ("good" + takes.JOURNAL_SUFFIX))
    bad = tmp_path / ("bad" + takes.JOURNAL_SUFFIX)
    bad.write_text("garbage\n", encoding="utf-8")
    monkeypatch.setattr(b, "take_library", lambda: TakeLibrary(tmp_path))
    b.recover_takes()
    assert [p.name for p in b.recovered_takes] == ["shot.magicam.json"]  # il nome e' quello della take, non del file
    assert b.unrecovered_takes == [bad]


# --- 7: il telefono torna da una chiamata o dal blocco schermo ------------------------------------------------------


def after_a_call(recenter_after: int | None) -> tuple[float, float]:
    """Calibrato, 1 m di carrello, poi 30 s di chiamata durante i quali il telefono si sposta di 2 m; al ritorno
    ARKit rilocalizza (pose con tracking limitato) e riparte. Torna (salto al ritorno, salto al Recenter)."""
    from magicam.session import Session

    s = Session()
    s.filter_enabled = False
    s.calibrate(Transform((0.0, 0.0, 0.0), HERE.quat), HERE)
    cam = None
    for i in range(61):
        cam = s.update(msg(i, 1.0 + i / 60.0, x=i / 60.0))
    before = cam.pos[0]  # la camera e' a 1 m dall'ancora
    t = 31.0
    for i in range(30):  # rilocalizza: la camera sta ferma
        limited = PoseMessage(
            100 + i,
            t + i / 60.0,
            TrackingState.LIMITED,
            TrackingReason.RELOCALIZING,
            (3.0, 0, 0),
            HERE.quat,
            1500.0,
            1920,
            1440,
        )
        assert s.update(limited) is None
    first = s.update(msg(200, t + 0.5, x=3.0))
    back_jump = abs(first.pos[0] - before)
    jump = 0.0
    for i in range(1, 31):  # il regista riprende a muoversi, 1 cm a posa
        cam = s.update(msg(200 + i, t + 0.5 + i / 60.0, x=3.0 + 0.01 * i))
        if recenter_after == i:
            s.recenter()
            after = s.update(msg(1000, t + 0.5 + i / 60.0 + 0.001, x=3.0 + 0.01 * i))
            jump = abs(after.pos[0] - cam.pos[0])
            break
    return back_jump, jump


def test_back_from_a_call_the_camera_does_not_jump_and_needs_no_recenter():
    back_jump, _ = after_a_call(None)
    assert back_jump < 1e-9  # il PC riancora da solo: la camera resta dov'era, il telefono dov'e' ora


def test_a_recenter_sent_by_the_app_after_the_call_makes_the_camera_jump_back():
    """MISURA del perche' l'app non deve mandarlo: arriva qualche posa dopo, e riporta la camera indietro."""
    _, jump = after_a_call(10)
    assert jump == pytest.approx(0.10, abs=1e-6)


def test_after_a_silence_longer_than_the_pairing_the_poses_are_dropped_until_the_next_ping():
    """Punto 10, visto nel simulatore: 80-86 pose «non abbinate» a meta' sessione. Il telefono mandava il PING ogni
    60 pose, non ogni secondo: dopo una pausa piu' lunga di PAIR_TTL_S le pose arrivano PRIMA del PING e si perdono.
    Questo test fissa la regola del PC (e' voluta): la cura sta nel telefono, che saluta prima di riprendere."""
    from magicam.receiver import PAIR_TTL_S, Receiver

    r = Receiver(port=0, expected_token=4242)
    r._handle(command(Command.PING, token=4242, seq=1), A, 10.0)
    for i in range(60):
        r._handle(pose(i, 10.0 + i / 60), A, 10.0 + i / 60)
    assert r.stats.received == 60 and r.stats.unpaired == 0
    back = 11.0 + PAIR_TTL_S + 0.5  # l'app e' stata ferma: niente pose e niente PING
    for i in range(59):  # riprende: 59 pose, il PING arriverebbe solo alla sessantesima
        r._handle(pose(60 + i, back + i / 60), A, back + i / 60)
    assert r.stats.unpaired == 59, r.stats.unpaired  # tutte perse
    r._handle(command(Command.PING, token=4242, seq=2), A, back + 1.0)
    r._handle(pose(200, back + 1.01), A, back + 1.01)
    assert r.stats.received == 61
    # contrasto, la cura del telefono: il PING PRIMA della prima posa dopo la pausa, e non se ne perde nessuna
    r2 = Receiver(port=0, expected_token=4242)
    r2._handle(command(Command.PING, token=4242, seq=1), A, 10.0)
    r2._handle(pose(0, 10.0), A, 10.0)
    r2._handle(command(Command.PING, token=4242, seq=2), A, back)
    for i in range(59):
        r2._handle(pose(1 + i, back + i / 60), A, back + i / 60)
    assert r2.stats.unpaired == 0 and r2.stats.received == 60
