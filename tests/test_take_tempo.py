"""Il tempo delle chiavi non deve tremare: il ritardo ballerino della rete non e' un movimento dell'operatore.

Trovato con la camminata in Maya 2026: posizione giusta, ma ogni chiave prendeva il tempo dell'ultima posa ARRIVATA
quando il fotogramma e' andato a video. A 1,1 m/s: fino a 1 cm fra due fotogrammi con la rete buona, 6,5 col Wi-Fi.
"""

import random
from itertools import pairwise

import pytest

from magicam.math3d import Transform
from magicam.takes import Sample, Take, keys_for_take, steady_anchors, timeline_anchors

FPS, SPEED = 24.0, 1.1


def straight_take(late_ms, playback_fps=FPS, stall=None) -> Take:
    """10 s dritti a velocita' costante. La posa `i` arriva dopo `late_ms(i)`; il tick (60 Hz) prende le arrivate, butta
    le piu' vecchie di quelle gia' prese e lega il fotogramma all'ultima, come il ponte. `stall` = (da, durata) in s."""
    waiting = sorted((i / 60.0 + late_ms(i) / 1000.0, i) for i in range(600))
    samples, newest = [], -1
    for tick in range(1, 620):
        now = tick / 60.0
        batch = []
        while waiting and waiting[0][0] <= now:
            i = waiting.pop(0)[1]
            if i > newest:
                newest = i
                batch.append(i)
        head = now if not stall or now <= stall[0] else max(stall[0], now - stall[1])
        for i in batch:
            t = i / 60.0
            cam = Transform((SPEED * t, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0))
            samples.append(Sample(t, cam, cam, frame=float(1 + int(head * playback_fps)) if i == batch[-1] else None))
    return Take("t", tuple(samples), {"rec_frame": 1.0})


def steps_cm(take: Take) -> list[float]:
    keys, mode = keys_for_take(take, FPS, 1)
    assert mode == "timeline"
    x = [100.0 * k.camera.pos[0] for k in keys]
    return [b - a for a, b in pairwise(x[2:-2])]


@pytest.mark.parametrize("jitter_ms", [0.0, 20.0, 60.0])
def test_a_steady_walk_has_steady_keys(jitter_ms):
    rng = random.Random(1)
    steps = steps_cm(straight_take(lambda _i: rng.uniform(0.0, jitter_ms)))
    want = 100.0 * SPEED / FPS
    # entro il 5 % del passo; senza la cura: 20 % gia' senza ritardi, 60 % con 20 ms, 140 % con 60 ms
    assert max(abs(s - want) for s in steps) < 0.05 * want, (min(steps), max(steps), want)


def test_a_slower_playback_still_puts_each_pose_where_it_was_seen():
    """Maya che riproduce a 20 fps invece di 24: ogni fotogramma tiene il SUO tempo, il moto non si riscala a 24."""
    steps = steps_cm(straight_take(lambda _i: 0.0, playback_fps=20.0))
    assert max(abs(s - 100.0 * SPEED / 20.0) for s in steps) < 0.05


def test_a_real_stall_is_not_smoothed_away():
    """Contrasto: Maya fermo mezzo secondo a meta' take. Prima e dopo resta cio' che si vedeva."""
    take = straight_take(lambda _i: 0.0, stall=(5.0, 0.5))
    seen = dict(timeline_anchors(take))
    kept = dict(steady_anchors(timeline_anchors(take)))
    far_from_stall = [f for f in seen if abs(f - 120) > 30]
    assert max(abs(kept[f] - seen[f]) for f in far_from_stall) < 0.03
    assert kept[max(kept)] - kept[min(kept)] == pytest.approx(seen[max(seen)] - seen[min(seen)], abs=0.05)
    times = [kept[f] for f in sorted(kept)]
    assert all(b > a for a, b in pairwise(times))
