"""Timecode dai fotogrammi: risposte note a 23.976, 24, 25, 29.97 drop e non drop, 30; andata e ritorno; contrasti."""

import pytest

from magicam import timecode as tc
from magicam.timecode import frame_rate, frame_to_timecode, timecode_to_frame

# (fps, drop, fotogramma, etichetta): risposte note, calcolate a mano dalla definizione SMPTE
KNOWN = [
    (24.0, False, 0, "00:00:00:00"),
    (24.0, False, 23, "00:00:00:23"),
    (24.0, False, 24, "00:00:01:00"),
    (24.0, False, 86400, "01:00:00:00"),
    (23.976, False, 86400, "01:00:00:00"),  # stesse etichette del 24: cambia solo quanto dura un fotogramma
    (25.0, False, 90000, "01:00:00:00"),
    (25.0, False, 1525, "00:01:01:00"),
    (30.0, False, 1800, "00:01:00:00"),
    (30.0, False, 108000, "01:00:00:00"),
    (29.97, False, 1800, "00:01:00:00"),  # non drop: l'etichetta resta indietro rispetto all'orologio
    (29.97, False, 107892, "00:59:56:12"),
    (29.97, True, 0, "00:00:00;00"),
    (29.97, True, 1799, "00:00:59;29"),
    (29.97, True, 1800, "00:01:00;02"),  # primo salto: ;00 e ;01 non esistono
    (29.97, True, 3597, "00:01:59;29"),
    (29.97, True, 3598, "00:02:00;02"),
    (29.97, True, 17981, "00:09:59;29"),
    (29.97, True, 17982, "00:10:00;00"),  # il decimo minuto non salta
    (29.97, True, 107892, "01:00:00;00"),  # un'ora vera = 107892 fotogrammi a 29,97
    (59.94, True, 3600, "00:01:00;04"),
    (59.94, True, 215784, "01:00:00;00"),
]


@pytest.mark.parametrize(("fps", "drop", "frame", "label"), KNOWN)
def test_known_answers(fps, drop, frame, label):
    rate = frame_rate(fps, drop)
    assert frame_to_timecode(frame, rate) == label
    assert timecode_to_frame(label, rate) == frame


@pytest.mark.parametrize(
    ("fps", "drop"),
    [(23.976, False), (24, False), (25, False), (29.97, False), (29.97, True), (30, False), (59.94, True)],
)
def test_round_trip_and_labels_never_repeat(fps, drop):
    rate = frame_rate(fps, drop)
    seen = set()
    for frame in range(0, 40000):
        label = frame_to_timecode(frame, rate)
        assert label not in seen
        seen.add(label)
        assert timecode_to_frame(label, rate) == frame


def test_drop_frame_follows_the_clock_and_non_drop_does_not():
    # contrasto fra i due: dopo un'ora VERA a 29,97 il drop dice 01:00:00, il non drop e' 3,6 s indietro
    frames_in_a_real_hour = round(3600 * 30 * tc.NTSC)
    assert frame_to_timecode(frames_in_a_real_hour, frame_rate(29.97, True)) == "01:00:00;00"
    assert frame_to_timecode(frames_in_a_real_hour, frame_rate(29.97, False)) == "00:59:56:12"


def test_rates_are_recognised_and_the_wrong_ones_refused():
    assert frame_rate(23.976).ntsc and frame_rate(23.976).nominal == 24
    assert not frame_rate(24).ntsc
    assert abs(frame_rate(29.97).fps - 30000 / 1001) < 1e-12
    for fps, drop in [(24, True), (25, True), (30, True), (23.976, True)]:
        with pytest.raises(ValueError, match="drop-frame"):
            frame_rate(fps, drop)
    for fps in (0, -24, 12.5, 26, float("nan")):
        with pytest.raises(ValueError):
            frame_rate(fps)


def test_labels_that_do_not_exist_are_refused():
    df, ndf = frame_rate(29.97, True), frame_rate(29.97, False)
    with pytest.raises(ValueError, match="does not exist"):
        timecode_to_frame("00:01:00;00", df)
    assert timecode_to_frame("00:10:00;00", df) == 17982  # contrasto: al decimo minuto esiste
    with pytest.raises(ValueError):
        timecode_to_frame("00:01:00;02", ndf)  # punto e virgola con frequenza non drop
    with pytest.raises(ValueError):
        timecode_to_frame("00:00:00:30", ndf)
    with pytest.raises(ValueError):
        timecode_to_frame("12:34", ndf)


def test_negative_frames_and_the_description_block():
    assert frame_to_timecode(-24, frame_rate(24)) == "-00:00:01:00"
    assert timecode_to_frame("-00:00:01:00", frame_rate(24)) == -24
    d = tc.describe(1001, 1240, 24.0)
    assert d["start"] == "00:00:41:17" and d["end"] == "00:00:51:16"
    assert d["start_frame"] == 1001 and d["end_frame"] == 1240 and d["drop_frame"] is False
    assert "not genlock" in str(d["source"])
