"""Esportazione USD: il file si rilegge con un lettore scritto qui e i numeri si confrontano con la take.

Contrasti: un file con la scala sbagliata, con la matrice trasposta o con l'asse alto sbagliato NON passa lo
stesso controllo. Il lettore non usa il codice che scrive: legge il testo con espressioni regolari.
"""

import math
import re

import pytest

from magicam import usd_export
from magicam.math3d import Transform, quat_rotate
from magicam.takes import Keyframe, Sample, Take, load_take, save_take

S = math.sin(math.radians(15.0))
C = math.cos(math.radians(15.0))


def keys() -> list[Keyframe]:
    """Dieci chiavi che si spostano su tutti e tre gli assi e ruotano attorno a Y e a X: niente simmetrie."""
    out = []
    for i in range(10):
        a = math.radians(7.0 * i + 20.0)
        qy = (0.0, math.sin(a / 2), 0.0, math.cos(a / 2))
        qx = (S, 0.0, 0.0, C)
        # q = qy * qx, scritto per esteso
        q = (
            qy[3] * qx[0] + qy[1] * 0.0 - 0.0,
            qy[1] * qx[3],
            -qy[1] * qx[0],
            qy[3] * qx[3],
        )
        out.append(
            Keyframe(1001 + i, i / 24.0, Transform((0.3 * i, 1.6 + 0.01 * i, 4.0 - 0.2 * i), q), 1500.0 + 10 * i)
        )
    return out


def read(text: str) -> dict:
    """Lettore indipendente del sottoinsieme di usda che ci serve."""
    head = text.split(")", 1)[0]
    meta = dict(re.findall(r"^\s+(\w+) = ([^\n]+)$", head, flags=re.M))
    xf = text.split("xformOp:transform.timeSamples = {", 1)[1].split("}", 1)[0]
    matrices = {}
    for frame, body in re.findall(r"^\s+(-?\d+): \( (.+) \),$", xf, flags=re.M):
        rows = [[float(v) for v in row.split(",")] for row in re.findall(r"\(([^()]+)\)", body)]
        assert [len(r) for r in rows] == [4, 4, 4, 4]
        matrices[int(frame)] = rows
    focal: dict | float
    if "focalLength.timeSamples" in text:
        block = text.split("focalLength.timeSamples = {", 1)[1].split("}", 1)[0]
        focal = {int(f): float(v) for f, v in re.findall(r"^\s+(-?\d+): ([-\d.e+]+),$", block, flags=re.M)}
    else:
        focal = float(re.search(r"float focalLength = ([-\d.e+]+)", text).group(1))  # type: ignore[union-attr]
    return {
        "meta": meta,
        "matrices": matrices,
        "focal": focal,
        "h_aperture": float(re.search(r"horizontalAperture = ([-\d.e+]+)", text).group(1)),  # type: ignore[union-attr]
        "v_aperture": float(re.search(r"verticalAperture = ([-\d.e+]+)", text).group(1)),  # type: ignore[union-attr]
        "order": re.search(r"xformOpOrder = \[(.+)\]", text).group(1),  # type: ignore[union-attr]
    }


def check_against(text: str, ks: list[Keyframe], fps: float) -> None:
    """Il file dice la stessa camera della take? Solleva AssertionError col primo numero che non torna."""
    doc = read(text)
    meta = doc["meta"]
    assert meta["upAxis"] == '"Y"', "the take is Y-up"
    meters_per_unit = float(meta["metersPerUnit"])
    assert float(meta["timeCodesPerSecond"]) == pytest.approx(fps, abs=1e-9)
    assert int(meta["startTimeCode"]) == ks[0].frame and int(meta["endTimeCode"]) == ks[-1].frame
    assert doc["order"] == '"xformOp:transform"'
    assert sorted(doc["matrices"]) == [k.frame for k in ks]
    for k in ks:
        m = doc["matrices"][k.frame]
        # posizione: l'ultima riga, nelle unita' del file, riportata in metri
        for axis in range(3):
            assert m[3][axis] * meters_per_unit == pytest.approx(k.camera.pos[axis], abs=1e-6), (
                "position",
                k.frame,
                axis,
            )
        assert [m[0][3], m[1][3], m[2][3], m[3][3]] == [0.0, 0.0, 0.0, 1.0]
        # orientamento: la riga i e' l'asse locale i della camera visto dal mondo
        for i, local in enumerate(((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))):
            world = quat_rotate(k.camera.quat, local)
            for axis in range(3):
                assert m[i][axis] == pytest.approx(world[axis], abs=1e-6), ("axis", k.frame, i, axis)


def test_the_file_says_the_same_camera_as_the_take():
    ks = keys()
    text = usd_export.usda_text("shot 01", ks, 24.0, 35.0)
    check_against(text, ks, 24.0)
    doc = read(text)
    assert doc["meta"]["defaultPrim"] == '"shot_01"' and 'def Xform "shot_01"' in text
    assert doc["meta"]["metersPerUnit"] == "0.01"
    assert doc["focal"] == 35.0 and (doc["h_aperture"], doc["v_aperture"]) == (36.0, 24.0)
    assert text.startswith("#usda 1.0\n")


def test_the_camera_looks_where_the_take_says():
    # una camera USD guarda lungo -Z locale: la direzione nel file deve essere quella della take
    ks = keys()
    doc = read(usd_export.usda_text("t", ks, 24.0, 35.0))
    for k in ks:
        forward = quat_rotate(k.camera.quat, (0.0, 0.0, -1.0))
        row_z = doc["matrices"][k.frame][2]
        assert [-row_z[0], -row_z[1], -row_z[2]] == pytest.approx(list(forward), abs=1e-6)


def test_a_wrong_scale_is_caught():
    ks = keys()
    text = usd_export.usda_text("t", ks, 24.0, 35.0)
    wrong = text.replace("metersPerUnit = 0.01", "metersPerUnit = 1")
    assert wrong != text
    with pytest.raises(AssertionError, match="position"):
        check_against(wrong, ks, 24.0)


def test_a_transposed_matrix_is_caught():
    ks = keys()
    text = usd_export.usda_text("t", ks, 24.0, 35.0)

    def transpose(match: re.Match) -> str:
        rows = [[v.strip() for v in row.split(",")] for row in re.findall(r"\(([^()]+)\)", match.group(2))]
        t = [[rows[c][r] for c in range(4)] for r in range(4)]
        return f"{match.group(1)}: ( " + ", ".join("(" + ", ".join(r) + ")" for r in t) + " ),"

    wrong = re.sub(r"(-?\d+): \( (.+) \),", transpose, text)
    assert wrong != text
    with pytest.raises(AssertionError):
        check_against(wrong, ks, 24.0)


def test_a_wrong_up_axis_and_a_wrong_rate_are_caught():
    ks = keys()
    text = usd_export.usda_text("t", ks, 24.0, 35.0)
    with pytest.raises(AssertionError, match="Y-up"):
        check_against(text.replace('upAxis = "Y"', 'upAxis = "Z"'), ks, 24.0)
    with pytest.raises(AssertionError):
        check_against(text, ks, 25.0)


def test_focal_length_from_the_phone_per_frame_and_fixed():
    ks = keys()
    mm = usd_export.focal_mm_from_phone(ks, image_w=1920, horizontal_aperture_mm=36.0)
    assert mm[0] == pytest.approx(1500.0 * 36.0 / 1920) and mm[-1] == pytest.approx(1590.0 * 36.0 / 1920)
    doc = read(usd_export.usda_text("t", ks, 24.0, mm))
    assert doc["focal"] == {k.frame: pytest.approx(f, rel=1e-9) for k, f in zip(ks, mm, strict=True)}
    # contrasto: con un altro dorso la focale in mm cambia in proporzione
    assert usd_export.focal_mm_from_phone(ks, 1920, 24.0)[0] == pytest.approx(mm[0] * 24.0 / 36.0)
    with pytest.raises(ValueError, match="no focal length"):
        usd_export.focal_mm_from_phone(ks, image_w=0, horizontal_aperture_mm=36.0)


def test_frame_rates_and_timecode_in_the_file():
    ks = keys()
    for fps in (23.976, 24.0, 25.0, 29.97, 30.0):
        block = usd_export.timecode.describe(ks[0].frame, ks[-1].frame, fps, drop=False)
        text = usd_export.usda_text("t", ks, fps, 35.0, timecode_block=block)
        check_against(text, ks, fps)
        assert f'string magicam_timecode_start = "{block["start"]}"' in text
        assert "not genlock" in text
    df = usd_export.timecode.describe(1800, 1809, 29.97, drop=True)
    assert 'magicam_timecode_start = "00:01:00;02"' in usd_export.usda_text("t", ks, 29.97, 35.0, timecode_block=df)


def test_bad_input_is_refused():
    ks = keys()
    for bad in (dict(fps=0.0, focal_mm=35.0), dict(fps=24.0, focal_mm=0.0), dict(fps=24.0, focal_mm=[35.0, 36.0])):
        with pytest.raises(ValueError):
            usd_export.usda_text("t", ks, bad["fps"], bad["focal_mm"])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="no keys"):
        usd_export.usda_text("t", [], 24.0, 35.0)
    assert usd_export.prim_name("3 colpi!") == "take_3_colpi" and usd_export.prim_name("") == "take"


def saved_take(tmp_path, with_lens: bool = True):
    here = Transform((0.0, 1.6, 4.0), (0.0, 0.0, 0.0, 1.0))
    samples = tuple(
        Sample(
            5.0 + i / 60.0,
            Transform((0.01 * i, 1.6, 4.0), here.quat),
            here,
            1500.0 if with_lens else 0.0,
            1920 if with_lens else 0,
            1440,
        )
        for i in range(121)
    )
    return save_take(Take("shot", samples, {"scene_fps": 24.0, "rec_frame": 101.0}), tmp_path / "shot.json")


def test_a_saved_take_exports_from_the_command_line(tmp_path, capsys):
    src = saved_take(tmp_path)
    out = tmp_path / "shot.usda"
    assert usd_export.main([str(src), str(out)]) == 0
    doc = read(out.read_text(encoding="utf-8"))
    assert sorted(doc["matrices"])[0] == 101 and len(doc["matrices"]) == 49  # 2 s a 24 fps, dal fotogramma del Rec
    assert doc["matrices"][101][3][:3] == pytest.approx([0.0, 160.0, 400.0])
    assert doc["matrices"][149][3][0] == pytest.approx(120.0)  # 1,2 m in centimetri
    assert doc["focal"][101] == pytest.approx(1500.0 * 36.0 / 1920)
    assert 'magicam_timecode_start = "00:00:04:05"' in out.read_text(encoding="utf-8")
    # non sovrascrive
    assert usd_export.main([str(src), str(out)]) == 1 and "already exists" in capsys.readouterr().err
    # la take su disco non cambia
    assert len(load_take(src).samples) == 121


def test_a_take_without_lens_data_needs_a_focal_length(tmp_path, capsys):
    src = saved_take(tmp_path, with_lens=False)
    assert usd_export.main([str(src), str(tmp_path / "a.usda")]) == 1
    assert "no focal length" in capsys.readouterr().err and not (tmp_path / "a.usda").exists()
    assert (
        usd_export.main([str(src), str(tmp_path / "b.usda"), "--focal-mm", "50", "--fps", "25", "--start-frame", "1"])
        == 0
    )
    doc = read((tmp_path / "b.usda").read_text(encoding="utf-8"))
    assert doc["focal"] == 50.0 and float(doc["meta"]["timeCodesPerSecond"]) == 25.0 and len(doc["matrices"]) == 51


# --- il drop-frame della take passa all'esportazione ----------------------------------------------------------------


def take_at(fps: float, drop: bool | None, tmp_path, name: str):
    """Una take di 1 s dal fotogramma 1800; `drop=None` = take vecchia, senza blocco timecode nei metadati."""
    here = Transform((0.0, 1.6, 4.0), (0.0, 0.0, 0.0, 1.0))
    samples = tuple(Sample(5.0 + i / 60.0, here, here, 1500.0, 1920, 1440) for i in range(61))
    t = Take(name, samples, {"scene_fps": fps, "rec_frame": 1800.0})
    if drop is not None:
        from magicam.takes import stamp_timecode

        assert stamp_timecode(t, fps, drop, 1) is not None
    return save_take(t, tmp_path / f"{name}.json")


def exported_start(tmp_path, src, *options: str) -> str:
    out = tmp_path / f"out{len(list(tmp_path.glob('*.usda')))}.usda"
    assert usd_export.main([str(src), str(out), *options]) == 0
    return re.search(r'magicam_timecode_start = "([^"]+)"', out.read_text(encoding="utf-8")).group(1)  # type: ignore[union-attr]


def test_a_drop_frame_take_exports_with_drop_frame_labels(tmp_path):
    src = take_at(29.97, True, tmp_path, "df")
    assert load_take(src).metadata["timecode"]["start"] == "00:01:00;02"  # type: ignore[index]
    assert exported_start(tmp_path, src) == "00:01:00;02"


def test_a_non_drop_take_and_an_old_take_stay_non_drop(tmp_path):
    assert exported_start(tmp_path, take_at(29.97, False, tmp_path, "ndf")) == "00:01:00:00"
    assert exported_start(tmp_path, take_at(29.97, None, tmp_path, "old")) == "00:01:00:00"


def test_the_command_line_can_force_either_way(tmp_path):
    df, ndf = take_at(29.97, True, tmp_path, "df"), take_at(29.97, False, tmp_path, "ndf")
    assert exported_start(tmp_path, df, "--no-drop-frame") == "00:01:00:00"
    assert exported_start(tmp_path, ndf, "--drop-frame") == "00:01:00;02"


def test_drop_frame_is_not_inherited_when_the_rate_changes(tmp_path, capsys):
    df = take_at(29.97, True, tmp_path, "df")
    # a 25 fps il drop non esiste: non si eredita, e il file ha il timecode non drop di quella frequenza
    assert exported_start(tmp_path, df, "--fps", "25") == "00:01:12:00"
    # chiederlo a mano dove non esiste e' un errore detto, non un file senza timecode
    assert usd_export.main([str(df), str(tmp_path / "bad.usda"), "--fps", "25", "--drop-frame"]) == 1
    assert "drop-frame" in capsys.readouterr().err and not (tmp_path / "bad.usda").exists()
