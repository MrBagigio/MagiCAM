"""Datagrammi MagiCAM v2: pack/unpack binario, little-endian. Specifica in docs/PROTOCOL.md.

Ogni cosa che non torna (magic, versione, lunghezza, NaN, quaternione non unitario) e' un `ProtocolError`
tipizzato: chi riceve lo conta, mai lo ingoia.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from enum import IntEnum

from magicam import PROTOCOL_VERSION

MAGIC = b"MGC2"

_HEADER = struct.Struct("<4sHHId")  # magic, version, type, seq, t_sensor
_POSE = struct.Struct("<BB3f4ffHHf")  # state, reason, pos, quat, focal_px, w, h, exposure
_COMMAND = struct.Struct("<HIf")  # cmd, token, value
_STATS = struct.Struct("<IIfB")  # received, lost, latency_ms, flags
_FRAME = struct.Struct("<IHHIHH")  # frame_id, chunk_index, chunk_count, total_len, width, height

HEADER_SIZE = _HEADER.size  # 20
POSE_SIZE = HEADER_SIZE + _POSE.size  # 62
COMMAND_SIZE = HEADER_SIZE + _COMMAND.size  # 30
STATS_SIZE = HEADER_SIZE + _STATS.size  # 33
FRAME_HEADER_SIZE = HEADER_SIZE + _FRAME.size  # 36
FRAME_CHUNK_SIZE = 1200  # byte d'immagine per datagramma: 1236 in tutto, sotto la MTU di una rete normale
FRAME_MAX_CHUNKS = 128  # 153600 byte: un'immagine piu' grande non e' un mirino

QUAT_NORM_TOLERANCE = 0.01
# Limiti di buon senso: un numero finito non basta. MISURATO prima della cura (tests/test_hardening.py): una
# posa a 1e9 metri, una focale negativa o un tempo negativo passavano e arrivavano alla camera di Maya.
POS_LIMIT_M = 1000.0  # il mondo di ARKit e' una stanza, un teatro di posa: un chilometro e' gia' un errore
FOCAL_PX_LIMIT = 100000.0  # la larghezza dell'immagine e' un u16: una focale cosi' non esiste


class ProtocolError(ValueError):
    """Datagramma che non rispetta docs/PROTOCOL.md. Il messaggio dice quale campo."""


class MessageType(IntEnum):
    POSE = 1
    COMMAND = 2
    STATS = 3
    FRAME = 4  # un pezzo dell'immagine del mirino, dal PC al telefono


class TrackingState(IntEnum):
    NORMAL = 0
    LIMITED = 1
    NOT_AVAILABLE = 2


class TrackingReason(IntEnum):
    NONE = 0
    INITIALIZING = 1
    RELOCALIZING = 2
    EXCESSIVE_MOTION = 3
    INSUFFICIENT_FEATURES = 4


class Command(IntEnum):
    CALIBRATE = 1
    RECENTER = 2
    FREEZE = 3
    UNFREEZE = 4
    REC_START = 5
    REC_STOP = 6
    SCALE_SET = 7
    PING = 8
    VIEWFINDER = 9  # value 1: mandami l'immagine della camera; 0: smetti. Va rinnovato.
    LENS_SET = 10  # value: focale in mm (24, 35, 50, 85...); 0 = l'obiettivo vero del telefono


class StatsFlag(IntEnum):
    CALIBRATED = 1
    FROZEN = 2
    RECORDING = 4
    TRACKING_BAD = 8
    LENS_REFUSED = 32  # l'ultimo cambio d'obiettivo non e' passato: in Maya la focale la decide Maya
    CALIBRATE_REFUSED = 16  # l'ultimo Calibrate non ha fatto niente (tracking non buono, o nessuna posa)


@dataclass(frozen=True, slots=True)
class PoseMessage:
    seq: int
    t_sensor: float
    tracking_state: TrackingState
    tracking_reason: TrackingReason
    pos: tuple[float, float, float]
    quat: tuple[float, float, float, float]  # x, y, z, w
    focal_px: float = 0.0
    image_w: int = 0
    image_h: int = 0
    exposure_offset: float = 0.0

    @property
    def tracking_ok(self) -> bool:
        return self.tracking_state is TrackingState.NORMAL


@dataclass(frozen=True, slots=True)
class CommandMessage:
    seq: int
    t_sensor: float
    cmd: Command
    token: int = 0
    value: float = 0.0


@dataclass(frozen=True, slots=True)
class StatsMessage:
    seq: int
    t_sensor: float
    received: int
    lost: int
    latency_ms: float
    flags: int = 0


@dataclass(frozen=True, slots=True)
class FrameChunk:
    """Un pezzo di un'immagine JPEG. I pezzi sono tutti da FRAME_CHUNK_SIZE byte, l'ultimo piu' corto."""

    seq: int
    t_sensor: float
    frame_id: int
    index: int
    count: int
    total_len: int
    width: int
    height: int
    payload: bytes


Message = PoseMessage | CommandMessage | StatsMessage | FrameChunk


def _header(msg_type: MessageType, seq: int, t_sensor: float) -> bytes:
    return _HEADER.pack(MAGIC, PROTOCOL_VERSION, int(msg_type), seq & 0xFFFFFFFF, t_sensor)


def pack_pose(m: PoseMessage) -> bytes:
    return _header(MessageType.POSE, m.seq, m.t_sensor) + _POSE.pack(
        int(m.tracking_state),
        int(m.tracking_reason),
        *m.pos,
        *m.quat,
        m.focal_px,
        m.image_w,
        m.image_h,
        m.exposure_offset,
    )


def pack_command(m: CommandMessage) -> bytes:
    return _header(MessageType.COMMAND, m.seq, m.t_sensor) + _COMMAND.pack(int(m.cmd), m.token, m.value)


def pack_stats(m: StatsMessage) -> bytes:
    return _header(MessageType.STATS, m.seq, m.t_sensor) + _STATS.pack(m.received, m.lost, m.latency_ms, m.flags & 0xFF)


def pack_frame_chunk(m: FrameChunk) -> bytes:
    head = _header(MessageType.FRAME, m.seq, m.t_sensor)
    return head + _FRAME.pack(m.frame_id, m.index, m.count, m.total_len, m.width, m.height) + m.payload


def pack(m: Message) -> bytes:
    if isinstance(m, FrameChunk):
        return pack_frame_chunk(m)
    if isinstance(m, PoseMessage):
        return pack_pose(m)
    if isinstance(m, CommandMessage):
        return pack_command(m)
    return pack_stats(m)


def _finite(name: str, *values: float) -> None:
    for v in values:
        if math.isnan(v) or math.isinf(v):
            raise ProtocolError(f"{name}: non-finite value {v!r}")


def unpack(data: bytes) -> Message:
    """Decodifica un datagramma. Solleva ProtocolError su qualunque scostamento dalla specifica."""
    if len(data) < HEADER_SIZE:
        raise ProtocolError(f"header: {len(data)} bytes, {HEADER_SIZE} needed")
    magic, version, mtype, seq, t_sensor = _HEADER.unpack_from(data)
    if magic != MAGIC:
        raise ProtocolError(f"magic: {magic!r}")
    if version != PROTOCOL_VERSION:
        raise ProtocolError(f"version: {version}, expected {PROTOCOL_VERSION}")
    _finite("t_sensor", t_sensor)

    if mtype == MessageType.POSE:
        if len(data) != POSE_SIZE:
            raise ProtocolError(f"pose: {len(data)} bytes, expected {POSE_SIZE}")
        state, reason, px, py, pz, qx, qy, qz, qw, focal, w, h, ev = _POSE.unpack_from(data, HEADER_SIZE)
        _finite("pos", px, py, pz)
        _finite("quat", qx, qy, qz, qw)
        _finite("focal_px", focal)
        _finite("exposure_offset", ev)
        if max(abs(px), abs(py), abs(pz)) > POS_LIMIT_M:
            raise ProtocolError(f"pos: beyond {POS_LIMIT_M:g} m")
        if not 0.0 <= focal <= FOCAL_PX_LIMIT:
            raise ProtocolError(f"focal_px: {focal!r}")
        if t_sensor < 0.0:
            raise ProtocolError(f"t_sensor: {t_sensor!r}")
        norm = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
        if abs(norm - 1.0) > QUAT_NORM_TOLERANCE:
            raise ProtocolError(f"quat: norm {norm:.4f} outside 1±{QUAT_NORM_TOLERANCE}")
        try:
            tstate = TrackingState(state)
            treason = TrackingReason(reason)
        except ValueError as e:
            raise ProtocolError(f"tracking: {e}") from e
        return PoseMessage(seq, t_sensor, tstate, treason, (px, py, pz), (qx, qy, qz, qw), focal, w, h, ev)

    if mtype == MessageType.COMMAND:
        if len(data) != COMMAND_SIZE:
            raise ProtocolError(f"command: {len(data)} bytes, expected {COMMAND_SIZE}")
        cmd, token, value = _COMMAND.unpack_from(data, HEADER_SIZE)
        _finite("value", value)
        try:
            return CommandMessage(seq, t_sensor, Command(cmd), token, value)
        except ValueError as e:
            raise ProtocolError(f"cmd: {e}") from e

    if mtype == MessageType.STATS:
        if len(data) != STATS_SIZE:
            raise ProtocolError(f"stats: {len(data)} bytes, expected {STATS_SIZE}")
        received, lost, latency_ms, flags = _STATS.unpack_from(data, HEADER_SIZE)
        _finite("latency_ms", latency_ms)
        return StatsMessage(seq, t_sensor, received, lost, latency_ms, flags)

    if mtype == MessageType.FRAME:
        if len(data) <= FRAME_HEADER_SIZE:
            raise ProtocolError(f"frame: {len(data)} bytes, more than {FRAME_HEADER_SIZE} needed")
        frame_id, index, count, total_len, width, height = _FRAME.unpack_from(data, HEADER_SIZE)
        payload = data[FRAME_HEADER_SIZE:]
        if not 1 <= count <= FRAME_MAX_CHUNKS or index >= count:
            raise ProtocolError(f"frame: chunk {index} of {count}")
        if count != (total_len + FRAME_CHUNK_SIZE - 1) // FRAME_CHUNK_SIZE:
            raise ProtocolError(f"frame: {total_len} bytes do not make {count} chunks")
        expected = FRAME_CHUNK_SIZE if index < count - 1 else total_len - (count - 1) * FRAME_CHUNK_SIZE
        if len(payload) != expected:
            raise ProtocolError(f"frame: chunk {index} has {len(payload)} bytes, expected {expected}")
        return FrameChunk(seq, t_sensor, frame_id, index, count, total_len, width, height, payload)

    raise ProtocolError(f"type: {mtype}")
