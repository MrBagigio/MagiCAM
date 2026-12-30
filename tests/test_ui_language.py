"""Niente italiano nei testi che l'utente legge: pannello, messaggi d'errore e log del pacchetto, app iOS.

Si leggono i sorgenti (stringhe Python senza i docstring, stringhe Swift senza i commenti) e si cercano parole
italiane che in inglese non esistono. Il contrasto: lo stesso cercatore, sui testi del v2 (copiati qui sotto),
deve trovarle. Commenti e docstring restano in italiano: non sono interfaccia.
NON e' una prova che l'inglese sia buono o completo: prova che le parole italiane note non ci sono piu'.
"""

import ast
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]

ITALIAN = frozenset(
    """
    abbinate altezza ancora annuncio aperto assente assenti attesa attesi avvia avviato blocca calibra calibrata
    calibrazione campi campione campioni chiavi codice collegamento collegato comando connessione crescente cuocio
    disponibili errore ferma fermo fermato filtro finto formati fotogramma fotogrammi gia guarda inviate inviati
    ascolto latenza limitato media memoria movimento nessun nessuna nome normale nullo nuova nuovo pacchetti persi
    perse persa pilotato porta premi pronto quaternione registrati registrazione registro rete ricentra ricevute
    ricevuti richiesto rifiutate rifiutato rilascia riordinate ripresa ripreso risposta salvata sbagliato scala
    scena servono spediti stima telefono tremolio trovati trovato unita usa vuoto
    """.split()  # noqa: SIM905 - un elenco di parole si legge meglio cosi
)
# parole italiane che sono anche inglesi o nomi di cose: restano fuori dall'elenco apposta
assert not ITALIAN & {"camera", "take", "freeze", "tracking", "stop", "rec", "host", "bonjour", "dolly", "non", "per"}

WORD = re.compile(r"[A-Za-zÀ-ÿ]+")


def italian_words(text: str) -> set[str]:
    return {w.lower() for w in WORD.findall(text)} & ITALIAN


def python_ui_strings(path: Path) -> list[str]:
    """Le stringhe di un file Python, senza docstring (che sono documentazione, in italiano)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                docstrings.add(id(body[0].value))
    return [
        n.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings
    ]


def swift_ui_strings(source: str) -> list[str]:
    """Le stringhe fra virgolette di un sorgente Swift, tolti i commenti `//` (anche in coda a una riga)."""
    out: list[str] = []
    for line in source.splitlines():
        code = re.sub(r'("(?:[^"\\]|\\.)*")|//.*$', lambda m: m.group(1) or "", line)
        out += re.findall(r'"((?:[^"\\]|\\.)*)"', code)
    return out


PYTHON_FILES = [*sorted((REPO / "magicam").rglob("*.py")), REPO / "install_magicam.py"]
SWIFT_FILES = [
    *sorted((REPO / "ios" / "MagiCAM").glob("*.swift")),
    *sorted((REPO / "ios" / "Packages" / "MagiCAMCore" / "Sources").rglob("*.swift")),
]


@pytest.mark.parametrize("path", PYTHON_FILES, ids=lambda p: p.relative_to(REPO).as_posix())
def test_python_user_facing_strings_have_no_italian(path):
    found = {w: s for s in python_ui_strings(path) for w in italian_words(s)}
    assert not found, found


@pytest.mark.parametrize("path", SWIFT_FILES, ids=lambda p: p.relative_to(REPO).as_posix())
def test_swift_user_facing_strings_have_no_italian(path):
    found = {w: s for s in swift_ui_strings(path.read_text(encoding="utf-8")) for w in italian_words(s)}
    assert not found, found


def test_ios_permission_texts_have_no_italian():
    lines = [ln for ln in (REPO / "ios" / "project.yml").read_text(encoding="utf-8").splitlines() if "Usage" in ln]
    assert len(lines) == 2  # fotocamera e rete locale: se spariscono, questo test non guarderebbe niente
    assert not italian_words(" ".join(lines))


def test_the_scan_is_looking_at_something():
    # un cercatore che non trova file o stringhe sarebbe sempre verde
    assert len(PYTHON_FILES) >= 12 and len(SWIFT_FILES) >= 8
    assert len(python_ui_strings(REPO / "magicam" / "ui" / "text.py")) > 60
    content = (REPO / "ios" / "MagiCAM" / "ContentView.swift").read_text(encoding="utf-8")
    assert len(swift_ui_strings(content)) > 30


# --- contrasto: i testi del v2 (commit 9364089), su cui il cercatore DEVE scattare ---------------------------------

V2_PYTHON = '''
"""Pannello: questo docstring in italiano con telefono e collegamento NON deve contare."""
start = QPushButton("Avvia")
pill = f"collegato · premi Calibra · {rate:.0f} Hz"
raise RuntimeError(f"camera '{cam}' non esiste: take salvata senza chiavi")
'''

V2_SWIFT = """
// commento in italiano: telefono, collegamento, rete (non deve contare)
Button(manager.isRunning ? "Ferma" : "Avvia") {  // Avvia in un commento di coda
return LiveStatus(level: .bad, title: "MAYA NON RISPONDE", detail: "nessuna risposta da 3 s")
let url = "http://example.com/path"
"""


def test_contrast_the_scan_fires_on_the_v2_python_texts_and_skips_docstrings(tmp_path):
    f = tmp_path / "v2.py"
    f.write_text(V2_PYTHON, encoding="utf-8")
    found = {w for s in python_ui_strings(f) for w in italian_words(s)}
    assert {"avvia", "collegato", "premi", "calibra", "salvata", "chiavi"} <= found
    assert "telefono" not in found and "collegamento" not in found  # stavano solo nel docstring


def test_contrast_the_scan_fires_on_the_v2_swift_texts_and_skips_comments():
    strings = swift_ui_strings(V2_SWIFT)
    assert "http://example.com/path" in strings  # `//` dentro una stringa non e' un commento
    found = {w for s in strings for w in italian_words(s)}
    assert {"ferma", "avvia", "nessuna", "risposta"} <= found
    assert "telefono" not in found and "rete" not in found  # stavano solo nel commento
