"""Una camminata realistica dentro Maya VERO: passi, panoramica, inclinazione, accovacciata. Solo col si' dell'utente.

    python tests_maya/run_camminata.py "C:/Program Files/Autodesk/Maya2026" C:/cartella/nuova

Un Maya solo, due take della stessa camminata (`fake_phone.operator_walk`): rete buona e Wi-Fi «far». Le chiavi della
camera della take si confrontano con la traiettoria esatta. Atteso, scritto PRIMA:
- errore massimo 2 cm e 2 gradi con la rete buona (gli stessi limiti di tests/test_filter_tuning.py), 3 e 3 col Wi-Fi;
- col solver (dal 2027-01-01) 1 cm e 1 grado in tutte e due, e almeno il 90 % dell'ampiezza dei passi; `live` e' la
  stessa take senza solver, per contrasto: deve venire peggio. Nessuna ripartenza a meta' take;
- la scatola nera tiene tutte le pose ricevute, e non conta salti;
- un fotogramma non avanza mai piu' di 0,5 cm oltre il vero (prima della cura del tempo: 1,1 e 6,5 cm);
- la take dura quanto la camminata: la timeline e il tempo del telefono non si scostano piu' di 2 fotogrammi.
"""

from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from misura_camminata import compare
from run_maya_vero import Runner, close, say, start_maya, wait_phase

from magicam.blackbox import load, report
from magicam.fake_phone import WIFI, FakePhone, operator_walk
from magicam.math3d import Transform, apply_anchor, from_maya_matrix
from magicam.protocol import Command, StatsFlag
from magicam.takes import keys_for_take, load_take

FPS = 24.0


def walk(port: int, work: Path, name: str, wifi: str | None) -> None:
    r = Runner(FakePhone(("127.0.0.1", port), trajectory=operator_walk(), wifi=WIFI[wifi] if wifi else None))
    r.go(2.0)
    r.phone.send(Command.CALIBRATE)
    r.go(3.0)
    r.phone.send(Command.REC_START)
    r.go(14.0)
    rec = r.phone.flag(StatsFlag.RECORDING)
    r.phone.send(Command.REC_STOP)
    r.go(1.0)
    r.phone.flush()
    log = r.phone.log
    r.phone.close()
    say(
        work,
        name,
        {
            "rec_seen": rec,
            "sent": sum(log),
            "not_sent": len(log) - sum(log),
            "images": r.images,
            "image_size": r.phone.frame[1:] if r.phone.frame else None,
            "images_per_s": round(r.images / r.t, 1),
        },
    )


def measure(work: Path, got: dict, name: str) -> dict:
    w = got[f"walk_{name}"]
    ap, aq, cp, cq = (tuple(x) for x in w["anchor"])
    traj = operator_walk()

    def truth(t: float) -> Transform:
        return apply_anchor(Transform(ap, aq), 1.0, Transform(cp, cq), traj(t - 1000.0))

    take = load_take(work / "takes" / got[f"take_{name}"]["file"])
    keys, _mode = keys_for_take(take, FPS, 1)
    when = {k.frame: take.t0 + k.t for k in keys}
    track = [(when[round(f)], from_maya_matrix(m)) for f, m in w["keys"] if round(f) in when]
    out = compare([(t - 1000.0, c) for t, c in track], lambda t: truth(t + 1000.0))
    live = keys_for_take(take, FPS, 1, refine=False)[0]
    out["live"] = compare([(take.t0 + k.t - 1000.0, k.camera) for k in live], lambda t: truth(t + 1000.0))
    f0, t0 = keys[0].frame, when[keys[0].frame]
    drift = [abs((t - t0) * FPS - (f - f0)) for f, t in when.items()]
    # a video i fotogrammi passano a intervalli uguali: ogni passo della camera contro quello vero in 1/24 s
    mean = sum(when[k.frame] - k.frame / FPS for k in keys) / len(keys)
    cams = [from_maya_matrix(m).pos for _f, m in w["keys"]]
    real = [truth(f / FPS + mean).pos for f, _m in w["keys"]]
    steps = [abs(math.dist(cams[i + 1], cams[i]) - math.dist(real[i + 1], real[i])) for i in range(len(cams) - 1)]
    out["step_error_cm"] = round(100.0 * max(steps[2:-2]), 2)
    out.update(
        keys_in_maya=len(w["keys"]), mode=w["mode"], reanchors=w["reanchors"], samples=len(take.samples),
        drift_frames=round(max(drift), 2), tick_max_ms=got[name]["tick_max_ms"],
    )  # fmt: skip
    return out


def main(argv: list[str]) -> int:
    maya_dir, work = Path(argv[1]), Path(argv[2]).resolve()
    work.mkdir(parents=True, exist_ok=False)
    t0 = time.perf_counter()
    proc = start_maya(maya_dir, work, "cammina")
    try:
        port = wait_phase(work, "walk", proc)["port"]
        walk(port, work, "good", None)
        wait_phase(work, "walk2", proc, 30)
        walk(port, work, "far", "far")
        wait_phase(work, "end", proc, 30)
    finally:
        print("Maya:", close(proc, 40), f"durata {time.perf_counter() - t0:.0f} s", flush=True)
    got = json.loads((work / "esito_cammina.json").read_text("utf-8"))
    res = {n: measure(work, got, n) for n in ("good", "far")}
    raw = report(load(Path(got["blackbox"])))
    res["raw"] = raw
    (work / "misura.json").write_text(json.dumps(res, indent=1), "utf-8")
    print(json.dumps(res), got["errors"])
    g, f = res["good"], res["far"]
    checks = {
        "within 1 cm and 1 deg": max(g["max_cm"], f["max_cm"], g["max_deg"], f["max_deg"]) <= 1,
        "better than live": g["rms_cm"] < g["live"]["rms_cm"] and f["rms_cm"] < f["live"]["rms_cm"],
        "steps kept": g["step_kept"] >= 0.9 and f["step_kept"] >= 0.9,
        "black box has every pose": raw["received"] == got["far"]["received"] and raw["jumps_absorbed"] == 0,
        "no re-anchor": g["reanchors"] == 0 and f["reanchors"] == 0,
        "timeline in time": g["drift_frames"] <= 2 and f["drift_frames"] <= 2,
        "no judder": g["step_error_cm"] <= 0.5 and f["step_error_cm"] <= 0.5,
        "no errors": not got["errors"],
    }
    print(checks)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
