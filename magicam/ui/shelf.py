"""Pulsante MagiCAM su una shelf di Maya (di solito «Custom»), con l'icona SVG.

Installazione in un passo: trascinare `install_magicam.py` (nella radice del repo) dentro la finestra di Maya.
A mano, una volta:
    from magicam.ui.shelf import install
    install("Custom")
Idempotente: se il pulsante MagiCAM c'e' gia' lo aggiorna, non ne aggiunge un secondo. Salva SOLO quella shelf, dopo
una copia di sicurezza del suo file (`shelf_<nome>.mel.bak_magicam_<data>`): le altre shelf non si toccano.

MISURATO: Maya 2026 (16/10, prima della traduzione dei testi). Maya 2024 e 2025: non provato.
"""

from __future__ import annotations

import shutil
import time
from pathlib import Path

LABEL = "MagiCAM"
ICON_NAME = "magicam_shelf.svg"
REPO_ROOT = Path(__file__).resolve().parents[2]
ICON_SRC = Path(__file__).with_name("icons") / ICON_NAME
ANNOTATION = "MagiCAM - virtual camera from a phone: opens the panel (connect, calibrate, takes)"
DEFAULT_SHELF = "Custom"


def build_command(repo_root: Path | str) -> str:
    """Il Python del pulsante: mette la cartella del repo nel path e apre il pannello.

    Il percorso entra con `repr`, non fra virgolette scritte a mano: una cartella con un apice, una virgoletta o
    una barra finale non rompe il pulsante (`tests/test_shelf_command.py` prova il contrasto col modo di prima).
    """
    return (
        "import sys\n"
        f"root = {str(repo_root)!r}\n"
        "if root not in sys.path:\n"
        "    sys.path.insert(0, root)\n"
        "from magicam.ui.panel import show\n"
        "show()\n"
    )


COMMAND = build_command(REPO_ROOT)


def choose_shelf(wanted: str | None, existing: list[str], current: str | None) -> str:
    """Quale shelf usare: quella chiesta se c'e'; senza richiesta «Custom», poi quella in vista, poi la prima.

    Una shelf chiesta per nome e assente e' un errore (niente ripiego silenzioso su un'altra).
    """
    if wanted is not None:
        if wanted not in existing:
            raise RuntimeError(f"shelf '{wanted}' not found (shelves: {', '.join(existing) or 'none'})")
        return wanted
    for candidate in (DEFAULT_SHELF, current):
        if candidate is not None and candidate in existing:
            return candidate
    if not existing:
        raise RuntimeError("Maya has no shelf to put the MagiCAM button on")
    return existing[0]


def install(shelf: str | None = DEFAULT_SHELF) -> str:
    """Mette (o aggiorna) il pulsante e salva la shelf. Restituisce il nome del pulsante.

    `shelf=None` sceglie da solo (vedi `choose_shelf`): e' cio' che fa l'installazione per trascinamento.
    """
    import maya.cmds as cmds
    import maya.mel as mel

    top = mel.eval("$tmp = $gShelfTopLevel")
    existing_shelves = [str(s) for s in (cmds.shelfTabLayout(top, q=True, childArray=True) or [])]
    current = cmds.shelfTabLayout(top, q=True, selectTab=True)
    shelf = choose_shelf(shelf, existing_shelves, str(current) if current else None)

    icons_dir = Path(cmds.internalVar(userBitmapsDir=True))
    icons_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ICON_SRC, icons_dir / ICON_NAME)

    existing = [
        b
        for b in (cmds.shelfLayout(shelf, q=True, childArray=True) or [])
        if cmds.objectTypeUI(b) == "shelfButton" and cmds.shelfButton(b, q=True, label=True) == LABEL
    ]
    opts = dict(
        label=LABEL,
        annotation=ANNOTATION,
        image=ICON_NAME,
        image1=ICON_NAME,
        style="iconOnly",
        sourceType="python",
        command=COMMAND,
        # MISURATO (2026-10-16): un pulsante creato su una scheda non in vista si salva con «-visible 0», e al
        # riavvio di Maya resterebbe nascosto. Lo si dichiara visibile e si mostra la scheda PRIMA di salvare.
        visible=True,
        manage=True,
    )
    cmds.shelfTabLayout(top, e=True, selectTab=shelf)
    if existing:
        button = existing[0]
        cmds.shelfButton(button, e=True, **opts)
    else:
        button = cmds.shelfButton(parent=shelf, **opts)

    shelf_file = Path(cmds.internalVar(userShelfDir=True)) / f"shelf_{shelf}.mel"
    if shelf_file.is_file():
        backup = shelf_file.with_name(f"{shelf_file.name}.bak_magicam_{time.strftime('%Y%m%d_%H%M%S')}")
        shutil.copy2(shelf_file, backup)
    mel.eval(f'saveShelf "{shelf}" "{(shelf_file.parent / f"shelf_{shelf}").as_posix()}"')
    saved = shelf_file.read_text(encoding="utf-8", errors="replace")
    at = saved.find(f'-label "{LABEL}"')
    block = saved[saved.rfind("shelfButton", 0, at) : at] if at >= 0 else ""
    if not block or "-visible 0" in block:
        raise RuntimeError(f"the {LABEL} button was saved invisible in {shelf_file}: check that file")
    return str(button)
