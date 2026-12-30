"""Un solo posto dove si sceglie Qt: PySide6 (Maya 2025 e 2026) oppure PySide2 (Maya 2024).

MISURATO: solo Maya 2026 (PySide6). Il ramo PySide2 e' scritto e NON provato in un Maya 2024 vero: il test
`tests/test_qt_binding.py` prova la SCELTA del binding con moduli finti, non che il pannello giri sotto PySide2.
"""

from __future__ import annotations

import importlib
from typing import Any

BINDINGS: tuple[tuple[str, str], ...] = (("PySide6", "shiboken6"), ("PySide2", "shiboken2"))


def load() -> tuple[str, Any, Any, Any]:
    """Restituisce (nome del binding, QtCore, QtGui, QtWidgets) del primo binding che si importa."""
    errors: list[str] = []
    for name, _ in BINDINGS:
        try:
            return (
                name,
                importlib.import_module(f"{name}.QtCore"),
                importlib.import_module(f"{name}.QtGui"),
                importlib.import_module(f"{name}.QtWidgets"),
            )
        except ImportError as e:
            errors.append(f"{name}: {e}")
    raise ImportError(
        "MagiCAM needs PySide6 (Maya 2025 and later) or PySide2 (Maya 2024); neither could be imported. "
        "Open the panel from inside Maya. Details: " + "; ".join(errors)
    )


def wrap_instance(binding: str) -> Any:
    """`wrapInstance` dello shiboken che va col binding scelto (mai quello dell'altro: i due non si mescolano)."""
    shiboken = dict(BINDINGS)[binding]
    return importlib.import_module(shiboken).wrapInstance
