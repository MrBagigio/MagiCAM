"""Batteria di simulazioni: il telefono finto contro il ricevitore VERO, su socket in loopback, senza Maya.

    python -m magicam.sim_battery

Ogni scenario sa in anticipo che cosa il ricevitore deve contare, perche' il telefono finto sa che cosa ha
mandato; il verdetto e' il confronto, numero per numero. Esce con 1 se uno scenario non torna.

COSA DICE E COSA NO. Dice che il lato PC regge il protocollo in questi casi, su questa macchina. Non dice niente
di un iPhone vero: tracking di ARKit, Wi-Fi, calore e batteria non sono simulati. Non passa da Maya: il ponte e
la camera si provano nei test (`tests/test_fake_phone.py`) con un Maya finto, e in Maya solo dall'utente.
"""

from __future__ import annotations

import sys
import time
from collections.abc import Callable
from dataclasses import dataclass

from magicam import receiver as receiver_module
from magicam.fake_phone import WIFI, FakePhone, expected_counts, hand
from magicam.receiver import Receiver

RATE = 60


@dataclass(frozen=True)
class Result:
    name: str
    expected: dict[str, float]
    observed: dict[str, float]

    @property
    def ok(self) -> bool:
        return self.expected == self.observed


def _wait(pred: Callable[[], bool], timeout: float = 3.0) -> bool:
    end = time.perf_counter() + timeout
    while time.perf_counter() < end:
        if pred():
            return True
        time.sleep(0.005)
    return pred()


def _received_is(r: Receiver, n: int) -> Callable[[], bool]:
    return lambda: r.stats.received == n


def _silence() -> None:
    """Il tempo dopo il quale il ricevitore considera muto un telefono sullo stesso indirizzo."""
    time.sleep(max(0.0, receiver_module.STALE_AFTER_S) + 0.1)


def _run(
    name: str, body: Callable[[Receiver, list[FakePhone]], tuple[dict[str, float], Callable[[], dict[str, float]]]]
) -> Result:
    r = Receiver(port=0, host="127.0.0.1")
    r.start()
    phones: list[FakePhone] = []
    try:
        expected, observe = body(r, phones)
        _wait(lambda: observe() == expected)
        return Result(name, expected, observe())
    finally:
        for p in phones:
            p.close()
        r.stop()


def _phone(r: Receiver, phones: list[FakePhone], **kw: object) -> FakePhone:
    p = FakePhone(("127.0.0.1", r.port), **kw)  # type: ignore[arg-type]
    phones.append(p)
    p.connect()
    return p


def _counts(r: Receiver, *names: str) -> dict[str, float]:
    return {n: float(getattr(r.stats, n)) for n in names}


def clean(r: Receiver, phones: list[FakePhone]):  # type: ignore[no-untyped-def]
    p = _phone(r, phones, seed=1)
    p.run(10.0)
    want = hand(1)((600 - 1) / RATE).pos

    def observe() -> dict[str, float]:
        latest = r.latest()
        err = max(abs(a - b) for a, b in zip(latest[0].pos, want, strict=True)) if latest else 1.0
        return {**_counts(r, "received", "lost", "reordered", "rejected"), "last_pose_within_1e-6_m": float(err < 1e-6)}

    return {"received": 600.0, "lost": 0.0, "reordered": 0.0, "rejected": 0.0, "last_pose_within_1e-6_m": 1.0}, observe


def _loss(fraction: float):  # type: ignore[no-untyped-def]
    def body(r: Receiver, phones: list[FakePhone]):  # type: ignore[no-untyped-def]
        p = _phone(r, phones, loss=fraction, seed=3)
        p.run(5.0)
        last = max(i for i, sent in enumerate(p.log) if sent)
        holes = sum(1 for sent in p.log[:last] if not sent)
        return {"received": float(300 - p.dropped), "lost": float(holes)}, lambda: _counts(r, "received", "lost")

    return body


def reorder(r: Receiver, phones: list[FakePhone]):  # type: ignore[no-untyped-def]
    p = _phone(r, phones, reorder=0.1, seed=5)
    p.run(5.0)

    def observe() -> dict[str, float]:
        latest = r.latest()
        return {**_counts(r, "received", "reordered"), "last_seq": float(latest[0].seq) if latest else -1.0}

    return {"received": float(300 - p.swapped), "reordered": float(p.swapped), "last_seq": 299.0}, observe


def _wifi(name: str):  # type: ignore[no-untyped-def]
    def body(r: Receiver, phones: list[FakePhone]):  # type: ignore[no-untyped-def]
        p = _phone(r, phones, wifi=WIFI[name], seed=7)
        p.run(10.0)
        want = {k: float(v) for k, v in expected_counts(p.delivered).items()}
        want["last_seq"] = float(max(p.delivered))

        def observe() -> dict[str, float]:
            latest = r.latest()
            return {**_counts(r, "received", "reordered", "lost"), "last_seq": float(latest[0].seq) if latest else -1.0}

        return want, observe

    return body


def network_drop(r: Receiver, phones: list[FakePhone]):  # type: ignore[no-untyped-def]
    p = _phone(r, phones)
    p.run(1.0)
    p.network_up = False
    p.run(2.0, t_from=1.0)
    p.network_up = True
    p.run(1.0, t_from=3.0)
    return {"received": 120.0, "lost": 120.0, "reordered": 0.0}, lambda: _counts(r, "received", "lost", "reordered")


def app_restarts(r: Receiver, phones: list[FakePhone]):  # type: ignore[no-untyped-def]
    p = _phone(r, phones)
    p.run(0.5)
    for i in range(3):
        _wait(_received_is(r, 30 * (i + 1)))
        _silence()
        p.restart_app()
        p.run(0.5, t_from=10.0 * (i + 1))

    def observe() -> dict[str, float]:
        latest = r.latest()
        return {**_counts(r, "received", "reordered"), "last_seq": float(latest[0].seq) if latest else -1.0}

    return {"received": 120.0, "reordered": 0.0, "last_seq": 29.0}, observe


def wrong_code(r: Receiver, phones: list[FakePhone]):  # type: ignore[no-untyped-def]
    r.expected_token = 123456
    p = _phone(r, phones, token=111111)
    p.run(1.0)
    return {"received": 0.0, "unpaired": 60.0}, lambda: _counts(r, "received", "unpaired")


def code_changed(r: Receiver, phones: list[FakePhone]):  # type: ignore[no-untyped-def]
    r.expected_token = 123456
    p = _phone(r, phones, token=123456)
    p.run(0.9)
    _wait(lambda: r.stats.received == 54)
    r.expected_token = 654321  # il regista preme «New code»: chi aveva il vecchio e' fuori subito
    p.run(0.9, t_from=0.9)
    return {"received": 54.0, "unpaired": 54.0}, lambda: _counts(r, "received", "unpaired")


def two_phones(r: Receiver, phones: list[FakePhone]):  # type: ignore[no-untyped-def]
    first, second = _phone(r, phones), _phone(r, phones)
    second.t0 = 5000.0
    for i in range(60):
        first.step(i / RATE)
        second.step(i / RATE)
    return {"received": 60.0, "other_sender": 60.0, "takeovers": 0.0}, lambda: _counts(
        r, "received", "other_sender", "takeovers"
    )


_SECRET = bytes(range(16))  # un segreto di prova, uguale a quello dei test: non protegge niente
_SIGNED = ("received", "lost", "unsigned", "bad_signature", "replayed")


def signed_clean(r: Receiver, phones: list[FakePhone]):  # type: ignore[no-untyped-def]
    r.set_secret(_SECRET)
    _phone(r, phones, seed=1, secret=_SECRET).run(10.0)
    want = {"received": 600.0, "lost": 0.0, "unsigned": 0.0, "bad_signature": 0.0, "replayed": 0.0}
    return want, lambda: _counts(r, *_SIGNED)


def signed_intruders(r: Receiver, phones: list[FakePhone]):  # type: ignore[no-untyped-def]
    r.set_secret(_SECRET)
    _phone(r, phones, seed=2).run(1.0)  # un'app di prima, non firmata: 2 PING, 1 mirino, 60 pose
    _phone(r, phones, seed=3, secret=bytes(16)).run(1.0)  # un altro segreto: 2 saluti, e non parte mai
    _phone(r, phones, seed=1, secret=_SECRET).run(2.0)
    want = {"received": 120.0, "lost": 0.0, "unsigned": 63.0, "bad_signature": 2.0, "replayed": 0.0}
    return want, lambda: _counts(r, *_SIGNED)


SCENARIOS: list[tuple[str, Callable]] = [  # type: ignore[type-arg]
    ("10 s of a hand-held phone, clean network", clean),
    ("5% of the packets lost", _loss(0.05)),
    ("20% of the packets lost", _loss(0.20)),
    ("10% of the packets out of order", reorder),
    ("Wi-Fi at home: small delay, rare bursts (assumed numbers)", _wifi("home")),
    ("crowded Wi-Fi: delay that varies, losses in bursts (assumed numbers)", _wifi("crowded")),
    ("far from the router: long delay, long bursts (assumed numbers)", _wifi("far")),
    ("network down for 2 s, then back", network_drop),
    ("app closed and reopened three times", app_restarts),
    ("wrong pairing code", wrong_code),
    ("pairing code changed while streaming", code_changed),
    ("two phones at once", two_phones),
    ("signed messages (v3): 10 s of a hand-held phone", signed_clean),
    ("signed messages (v3): an older app and a phone with another key are refused", signed_intruders),
]


def battery() -> list[Result]:
    return [_run(name, body) for name, body in SCENARIOS]


def main() -> int:
    results = battery()
    for res in results:
        print(f"{'PASS' if res.ok else 'FAIL'}  {res.name}")
        for key, want in res.expected.items():
            got = res.observed.get(key)
            print(f"        {key}: expected {want:g}, observed {got:g}{'' if got == want else '   <--'}")
    failed = sum(not res.ok for res in results)
    print(
        f"{len(results) - failed} of {len(results)} scenarios pass. Simulated phone: says nothing about a real iPhone."
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
