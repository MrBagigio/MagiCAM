"""Il segreto della firma (v3) sul PC: un file solo, nella cartella di configurazione dell'utente.

DOVE STA: `%APPDATA%/MagiCAM/secret.key` su Windows, `$XDG_CONFIG_HOME/magicam/secret.key` (o `~/.config/...`)
altrove. NON accanto alla scena e non nella cartella delle take: quelle si copiano, si mandano, si mettono in rete.

CHI LO LEGGE: in chiaro, chiunque possa leggere quel file. Altrove il file nasce 0600 in una cartella 0700 (solo
l'utente). Su Windows vale il permesso ereditato dal profilo dell'utente (l'utente, gli amministratori, il sistema):
qui non si tocca nessuna ACL. Non e' cifrato: chi entra nell'account dell'utente lo legge. E' lo stesso livello di
una chiave SSH senza frase.

Il segreto non va MAI in un registro, in una take, in un messaggio d'errore: gli errori di questo modulo dicono il
nome del file, mai il contenuto.
"""

from __future__ import annotations

import contextlib
import os
import sys
from pathlib import Path

from magicam import signing

FILE_NAME = "secret.key"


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


def _write(path: Path, secret: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        with contextlib.suppress(OSError):
            os.chmod(path.parent, 0o700)
    tmp = path.with_name(f"{path.name}.tmp{os.getpid()}")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # nasce gia' chiuso agli altri
        with os.fdopen(fd, "w", encoding="ascii") as fh:
            fh.write(signing.secret_to_text(secret) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)  # atomica: o il segreto di prima o quello nuovo, mai un file a meta'
    except OSError as e:
        raise SecretError(f"{path.name}: not written ({type(e).__name__})") from None
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()


def load_or_create(path: Path) -> bytes:
    """Il segreto che c'e', o uno nuovo se non c'e'. Un file rovinato NON si sostituisce da solo: e' un errore."""
    secret = load(path)
    if secret is None:
        secret = signing.new_secret()
        _write(path, secret)
    return secret


def renew(path: Path) -> bytes:
    """Un segreto nuovo al posto di quello di prima, che sul disco non resta. Chi chiama lo passa poi a
    `Receiver.set_secret`: da li' i telefoni che hanno quello di prima sono rifiutati e vanno ricollegati col QR."""
    secret = signing.new_secret()
    _write(path, secret)
    return secret
