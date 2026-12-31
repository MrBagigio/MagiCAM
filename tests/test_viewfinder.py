"""Mirino: l'immagine della camera di Maya va al telefono a pezzi (messaggio tipo 4), solo a chi l'ha chiesta.

Ogni regola ha il suo contrasto: il caso buono passa, quello sbagliato no. La cattura in Maya qui e' finta:
quella vera (`maya_bridge.capture_camera_view`) la prova `tests_maya/`.
"""

import threading

import pytest
from linkhelp import A, B, bridge, command, pose

from magicam import protocol, viewfinder
from magicam.protocol import Command, FrameChunk, ProtocolError
from magicam.receiver import PAIR_TTL_S, VIEWFINDER_TTL_S, Receiver
from magicam.viewfinder import Pacer, Viewfinder

VETTORE_FRAME = bytes.fromhex(
    "4d474332"  # magic
    "0200"  # version
    "0400"  # type 4 = frame
    "05000000"  # seq
    "000000000000f83f"  # t_sensor 1.5
    "03000000"  # frame_id
    "0100"  # chunk_index
    "0200"  # chunk_count
    "b3040000"  # total_len 1203
    "e001"  # width 480
    "0e01"  # height 270
    "ffd900"  # gli ultimi 3 byte dell'immagine
)
CHUNK = FrameChunk(5, 1.5, 3, 1, 2, 1203, 480, 270, bytes.fromhex("ffd900"))


def test_frame_chunk_matches_the_known_bytes_and_comes_back():
    assert protocol.pack(CHUNK) == VETTORE_FRAME
    assert protocol.unpack(VETTORE_FRAME) == CHUNK
    assert protocol.FRAME_HEADER_SIZE == 36 and len(VETTORE_FRAME) == 39


@pytest.mark.parametrize(
    "change",
    [
        dict(index=2),  # pezzo oltre il conto
        dict(count=0, index=0),
        dict(count=protocol.FRAME_MAX_CHUNKS + 1),
        dict(total_len=1204),  # l'ultimo pezzo non ha la lunghezza che il totale chiede
        dict(total_len=2401),  # il totale chiede 3 pezzi, il conto dice 2
        dict(index=0),  # un pezzo non ultimo deve essere pieno
        dict(payload=b""),
    ],
)
def test_a_malformed_frame_chunk_is_refused(change):
    fields = dict(
        seq=5,
        t_sensor=1.5,
        frame_id=3,
        index=1,
        count=2,
        total_len=1203,
        width=480,
        height=270,
        payload=b"\xff\xd9\x00",
    )
    fields.update(change)
    with pytest.raises(ProtocolError):
        protocol.unpack(protocol.pack_frame_chunk(FrameChunk(**fields)))


def test_an_image_is_split_and_comes_back_whole():
    jpeg = bytes(range(256)) * 20  # 5120 byte: 5 pezzi, l'ultimo corto
    grams = viewfinder.datagrams(7, jpeg, 480, 270, 1.0)
    chunks = [protocol.unpack(g) for g in grams]
    assert [c.index for c in chunks] == [0, 1, 2, 3, 4] and {c.count for c in chunks} == {5}
    assert max(len(g) for g in grams) <= 1236  # sotto la MTU di una rete normale
    assert b"".join(c.payload for c in chunks) == jpeg
    with pytest.raises(ValueError, match="too large"):
        viewfinder.datagrams(8, b"x" * (viewfinder.MAX_IMAGE_BYTES + 1), 480, 270, 1.0)


# --- a chi va l'immagine ---------------------------------------------------------------------------------------------


def receiver(token: int | None = 123456) -> Receiver:
    r = Receiver(port=0, host="127.0.0.1")
    r.expected_token = token
    return r


def ask(r: Receiver, addr, now: float, token: int = 123456, on: bool = True) -> None:
    r._handle(command(Command.VIEWFINDER, token, 1.0 if on else 0.0), addr, now)


def test_frames_go_only_to_the_active_phone_that_asked_with_the_code():
    r = receiver()
    r._handle(command(Command.PING, 123456), A, 0.0)
    r._handle(pose(1, 1.0), A, 0.1)
    assert r.viewfinder_target(0.2) is None  # e' attivo e abbinato, ma non l'ha chiesta: un'app di prima
    ask(r, A, 0.2)
    assert r.viewfinder_target(0.3) == A
    # un altro apparecchio che la chiede non la riceve: non e' lui che muove la camera
    ask(r, B, 0.3)
    assert r.viewfinder_target(0.4) == A
    # chi la chiede col codice sbagliato non conta
    r2 = receiver()
    r2._handle(command(Command.PING, 123456), A, 0.0)
    r2._handle(pose(1, 1.0), A, 0.1)
    ask(r2, A, 0.2, token=111111)
    assert r2.viewfinder_target(0.3) is None


def test_who_only_sent_a_command_gets_no_frames():
    # senza codice chiunque sulla LAN puo' mandare un comando: non deve bastare per ricevere la scena.
    # (Le stats ripiegano su chi ha mandato l'ultimo comando; il mirino no.)
    r = receiver(None)
    ask(r, B, 0.0, token=0)
    assert r.viewfinder_target(0.1) is None
    r._handle(pose(1, 1.0), B, 0.2)  # contrasto: quando e' lui a muovere la camera, la riceve
    assert r.viewfinder_target(0.3) == B


def test_the_request_expires_stops_and_dies_with_the_code():
    r = receiver()
    r._handle(command(Command.PING, 123456), A, 0.0)
    r._handle(pose(1, 1.0), A, 0.1)
    ask(r, A, 0.2)
    assert r.viewfinder_target(0.2 + VIEWFINDER_TTL_S - 0.1) == A
    assert r.viewfinder_target(0.2 + VIEWFINDER_TTL_S + 0.1) is None  # il telefono ha smesso di chiederla
    ask(r, A, 1.0)
    ask(r, A, 1.1, on=False)
    assert r.viewfinder_target(1.2) is None  # l'ha spenta dall'app
    ask(r, A, 1.3)
    r.expected_token = 654321
    assert r.viewfinder_target(1.4) is None  # codice nuovo: tutti sganciati, anche dal mirino
    assert PAIR_TTL_S > 0


def test_the_request_is_not_a_command_for_the_bridge():
    r = receiver(None)
    seen = []
    r.on_command = lambda m, a: seen.append(m.cmd)
    ask(r, A, 0.0, token=0)
    r._handle(command(Command.FREEZE), A, 0.1)
    assert seen == [Command.FREEZE]


# --- quanto costa a Maya ---------------------------------------------------------------------------------------------


def test_the_pacer_limits_the_rate_and_the_share_of_the_main_thread():
    p = Pacer(max_fps=10.0, max_share=0.25)
    assert p.due(0.0)
    p.note(cost_s=0.001, now=0.0)  # cattura leggera: comanda la frequenza
    assert not p.due(0.09) and p.due(0.1)
    p.note(cost_s=0.050, now=0.1)  # cattura pesante: 50 ms ogni 200, non ogni 100
    assert not p.due(0.25) and p.due(0.31)


class FakeReceiver:
    def __init__(self, target=A):
        self.target, self.sent = target, []

    def viewfinder_target(self, now=None):
        return self.target

    def send_frame(self, grams, dest):
        self.sent.append((dest, list(grams)))
        return True


def test_nothing_is_captured_when_off_or_when_nobody_asked():
    calls = []
    vf = Viewfinder(lambda w: calls.append(w) or (b"jpeg", 480, 270))
    vf.tick(FakeReceiver(), 0.0)
    assert calls == []  # spento: e' il default
    vf.enabled = True
    vf.tick(FakeReceiver(target=None), 0.0)
    assert calls == []  # acceso, ma nessun telefono la vuole: Maya non paga niente
    rx = FakeReceiver()
    vf.tick(rx, 0.0)
    assert calls == [viewfinder.DEFAULT_WIDTH] and vf.frames_sent == 1
    dest, grams = rx.sent[0]
    chunk = protocol.unpack(grams[0])
    assert dest == A and chunk.payload == b"jpeg" and (chunk.width, chunk.height) == (480, 270)
    vf.tick(rx, 0.01)
    assert len(rx.sent) == 1  # non a ogni tick: al massimo MAX_FPS


def test_no_view_is_not_an_error_but_a_broken_capture_turns_the_viewfinder_off():
    vf = Viewfinder(lambda w: None)
    vf.enabled = True
    for i in range(10):
        vf.tick(FakeReceiver(), float(i))
    assert vf.enabled and vf.no_view == 10 and vf.fault == ""  # nessun pannello guarda dalla camera: si aspetta

    def broken(w):
        raise RuntimeError("no buffer")

    vf = Viewfinder(broken)
    vf.enabled = True
    for i in range(viewfinder.MAX_FAILURES):
        assert vf.enabled
        vf.tick(FakeReceiver(), float(i))
    assert not vf.enabled and "no buffer" in vf.fault  # si spegne e lo dice: non un errore per fotogramma


def test_an_image_too_large_is_dropped_and_the_next_one_is_smaller():
    widths = []

    def capture(w):
        widths.append(w)
        return (b"x" * (viewfinder.MAX_IMAGE_BYTES + 1 if w > 480 else 100), w, w * 9 // 16)

    vf = Viewfinder(capture)
    vf.enabled = True
    rx = FakeReceiver()
    vf.tick(rx, 0.0)
    assert rx.sent == [] and vf.too_large == 1
    vf.tick(rx, 1.0)
    assert widths == [960, 480] and len(rx.sent) == 1


def test_the_bridge_sends_the_view_during_the_tick_and_survives_a_broken_capture(monkeypatch):
    b, r, _calls = bridge(monkeypatch)
    sent = []
    monkeypatch.setattr(r, "send_frame", lambda grams, dest: sent.append(dest) or True)
    r._handle(pose(1, 1.0), A, 0.0)
    r._handle(command(Command.VIEWFINDER, 0, 1.0), A, 0.0)
    monkeypatch.setattr(r, "viewfinder_target", lambda now=None: A)
    b.viewfinder.capture = lambda w: (b"jpeg", 480, 270)
    b.tick()
    assert sent == []  # spento finche' non lo si accende dal pannello
    b.viewfinder.enabled = True
    b.tick()
    assert sent == [A]

    def broken(w):
        raise RuntimeError("boom")

    b.viewfinder.capture = broken
    b.viewfinder.pacer = Pacer(max_fps=1e9, max_share=1e9)
    for _ in range(viewfinder.MAX_FAILURES + 1):
        b.tick()
    assert not b.viewfinder.enabled and b.fault is None  # il mirino si spegne, la camera continua


def test_the_slow_half_runs_outside_the_main_thread_and_never_queues():
    gate, where = threading.Event(), []

    def finish():
        where.append(threading.current_thread() is threading.main_thread())
        assert gate.wait(5)
        return b"x" * (protocol.FRAME_CHUNK_SIZE * 20), 960, 540

    captures = []
    vf = Viewfinder(lambda w: captures.append(w) or finish)
    vf.enabled = True
    rx = FakeReceiver()
    for i in range(5):  # il thread e' occupato: i tick passano senza aspettare e senza accumulare immagini
        vf.tick(rx, float(i))
    assert len(captures) == 1 and vf.frames_sent == 0
    gate.set()
    vf._worker.join(5)
    assert where == [False] and vf.frames_sent == 1
    chunks = [protocol.unpack(g) for _dest, grams in rx.sent for g in grams]
    assert [c.index for c in chunks] == list(range(20)) and len(rx.sent) == 3  # a gruppi, nell'ordine
    vf.tick(rx, 9.0)
    assert len(captures) == 2  # contrasto: libero, riparte


def test_an_error_in_the_thread_turns_the_viewfinder_off_and_says_why():
    def finish():
        raise RuntimeError("no jpeg")

    vf = Viewfinder(lambda w: finish)
    vf.enabled = True
    for i in range(viewfinder.MAX_FAILURES):
        vf.tick(FakeReceiver(), float(i))
        vf._worker.join(5)
    assert not vf.enabled and "no jpeg" in vf.fault


def test_the_rate_reaches_25_images_a_second_when_the_capture_is_cheap():
    vf = Viewfinder(lambda w: (b"jpeg", 960, 540), clock=lambda: 0.0)
    vf.enabled = True
    for i in range(600):  # 10 s di tick a 60 Hz
        vf.tick(FakeReceiver(), i / 60.0)
    assert 245 <= vf.frames_sent <= 251
