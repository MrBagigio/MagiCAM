"""Il lato PC per la prova dell'app nel simulatore (solo CI): il RICEVITORE VERO di `magicam`, senza Maya.

Due porte: una col codice a 6 cifre, una con la firma (chiave FINTA, il repo e' pubblico). Al posto del ponte di
Maya c'e' un regista di poche righe che risponde ai comandi del telefono con gli stati che servono alle schermate:
REC acceso e spento, il primo Calibrate rifiutato, l'obiettivo rifiutato, e un'immagine per il mirino.
Quello che NON prova: Maya, il ponte, la rete vera (qui e' tutto su 127.0.0.1).

    python ios/ci/pc_side.py --out pc_side.json     # gira finche' non lo si ferma; scrive il riassunto ogni secondo
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from magicam import protocol, signing, viewfinder
from magicam.protocol import Command, CommandMessage, StatsFlag, StatsMessage
from magicam.receiver import Receiver

FAKE_SECRET = b"MAGICAM-FAKE-KEY"  # 16 byte, finti e pubblici: servono solo a questa prova
CODE = 123456
REFUSED_FOR_S = 4.0


def test_image() -> tuple[bytes, int, int]:
    from PIL import Image, ImageDraw  # solo nella CI: non e' una dipendenza di magicam

    w, h = 480, 270
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):
        for x in range(w):
            px[x, y] = (40 + x * 160 // w, 60 + y * 120 // h, 110)
    draw = ImageDraw.Draw(img)
    draw.rectangle((150, 85, 330, 185), outline=(255, 255, 255), width=3)
    draw.text((170, 125), "MAYA CAMERA (test image)", fill=(255, 255, 255))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=70)
    return out.getvalue(), w, h


class Director:
    """Risponde al telefono come farebbe il ponte, per quel che serve alle schermate."""

    def __init__(self, name: str, port: int, secret: bytes | None) -> None:
        self.name = name
        self.commands: list[str] = []
        self.recording = False
        self.frozen = False
        self.calibrated = False
        self.calibrate_refused_until = 0.0
        self.lens_refused_until = 0.0
        self.seq = 0
        self.frame_id = 0
        self.frames_sent = 0
        self.rx = Receiver(port=port, host="127.0.0.1", on_command=self.on_command)
        if secret is None:
            self.rx.expected_token = CODE
        else:
            self.rx.set_secret(secret)
        self.rx.start()

    def on_command(self, msg: CommandMessage, addr: tuple[str, int]) -> None:
        now = time.perf_counter()
        cmd = Command(msg.cmd)
        if cmd not in (Command.PING, Command.VIEWFINDER):
            self.commands.append(cmd.name)
        if cmd == Command.REC_START:
            self.recording = True
        elif cmd == Command.REC_STOP:
            self.recording = False
        elif cmd in (Command.FREEZE, Command.UNFREEZE):
            self.frozen = cmd == Command.FREEZE
        elif cmd == Command.CALIBRATE:
            if self.calibrated or "CALIBRATE" in self.commands[:-1]:
                self.calibrated = True
            else:
                self.calibrate_refused_until = now + REFUSED_FOR_S  # il primo: rifiutato, per vederlo a schermo
        elif cmd == Command.LENS_SET and msg.value > 0:
            self.lens_refused_until = now + REFUSED_FOR_S

    def tick(self, image: tuple[bytes, int, int]) -> None:
        now = time.perf_counter()
        self.rx.drain_recent()  # come fa il ponte: le pose si prendono, altrimenti la coda si riempie
        flags = 0
        if self.calibrated:
            flags |= StatsFlag.CALIBRATED
        if self.recording:
            flags |= StatsFlag.RECORDING
        if self.frozen:
            flags |= StatsFlag.FROZEN
        if now < self.calibrate_refused_until:
            flags |= StatsFlag.CALIBRATE_REFUSED
        if now < self.lens_refused_until:
            flags |= StatsFlag.LENS_REFUSED
        st = self.rx.stats
        self.seq += 1
        self.rx.send_to_sender(
            protocol.pack_stats(StatsMessage(self.seq, now, st.received, st.lost, st.latency_ms, int(flags)))
        )
        if self.rx.viewfinder_target() is not None:  # la richiesta la tiene il ricevitore, non arriva qui
            self.frame_id += 1
            jpeg, w, h = image
            for d in viewfinder.datagrams(self.frame_id, jpeg, w, h, now):
                self.rx.send_to_sender(d)
            self.frames_sent += 1

    def summary(self) -> dict[str, object]:
        st = self.rx.stats
        return {
            "name": self.name,
            "poses_received": st.received,
            "lost": st.lost,
            "commands": self.commands,
            "unpaired": st.unpaired,
            "rejected": st.rejected,
            "unsigned": st.unsigned,
            "signed_without_key": st.signed_without_key,
            "bad_signature": st.bad_signature,
            "replayed": st.replayed,
            "viewfinder_images_sent": self.frames_sent,
        }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="pc_side.json")
    ap.add_argument("--print-key", action="store_true", help="solo i 26 caratteri della chiave finta, ed esce")
    args = ap.parse_args()
    if args.print_key:
        print(signing.secret_to_text(FAKE_SECRET))
        return
    image = test_image()
    directors = [Director("code", 9000, None), Director("qr", 9001, FAKE_SECRET)]
    last_write = 0.0
    while True:
        for d in directors:
            d.tick(image)
        if time.perf_counter() - last_write > 1.0:
            last_write = time.perf_counter()
            Path(args.out).write_text(json.dumps([d.summary() for d in directors], indent=1), encoding="utf-8")
        time.sleep(0.2)


if __name__ == "__main__":
    main()
