"""Il segreto della firma sul PC: dove sta, chi lo legge, come se ne fa uno nuovo. E non esce mai da li'."""

import logging
import os
import stat
import sys

import pytest
from linkhelp import command, wait_until

from magicam import secret_store, signing
from magicam.fake_phone import FakePhone
from magicam.math3d import Transform
from magicam.protocol import Command
from magicam.receiver import Receiver
from magicam.takes import JOURNAL_SUFFIX, TakeLibrary, TakeRecorder

HERE = Transform((0.0, 1.6, 0.0), (0.0, 0.0, 0.0, 1.0))


def forms(secret: bytes) -> list[bytes]:
    """Tutti i modi in cui il segreto potrebbe finire scritto da qualche parte."""
    text = signing.secret_to_text(secret)
    out = [secret, secret.hex().encode(), secret.hex().upper().encode(), repr(secret).encode()]
    out += [
        text.encode(),
        text.replace("-", "").encode(),
        text.lower().encode(),
        text.replace("-", "").lower().encode(),
    ]
    return out


def test_the_secret_is_made_once_and_read_back(tmp_path):
    path = tmp_path / "cfg" / "secret.key"
    assert secret_store.load(path) is None  # non c'e' ancora: niente firma, non un errore
    first = secret_store.load_or_create(path)
    assert len(first) == signing.SECRET_SIZE and secret_store.load(path) == first
    assert secret_store.load_or_create(path) == first  # non se ne fa un altro per sbaglio
    assert [p.name for p in path.parent.iterdir()] == ["secret.key"]  # nessun file temporaneo rimasto


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits")
def test_only_the_owner_can_read_the_file(tmp_path):
    path = tmp_path / "cfg" / "secret.key"
    secret_store.load_or_create(path)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(path.parent).st_mode) == 0o700
    secret_store.renew(path)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_a_damaged_file_is_an_error_that_does_not_show_its_content_and_is_not_replaced(tmp_path):
    path = tmp_path / "secret.key"
    path.write_text("AAAA-BBBB-not-a-key\n", encoding="ascii")
    with pytest.raises(secret_store.SecretError) as e:
        secret_store.load(path)
    assert "AAAA" not in str(e.value) and "BBBB" not in str(e.value)
    with pytest.raises(secret_store.SecretError):
        secret_store.load_or_create(path)  # non lo sovrascrive in silenzio: scollegherebbe i telefoni
    assert path.read_text(encoding="ascii") == "AAAA-BBBB-not-a-key\n"


def test_a_new_secret_disconnects_the_phones_of_before(tmp_path):
    path = tmp_path / "secret.key"
    old = secret_store.load_or_create(path)
    r = Receiver(port=0, host="127.0.0.1")
    r.set_secret(old)
    r.start()
    phone = FakePhone(("127.0.0.1", r.port), secret=old)
    try:
        phone.connect()
        phone.run(0.5)
        assert wait_until(lambda: r.stats.received == 30)
        new = secret_store.renew(path)
        assert new != old and secret_store.load(path) == new
        r.set_secret(new)
        phone.run(2.0, t_from=0.5)  # saluta di nuovo, ma col segreto di prima
        assert wait_until(lambda: r.stats.bad_signature >= 2)
        assert r.stats.received == 30
        # contrasto: un telefono che ha preso il segreto nuovo passa
        again = FakePhone(("127.0.0.1", r.port + 0), secret=new, seed=2)
        again.t0 = 5000.0
        try:
            again.connect()
            assert again.session_ready
        finally:
            again.close()
    finally:
        phone.close()
        r.stop()


def test_the_secret_is_in_nothing_the_program_writes(tmp_path, caplog, capsys):
    key_file = tmp_path / "cfg" / "secret.key"
    secret = secret_store.load_or_create(key_file)
    caplog.set_level(logging.DEBUG)
    r = Receiver(port=0, host="127.0.0.1")
    r.set_secret(secret)
    r.start()
    phone = FakePhone(("127.0.0.1", r.port), secret=secret)
    rec = TakeRecorder()
    lib = TakeLibrary(tmp_path / "takes")
    lib.folder.mkdir()
    try:
        phone.connect()
        rec.start(
            "shot", frame=1.0, journal=lib.folder / ("shot" + JOURNAL_SUFFIX), extra={"scene": "1", "take_number": 1}
        )
        phone.run(1.0)
        assert wait_until(lambda: r.stats.received == 60)
        for msg in r.drain_recent():
            rec.add(msg, HERE)
        lib.save(rec.stop({"stats": repr(r.stats)}))
        # cose storte, che fanno parlare il registro: pacchetto non firmato, firma sbagliata, file rotto, rinnovo
        r._handle(command(Command.PING, 1), ("10.0.0.9", 1), 0.0)
        r._handle(signing.seal(bytes(32), command(Command.PING, 1)), ("10.0.0.9", 1), 0.0)
        bad = tmp_path / "cfg" / "bad.key"
        bad.write_text(signing.secret_to_text(secret)[:20], encoding="ascii")
        with pytest.raises(secret_store.SecretError) as e:
            secret_store.load(bad)
        bad.unlink()
        second = secret_store.renew(key_file)
        r.set_secret(second)
    finally:
        phone.close()
        r.stop()
    written = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file() and p != key_file}
    assert len(written) >= 2  # la take e il suo diario ci sono davvero
    out = capsys.readouterr()
    spoken = "\n".join(
        [caplog.text, out.out, out.err, str(e.value), repr(r), repr(r.stats), repr(phone.__dict__.keys())]
    ).encode()
    for one in (secret, second):
        for form in forms(one):
            assert form not in spoken
            for p, data in written.items():
                assert form not in data, p.name
    # contrasto: la ricerca trova davvero un segreto dove c'e'
    assert any(form in key_file.read_bytes() for form in forms(second))
    assert not any(form in key_file.read_bytes() for form in forms(secret))  # quello di prima non resta sul disco
