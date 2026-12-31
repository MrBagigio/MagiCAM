"""I testi del pannello (magicam/ui/text.py): ogni stato contro il suo opposto, senza Qt e senza Maya.

NON provato qui: che il pannello li disegni (serve Maya). Qui si prova la REGOLA che sceglie testo e colore.
"""

import pytest

from magicam.session import Hold
from magicam.ui import text as T  # noqa: N812

LIVE = dict(
    running=True, fault=None, link_lost=False, silence_s=0.0, received=300, rate_hz=30.0, hold=Hold.NONE, frozen=False
)


def pill(**changes):
    return T.pill(**{**LIVE, **changes})


def test_live_is_green_and_says_the_rate():
    assert pill() == ("live · 30 Hz", T.GREEN)
    assert pill(rate_hz=59.6)[0] == "live · 60 Hz"


@pytest.mark.parametrize(
    "changes, text, color",
    [
        (dict(running=False), "stopped", T.GREY),
        (dict(running=False, fault="camera 'c' no longer exists"), "STOPPED: camera 'c' no longer exists", T.RED),
        (dict(link_lost=True, silence_s=4.4), "CONNECTION LOST · 4 s", T.RED),
        (dict(received=0), "waiting for the phone", T.AMBER),
        (dict(rate_hz=0.4), "waiting for the phone", T.AMBER),
        (dict(hold=Hold.NOT_CALIBRATED), "connected · press Calibrate · 30 Hz", T.AMBER),
        (dict(hold=Hold.FROZEN, frozen=True), "FREEZE", T.AMBER),
        (dict(hold=Hold.TRACKING), "phone tracking is not normal", T.AMBER),
    ],
)
def test_every_state_that_is_not_live_differs_from_live(changes, text, color):
    assert pill(**changes) == (text, color)
    assert pill(**changes) != pill()  # il contrasto: lo stato cambia davvero cio' che si legge
    assert color != T.GREEN


def test_priority_a_fault_or_a_lost_link_is_never_hidden_by_a_milder_state():
    # col collegamento perso e la camera in freeze si deve leggere il collegamento perso, non FREEZE
    assert pill(link_lost=True, silence_s=2.0, frozen=True, hold=Hold.FROZEN)[1] == T.RED
    # non calibrata E in freeze: prima si dice di calibrare
    assert "Calibrate" in pill(hold=Hold.NOT_CALIBRATED, frozen=True)[0]
    # fermo per un guasto: il guasto resta scritto anche se i contatori dicono che arrivavano pose
    assert pill(running=False, fault="x")[0].startswith("STOPPED: ")


LINE = dict(
    running=True,
    fault=None,
    link_lost=False,
    silence_s=0.0,
    bonjour=False,
    hold=Hold.NONE,
    received=327,
    lost=78,
    reordered=1,
    rejected=2,
    unpaired=31,
    reanchors=3,
    applied_hz=29.6,
    last_cost_ms=0.123,
    max_cost_ms=1.5,
)


def test_status_line_carries_every_counter_under_its_own_name():
    line = T.status_line(**LINE)
    assert line == (
        "listening · Bonjour off · ok · received 327 · lost 78 · reordered 1 · rejected 2 · not paired 31 · "
        "re-anchors 3 · applied 30 Hz · tick 0.12 ms (max 1.50) · dropped unread 0 · jumps 0"
    )
    # contrasto: ogni contatore arriva alla riga (un contatore scambiato o dimenticato cambierebbe la riga)
    for key in ("received", "lost", "reordered", "rejected", "unpaired", "reanchors"):
        assert T.status_line(**{**LINE, key: 9999}) != line, key


def test_status_line_states():
    assert T.status_line(**{**LINE, "running": False}).startswith("stopped · ")
    assert T.status_line(**{**LINE, "running": False, "fault": "boom"}).startswith("STOPPED: boom · ")
    assert T.status_line(**{**LINE, "link_lost": True, "silence_s": 3.21}).startswith("CONNECTION LOST for 3.2 s · ")
    assert "Bonjour on" in T.status_line(**{**LINE, "bonjour": True})
    assert "not calibrated" in T.status_line(**{**LINE, "hold": Hold.NOT_CALIBRATED})


def test_take_summary_says_where_the_keys_went_only_when_they_were_baked():
    plain = T.take_summary("t.json", baked=False, keys=0, mode="", camera=None)
    assert plain == "saved: t.json"
    timeline = T.take_summary("t.json", baked=True, keys=240, mode="timeline", camera="take_001_cam")
    assert timeline == "saved: t.json · 240 keys on the frames you watched on take_001_cam"
    timed = T.take_summary("t.json", baked=True, keys=240, mode="time", camera="take_001_cam")
    assert "from the frame where Rec was pressed" in timed and timed != timeline
    # cottura chiesta ma nessuna camera scritta (bake fallito): non si dice che le chiavi ci sono
    assert T.take_summary("t.json", baked=True, keys=240, mode="timeline", camera=None) == plain


def test_tracking_label_and_rec_button():
    assert T.tracking_label("NORMAL", "NONE") == "normal"
    assert T.tracking_label("LIMITED", "EXCESSIVE_MOTION") == "limited (excessive motion)"
    assert T.tracking_label("NOT_AVAILABLE", "NONE") == "not available"
    assert T.rec_button(False, 12) == "● Rec"
    assert T.rec_button(True, 12) == "■ Stop · 12"
    assert T.recording_take("shot 3") != T.recording_take("shot 3", from_phone=True)


def test_hold_values_are_english():
    assert [h.value for h in Hold] == ["ok", "not calibrated", "frozen", "tracking not normal"]


def test_stat_names_have_one_label_per_counter():
    keys = [k for k, _ in T.STAT_NAMES]
    assert keys == ["rate", "received", "lost", "tracking", "rejected", "unpaired", "tick", "reanchors"]
    assert len({label for _, label in T.STAT_NAMES}) == len(keys)


def test_notices_tell_the_director_what_only_the_log_knew():
    quiet = dict(unread_dropped=0, jumps=0, recovered=[], unrecovered=[])
    assert T.notices(**quiet) == []
    lines = T.notices(unread_dropped=976, jumps=3, recovered=["shot.magicam.json"], unrecovered=["bad.magicam.rec"])
    assert len(lines) == 4
    assert "976" in lines[0] and "take" in lines[0]
    assert "3" in lines[1] and "jump" in lines[1]
    assert "shot.magicam.json" in lines[2] and "Recovered" in lines[2]
    assert "bad.magicam.rec" in lines[3] and "left" in lines[3]
    # contrasto: ognuno da solo fa la sua riga, e solo quella
    for key, value in (("unread_dropped", 1), ("jumps", 1), ("recovered", ["a"]), ("unrecovered", ["b"])):
        assert len(T.notices(**{**quiet, key: value})) == 1, key


def test_status_line_carries_the_new_counters():
    base = T.status_line(**LINE, unread_dropped=0, jumps=0)
    assert "dropped unread 0" in base and "jumps 0" in base
    assert T.status_line(**LINE, unread_dropped=7, jumps=0) != base
    assert T.status_line(**LINE, unread_dropped=0, jumps=7) != base
