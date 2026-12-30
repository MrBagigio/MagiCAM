"""Lancia un Maya con interfaccia per il banco del punto 1 e aspetta il suo JSON. Solo col si' dell'utente (PC = farm).

    python tests_maya/run_punto1.py "C:/Program Files/Autodesk/Maya2026" C:/cartella/di/lavoro

Le preferenze di Maya vanno in <cartella di lavoro>/prefs (MAYA_APP_DIR): shelf e impostazioni dell'utente non si
toccano, e il banco parte da un Maya «appena installato». Ferma SOLO il Maya che ha lanciato lui.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BENCH = REPO / "tests_maya" / "punto1_english_ui_install.py"


def main(argv: list[str]) -> int:
    maya_dir, work = Path(argv[1]), Path(argv[2]).resolve()
    limit_s = float(argv[3]) if len(argv) > 3 else 240.0
    work.mkdir(parents=True, exist_ok=True)
    out = work / "esito.json"
    if out.exists():
        out.unlink()
    mel = work / "avvio.mel"
    mel.write_text(
        f"python(\"import runpy; runpy.run_path('{BENCH.as_posix()}', run_name='magicam_bench')\");\n", encoding="utf-8"
    )
    env = dict(os.environ)
    env.update(
        MAYA_APP_DIR=str(work / "prefs"),
        MAGICAM_BENCH_OUT=str(out),
        MAYA_DISABLE_CIP="1",
        MAYA_DISABLE_CER="1",
        MAYA_NO_HOME="1",
        MAYA_SKIP_USERSETUP_PY="1",
    )
    env.pop("PYTHONPATH", None)
    env.pop("MAYA_MODULE_PATH", None)
    exe = maya_dir / "bin" / "maya.exe"
    start = time.perf_counter()
    proc = subprocess.Popen([str(exe), "-noAutoloadPlugins", "-script", str(mel)], env=env)
    print(f"maya pid {proc.pid}", flush=True)
    try:
        proc.wait(timeout=limit_s)
    except subprocess.TimeoutExpired:
        proc.kill()  # solo il Maya lanciato qui
        print(f"FERMATO a {limit_s:.0f} s: Maya non si e' chiuso da solo", flush=True)
    print(f"durata {time.perf_counter() - start:.0f} s, uscita {proc.returncode}, esito scritto: {out.is_file()}")
    return 0 if out.is_file() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
