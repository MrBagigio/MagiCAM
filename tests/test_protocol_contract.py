"""Il contratto fra telefono e Maya, provato col CONTRASTO: ogni controllo qui dimostra anche di saper fallire.

Perche' servono oltre a `test_protocol.py`:
- il vettore noto ha quat (0,0,0,1) e il roundtrip e' simmetrico: due campi dello stesso tipo SCAMBIATI in pack e in
  unpack passano tutti e due i controlli. Qui ogni campo si prova al SUO offset di docs/PROTOCOL.md, e un codec con
  qx/qy scambiati (costruito apposta) passa i controlli di prima e cade su questo.
- Python e Swift tengono due copie dei vettori e dei codici: prima le teneva allineate un commento. Qui si leggono
  i sorgenti Swift e si confrontano; una cifra cambiata nel testo Swift fa cadere il confronto.
NON provato qui: che il Swift COMPILATO produca quei byte (lo prova `swift test` in CI, non questo file).
"""

import itertools
import re
import struct
from dataclasses import replace
from pathlib import Path

import pytest
from test_protocol import VETTORI_NOTI, pose

from magicam import protocol
from magicam.protocol import (
    Command,
    MessageType,
    PoseMessage,
    StatsFlag,
    TrackingReason,
    TrackingState,
)

REPO = Path(__file__).resolve().parents[1]
SWIFT_CORE = REPO / "ios" / "Packages" / "MagiCAMCore"
SWIFT_PROTOCOL = SWIFT_CORE / "Sources" / "MagiCAMCore" / "Protocol.swift"
SWIFT_VECTORS = SWIFT_CORE / "Tests" / "MagiCAMCoreTests" / "PoseEncoderTests.swift"

# docs/PROTOCOL.md: nome del campo -> (primo byte, byte dopo l'ultimo, formato struct little-endian)
POSE_LAYOUT: dict[str, tuple[int, int, str]] = {
    "magic": (0, 4, "4s"),
    "version": (4, 6, "H"),
    "type": (6, 8, "H"),
    "seq": (8, 12, "I"),
    "t_sensor": (12, 20, "d"),
    "tracking_state": (20, 21, "B"),
    "tracking_reason": (21, 22, "B"),
    "pos_x": (22, 26, "f"),
    "pos_y": (26, 30, "f"),
    "pos_z": (30, 34, "f"),
    "quat_x": (34, 38, "f"),
    "quat_y": (38, 42, "f"),
    "quat_z": (42, 46, "f"),
    "quat_w": (46, 50, "f"),
    "focal_px": (50, 54, "f"),
    "image_w": (54, 56, "H"),
    "image_h": (56, 58, "H"),
    "exposure_offset": (58, 62, "f"),
}

# un cambio per campo: tutti i valori sono diversi da quelli di `pose()` e fra loro
POSE_CHANGES: dict[str, PoseMessage] = {
    "seq": replace(pose(), seq=0x01020304),
    "t_sensor": replace(pose(), t_sensor=123.456),
    "tracking_state": replace(pose(), tracking_state=TrackingState.LIMITED),
    "tracking_reason": replace(pose(), tracking_reason=TrackingReason.EXCESSIVE_MOTION),
    "pos_x": replace(pose(), pos=(9.5, 0.2, 0.3)),
    "pos_y": replace(pose(), pos=(0.1, 9.5, 0.3)),
    "pos_z": replace(pose(), pos=(0.1, 0.2, 9.5)),
    "quat_x": replace(pose(), quat=(0.25, 0.0, 0.0, 1.0)),
    "quat_y": replace(pose(), quat=(0.0, 0.25, 0.0, 1.0)),
    "quat_z": replace(pose(), quat=(0.0, 0.0, 0.25, 1.0)),
    "quat_w": replace(pose(), quat=(0.0, 0.0, 0.0, 0.25)),
    "focal_px": replace(pose(), focal_px=1234.5),
    "image_w": replace(pose(), image_w=4032),
    "image_h": replace(pose(), image_h=3024),
    "exposure_offset": replace(pose(), exposure_offset=-1.5),
}


def changed_bytes(a: bytes, b: bytes) -> set[int]:
    assert len(a) == len(b)
    return {i for i in range(len(a)) if a[i] != b[i]}


def field_lands_at_its_offset(pack, field: str) -> bool:
    """Cambiare UN campo cambia byte solo dentro il suo intervallo di docs/PROTOCOL.md (e ne cambia almeno uno)."""
    start, end, _ = POSE_LAYOUT[field]
    moved = changed_bytes(pack(pose()), pack(POSE_CHANGES[field]))
    return bool(moved) and moved <= set(range(start, end))


def test_layout_table_covers_the_whole_datagram_without_gaps_or_overlaps():
    spans = sorted((s, e) for s, e, _ in POSE_LAYOUT.values())
    assert spans[0][0] == 0 and spans[-1][1] == protocol.POSE_SIZE
    assert all(a[1] == b[0] for a, b in itertools.pairwise(spans))
    assert all(struct.calcsize("<" + fmt) == e - s for s, e, fmt in POSE_LAYOUT.values())


@pytest.mark.parametrize("field", sorted(POSE_CHANGES))
def test_pack_puts_each_pose_field_at_its_documented_offset(field):
    assert field_lands_at_its_offset(protocol.pack, field)


@pytest.mark.parametrize("field", sorted(POSE_CHANGES))
def test_unpack_reads_each_pose_field_from_its_documented_offset(field):
    # il valore si scrive A MANO nell'intervallo documentato, senza passare da pack: unpack deve ritrovarlo
    start, end, fmt = POSE_LAYOUT[field]
    wanted = POSE_CHANGES[field]
    raw = bytearray(protocol.pack(pose()))
    raw[start:end] = protocol.pack(wanted)[start:end]
    if field.startswith("quat"):  # un quaternione non unitario e' rifiutato: lo si rende unitario negli ALTRI campi
        raw = bytearray(protocol.pack(pose()))
        values = {"quat_x": 0.0, "quat_y": 0.0, "quat_z": 0.0, "quat_w": 0.0}
        values[field] = 0.6
        values["quat_w" if field != "quat_w" else "quat_x"] = 0.8
        for name, v in values.items():
            s, e, f = POSE_LAYOUT[name]
            raw[s:e] = struct.pack("<" + f, v)
        back = protocol.unpack(bytes(raw))
        assert isinstance(back, PoseMessage)
        got = dict(zip(("quat_x", "quat_y", "quat_z", "quat_w"), back.quat, strict=True))
        assert got == pytest.approx(values, abs=1e-6)
        return
    back = protocol.unpack(bytes(raw))
    assert isinstance(back, PoseMessage)
    flat = {
        "seq": back.seq,
        "t_sensor": back.t_sensor,
        "tracking_state": back.tracking_state,
        "tracking_reason": back.tracking_reason,
        "pos_x": back.pos[0],
        "pos_y": back.pos[1],
        "pos_z": back.pos[2],
        "focal_px": back.focal_px,
        "image_w": back.image_w,
        "image_h": back.image_h,
        "exposure_offset": back.exposure_offset,
    }
    (expected,) = struct.unpack("<" + fmt, protocol.pack(wanted)[start:end])
    assert flat[field] == expected


def test_contrast_a_codec_with_two_fields_swapped_passes_the_old_checks_and_fails_this_one():
    """Il difetto costruito apposta: qx e qy scambiati sia in pack sia in unpack."""

    def swap(m: PoseMessage) -> PoseMessage:
        x, y, z, w = m.quat
        return replace(m, quat=(y, x, z, w))

    def swapped_pack(m):
        return protocol.pack(swap(m))

    def swapped_unpack(data):
        return swap(protocol.unpack(data))

    # i due controlli di test_protocol.py NON lo vedono...
    assert swapped_pack(pose()) == VETTORI_NOTI["pose"]
    generic = replace(pose(), quat=(0.6, 0.0, 0.0, 0.8))
    assert swapped_unpack(swapped_pack(generic)).quat == pytest.approx(generic.quat, abs=1e-6)
    # ...questo si': il campo non sta al suo posto
    assert not field_lands_at_its_offset(swapped_pack, "quat_x")
    assert not field_lands_at_its_offset(swapped_pack, "quat_y")
    assert field_lands_at_its_offset(protocol.pack, "quat_x")


# --- Python contro i sorgenti Swift --------------------------------------------------------------------------------


def swift_hex(text: str, name: str) -> bytes:
    """`static let <name> = "..." + "..."` nei test Swift -> byte."""
    m = re.search(rf"static let {name}\s*=\s*((?:\"[0-9a-fA-F]+\"\s*\+?\s*)+)", text)
    assert m, f"{name} non trovato nei test Swift"
    return bytes.fromhex("".join(re.findall(r'"([0-9a-fA-F]+)"', m.group(1))))


def swift_enum(text: str, name: str) -> dict[str, int]:
    """`enum <name>: ... { case a = 1 ... }` -> {"A": 1}, coi nomi da camelCase a MAIUSCOLE_CON_TRATTINI."""
    m = re.search(rf"enum {name}\b[^{{]*\{{(.*?)\n\}}", text, re.S)
    assert m, f"enum {name} non trovato in Protocol.swift"
    cases = re.findall(r"case (\w+) = (\d+)", m.group(1))
    return {re.sub(r"(?<!^)(?=[A-Z])", "_", n).upper(): int(v) for n, v in cases}


def swift_flags(text: str) -> dict[str, int]:
    found = re.findall(r"static let (\w+) = StatsFlags\(rawValue: (\d+)\)", text)
    return {re.sub(r"(?<!^)(?=[A-Z])", "_", n).upper(): int(v) for n, v in found}


def swift_int(text: str, name: str) -> int:
    m = re.search(rf"static let {name}(?:: \w+)? = (\d+)", text)
    assert m, f"{name} non trovato in Protocol.swift"
    return int(m.group(1))


def python_enum(e) -> dict[str, int]:
    return {m.name: int(m.value) for m in e}


@pytest.fixture(scope="module")
def swift_protocol() -> str:
    return SWIFT_PROTOCOL.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def swift_vectors() -> str:
    return SWIFT_VECTORS.read_text(encoding="utf-8")


@pytest.mark.parametrize("swift_name, key", [("poseHex", "pose"), ("commandHex", "command"), ("statsHex", "stats")])
def test_swift_tests_use_the_same_known_vectors_as_python(swift_vectors, swift_name, key):
    assert swift_hex(swift_vectors, swift_name) == VETTORI_NOTI[key]


def test_contrast_one_changed_digit_in_the_swift_vector_is_seen(swift_vectors):
    at = swift_vectors.index("cdcccc3d")  # pos.x = 0.1 nel vettore della posa
    tampered = swift_vectors[:at] + "cdcccc3e" + swift_vectors[at + 8 :]
    assert swift_hex(tampered, "poseHex") != VETTORI_NOTI["pose"]


@pytest.mark.parametrize(
    "swift_name, py_enum",
    [
        ("MessageType", MessageType),
        ("TrackingStateCode", TrackingState),
        ("TrackingReasonCode", TrackingReason),
        ("CommandCode", Command),
    ],
)
def test_swift_and_python_use_the_same_codes(swift_protocol, swift_name, py_enum):
    assert swift_enum(swift_protocol, swift_name) == python_enum(py_enum)


def test_swift_and_python_use_the_same_stats_flags_sizes_and_version(swift_protocol):
    assert swift_flags(swift_protocol) == python_enum(StatsFlag)
    assert swift_int(swift_protocol, "version") == protocol.PROTOCOL_VERSION
    assert swift_int(swift_protocol, "headerSize") == protocol.HEADER_SIZE
    assert swift_int(swift_protocol, "poseSize") == protocol.POSE_SIZE
    assert swift_int(swift_protocol, "commandSize") == protocol.COMMAND_SIZE
    assert swift_int(swift_protocol, "statsSize") == protocol.STATS_SIZE
    assert f'Array("{protocol.MAGIC.decode()}".utf8)' in swift_protocol


def test_contrast_a_renumbered_swift_command_is_seen(swift_protocol):
    tampered = swift_protocol.replace("case recStart = 5", "case recStart = 6")
    assert tampered != swift_protocol
    assert swift_enum(tampered, "CommandCode") != python_enum(Command)
