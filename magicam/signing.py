"""Firma dei messaggi (protocollo v3): chi non ha il segreto non puo' fingersi il telefono ne' il PC.

Solo `hmac` e `hashlib` della libreria standard (ci sono nel Python di Maya). Niente cifratura: chi ascolta la rete
vede il movimento della camera e il mirino, ma non puo' cambiarli. Il disegno intero sta in `docs/PROTOCOL.md`.

- Segreto: 16 byte a caso, scelti dal PC. Il telefono lo prende una volta (QR, o 26 caratteri a mano).
- Un datagramma firmato e' quello della v2 col campo `version` a 3, piu' 16 byte in coda:
  `HMAC-SHA256(chiave, tutto cio' che precede)[:16]`.
- Due versi, due chiavi: un pacchetto del telefono rimandato al telefono non passa.
- Chiave FISSA (solo dal segreto): firma il saluto del telefono (PING) e la risposta del PC col numero di sessione.
- Chiave DI SESSIONE (segreto + numero di sessione del PC + numero di corsa dell'app): firma tutto il resto. Un
  pacchetto registrato in una sessione di prima, o in una corsa di prima dell'app, non passa.

IL SEGRETO NON SI SCRIVE MAI in un registro, in una take, in un messaggio d'errore.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct

SECRET_SIZE = 16
TAG_SIZE = 16
NONCE_SIZE = 8
SIGNED_VERSION = 3
PLAIN_VERSION = 2
SESSION_TYPE = 5  # PC -> telefono: «questo e' il numero di sessione», in risposta a un saluto
PHONE_TO_PC = b"magicam v3 phone->pc"
PC_TO_PHONE = b"magicam v3 pc->phone"

_VERSION_AT = 4  # offset del campo version (u16) nell'intestazione
_SESSION = struct.Struct("<4sHHId8sI")  # intestazione, numero di sessione, numero di corsa dell'app
SESSION_SIZE = _SESSION.size + TAG_SIZE


def new_secret() -> bytes:
    return secrets.token_bytes(SECRET_SIZE)


def secret_to_text(secret: bytes) -> str:
    """26 caratteri (base32 senza riempimento, a gruppi) per chi non puo' inquadrare il QR."""
    if len(secret) != SECRET_SIZE:
        raise ValueError("a secret is 16 bytes")
    raw = base64.b32encode(secret).decode("ascii").rstrip("=")
    return "-".join(raw[i : i + 4] for i in range(0, len(raw), 4))


def text_to_secret(text: str) -> bytes:
    """L'inverso, tollerante a spazi, trattini e minuscole. `ValueError` se non sono 16 byte."""
    raw = "".join(ch for ch in text.upper() if ch.isalnum())
    try:
        secret = base64.b32decode(raw + "=" * (-len(raw) % 8))
    except Exception as e:
        raise ValueError("not a MagiCAM key") from e  # il testo NON va nel messaggio: e' un segreto
    if len(secret) != SECRET_SIZE:
        raise ValueError("not a MagiCAM key")
    return secret


def _mac(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.sha256).digest()


def static_key(secret: bytes, direction: bytes) -> bytes:
    return _mac(secret, direction)


def session_key(secret: bytes, direction: bytes, nonce: bytes, run_id: int) -> bytes:
    return _mac(secret, direction + nonce + struct.pack("<I", run_id & 0xFFFFFFFF))


def new_nonce(unix_time: float) -> bytes:
    """Numero di sessione: 4 byte di ora (cosi' il telefono non torna a uno vecchio) e 4 a caso."""
    return struct.pack(">I", int(unix_time) & 0xFFFFFFFF) + secrets.token_bytes(4)


def nonce_time(nonce: bytes) -> int:
    return int(struct.unpack(">I", nonce[:4])[0])


def seal(key: bytes, datagram: bytes) -> bytes:
    """Un datagramma v2 -> lo stesso con version 3 e la firma in coda."""
    body = datagram[:_VERSION_AT] + struct.pack("<H", SIGNED_VERSION) + datagram[_VERSION_AT + 2 :]
    return body + _mac(key, body)[:TAG_SIZE]


def open_sealed(key: bytes, data: bytes) -> bytes | None:
    """Il datagramma v2 che c'era dentro, o None se la firma non torna. Confronto a tempo costante."""
    if len(data) < _VERSION_AT + 2 + TAG_SIZE:
        return None
    body, tag = data[:-TAG_SIZE], data[-TAG_SIZE:]
    if not hmac.compare_digest(_mac(key, body)[:TAG_SIZE], tag):
        return None
    return body[:_VERSION_AT] + struct.pack("<H", PLAIN_VERSION) + body[_VERSION_AT + 2 :]


def version_of(data: bytes) -> int | None:
    if len(data) < _VERSION_AT + 2:
        return None
    return int(struct.unpack_from("<H", data, _VERSION_AT)[0])


def pack_session(secret: bytes, seq: int, nonce: bytes, run_id: int) -> bytes:
    """PC -> telefono, firmato con la chiave fissa: il numero di sessione per la corsa `run_id` dell'app."""
    body = _SESSION.pack(b"MGC2", SIGNED_VERSION, SESSION_TYPE, seq & 0xFFFFFFFF, 0.0, nonce, run_id & 0xFFFFFFFF)
    return body + _mac(static_key(secret, PC_TO_PHONE), body)[:TAG_SIZE]


def unpack_session(secret: bytes, data: bytes) -> tuple[bytes, int] | None:
    """(numero di sessione, numero di corsa) se e' un messaggio di sessione con la firma giusta, altrimenti None."""
    if len(data) != SESSION_SIZE:
        return None
    body, tag = data[:-TAG_SIZE], data[-TAG_SIZE:]
    if not hmac.compare_digest(_mac(static_key(secret, PC_TO_PHONE), body)[:TAG_SIZE], tag):
        return None
    magic, version, mtype, _seq, _t, nonce, run_id = _SESSION.unpack(body)
    if magic != b"MGC2" or version != SIGNED_VERSION or mtype != SESSION_TYPE:
        return None
    return nonce, int(run_id)
