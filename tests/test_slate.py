"""Ciak: scena e numero di take, e il giudizio «buona» o «scarta». Scartare MARCA: non sposta e non cancella file."""

import pytest

from magicam.math3d import Transform
from magicam.takes import Sample, Take, TakeLibrary, load_take, next_take_number, slate_name
from magicam.ui import text as T  # noqa: N812

HERE = Transform((0.0, 1.6, 0.0), (0.0, 0.0, 0.0, 1.0))


def take(name: str, scene: str = "", number: int = 0, n: int = 30) -> Take:
    samples = tuple(Sample(1.0 + i / 60.0, HERE, HERE, 1500.0, 1920, 1440) for i in range(n))
    meta: dict[str, object] = {"samples": n}
    if scene:
        meta.update(scene=scene, take_number=number)
    return Take(name, samples, meta)


def test_takes_of_a_scene_are_numbered_one_after_the_other(tmp_path):
    lib = TakeLibrary(tmp_path)
    assert next_take_number(lib, "12A") == 1 and slate_name("12A", 1) == "12A_T001"
    lib.save(take("12A_T001", "12A", 1))
    lib.save(take("12A_T002", "12A", 2))
    lib.save(take("7_T001", "7", 1))
    lib.save(take("free_name"))
    assert next_take_number(lib, "12A") == 3 and next_take_number(lib, "7") == 2 and next_take_number(lib, "9") == 1
    # un nome di scena con caratteri strani non rompe il nome del file
    assert slate_name("int. bar / night", 4) == "int._bar_night_T004"
    with pytest.raises(ValueError):
        slate_name("   ", 1)


def test_good_and_discard_are_written_in_the_take_and_nothing_is_moved_or_deleted(tmp_path):
    lib = TakeLibrary(tmp_path)
    path = lib.save(take("12A_T001", "12A", 1))
    other = lib.save(take("12A_T002", "12A", 2))
    before = load_take(path)
    untouched = other.read_bytes()
    for verdict in ("good", "discard", ""):
        lib.mark(path, verdict)
        after = load_take(path)
        assert after.metadata.get("verdict", "") == verdict
        assert after.samples == before.samples and after.name == before.name
        assert after.metadata["scene"] == "12A" and after.metadata["take_number"] == 1
        assert sorted(p.name for p in tmp_path.iterdir()) == ["12A_T001.magicam.json", "12A_T002.magicam.json"]
    assert other.read_bytes() == untouched  # contrasto: l'altra take non e' stata toccata
    with pytest.raises(ValueError):
        lib.mark(path, "maybe")


def test_the_list_says_scene_take_and_verdict(tmp_path):
    lib = TakeLibrary(tmp_path)
    a = lib.save(take("12A_T001", "12A", 1))
    lib.save(take("12A_T002", "12A", 2))
    lib.save(take("free_name"))
    (tmp_path / "broken.magicam.json").write_text("{", encoding="utf-8")
    lib.mark(a, "discard")
    entries = lib.entries()
    assert [(e.scene, e.take_number, e.verdict) for e in entries] == [
        ("12A", 1, "discard"),
        ("12A", 2, ""),
        ("", 0, ""),
    ]
    lines = [T.take_list_line(e.name, e.scene, e.take_number, e.verdict, e.duration) for e in entries]
    assert lines[0].startswith("12A · take 1 · DISCARD") and "GOOD" not in lines[1] and lines[2].startswith("free_name")
    assert T.take_list_line("x", "12A", 2, "good", 3.25) == "12A · take 2 · GOOD · 3.2 s"
    assert lib.unreadable == [tmp_path / "broken.magicam.json"]  # una take rotta non ferma la lista, e si dice


def test_the_bridge_names_takes_from_the_slate_and_marks_the_last_one(monkeypatch, tmp_path):
    from linkhelp import A, bridge, pose

    from magicam import maya_bridge
    from magicam.protocol import Command

    b, r, _calls = bridge(monkeypatch)
    cmds = maya_bridge._cmds()
    cmds.file = lambda *a, **k: ""
    cmds.currentUnit = lambda *a, **k: "film"
    lib = TakeLibrary(tmp_path)
    monkeypatch.setattr(b, "take_library", lambda: lib)
    monkeypatch.setattr(b, "bake_take", lambda *a, **k: 0)
    b.rec_plays_timeline = False
    r._handle(pose(0, 1.0), A, 0.0)
    b.tick()
    b.handle_command(Command.CALIBRATE)
    b.slate_scene = "12A"
    seq = 1
    for _ in range(2):
        b.handle_command(Command.REC_START)  # dal telefono: senza nome, lo da' il ciak
        for _i in range(20):
            r._handle(pose(seq, 1.0 + seq / 60.0), A, seq / 60.0)
            seq += 1
            b.tick()
        b.handle_command(Command.REC_STOP)
    assert [(e.scene, e.take_number, e.verdict) for e in lib.entries()] == [("12A", 1, ""), ("12A", 2, "")]
    assert b.last_take_path.name == "12A_T002.magicam.json"
    b.mark_last_take("discard")
    assert [(e.take_number, e.verdict) for e in lib.entries()] == [(1, ""), (2, "discard")]
    assert b.last_take_path.exists() and b.fault is None
    # contrasto: senza scena il nome resta quello di prima (data e ora) e la take non ha ciak
    b.slate_scene = ""
    b.handle_command(Command.REC_START)
    r._handle(pose(seq, 1.0 + seq / 60.0), A, seq / 60.0)
    r._handle(pose(seq + 1, 1.0 + (seq + 1) / 60.0), A, (seq + 1) / 60.0)
    b.tick()
    b.handle_command(Command.REC_STOP)
    assert b.last_take_path.name.startswith("take_") and len(lib.entries()) == 3
    # un nome scritto a mano vince sul ciak
    b.slate_scene = "12A"
    b.start_take("pickup")
    assert b.recorder.name == "pickup"


def test_the_next_number_does_not_load_the_takes_and_counts_what_cannot_be_read(tmp_path, monkeypatch):
    from magicam import takes as takes_mod

    lib = TakeLibrary(tmp_path)
    lib.save(take(slate_name("12A", 1), "12A", 1))
    (tmp_path / "12A_T002.magicam.json").write_text("{ broken", encoding="utf-8")  # una take che non si legge
    (tmp_path / "12A_T003.magicam.rec").write_text("{ a journal left by a crash", encoding="utf-8")
    lib.discard(lib.save(take(slate_name("12A", 4), "12A", 4)))  # finita nel cestino: il numero resta preso
    lib.save(take(slate_name("12AB", 9), "12AB", 9))  # un'altra scena che comincia uguale non conta

    def no_loading(path):
        raise AssertionError(f"the take {path.name} was loaded just to count")

    monkeypatch.setattr(takes_mod, "load_take", no_loading)
    assert next_take_number(lib, "12A") == 5
    assert next_take_number(lib, "12AB") == 10 and next_take_number(lib, "7") == 1


def test_a_take_recovered_from_the_journal_keeps_scene_and_number(tmp_path):
    from magicam.protocol import PoseMessage, TrackingReason, TrackingState
    from magicam.takes import JOURNAL_SUFFIX, TakeRecorder, recover_journal

    journal = tmp_path / ("12A_T003" + JOURNAL_SUFFIX)
    rec = TakeRecorder()
    rec.start("12A_T003", frame=1.0, journal=journal, extra={"scene": "12A", "take_number": 3})
    for i in range(40):
        pose = PoseMessage(
            i, 10.0 + i / 60.0, TrackingState.NORMAL, TrackingReason.NONE, HERE.pos, HERE.quat, 1500.0, 1920, 1440
        )
        rec.add(pose, HERE)
    rec.abandon_for_test()
    got = recover_journal(journal)
    assert got is not None and (got.metadata.get("scene"), got.metadata.get("take_number")) == ("12A", 3)
    assert got.metadata.get("recovered") is True and len(got.samples) >= 30
