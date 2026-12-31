"""Punto 12: Maya VERO con interfaccia, comandato dal telefono finto da un altro processo. Solo col si' dell'utente.

    python tests_maya/run_maya_vero.py "C:/Program Files/Autodesk/Maya2026" C:/cartella/di/lavoro

Tre Maya, uno dopo l'altro, con preferenze pulite in <lavoro>/prefs: "prova" (codice, QR, chiave nuova), "muori" (chiuso
di colpo a meta' take) e "recupera" (riaperto sulla stessa cartella). Ferma SOLO i Maya che ha lanciato lui.

Atteso, scritto PRIMA:
- la camera si sposta di 100 cm quando il telefono si sposta di 1 m, e la take ha le chiavi con la stessa corsa;
- l'obiettivo 50 mm scelto dal telefono arriva sulla camera; il mirino arriva al telefono come JPEG intero;
- col QR (letto dallo schermo di Maya) comanda il telefono con la chiave, non quello col codice, e il pannello lo dice;
- dopo «New key» il telefono di prima e' rifiutato;
- Maya chiuso di colpo: alla riapertura la take c'e', con scena e numero, e non manca piu' di un secondo di pose.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from magicam import qr, signing  # noqa: E402
from magicam.fake_phone import FakePhone  # noqa: E402
from magicam.math3d import Transform  # noqa: E402
from magicam.protocol import Command, StatsFlag  # noqa: E402


def slide(t: float) -> Transform:
    """Fermo fino a 6 s, un metro a destra in 2 s, poi fermo."""
    u = min(1.0, max(0.0, (t - 6.0) / 2.0))
    return Transform((u * u * (3 - 2 * u), 0.0, 0.0), (0.0, 0.0, 0.0, 1.0))


def start_maya(maya_dir: Path, work: Path, mode: str) -> subprocess.Popen:
    mel = work / f"avvio_{mode}.mel"
    bench = (REPO / "tests_maya" / "maya_vero_telefono.py").as_posix()
    mel.write_text(f"python(\"import runpy; runpy.run_path('{bench}', run_name='magicam_bench')\");\n", "utf-8")
    (work / "fase.json").unlink(missing_ok=True)
    env = dict(os.environ)
    env.update(
        MAYA_APP_DIR=str(work / "prefs"), MAGICAM_BENCH_WORK=str(work), MAGICAM_BENCH_MODE=mode, MAYA_DISABLE_CIP="1",
        MAYA_DISABLE_CER="1", MAYA_NO_HOME="1", MAYA_SKIP_USERSETUP_PY="1",
    )  # fmt: skip
    env.pop("PYTHONPATH", None)
    env.pop("MAYA_MODULE_PATH", None)
    exe = maya_dir / "bin" / "maya.exe"
    return subprocess.Popen([str(exe), "-noAutoloadPlugins", "-script", str(mel)], env=env)


def wait_phase(work: Path, name: str, proc: subprocess.Popen, limit_s: float = 150.0) -> dict:
    end = time.perf_counter() + limit_s
    while time.perf_counter() < end and proc.poll() is None:
        try:
            got = json.loads((work / "fase.json").read_text("utf-8"))
        except (OSError, ValueError):
            got = {}
        if got.get("phase") == name:
            return got
        time.sleep(0.1)
    raise RuntimeError(f"fase {name!r} mai arrivata (Maya vivo: {proc.poll() is None})")


class Runner:
    """Il telefono finto in tempo reale, che conta le immagini del mirino arrivate."""

    def __init__(self, phone: FakePhone) -> None:
        self.phone, self.t, self.images, self._seen = phone, 0.0, 0, phone.frame_at
        phone.connect()

    def go(self, seconds: float) -> None:
        dt = 1.0 / self.phone.profile.rate_hz
        start = time.perf_counter()
        for i in range(round(seconds / dt)):
            self.phone.step(self.t)
            self.phone.poll()
            self.t += dt
            if self.phone.frame_at != self._seen:
                self._seen = self.phone.frame_at
                self.images += 1
            time.sleep(max(0.0, start + (i + 1) * dt - time.perf_counter()))

    def shot(self, work: Path, name: str) -> dict:
        """REC da fermo, un metro, stop: da chiamare a t = 5 s."""
        ph = self.phone
        self.go(2.0)
        ph.send(Command.CALIBRATE)
        ph.send(Command.LENS_SET, 50.0)
        self.go(3.0)
        ph.send(Command.REC_START)
        self.go(1.0)
        rec = ph.flag(StatsFlag.RECORDING)
        self.go(3.0)
        ph.send(Command.REC_STOP)
        self.go(2.0)
        s = ph.stats
        out = {
            "sent": len(ph.log), "received": s.received if s else 0, "lost": s.lost if s else None, "rec_seen": rec,
            "rec_after": ph.flag(StatsFlag.RECORDING), "calibrated": ph.flag(StatsFlag.CALIBRATED),
            "lens_refused": ph.flag(StatsFlag.LENS_REFUSED), "images": self.images,
            "image_size": ph.frame[1:] if ph.frame else None, "seconds": self.t,
        }  # fmt: skip
        if ph.frame:
            (work / f"mirino_{name}.jpg").write_bytes(ph.frame[0])
        return out


def say(work: Path, name: str, facts: dict) -> None:
    tmp = work / f"telefono_{name}.tmp"
    tmp.write_text(json.dumps(facts, indent=1), "utf-8")
    os.replace(tmp, work / f"telefono_{name}.json")
    print(name, json.dumps(facts), flush=True)


def key_from_screen(work: Path) -> tuple[bytes, str]:
    """La chiave letta dalla finestra del QR con un lettore che non e' nostro; senza OpenCV, dal file (e si dice)."""
    try:
        import cv2

        text, _pts, _raw = cv2.QRCodeDetector().detectAndDecode(cv2.imread(str(work / "qr_schermo.png")))
        key = qr.parse(text)
        if key:
            return signing.text_to_secret(key), "QR sullo schermo di Maya"
        how = "QR NON letto"
    except ImportError:
        how = "OpenCV manca"
    return signing.text_to_secret((work / "chiave" / "secret.key").read_text("ascii")), f"dal file ({how})"


def close(proc: subprocess.Popen, limit_s: float) -> str:
    try:
        return f"uscita {proc.wait(timeout=limit_s)}"
    except subprocess.TimeoutExpired:
        proc.kill()  # solo il Maya lanciato qui
        return "FERMATO: non si e' chiuso da solo"


def main(argv: list[str]) -> int:
    maya_dir, work = Path(argv[1]), Path(argv[2]).resolve()
    work.mkdir(parents=True, exist_ok=False)  # sempre una cartella nuova
    t0 = time.perf_counter()

    proc = start_maya(maya_dir, work, "prova")
    try:
        f = wait_phase(work, "code", proc)
        dest = ("127.0.0.1", f["port"])
        print(f"Maya pronto in {time.perf_counter() - t0:.0f} s", flush=True)
        r = Runner(FakePhone(dest, token=f["token"], trajectory=slide))
        say(work, "code", r.shot(work, "code"))
        r.phone.close()
        f = wait_phase(work, "qr", proc, 30)
        old = Runner(FakePhone(dest, token=f["token"], trajectory=slide))
        old.go(1.5)
        old.phone.send(Command.REC_START)
        old.go(0.5)
        refused = old.phone.stats is None
        old.phone.close()
        secret, how = key_from_screen(work)
        r = Runner(FakePhone(dest, trajectory=slide, secret=secret))
        say(work, "qr", {"key": how, "old_app_got_no_answer": refused, **r.shot(work, "qr")})
        wait_phase(work, "newkey", proc, 30)
        r.go(0.5)
        r.phone.stats = None  # via le risposte di prima della chiave nuova, rimaste nella coda del socket
        r.go(2.5)
        say(work, "newkey", {"old_key_got_no_answer": r.phone.stats is None})
        r.phone.close()
    finally:
        print("prova:", close(proc, 40), flush=True)

    proc = start_maya(maya_dir, work, "muori")
    try:
        f = wait_phase(work, "die", proc)
        r = Runner(FakePhone(("127.0.0.1", f["port"]), trajectory=slide))
        r.go(1.0)
        r.phone.send(Command.CALIBRATE)
        r.phone.send(Command.REC_START)
        r.go(3.0)  # la timeline di prova dura 5 s: qui la take e' ancora aperta
        seen = r.phone.flag(StatsFlag.RECORDING)
    finally:
        proc.kill()  # di colpo, a meta' take: e' la prova
    r.phone.close()
    say(work, "die", {"rec_seen": seen, "rec_seconds": 3.0, "rate": r.phone.profile.rate_hz})
    proc.wait(timeout=30)

    proc = start_maya(maya_dir, work, "recupera")
    print("recupera:", close(proc, 150), flush=True)
    print(f"durata {time.perf_counter() - t0:.0f} s")
    return 0 if (work / "esito_recupera.json").is_file() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
