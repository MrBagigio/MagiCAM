"""Il segreto della firma (v3) sul PC: un file solo, nella cartella di configurazione dell'utente.

DOVE STA: `%APPDATA%/MagiCAM/secret.key` su Windows, `$XDG_CONFIG_HOME/magicam/secret.key` (o `~/.config/...`)
altrove. NON accanto alla scena e non nella cartella delle take: quelle si copiano, si mandano, si mettono in rete.

CHI LO LEGGE: in chiaro, chiunque possa leggere quel file. Fuori da Windows il file nasce 0600 in una cartella 0700
(solo l'utente). Su Windows il file nasce vuoto, gli si toglie l'eredita' dei permessi e gli si lasciano solo
l'utente, gli amministratori e il sistema (`icacls`), e solo DOPO ci si scrive il segreto. MISURATO prima della
cura: «vale il permesso ereditato dal profilo» era un'ipotesi, e in una cartella aperta il file nasceva leggibile
da tutti (voce WD nel descrittore). Non e' cifrato: chi entra nell'account dell'utente lo legge. E' lo stesso
livello di una chiave SSH senza frase.

Il segreto non va MAI in un registro, in una take, in un messaggio d'errore: gli errori di questo modulo dicono il
nome del file, mai il contenuto.
"""

from __future__ import annotations

import contextlib
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

from magicam import signing

FILE_NAME = "secret.key"
log = logging.getLogger(__name__)


class SecretError(Exception):
    """Il file del segreto c'e' ma non si puo' usare. Il messaggio non contiene mai il contenuto del file."""


def default_path() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "MagiCAM" / FILE_NAME
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "magicam" / FILE_NAME


def load(path: Path) -> bytes | None:
    """Il segreto, o None se il file non c'e' (firma mai accesa). `SecretError` se c'e' ma non si legge."""
    try:
        text = path.read_text(encoding="ascii")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError) as e:
        raise SecretError(f"{path.name}: not readable ({type(e).__name__})") from None
    try:
        return signing.text_to_secret(text)
    except ValueError:
        raise SecretError(f"{path.name}: not a MagiCAM key file") from None


def _process_user_sid() -> str:
    """Il SID dell'utente di QUESTO processo, chiesto a Windows (vale anche per gli account di dominio)."""
    if sys.platform != "win32":
        raise SecretError("not on Windows")
    import ctypes
    from ctypes import wintypes

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi.GetTokenInformation.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)
    ]  # fmt: skip
    advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    token = wintypes.HANDLE()
    if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
        raise SecretError("the user of this process could not be read")
    try:
        size = wintypes.DWORD()
        advapi.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))  # 1 = TokenUser: quanto e' grande
        buf = ctypes.create_string_buffer(size.value)
        if not advapi.GetTokenInformation(token, 1, buf, size, ctypes.byref(size)):
            raise SecretError("the user of this process could not be read")
        sid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]  # TOKEN_USER comincia col puntatore al SID
        text = ctypes.c_void_p()
        if not advapi.ConvertSidToStringSidW(sid, ctypes.byref(text)):
            raise SecretError("the user of this process could not be read")
        try:
            return ctypes.wstring_at(text.value or 0)
        finally:
            kernel.LocalFree(text)
    finally:
        kernel.CloseHandle(token)


def _restrict_on_windows(path: Path) -> None:
    """Solo l'utente, gli amministratori e il sistema. Se non riesce, il segreto NON si scrive."""
    # Il SID del processo, non un nome letto dall'ambiente. MISURATO prima della cura: con LOGNAME o USERNAME
    # sbagliati `getpass.getuser()` dava un altro nome e icacls falliva (o dava il file a un altro).
    who = _process_user_sid()
    cmd = ["icacls", str(path), "/inheritance:r", "/grant:r", f"*{who}:F", "*S-1-5-18:F", "*S-1-5-32-544:F"]
    try:
        done = subprocess.run(
            cmd, capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
    except (OSError, subprocess.SubprocessError) as e:
        raise SecretError(f"{path.name}: access could not be restricted ({type(e).__name__})") from None
    if done.returncode != 0:
        raise SecretError(f"{path.name}: access could not be restricted (icacls {done.returncode})")


def _write(path: Path, secret: bytes, replace: bool = True) -> bool:
    """False solo con `replace=False`, se il file c'era gia': non si tocca."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        with contextlib.suppress(OSError):
            os.chmod(path.parent, 0o700)
    tmp = path.with_name(f"{path.name}.tmp{os.getpid()}")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # nasce gia' chiuso agli altri
        if sys.platform == "win32":
            os.close(fd)
            _restrict_on_windows(tmp)  # prima il permesso, poi il contenuto
            fd = os.open(tmp, os.O_WRONLY)
        with os.fdopen(fd, "w", encoding="ascii") as fh:
            fh.write(signing.secret_to_text(secret) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        if replace:
            os.replace(tmp, path)  # atomica: o il segreto di prima o quello nuovo, mai un file a meta'
            return True
        try:
            os.link(tmp, path)  # atomica e NON sovrascrive: se un altro Maya l'ha creato intanto, fallisce
        except FileExistsError:
            return False
        except OSError:
            # Un disco senza collegamenti fisici (FAT, certe condivisioni). MISURATO prima della cura: il QR non si
            # accendeva, con un «not written» che non diceva cosa fare. Si passa a un'altra via che non sovrascrive.
            return _place_without_links(tmp, path, secret)
        return True
    except OSError as e:
        raise SecretError(f"{path.name}: not written ({type(e).__name__})") from None
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()


def _place_without_links(tmp: Path, path: Path, secret: bytes) -> bool:
    try:
        if sys.platform == "win32":
            os.rename(tmp, path)  # su Windows rinominare NON sovrascrive: fallisce se il file c'e'
            return True
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # altrove: creazione esclusiva
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="ascii") as fh:
        fh.write(signing.secret_to_text(secret) + "\n")
    return True


def load_or_create(path: Path) -> bytes:
    """Il segreto che c'e', o uno nuovo se non c'e'. Un file rovinato NON si sostituisce da solo: e' un errore."""
    secret = load(path)
    if secret is None:
        secret = _create(path)
    return secret


def _create(path: Path) -> bytes:
    """Crea il segreto senza MAI sovrascriverne uno. MISURATO prima della cura: due Maya al primo avvio insieme,
    l'ultimo scriveva e l'altro restava in memoria con un segreto che sul disco non c'era piu'."""
    secret = signing.new_secret()
    if _write(path, secret, replace=False):
        return secret
    other = load(path)
    if other is None:
        raise SecretError(f"{path.name}: appeared and disappeared while it was being created")
    return other


def renew(path: Path) -> bytes:
    """Un segreto nuovo al posto di quello di prima, che sul disco non resta. Chi chiama lo passa poi a
    `Receiver.set_secret`: da li' i telefoni che hanno quello di prima sono rifiutati e vanno ricollegati col QR."""
    secret = signing.new_secret()
    _write(path, secret)
    return secret


def next_session_time(path: Path, now: float | None = None) -> int:
    """L'ora da mettere nel numero di sessione: adesso, ma mai indietro rispetto all'ultima usata, che resta scritta
    accanto al segreto (`secret.key.session`, non e' un segreto). Cosi' se l'orologio del PC torna indietro fra uno
    Start e l'altro, il telefono non rifiuta il numero nuovo come «vecchio»."""
    side = path.with_name(path.name + ".session")
    last = 0
    with contextlib.suppress(OSError, ValueError):
        last = int(side.read_text(encoding="ascii").strip())
    value = max(int(time.time() if now is None else now), last + 1 if last else 0)
    tmp = side.with_name(f"{side.name}.tmp{os.getpid()}")
    try:
        side.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(str(value), encoding="ascii")
        os.replace(tmp, side)
    except OSError as e:
        # la cura dell'orologio non c'e' piu': si dice, senza segreto
        log.warning(
            "%s: the session time could not be saved (%s). If the PC clock is set back, restart the app on the phone.",
            side.name,
            type(e).__name__,
        )
        with contextlib.suppress(OSError):
            tmp.unlink()
    return value
