# MagiCAM protocol v2 — summary in English

This is a summary. The reference is [`PROTOCOL.md`](PROTOCOL.md) (Italian) and, above all, the code:
`magicam/protocol.py` on the Maya side and `ios/Packages/MagiCAMCore` on the phone. Both sides are tested against
the same byte vectors (`tests/test_protocol.py`, `tests/test_protocol_contract.py`, `PoseEncoderTests.swift`). If
this page and the code disagree, the code is right and this page has a bug: please report it.

UDP, binary, little-endian. One datagram is one message. Protocol version: **2**.

## Header (20 bytes, every message)

| offset | field | type | value |
|---|---|---|---|
| 0 | magic | 4 bytes | `MGC2` |
| 4 | version | u16 | 2 |
| 6 | type | u16 | 1 pose · 2 command · 3 stats · 4 frame |
| 8 | seq | u32 | counter per type and per sender; starts from 0 at every launch |
| 12 | t_sensor | f64 | seconds on the sender's monotonic clock (`ARFrame.timestamp` for poses) |

## 1 — pose (phone → PC), 62 bytes

| offset | field | type | notes |
|---|---|---|---|
| 20 | tracking_state | u8 | 0 normal · 1 limited · 2 not available |
| 21 | tracking_reason | u8 | 0 none · 1 initializing · 2 relocalizing · 3 excessive motion · 4 insufficient features |
| 22 | pos | 3 × f32 | metres, ARKit world (gravity-aligned) |
| 34 | quat | 4 × f32 | x, y, z, w, unit length |
| 50 | focal_px | f32 | focal length in pixels; 0 if unknown |
| 54 | image_w | u16 | image width in pixels; 0 if unknown |
| 56 | image_h | u16 | |
| 58 | exposure_offset | f32 | EV, informative |

Rejected and counted: wrong magic or version, wrong length, NaN or infinity, quaternion norm outside 0.99–1.01.

Limits on receive (2026-12-31): position within 1000 m per axis, focal length between 0 and 100000 px,
`t_sensor` not negative. Outside these the pose is rejected, like a non-finite number.

## 2 — command (either direction), 30 bytes

| offset | field | type | notes |
|---|---|---|---|
| 20 | cmd | u16 | 1 calibrate · 2 recenter · 3 freeze · 4 unfreeze · 5 rec_start · 6 rec_stop · 7 scale_set · 8 ping · 9 viewfinder · 10 lens_set |
| 22 | token | u32 | pairing code; 0 = none |
| 26 | value | f32 | argument (the scale, for `scale_set`) |

## 3 — stats (PC → phone, twice a second), 33 bytes

| offset | field | type | notes |
|---|---|---|---|
| 20 | received | u32 | poses accepted since start |
| 24 | lost | u32 | gaps in `seq` |
| 28 | latency_ms | f32 | **not a latency**, see below |
| 32 | flags | u8 | bit0 calibrated · bit1 frozen · bit2 recording · bit3 tracking not normal · bit4 calibrate refused · bit5 lens refused |

`lens_set` (2026-12-31): `value` is a focal length in mm (8 to 400), 0 means the phone's own lens. The PC applies
it only when the director chose "Lens: from the phone"; otherwise it raises bit5 for 3 s. A PC from before
rejects command 10 as unknown and carries on; an app from before never sends it and ignores bit5.

`latency_ms` keeps its name so the bytes do not change, but it is not the phone-to-PC latency: the two clocks cannot
be compared. It is how much later the last pose arrived than the most punctual of the last 120. A constant delay,
even of seconds, reads as zero.

Bit 4 stays up for 3 seconds after a *Calibrate* that did nothing (poor tracking, or no pose yet). An app that does
not know the bit ignores it; the protocol version does not change.

## 4 — frame (PC → phone), 36-byte header plus image bytes

The viewfinder: what the Maya camera sees, as a JPEG cut in pieces, one piece per datagram.

| offset | field | type | notes |
|---|---|---|---|
| 20 | frame_id | u32 | image number, grows by 1; starts again when Maya restarts |
| 24 | chunk_index | u16 | from 0 |
| 26 | chunk_count | u16 | 1 to 128 |
| 28 | total_len | u32 | bytes of the whole JPEG |
| 32 | width | u16 | pixels |
| 34 | height | u16 | |
| 36 | payload | bytes | 1200 per piece, the last one shorter |

- Sent only to the phone that moves the camera, only while it is paired, and only if it asked: command 9
  (`viewfinder`, value 1) once a second; the request lasts 3 seconds. An older app never asks and receives nothing;
  an older PC drops command 9 as unknown.
- Off until turned on in the Maya panel. At most 10 images a second and a quarter of Maya's main thread.
- The phone shows only complete images, drops pieces of older ones, marks the picture as frozen after 1 second
  without a new one and removes it after 5.
- The image is not encrypted. Not run in Maya or on a real iPhone yet.

## Pairing and receiver rules

Poses carry no code. The PC shows a 6-digit code; the phone sends it in every command and in a `ping` once a second.

- A sender is paired after a command with the right code, and stays paired while it keeps sending poses or pings.
  It expires after 3 seconds of silence, or when the code changes.
- One phone moves the camera at a time: the sender of the last accepted pose. Another sender takes over only when
  that one is silent: after 0.5 s if it is the same IP on a new port (the app reopened), after 3 s if it is
  another IP.
- A pose whose `seq` went back but whose `t_sensor` moved forward is the app restarted, not a late packet: counting
  restarts. A pose with an older `t_sensor` is dropped whatever its `seq`. After 3 s of silence anything is a new
  stream (the phone was rebooted).
- After 5 wrong codes in a row from one IP, that IP gets one attempt every 2 seconds.
- `scale_set` outside 0.01–100 is refused and counted; nothing stops.

## Message signing (v3): written in the receiver, NOT yet switched on in the product (2026-12-31)

The library (`magicam/signing.py`), the receiver and the simulated phone speak it and are tested. Still
missing: the panel button, the QR code, where the PC keeps the secret, the iOS app. Until something calls
`Receiver.set_secret`, everything behaves as in v2. The full text, with the known vector, is in `PROTOCOL.md`.

- Authenticity only, no encryption. HMAC-SHA256 from the system libraries, nothing home-made.
- Secret: 16 random bytes chosen by the PC; the phone gets it once (QR, or 26 characters typed by hand).
- A signed datagram is the v2 one with `version` 3 and 16 more bytes: `HMAC-SHA256(key, all bytes before)[:16]`.
- Keys: a fixed one per direction, `H("magicam v3 phone->pc")` and `H("magicam v3 pc->phone")`, and a session
  one, `H(direction || session number[8] || run number[4, little endian])`.
- Hello (phone to PC): a PING signed with the fixed key, the app's run number in `token`. Sent on connect and
  every second. Session message (PC to phone), type 5, 48 bytes: session number, run number, fixed-key
  signature; sent in reply to every hello. Everything else uses the session key.
- A repeated packet, one from another session or run, one signed for the other direction, and an unsigned v2
  packet are all refused and counted (`replayed`, `bad_signature`, `unsigned`).

## Known limits

- Nothing is encrypted or authenticated beyond the 6-digit code.
- The limit on wrong codes is per IP address: a sender that forges its source address gets around it.
- These rules are tested with built packets and on loopback sockets. They have not been observed with a real phone
  restarting, or on a network with real loss.
