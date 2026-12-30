"""Il timecode di una take nei metadati: dai fotogrammi delle sue chiavi, e sopravvive al salvataggio."""

from magicam.math3d import Transform
from magicam.takes import (
    Sample,
    Take,
    drop_frame_from_maya_time_unit,
    fps_from_maya_time_unit,
    load_take,
    save_take,
    stamp_timecode,
)

HERE = Transform((0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0))


def take(seconds: float, rec_frame: float | None, frames: bool = False) -> Take:
    n = int(seconds * 60) + 1
    samples = tuple(
        Sample(10.0 + i / 60.0, HERE, HERE, frame=(1001.0 + round(i * 24 / 60)) if frames and i % 3 == 0 else None)
        for i in range(n)
    )
    return Take("t", samples, {"rec_frame": rec_frame})


def test_timecode_from_the_frame_where_rec_was_pressed():
    t = take(10.0, rec_frame=1001.0)
    block = stamp_timecode(t, 24.0, False, fallback_start=1)
    assert block is not None and t.metadata["timecode"] is block
    assert block["start_frame"] == 1001 and block["end_frame"] == 1241 and block["keys"] == 241
    assert block["start"] == "00:00:41:17" and block["end"] == "00:00:51:17"
    assert block["frames_from"] == "tempo" and block["rate"] == "24"


def test_timecode_from_the_frames_the_timeline_showed():
    t = take(2.0, rec_frame=1.0, frames=True)
    block = stamp_timecode(t, 24.0, False, fallback_start=1)
    assert block is not None and block["frames_from"] == "timeline"
    assert block["start_frame"] == 1001 and block["start"] == "00:00:41:17"


def test_the_same_take_at_another_rate_gets_another_timecode():
    # contrasto: stessi campioni, fps diversi -> fotogramma finale ed etichette diverse
    a = stamp_timecode(take(10.0, 1800.0), 30.0, False, 1)
    b = stamp_timecode(take(10.0, 1800.0), 29.97, True, 1)
    c = stamp_timecode(take(10.0, 1800.0), 25.0, False, 1)
    assert a is not None and b is not None and c is not None
    assert (a["start"], a["end_frame"]) == ("00:01:00:00", 2100)
    assert (b["start"], b["drop_frame"]) == ("00:01:00;02", True)
    assert (c["start"], c["end_frame"]) == ("00:01:12:00", 2050)


def test_no_timecode_for_an_empty_take_or_a_rate_without_one():
    empty = Take("e", (), {})
    assert stamp_timecode(empty, 24.0, False, 1) is None and "timecode" not in empty.metadata
    odd = take(1.0, 1.0)
    assert stamp_timecode(odd, 12.5, False, 1) is None and "timecode" not in odd.metadata


def test_the_timecode_survives_saving_and_loading(tmp_path):
    t = take(1.0, rec_frame=100.0)
    stamp_timecode(t, 25.0, False, 1)
    again = load_take(save_take(t, tmp_path / "t.json"))
    assert again.metadata["timecode"] == t.metadata["timecode"]
    assert "not genlock" in str(again.metadata["timecode"]["source"])  # type: ignore[index]


def test_maya_time_units_with_drop_frame():
    assert drop_frame_from_maya_time_unit("29.97df") and drop_frame_from_maya_time_unit("59.94df")
    assert not drop_frame_from_maya_time_unit("29.97fps") and not drop_frame_from_maya_time_unit("film")
    assert fps_from_maya_time_unit("59.94df") == 59.94
