"""Esporta una take in USD testo (.usda): una camera con la posa e la focale per fotogramma. Python puro.

Niente dipendenze: il file si scrive a mano, quindi qui c'e' solo cio' che serve a una camera.

    python -m magicam.usd_export take.json shot.usda --focal-mm 35

Convenzioni scritte nel file, e perche':
- `metersPerUnit = 0.01` (centimetri) e `upAxis = "Y"`: come Maya. Fisso, non un'opzione: in USD focale e dorso
  sono in decimi dell'unita' di scena, e solo coi centimetri quei numeri sono i millimetri che tutti si aspettano.
- La matrice e' riga-vettore con la traslazione nell'ultima riga, come in USD e in Maya; la camera guarda lungo -Z.
- `timeCodesPerSecond` = fps della take; i tempi dei campioni sono i fotogrammi della timeline di Maya.
- Il timecode nei metadati deriva da quei fotogrammi: non e' genlock ne' sincronizzato con altri apparecchi.

NON PROVATO: il file non e' mai stato aperto in un lettore USD (usdview, Maya, Houdini). I test rileggono il testo
con un lettore scritto apposta e confrontano i numeri con la take; la grammatica segue la documentazione di USD.
"""

from __future__ import annotations

import argparse
import math
import os
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from magicam import __version__, timecode
from magicam.math3d import to_maya_matrix
from magicam.takes import Keyframe, Take, keys_for_take, load_take, resample, solver_for

METERS_PER_UNIT = 0.01  # centimetri: vedi il docstring del modulo
UNITS_PER_METER = 100.0
DEFAULT_APERTURE_MM = (36.0, 24.0)  # dorso pieno formato, se chi esporta non dice il suo


def _num(v: float) -> str:
    if not math.isfinite(v):
        raise ValueError(f"cannot write a non-finite number: {v!r}")
    text = f"{v:.10g}"
    return "0" if text in ("-0", "0") else text


def prim_name(name: str) -> str:
    """Un nome valido per un prim USD: lettere, cifre e _, senza cominciare con una cifra."""
    safe = re.sub(r"[^A-Za-z0-9_]", "_", name).strip("_") or "take"
    return f"take_{safe}" if safe[0].isdigit() else safe


def focal_mm_from_phone(keys: Sequence[Keyframe], image_w: int, horizontal_aperture_mm: float) -> list[float]:
    """La focale del telefono (pixel) in millimetri sul dorso dato: focale_px * dorso_mm / larghezza_px."""
    if image_w <= 0 or any(k.focal_px <= 0 for k in keys):
        raise ValueError("this take has no focal length from the phone: give one in millimetres")
    return [k.focal_px * horizontal_aperture_mm / image_w for k in keys]


def usda_text(
    name: str,
    keys: Sequence[Keyframe],
    fps: float,
    focal_mm: float | Sequence[float],
    aperture_mm: tuple[float, float] = DEFAULT_APERTURE_MM,
    timecode_block: dict[str, object] | None = None,
) -> str:
    """Il testo del file. `focal_mm`: un numero (focale fissa) o uno per chiave (focale animata)."""
    if not keys:
        raise ValueError("no keys to export")
    if fps <= 0 or not math.isfinite(fps):
        raise ValueError(f"fps must be > 0: {fps!r}")
    animated = not isinstance(focal_mm, (int, float))
    focals = [float(f) for f in focal_mm] if not isinstance(focal_mm, (int, float)) else [float(focal_mm)]
    if animated and len(focals) != len(keys):
        raise ValueError(f"{len(focals)} focal lengths for {len(keys)} keys")
    if any(f <= 0 for f in focals) or min(aperture_mm) <= 0:
        raise ValueError("focal length and aperture must be > 0")
    root = prim_name(name)
    out = [
        "#usda 1.0",
        "(",
        f'    defaultPrim = "{root}"',
        f'    doc = "MagiCAM {__version__}: camera take. Frames are Maya timeline frames."',
        f"    startTimeCode = {keys[0].frame}",
        f"    endTimeCode = {keys[-1].frame}",
        f"    timeCodesPerSecond = {_num(fps)}",
        f"    framesPerSecond = {_num(fps)}",
        f"    metersPerUnit = {_num(METERS_PER_UNIT)}",
        '    upAxis = "Y"',
    ]
    if timecode_block:
        out.append("    customLayerData = {")
        for key in ("start", "end", "rate", "source"):
            value = str(timecode_block[key]).replace("\\", "\\\\").replace('"', '\\"')
            out.append(f'        string magicam_timecode_{key} = "{value}"')
        out.append("    }")
    out += [")", "", f'def Xform "{root}"', "{", "    matrix4d xformOp:transform.timeSamples = {"]
    for k in keys:
        m = to_maya_matrix(k.camera, UNITS_PER_METER)
        rows = ", ".join("(" + ", ".join(_num(v) for v in m[i : i + 4]) + ")" for i in (0, 4, 8, 12))
        out.append(f"        {k.frame}: ( {rows} ),")
    out += ["    }", '    uniform token[] xformOpOrder = ["xformOp:transform"]', "", '    def Camera "camera"', "    {"]
    out.append("        float2 clippingRange = (1, 1000000)")
    if animated:
        out.append("        float focalLength.timeSamples = {")
        out += [f"            {k.frame}: {_num(f)}," for k, f in zip(keys, focals, strict=True)]
        out.append("        }")
    else:
        out.append(f"        float focalLength = {_num(focals[0])}")
    out += [
        f"        float horizontalAperture = {_num(aperture_mm[0])}",
        f"        float verticalAperture = {_num(aperture_mm[1])}",
        '        token projection = "perspective"',
        "    }",
        "}",
        "",
    ]
    return "\n".join(out)


def export_take(
    take: Take,
    path: Path,
    fps: float | None = None,
    focal_mm: float | None = None,
    aperture_mm: tuple[float, float] = DEFAULT_APERTURE_MM,
    start_frame: int | None = None,
    drop_frame: bool | None = None,
) -> Path:
    """Scrive la take in `path` (.usda). Non sovrascrive un file che c'e' gia'.

    `fps`: se manca, quello della scena scritto nei metadati della take. `focal_mm`: se manca, la focale del
    telefono campione per campione. `drop_frame`: se manca, quello con cui la take e' stata registrata, purche'
    si esporti alla sua frequenza. `start_frame` forza le chiavi «a tempo» da quel fotogramma; senza, sono i
    fotogrammi che la timeline ha mostrato o, a timeline ferma, quello del Rec."""
    if fps is None:
        meta_fps = take.metadata.get("scene_fps")
        if not isinstance(meta_fps, (int, float)):
            raise ValueError("the take does not say its frame rate: give one")
        fps = float(meta_fps)
    keys = (
        resample(take, fps, start_frame, solver_for(take))
        if start_frame is not None
        else keys_for_take(take, fps, 1)[0]
    )
    if not keys:
        raise ValueError(f"take '{take.name}' has no samples")
    image_w = next((s.image_w for s in take.samples if s.image_w > 0), 0)
    focal: float | list[float] = (
        focal_mm if focal_mm is not None else focal_mm_from_phone(keys, image_w, aperture_mm[0])
    )
    if drop_frame is None:
        drop_frame = _drop_frame_of(take, fps)
    elif drop_frame:
        timecode.frame_rate(fps, drop=True)  # chiesto a mano dove non esiste: errore detto, non un file muto
    try:
        block: dict[str, object] | None = timecode.describe(keys[0].frame, keys[-1].frame, fps, drop_frame)
    except ValueError:
        block = None  # fps senza timecode standard: il file resta valido, senza etichette
    text = usda_text(take.name, keys, fps, focal, aperture_mm, block)
    path = Path(path)
    if path.exists():
        raise FileExistsError(f"{path} already exists: choose another name")
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)
    return path


def _drop_frame_of(take: Take, fps: float) -> bool:
    """Il drop-frame con cui la take e' stata registrata, se si esporta alla SUA frequenza.

    MISURATO prima della cura (tests/test_usd_export.py): una take a 29,97 drop usciva con 00:01:00:00 al
    fotogramma 1800 invece di 00:01:00;02. A un'altra frequenza il drop non si eredita: e' una proprieta'
    della frequenza, non della take."""
    block = take.metadata.get("timecode")
    if not isinstance(block, dict) or block.get("drop_frame") is not True:
        return False
    take_fps = block.get("fps")
    return isinstance(take_fps, (int, float)) and abs(float(take_fps) - fps) < 0.01


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Export a MagiCAM take (.json) as a USD text file (.usda).")
    p.add_argument("take", type=Path, help="the take file saved by MagiCAM")
    p.add_argument("out", type=Path, help="the .usda file to write (never overwritten)")
    p.add_argument("--fps", type=float, help="frame rate; default: the scene rate stored in the take")
    p.add_argument("--focal-mm", type=float, help="fixed focal length; default: the phone's, per frame")
    p.add_argument("--aperture-mm", type=float, nargs=2, default=DEFAULT_APERTURE_MM, metavar=("W", "H"))
    p.add_argument("--start-frame", type=int, help="place the keys from this frame, at the frame rate")
    drop = p.add_mutually_exclusive_group()
    drop.add_argument(
        "--drop-frame",
        dest="drop_frame",
        action="store_true",
        default=None,
        help="drop-frame timecode labels (29.97 and 59.94 only); default: as the take was recorded",
    )
    drop.add_argument("--no-drop-frame", dest="drop_frame", action="store_false", help="non-drop labels")
    a = p.parse_args(argv)
    try:
        out = export_take(
            load_take(a.take),
            a.out,
            a.fps,
            a.focal_mm,
            (a.aperture_mm[0], a.aperture_mm[1]),
            a.start_frame,
            a.drop_frame,
        )
    except (ValueError, OSError) as e:
        print(f"not exported: {e}", file=sys.stderr)
        return 1
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
