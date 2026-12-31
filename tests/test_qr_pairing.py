"""L'abbinamento col QR nel ponte: una scelta, col codice a 6 cifre che resta il predefinito."""

import sys

import pytest
from linkhelp import A, bridge, command, pose

from magicam import qr, secret_store, signing
from magicam.protocol import Command
from magicam.ui import text as T  # noqa: N812


def signed_phone(r, run=7, addr=A):
    secret = r._secret
    r._handle(signing.seal(signing.static_key(secret, signing.PHONE_TO_PC), command(Command.PING, run)), addr, 0.0)
    return signing.session_key(secret, signing.PHONE_TO_PC, r.session_nonce, run)


def test_the_code_stays_the_default_and_the_qr_is_a_choice(monkeypatch, tmp_path):
    b, r, _calls = bridge(monkeypatch)
    path = tmp_path / "cfg" / "secret.key"
    b.require_token(123456)
    assert b.pairing_mode == "code" and not r.secret_set and not path.exists()
    with pytest.raises(RuntimeError):
        b.pairing_qr()  # senza averlo scelto non c'e' nessun QR da mostrare
    b.use_qr_pairing(path)
    assert b.pairing_mode == "qr" and r.secret_set and secret_store.load(path) is not None
    key = signed_phone(r)
    r._handle(signing.seal(key, pose(1, 1.0)), A, 0.01)
    assert r.stats.received == 1
    # un'app di prima, anche col codice giusto, e' rifiutata davvero, e il pannello lo dice
    r._handle(command(Command.PING, 123456), A, 0.02)
    r._handle(pose(2, 1.1), A, 0.03)
    assert r.stats.received == 1 and b.old_app_packets == 2
    assert any(
        "older" in line for line in T.notices(unread_dropped=0, jumps=0, recovered=[], unrecovered=[], old_app=2)
    )
    assert T.notices(unread_dropped=0, jumps=0, recovered=[], unrecovered=[], old_app=0) == []
    # e si torna indietro: il codice di prima vale ancora, la firma e' spenta
    b.use_code_pairing()
    assert b.pairing_mode == "code" and not r.secret_set and r.expected_token == 123456
    r._handle(command(Command.PING, 123456), A, 10.0)
    r._handle(pose(3, 20.0), A, 10.1)
    assert r.stats.received == 2


def test_the_qr_and_the_26_characters_are_the_stored_secret(monkeypatch, tmp_path):
    b, _r, _calls = bridge(monkeypatch)
    path = tmp_path / "secret.key"
    b.use_qr_pairing(path)
    matrix, text = b.pairing_qr()
    assert signing.text_to_secret(text) == secret_store.load(path)
    assert matrix == qr.secret_qr(text) and len(text.replace("-", "")) == 26


def test_a_new_key_disconnects_the_phones_of_before(monkeypatch, tmp_path):
    b, r, _calls = bridge(monkeypatch)
    path = tmp_path / "secret.key"
    b.use_qr_pairing(path)
    old_text = b.pairing_qr()[1]
    old_secret = r._secret
    key = signed_phone(r)
    r._handle(signing.seal(key, pose(1, 1.0)), A, 0.01)
    b.renew_secret()
    assert b.pairing_qr()[1] != old_text and secret_store.load(path) == r._secret != old_secret
    hello = signing.seal(signing.static_key(old_secret, signing.PHONE_TO_PC), command(Command.PING, 7))
    r._handle(hello, A, 1.0)
    r._handle(signing.seal(key, pose(2, 1.1)), A, 1.01)
    assert r.stats.received == 1 and r.stats.bad_signature == 2
    with pytest.raises(RuntimeError):
        b.use_code_pairing() or b.renew_secret()  # col codice non c'e' una chiave da rifare


def test_two_mayas_starting_together_end_up_with_the_same_secret(tmp_path, monkeypatch):
    path = tmp_path / "secret.key"
    real_load = secret_store.load
    seen = []

    def load_then_the_other_maya_writes(p):
        got = real_load(p)
        if not seen:  # la prima volta: non c'e'; subito dopo l'altro Maya lo crea
            seen.append(secret_store._create(p))
        return got

    monkeypatch.setattr(secret_store, "load", load_then_the_other_maya_writes)
    mine = secret_store.load_or_create(path)
    assert mine == seen[0] == real_load(path)  # non l'ho sovrascritto e non tengo in memoria un altro segreto
    assert [p.name for p in tmp_path.iterdir()] == ["secret.key"]


def test_the_session_number_never_goes_back_even_if_the_pc_clock_does(tmp_path, monkeypatch):
    path = tmp_path / "secret.key"
    first = secret_store.next_session_time(path, now=1_800_000_000)
    assert first == 1_800_000_000
    assert secret_store.next_session_time(path, now=1_800_000_005) == 1_800_000_005
    # l'orologio del PC e' stato messo indietro di un giorno, e Maya e' ripartito
    assert secret_store.next_session_time(path, now=1_799_913_600) == 1_800_000_006
    (tmp_path / "secret.key.session").write_text("rubbish", encoding="ascii")
    assert (
        secret_store.next_session_time(path, now=1_800_000_100) == 1_800_000_100
    )  # file rovinato: si riparte da adesso
    b, r, _calls = bridge(monkeypatch)
    monkeypatch.setattr(secret_store.time, "time", lambda: 1_700_000_000.0)  # indietro di anni
    b.use_qr_pairing(path)
    assert signing.nonce_time(r.session_nonce) == 1_800_000_101


@pytest.mark.skipif(sys.platform != "win32", reason="Windows access control list")
def test_on_windows_the_file_is_not_open_to_every_user(tmp_path):
    """Letto davvero: il descrittore di sicurezza del file, in SDDL. WD = tutti, BU = utenti del PC, AU = utenti
    autenticati, AN = anonimi. Nessuna di queste voci deve PERMETTERE qualcosa."""
    path = tmp_path / "cfg" / "secret.key"
    secret_store.load_or_create(path)

    def who_may(target) -> list[str]:
        # Chiesto a Windows direttamente (advapi32), non a PowerShell: sulla macchina della CI `Get-Acl` tornava
        # vuoto e la prova cadeva senza aver letto niente.
        import ctypes

        advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        dacl = 4  # DACL_SECURITY_INFORMATION
        sd = ctypes.c_void_p()
        advapi.GetNamedSecurityInfoW.argtypes = [ctypes.c_wchar_p, ctypes.c_int, ctypes.c_uint32] + [
            ctypes.c_void_p
        ] * 5
        advapi.GetNamedSecurityInfoW.restype = ctypes.c_uint32
        err = advapi.GetNamedSecurityInfoW(str(target), 1, dacl, None, None, None, None, ctypes.byref(sd))
        assert err == 0, err
        text = ctypes.c_wchar_p()
        convert = advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW
        convert.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p]
        convert.restype = ctypes.c_int
        assert convert(sd, 1, dacl, ctypes.byref(text), None), ctypes.get_last_error()
        out = text.value or ""
        assert out.startswith("D:") and "(" in out, out[:40]
        return [ace.rstrip(")").split(";")[-1] for ace in out.split("D:", 1)[1].split("(") if ace.startswith("A;")]

    for target in (path, secret_store.renew(path) and path):  # appena creato, e dopo una chiave nuova
        trustees = who_may(target)
        # solo il sistema (SY), gli amministratori (BA) e UN account (S-1-5-21-...): niente tutti, utenti, app
        accounts = {t for t in trustees if t.startswith("S-1-5-21-")}
        assert set(trustees) - accounts <= {"SY", "BA"} and len(accounts) == 1 and trustees, trustees
    # contrasto: un file qualunque nella stessa cartella di prova NON e' cosi' (la lettura distingue)
    plain = tmp_path / "plain.txt"
    plain.write_text("x", encoding="ascii")
    loose = who_may(plain)
    assert set(loose) - {t for t in loose if t.startswith("S-1-5-21-")} - {"SY", "BA"} or len(loose) != len(trustees)


def test_the_panel_words_for_the_qr():
    assert T.PAIRING_MODES == ("6-digit code", "QR key")
    assert "disconnect" in T.CONFIRM_NEW_KEY and "QR" in T.CONFIRM_NEW_KEY
    assert T.qr_caption("ABCD-EFGH").startswith("Scan this") and "ABCD-EFGH" in T.qr_caption("ABCD-EFGH")


def test_a_packet_with_a_wrong_signature_costs_a_handful_of_checks_not_sixty_four(monkeypatch):
    """MISURATO prima della cura: con 64 corse ricordate una firma falsa costava 224 microsecondi (65 verifiche),
    e 4.461 pacchetti falsi al secondo bastavano a tenere occupato il thread che riceve."""
    from magicam.receiver import Receiver

    secret = bytes(range(16))
    r = Receiver(port=0, host="127.0.0.1")
    r.set_secret(secret)
    for run in range(1, 201):  # 200 saluti di corse diverse, registrati e rimandati
        r._handle(signing.seal(signing.static_key(secret, signing.PHONE_TO_PC), command(Command.PING, run)), A, 0.0)
    calls = []
    real = signing.open_sealed
    monkeypatch.setattr(signing, "open_sealed", lambda key, data: calls.append(1) or real(key, data))
    r._handle(signing.seal(bytes(32), pose(1, 1.0)), ("10.9.9.9", 1), 0.0)
    assert r.stats.bad_signature == 1 and len(calls) <= 9, len(calls)
