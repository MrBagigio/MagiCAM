"""Il QR del segreto, provato con un lettore che non e' nostro (OpenCV). Nella CI il lettore e' obbligatorio."""

import os
import random

import pytest

from magicam import qr, signing

try:
    import cv2
    import numpy as np
except ImportError:  # pragma: no cover
    if os.environ.get("MAGICAM_REQUIRE_QR") == "1":
        raise
    cv2 = None

needs_reader = pytest.mark.skipif(cv2 is None, reason="opencv not installed (the CI installs it)")
SECRET = bytes(range(16))


def picture(matrix, scale=8, border=4):
    size = len(matrix)
    img = np.full(((size + 2 * border) * scale,) * 2, 255, dtype=np.uint8)
    for y, row in enumerate(matrix):
        for x, dark in enumerate(row):
            if dark:
                img[
                    (y + border) * scale : (y + border + 1) * scale, (x + border) * scale : (x + border + 1) * scale
                ] = 0
    return img


def read(matrix, **kw) -> str:
    text, _points, _straight = cv2.QRCodeDetector().detectAndDecode(picture(matrix, **kw))
    return text


@needs_reader
def test_an_independent_reader_reads_the_secret_back():
    text = signing.secret_to_text(SECRET)
    got = read(qr.secret_qr(text))
    assert got == "MGC3:" + text.replace("-", "")
    assert signing.text_to_secret(qr.parse(got)) == SECRET


@needs_reader
def test_fifty_random_secrets_and_both_versions_are_read_back():
    rng = random.Random(1)
    for _ in range(50):
        secret = bytes(rng.randrange(256) for _ in range(16))
        got = read(qr.secret_qr(signing.secret_to_text(secret)), scale=rng.choice((4, 6, 9)))
        assert signing.text_to_secret(qr.parse(got)) == secret
    for n in (1, 2, 17, 38, 39, 61):  # 38 e' il massimo della versione 2, 61 della 3
        text = "".join(rng.choice(qr.ALPHANUMERIC) for _ in range(n)).strip() or "A"
        assert read(qr.encode(text)) == text, n
    assert len(qr.encode("A" * 38)) == 25 and len(qr.encode("A" * 39)) == 29


@needs_reader
def test_a_little_damage_is_corrected_and_a_lot_is_not_read_as_the_same():
    matrix = qr.secret_qr(signing.secret_to_text(SECRET))
    want = read(matrix)
    size = len(matrix)
    data_area = [(x, y) for y in range(9, size - 9) for x in range(9, size - 9)]
    rng = random.Random(2)
    few = [row[:] for row in matrix]
    for x, y in rng.sample(data_area, 3):  # 3 moduli: dentro la correzione M (8 codeword su 44)
        few[y][x] = not few[y][x]
    assert read(few) == want
    many = [row[:] for row in matrix]
    for x, y in data_area:  # tutta la zona dei dati rovesciata: ben oltre la correzione
        many[y][x] = not many[y][x]
    assert read(many) != want
    other = qr.secret_qr(signing.secret_to_text(bytes(range(1, 17))))
    assert read(other) != want  # e un altro segreto e' un altro disegno


def test_what_does_not_fit_is_refused_and_a_foreign_code_is_not_ours():
    with pytest.raises(ValueError):
        qr.encode("lowercase")
    with pytest.raises(ValueError):
        qr.encode("A" * 62)
    assert qr.parse("HTTPS://EXAMPLE.COM") is None and qr.parse("MGC3:TOOSHORT") is None
    assert qr.parse("mgc3:" + "a" * 26) == "A" * 26
    m = qr.secret_qr(signing.secret_to_text(SECRET))
    assert len(m) == 25 and all(len(row) == 25 for row in m)
    # i tre mirini e il modulo sempre scuro stanno dove lo standard li vuole
    assert m[0][:7] == [True] * 7 and m[3][3] and not m[1][1] and m[24][0] and m[0][24] and m[17][8]


# Le 8 scritture del formato per il livello M, dalla tabella dello standard (ISO/IEC 18004, allegato C).
FORMAT_M = {
    "101010000010010", "101000100100101", "101111001111100", "101101101001011",
    "100010111111001", "100000011001110", "100111110010111", "100101010100000",
}  # fmt: skip


def test_the_format_bits_are_one_of_the_eight_of_the_standard_in_both_copies():
    seen = set()
    for n in range(40):
        m = qr.secret_qr(signing.secret_to_text(bytes((n * 7 + i) % 256 for i in range(16))))
        size = len(m)
        first = [(8, i) for i in range(6)] + [(8, 7), (8, 8), (7, 8)] + [(14 - i, 8) for i in range(9, 15)]
        second = [(size - 1 - i, 8) for i in range(8)] + [(8, size - 15 + i) for i in range(8, 15)]
        words = ["".join("1" if m[y][x] else "0" for x, y in reversed(where)) for where in (first, second)]
        assert words[0] == words[1] and words[0] in FORMAT_M, words
        seen.add(words[0])
    assert len(seen) >= 2  # la maschera si sceglie davvero: non e' sempre la stessa


@needs_reader
def test_the_code_as_drawn_has_the_whole_correction_left():
    """Un errore di disegno che il lettore corregge da solo si mangia il margine senza che nessuno lo veda.
    Qui si rovescia un modulo in 8 codeword diversi (tutto cio' che il livello M della versione 2 corregge, 8 su
    44): se il disegno avesse gia' un codeword sbagliato, non si leggerebbe piu'."""
    matrix = qr.secret_qr(signing.secret_to_text(SECRET))
    want = "MGC3:" + signing.secret_to_text(SECRET).replace("-", "")
    order = qr.data_order(2)
    assert len(order) == 44 * 8 + 7 and len(set(order)) == len(order)  # 44 codeword e 7 moduli che avanzano
    for first in (0, 9, 18, 27, 36):
        hurt = [row[:] for row in matrix]
        for k in range(first, first + 8):
            x, y = order[k * 8 + 3]
            hurt[y][x] = not hurt[y][x]
        assert read(hurt) == want, first
    nine = [row[:] for row in matrix]
    for k in range(9):  # contrasto: 9 codeword non si correggono
        x, y = order[k * 8 + 3]
        nine[y][x] = not nine[y][x]
    assert read(nine) != want
