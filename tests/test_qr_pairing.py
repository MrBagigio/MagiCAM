"""L'abbinamento col QR nel ponte: una scelta, col codice a 6 cifre che resta il predefinito."""

import subprocess
import sys

import pytest
from linkhelp import A, bridge, command, pose

from magicam import protocol, qr, secret_store, signing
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
    # La cartella si APRE a tutti prima, in lettura ed ereditabile: cosi' il contrasto non dipende dalla macchina.
    # MISURATO nella CI: la' la cartella temporanea eredita gia' solo sistema, amministratori e utente, e un file
    # qualunque era chiuso quanto il segreto (la prova passava anche senza la cura).
    path.parent.mkdir()
    opened = subprocess.run(
        ["icacls", str(path.parent), "/grant", "*S-1-1-0:(OI)(CI)R"], capture_output=True, timeout=60
    )
    assert opened.returncode == 0
    secret_store.load_or_create(path)

    def who_may(target) -> set[str]:
        # Chiesto a Windows direttamente (advapi32), voce per voce e coi SID PER INTERO. Due letture di prima erano
        # sbagliate: `Get-Acl` sulla macchina della CI tornava vuoto, e il testo SDDL abbrevia i SID noti (LA per
        # l'amministratore locale), cosi' l'utente della CI non si riconosceva piu'.
        import ctypes

        advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        dacl = ctypes.c_void_p()
        sd = ctypes.c_void_p()
        advapi.GetNamedSecurityInfoW.argtypes = [ctypes.c_wchar_p, ctypes.c_int, ctypes.c_uint32] + [
            ctypes.c_void_p
        ] * 5
        advapi.GetNamedSecurityInfoW.restype = ctypes.c_uint32
        err = advapi.GetNamedSecurityInfoW(str(target), 1, 4, None, None, ctypes.byref(dacl), None, ctypes.byref(sd))
        assert err == 0 and dacl.value, err
        advapi.GetAce.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
        advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        count = ctypes.cast(dacl.value + 4, ctypes.POINTER(ctypes.c_uint16))[0]  # ACL.AceCount
        assert count > 0
        out = set()
        for n in range(count):
            ace = ctypes.c_void_p()
            assert advapi.GetAce(dacl, n, ctypes.byref(ace))
            assert ctypes.cast(ace.value, ctypes.POINTER(ctypes.c_ubyte))[0] == 0, "solo voci che concedono"
            text = ctypes.c_void_p()
            assert advapi.ConvertSidToStringSidW(ace.value + 8, ctypes.byref(text))  # dopo intestazione e maschera
            out.add(ctypes.wstring_at(text.value))
        return out

    # chi sono io, chiesto a `whoami` e non al codice che si prova
    me = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, text=True, timeout=60).stdout
    me = me.strip().rsplit(",", 1)[-1].strip('"')
    assert me.startswith("S-1-5-"), "whoami non ha dato un SID"
    assert secret_store._process_user_sid() == me

    for target in (path, secret_store.renew(path) and path):  # appena creato, e dopo una chiave nuova
        assert who_may(target) == {"S-1-5-18", "S-1-5-32-544", me}  # sistema, amministratori, io: nessun altro
    # contrasto: un file qualunque nella stessa cartella di prova NON e' cosi' (la lettura distingue)
    plain = path.parent / "plain.txt"
    plain.write_text("x", encoding="ascii")
    assert "S-1-1-0" in who_may(plain)  # il file normale e' aperto a tutti, il segreto accanto no
    assert "S-1-1-0" not in who_may(path)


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


# --- riletto dall'altra chat ------------------------------------------------------------------------------------------


def test_the_file_goes_to_the_process_user_whatever_the_environment_says(tmp_path, monkeypatch):
    for name in ("LOGNAME", "USER", "LNAME", "USERNAME"):
        monkeypatch.setenv(name, "someone_else_entirely")
    path = tmp_path / "secret.key"
    assert secret_store.load(path) is None
    secret = secret_store.load_or_create(path)  # prima della cura: icacls falliva, o dava il file a un altro
    assert secret_store.load(path) == secret


def test_the_older_app_notice_goes_away_when_the_unsigned_packets_stop(monkeypatch, tmp_path):
    b, r, _calls = bridge(monkeypatch)
    b.use_qr_pairing(tmp_path / "secret.key")
    assert not b.old_app_trying(now=0.0)
    r._handle(pose(1, 1.0), A, 100.0)  # un pacchetto non firmato
    assert b.old_app_trying(now=101.0)
    assert not b.old_app_trying(now=100.0 + 30.0)  # non ne arrivano piu': l'avviso si spegne
    r._handle(pose(2, 1.1), A, 200.0)
    assert b.old_app_trying(now=200.5) and b.old_app_packets == 2  # il contatore resta, l'avviso segue il tempo
    b.use_code_pairing()
    assert not b.old_app_trying(now=200.6)


def test_a_session_time_that_cannot_be_saved_is_said_in_the_log(tmp_path, caplog):
    path = tmp_path / "secret.key"
    secret = secret_store.load_or_create(path)
    (tmp_path / "secret.key.session").mkdir()  # al posto del file c'e' una cartella: non si puo' scrivere
    with caplog.at_level("WARNING"):
        assert secret_store.next_session_time(path, now=1_800_000_000) == 1_800_000_000
    assert "session" in caplog.text and "clock" in caplog.text
    assert signing.secret_to_text(secret) not in caplog.text


def test_a_disk_without_hard_links_still_gets_its_secret_and_never_overwrites(tmp_path, monkeypatch):
    def no_links(src, dst):
        raise OSError(1, "hard links are not supported here")

    monkeypatch.setattr(secret_store.os, "link", no_links)
    path = tmp_path / "secret.key"
    first = secret_store.load_or_create(path)
    assert secret_store.load(path) == first and [p.name for p in tmp_path.iterdir()] == ["secret.key"]
    assert secret_store._create(path) == first  # un secondo Maya non sovrascrive nemmeno qui


def test_a_phone_with_a_key_while_maya_is_on_the_code_is_said_in_the_panel(monkeypatch):
    """Il codice resta il predefinito: un telefono con la chiave, prima, non si collegava e nessuno lo diceva."""
    b, r, _calls = bridge(monkeypatch)
    assert b.pairing_mode == "code" and not b.keyed_phone_trying(now=0.0)
    hello = protocol.pack_command(protocol.CommandMessage(1, 1.0, Command.PING, 77, 0.0))
    r._handle(signing.seal(signing.static_key(bytes(range(16)), signing.PHONE_TO_PC), hello), A, 100.0)
    assert r.stats.received == 0 and b.keyed_phone_packets == 1
    assert b.keyed_phone_trying(now=101.0)
    assert not b.keyed_phone_trying(now=130.0)  # ha smesso: l'avviso si spegne
    said = T.notices(unread_dropped=0, jumps=0, recovered=[], unrecovered=[], keyed_phone=1)
    assert any("QR key" in line and "remove the key" in line for line in said), said
    assert T.notices(unread_dropped=0, jumps=0, recovered=[], unrecovered=[], keyed_phone=0) == []
    # contrasto: un pacchetto v2 qualunque, o rumore, non accende l'avviso
    r._handle(pose(1, 1.0), A, 200.0)
    r._handle(b"\x00" * 46, A, 200.0)
    assert b.keyed_phone_packets == 1 and not b.keyed_phone_trying(now=200.5)


def test_the_viewfinder_reaches_a_phone_paired_with_the_qr(monkeypatch, tmp_path):
    """Trovato in Maya 2026: il pannello tiene il suo codice, e col QR acceso il mirino lo pretendeva ancora."""
    b, r, _calls = bridge(monkeypatch)
    b.require_token(123456)
    b.use_qr_pairing(tmp_path / "secret.key")
    key = signed_phone(r)
    r._handle(signing.seal(key, pose(1, 1.0)), A, 0.01)
    assert r.viewfinder_target(0.02) is None  # contrasto: non l'ha ancora chiesto
    r._handle(signing.seal(key, command(Command.VIEWFINDER, 0, 1.0, seq=2)), A, 0.02)
    assert r.viewfinder_target(0.03) == A


def test_a_phone_with_the_key_of_before_is_said_in_the_panel(monkeypatch, tmp_path):
    b, r, _calls = bridge(monkeypatch)
    b.use_qr_pairing(tmp_path / "secret.key")
    key = signed_phone(r)
    r._handle(signing.seal(key, pose(1, 1.0)), A, 100.0)
    assert r.stats.received == 1 and not b.wrong_key_trying(now=100.1)
    b.renew_secret()
    r._handle(signing.seal(key, pose(2, 1.1)), A, 101.0)
    assert r.stats.received == 1 and b.wrong_key_trying(now=101.5)
    assert not b.wrong_key_trying(now=130.0)  # ha smesso: l'avviso si spegne
    said = T.notices(unread_dropped=0, jumps=0, recovered=[], unrecovered=[], wrong_key=True)
    assert any("different QR key" in line for line in said), said
