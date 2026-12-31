"""Un codice QR piccolo, senza dipendenze: quanto basta per portare il segreto della firma al telefono.

Solo cio' che serve: modo alfanumerico (0-9, A-Z, spazio e `$%*+-./:`), versioni 2 e 3, correzione M, un blocco
solo. Niente di cio' che un QR generico chiede (byte, kanji, versioni grandi, blocchi intrecciati).
Lo standard e' ISO/IEC 18004. La prova che il disegno e' giusto NON e' questo file: e' un lettore indipendente
che lo legge (`tests/test_qr.py`, OpenCV).

Il contenuto e' un segreto: chi chiama non lo scrive in un registro, e questo modulo non registra niente.
"""

from __future__ import annotations

from itertools import pairwise

ALPHANUMERIC = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"
PREFIX = "MGC3:"  # davanti ai 26 caratteri del segreto: l'app riconosce un QR di MagiCAM

# versione -> (codeword di dati, codeword di correzione, centro del riquadro di allineamento); livello M, 1 blocco
_VERSIONS = {2: (28, 16, 18), 3: (44, 26, 22)}

Matrix = list[list[bool]]


def _gf_mul(a: int, b: int) -> int:
    out = 0
    for i in range(7, -1, -1):
        out = (out << 1) ^ ((out >> 7) * 0x11D)
        out ^= ((b >> i) & 1) * a
    return out


def _rs_remainder(data: list[int], degree: int) -> list[int]:
    gen = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            gen[j] = _gf_mul(gen[j], root)
            if j + 1 < degree:
                gen[j] ^= gen[j + 1]
        root = _gf_mul(root, 2)
    rem = [0] * degree
    for byte in data:
        factor = byte ^ rem.pop(0)
        rem.append(0)
        for i in range(degree):
            rem[i] ^= _gf_mul(gen[i], factor)
    return rem


def _codewords(text: str, n_data: int) -> list[int]:
    bits: list[int] = []

    def put(value: int, length: int) -> None:
        bits.extend((value >> i) & 1 for i in range(length - 1, -1, -1))

    put(0b0010, 4)  # modo alfanumerico
    put(len(text), 9)  # conteggio su 9 bit per le versioni 1-9
    idx = [ALPHANUMERIC.index(ch) for ch in text]
    for i in range(0, len(idx) - 1, 2):
        put(idx[i] * 45 + idx[i + 1], 11)
    if len(idx) % 2:
        put(idx[-1], 6)
    if len(bits) > n_data * 8:
        raise ValueError("too long for this QR version")
    put(0, min(4, n_data * 8 - len(bits)))
    put(0, -len(bits) % 8)
    data = [int("".join(map(str, bits[i : i + 8])), 2) for i in range(0, len(bits), 8)]
    for pad in (0xEC, 0x11) * n_data:
        if len(data) >= n_data:
            break
        data.append(pad)
    return data


def _mask(pattern: int, x: int, y: int) -> bool:
    return (
        (x + y) % 2 == 0,
        y % 2 == 0,
        x % 3 == 0,
        (x + y) % 3 == 0,
        (x // 3 + y // 2) % 2 == 0,
        x * y % 2 + x * y % 3 == 0,
        (x * y % 2 + x * y % 3) % 2 == 0,
        ((x + y) % 2 + x * y % 3) % 2 == 0,
    )[pattern]


def _penalty(m: Matrix) -> int:
    """Le regole 1, 2 e 4 dello standard (file lunghe, quadrati 2x2, equilibrio). La 3 non c'e': la maschera
    scelta puo' non essere la migliore possibile, ma ogni maschera e' valida e sta scritta nel codice stesso."""
    size = len(m)
    score = 0
    for lines in (m, [list(col) for col in zip(*m, strict=True)]):
        for line in lines:
            run = 1
            for a, b in pairwise(line):
                run = run + 1 if a == b else 1
                score += 3 if run == 5 else (1 if run > 5 else 0)
    for y in range(size - 1):
        for x in range(size - 1):
            if m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]:
                score += 3
    dark = sum(map(sum, m))
    return score + 10 * (abs(dark * 20 - size * size * 10) // (size * size))


def _put_format(base: Matrix, func: Matrix, pattern: int) -> None:
    size = len(base)
    value = pattern  # livello M = 00, poi i 3 bit della maschera
    rem = value
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    fmt = ((value << 10) | rem) ^ 0x5412
    bit = [bool((fmt >> i) & 1) for i in range(15)]
    first = [(8, i) for i in range(6)] + [(8, 7), (8, 8), (7, 8)] + [(14 - i, 8) for i in range(9, 15)]
    second = [(size - 1 - i, 8) for i in range(8)] + [(8, size - 15 + i) for i in range(8, 15)]
    for where in (first, second):
        for (x, y), dark in zip(where, bit, strict=True):
            base[y][x], func[y][x] = dark, True
    base[size - 8][8], func[size - 8][8] = True, True  # il modulo sempre scuro


def _frame(version: int) -> tuple[Matrix, Matrix]:
    """I moduli fissi (mirini, sincronismo, allineamento, posto del formato) e la mappa di quali sono."""
    size = 17 + 4 * version
    align = _VERSIONS[version][2]
    base: Matrix = [[False] * size for _ in range(size)]
    func: Matrix = [[False] * size for _ in range(size)]

    def put(x: int, y: int, dark: bool) -> None:
        if 0 <= x < size and 0 <= y < size:
            base[y][x], func[y][x] = dark, True

    for i in range(size):  # le due righe di sincronismo
        put(6, i, i % 2 == 0)
        put(i, 6, i % 2 == 0)
    for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):  # i tre mirini, col loro bordo bianco
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                put(cx + dx, cy + dy, max(abs(dx), abs(dy)) not in (2, 4))
    for dy in range(-2, 3):  # il riquadro di allineamento
        for dx in range(-2, 3):
            put(align + dx, align + dy, max(abs(dx), abs(dy)) != 1)
    _put_format(base, func, 0)  # prenota il posto: i dati non ci passano
    return base, func


def data_order(version: int) -> list[tuple[int, int]]:
    """I moduli dei dati (x, y) nell'ordine in cui si riempiono: a coppie di colonne da destra, salendo e
    scendendo; la colonna 6 (sincronismo) si salta."""
    _base, func = _frame(version)
    size = len(func)
    order = []
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        for vert in range(size):
            for j in range(2):
                x = right - j
                y = size - 1 - vert if ((right + 1) & 2) == 0 else vert
                if not func[y][x]:
                    order.append((x, y))
        right -= 2
    return order


def encode(text: str) -> Matrix:
    """La matrice del QR, `True` = modulo scuro, senza il bordo bianco (chi disegna ne mette 4 moduli)."""
    if any(ch not in ALPHANUMERIC for ch in text):
        raise ValueError("only digits, capital letters and  $%*+-./: fit in this QR")
    for version in sorted(_VERSIONS):
        n_data, n_ec, _align = _VERSIONS[version]
        try:
            data = _codewords(text, n_data)
            break
        except ValueError:
            continue
    else:
        raise ValueError("too long for this QR")
    stream = data + _rs_remainder(data, n_ec)
    base, func = _frame(version)
    size = len(base)
    for i, (x, y) in enumerate(data_order(version)):
        if i < len(stream) * 8:  # i moduli che avanzano restano chiari
            base[y][x] = bool((stream[i >> 3] >> (7 - (i & 7))) & 1)
    best: Matrix | None = None
    best_score = 0
    for pattern in range(8):
        _put_format(base, func, pattern)
        m = [[base[y][x] ^ (not func[y][x] and _mask(pattern, x, y)) for x in range(size)] for y in range(size)]
        score = _penalty(m)
        if best is None or score < best_score:
            best, best_score = m, score
    assert best is not None
    return best


def secret_qr(secret_text: str) -> Matrix:
    """Il QR del segreto: `MGC3:` e i 26 caratteri, senza trattini."""
    return encode(PREFIX + secret_text.replace("-", "").upper())


def parse(text: str) -> str | None:
    """I 26 caratteri del segreto da cio' che un lettore ha letto, o None se non e' un QR di MagiCAM."""
    body = text.strip().upper()
    return body[len(PREFIX) :] if body.startswith(PREFIX) and len(body) == len(PREFIX) + 26 else None
