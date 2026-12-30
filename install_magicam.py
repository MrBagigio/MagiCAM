"""MagiCAM one-step install for Autodesk Maya.

Drag this file from your file browser into the Maya window (viewport). It adds a MagiCAM button to the "Custom"
shelf (or, if there is none, to the shelf you are looking at) and tells you where. Nothing is copied into Maya's
folders except the button icon: the button runs MagiCAM from THIS folder, so do not move or delete it afterwards.
To update, replace the folder and drag this file in again. To uninstall, right-click the button and delete it.

Measured on Maya 2026 only. Written for Maya 2024 and 2025 as well, NOT tested there yet.
"""

from __future__ import annotations

import sys
from pathlib import Path


def _forget_loaded_magicam() -> None:
    # un MagiCAM gia' importato da un'altra cartella (o prima di un aggiornamento) resterebbe quello in memoria
    for name in [n for n in sys.modules if n == "magicam" or n.startswith("magicam.")]:
        del sys.modules[name]


def onMayaDroppedPythonFile(*_args: object) -> None:  # noqa: N802 - il nome lo decide Maya
    """Maya chiama questa funzione quando il file viene trascinato nella finestra."""
    import maya.cmds as cmds

    root = str(Path(__file__).resolve().parent)
    if root not in sys.path:
        sys.path.insert(0, root)
    _forget_loaded_magicam()
    try:
        from magicam.ui.shelf import install

        button = install(None)
        shelf = cmds.shelfButton(button, q=True, parent=True).split("|")[-1]
    except Exception as e:
        cmds.confirmDialog(title="MagiCAM", message=f"MagiCAM was not installed:\n{e}", button=["OK"], icon="critical")
        raise
    cmds.confirmDialog(
        title="MagiCAM",
        message=(
            f"MagiCAM is installed: press the MagiCAM button on the '{shelf}' shelf to open the panel.\n\n"
            f"It runs from:\n{root}\nKeep that folder where it is."
        ),
        button=["OK"],
    )
