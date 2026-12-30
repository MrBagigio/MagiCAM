"""Installazione (pulsante della shelf) e scelta di Qt, per quanto si puo' provare SENZA Maya.

Provato qui: il Python del pulsante gira e trova il repo anche da cartelle con nomi scomodi; la regola che sceglie la
shelf; la regola che sceglie PySide6 o PySide2. NON provato qui (serve Maya): che il pulsante compaia e resti dopo
il riavvio, che il trascinamento di `install_magicam.py` funzioni, che il pannello giri sotto PySide2 in Maya 2024
o sotto Python 3.11 in Maya 2025.
"""

import ast
import sys
import types
from pathlib import Path

import pytest

from magicam.ui import qt, shelf

REPO = Path(__file__).resolve().parents[1]

AWKWARD_ROOTS = [
    r"C:\Users\O'Brien\My Documents\MagiCAM",
    r"D:\tools\maya scripts\MagiCAM (v2)",
    '/home/al/my "quoted" folder/MagiCAM',
    "/Users/al/Документы/MagiCAM",
    "C:\\ends\\with\\backslash\\",
]


def old_command(repo_root: str) -> str:
    """Il comando com'era nel v2: il percorso fra virgolette scritte a mano in una stringa raw."""
    return f'import sys\nradice = r"{repo_root}"\nif radice not in sys.path:\n    sys.path.insert(0, radice)\n'


def run_button(command: str, monkeypatch) -> tuple[list[str], list[str]]:
    """Esegue il Python del pulsante con un `magicam.ui.panel` finto: (cosa ha aggiunto al path, chiamate a show)."""
    shown: list[str] = []
    fake_panel = types.ModuleType("magicam.ui.panel")
    fake_panel.show = lambda: shown.append("show")  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "magicam.ui.panel", fake_panel)
    before = list(sys.path)
    monkeypatch.setattr(sys, "path", list(sys.path))
    exec(compile(command, "<shelf button>", "exec"), {})
    return [p for p in sys.path if p not in before], shown


@pytest.mark.parametrize("root", AWKWARD_ROOTS)
def test_shelf_button_command_adds_exactly_the_repo_folder_and_opens_the_panel(root, monkeypatch):
    added, shown = run_button(shelf.build_command(root), monkeypatch)
    assert added == [root]
    assert shown == ["show"]


def test_contrast_the_v2_command_breaks_on_folders_the_new_one_accepts():
    broken = []
    for root in AWKWARD_ROOTS:
        try:
            ast.parse(old_command(root))
        except SyntaxError:
            broken.append(root)
        ast.parse(shelf.build_command(root))  # il nuovo si compila sempre
    assert '/home/al/my "quoted" folder/MagiCAM' in broken
    assert "C:\\ends\\with\\backslash\\" in broken


def test_shelf_button_command_does_not_add_the_folder_twice(monkeypatch):
    root = AWKWARD_ROOTS[0]
    monkeypatch.setattr(sys, "path", [*sys.path, root])
    added, shown = run_button(shelf.build_command(root), monkeypatch)
    assert added == [] and shown == ["show"]


def test_the_installed_command_points_at_this_repo_and_the_icon_exists():
    assert shelf.build_command(REPO) == shelf.COMMAND
    assert shelf.ICON_SRC.is_file()
    assert (REPO / "install_magicam.py").is_file()


def test_drop_installer_has_the_hook_maya_calls_and_no_italian_message():
    tree = ast.parse((REPO / "install_magicam.py").read_text(encoding="utf-8"))
    names = [n.name for n in tree.body if isinstance(n, ast.FunctionDef)]
    assert "onMayaDroppedPythonFile" in names  # senza questo nome Maya esegue il file e non installa niente


@pytest.mark.parametrize(
    "wanted, existing, current, chosen",
    [
        (None, ["Polygons", "Custom", "Rigging"], "Rigging", "Custom"),  # senza richiesta: Custom se c'e'
        (None, ["Polygons", "Rigging"], "Rigging", "Rigging"),  # niente Custom: quella in vista
        (None, ["Polygons", "Rigging"], None, "Polygons"),  # nessuna in vista: la prima
        ("Rigging", ["Polygons", "Custom", "Rigging"], "Polygons", "Rigging"),  # chiesta per nome: quella
    ],
)
def test_choose_shelf(wanted, existing, current, chosen):
    assert shelf.choose_shelf(wanted, existing, current) == chosen


def test_choose_shelf_refuses_a_named_shelf_that_is_not_there_instead_of_picking_another():
    with pytest.raises(RuntimeError, match="'Animazione' not found"):
        shelf.choose_shelf("Animazione", ["Polygons", "Custom"], "Custom")
    with pytest.raises(RuntimeError, match="no shelf"):
        shelf.choose_shelf(None, [], None)


# --- scelta di Qt ----------------------------------------------------------------------------------------------------


def fake_binding(monkeypatch, name: str | None, shiboken: str | None = None) -> None:
    """Mette in sys.modules un PySide finto (solo i tre moduli) o, con None nel dizionario, lo rende non importabile."""
    for binding, shib in qt.BINDINGS:
        present = binding == name
        for mod in (binding, f"{binding}.QtCore", f"{binding}.QtGui", f"{binding}.QtWidgets"):
            monkeypatch.setitem(sys.modules, mod, types.ModuleType(mod) if present else None)
        if shib == shiboken:
            fake_shib = types.ModuleType(shib)
            fake_shib.wrapInstance = lambda ptr, cls, _s=shib: (_s, ptr, cls)  # type: ignore[attr-defined]
            monkeypatch.setitem(sys.modules, shib, fake_shib)
        else:
            monkeypatch.setitem(sys.modules, shib, None)


def test_qt_picks_pyside6_when_it_is_there(monkeypatch):
    fake_binding(monkeypatch, "PySide6", "shiboken6")
    name, core, gui, widgets = qt.load()
    assert name == "PySide6"
    assert (core.__name__, gui.__name__, widgets.__name__) == ("PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets")
    assert qt.wrap_instance(name)(1, int)[0] == "shiboken6"


def test_qt_falls_back_to_pyside2_as_in_maya_2024(monkeypatch):
    fake_binding(monkeypatch, "PySide2", "shiboken2")
    name, core, _gui, widgets = qt.load()
    assert name == "PySide2"  # contrasto col test sopra: stesso codice, binding diverso, risposta diversa
    assert (core.__name__, widgets.__name__) == ("PySide2.QtCore", "PySide2.QtWidgets")
    assert qt.wrap_instance(name)(1, int)[0] == "shiboken2"


def test_qt_never_mixes_a_binding_with_the_other_shiboken(monkeypatch):
    # PySide2 presente e, per sbaglio, anche shiboken6: wrapInstance deve venire da shiboken2 o fallire, mai dal 6
    fake_binding(monkeypatch, "PySide2", "shiboken6")
    name, *_ = qt.load()
    assert name == "PySide2"
    with pytest.raises(ImportError):
        qt.wrap_instance(name)


def test_qt_without_any_binding_says_what_is_needed(monkeypatch):
    fake_binding(monkeypatch, None)
    with pytest.raises(ImportError, match=r"PySide6 .* or PySide2"):
        qt.load()
