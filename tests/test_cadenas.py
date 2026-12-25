"""Le cadenas des sauvegardes qui quittent le serveur (relais/cadenas.py) : le format « age », vérifié face à un fichier et à une clé
faits par le programme officiel."""

import base64
import hashlib
import io
import os
import zipfile

import pytest

from foulee.relais import cadenas

# Fabriqués par age 1.2.1 (age-keygen, puis age -r) : une clé jetable, qui n'a jamais servi qu'à ce test
KEY = "AGE-SECRET-" "KEY-12GXJTCC5PKP42MV7QPYLXZNTTTP6DG3YNHFD29TV0ZKN7Y0KK0CQ2QYPGD"
LOCK = "age1md6r23euq8y0ft5z49pcynslhwscx3l8nhy9uwezzpyq8vfr8v6qavxa7m"
OFFICIAL = base64.b64decode(
    "YWdlLWVuY3J5cHRpb24ub3JnL3YxCi0+IFgyNTUxOSB1YUpDaG9tNDBWRWNtQlkwV1RFaC9sK2pzQmJGdHp3VG9HUUFJYjczR0hJCkJrT0gyVX"
    "ZnQ1ZwcDVZbk94T2JJWmNybDBOb2RkclVGV3doTnRnYmgxd3MKLS0tIHNIa1cydUZFaXIyL0NkdVBzMVZIV3JlaGJnaUJHWjFVcGVuTkVWMXpm"
    "d0kK4uGdk8AhtV6cO4jEvyDyN3FusLpDAeIRXDiIvokhjijaBXSvblDMNNaJP5AfUjp0BRtc+pUezpGNNRD4H0O62mnjOTgU8b+zZcZ17/VwqE"
    "r/OqT1W9JzRha9+Y+6A+g/OKy4b9u3AJQ=")
CHUNK = 64 * 1024


def shut(data: bytes, pieces: int = 7001) -> bytes:
    out = io.BytesIO()
    with cadenas.Fermer(out, LOCK) as lock:
        for start in range(0, len(data), pieces):
            lock.write(data[start:start + pieces])
    return out.getvalue()


def opened(blob: bytes, key: str = KEY) -> bytes:
    return b"".join(cadenas.ouvrir(io.BytesIO(blob), key))


def test_the_official_program_and_foulee_understand_each_other():
    assert cadenas.publique(KEY) == LOCK                                     # comme « age-keygen -y »
    assert opened(OFFICIAL).decode() == "Ceci est une sauvegarde de Foulée, fermée par le programme « age ».\n"


@pytest.mark.parametrize("size", [0, 1, CHUNK - 1, CHUNK, CHUNK + 1, 3 * CHUNK, 3 * CHUNK + 12345])
def test_what_is_shut_opens_again(size):
    data = os.urandom(size)
    blob = shut(data)
    assert opened(blob) == data
    # le même contenu ne donne jamais deux fois le même fichier, et sa taille se connaît d'avance
    assert blob != shut(data) and len(blob) == cadenas.taille(size)


def test_the_lock_says_what_it_wrote():
    out = io.BytesIO()
    with cadenas.Fermer(out, LOCK) as lock:
        lock.write(b"x" * 100_000)
    assert lock.size == len(out.getvalue()) and lock.md5 == hashlib.md5(out.getvalue()).hexdigest()  # noqa: S324 (celui que Google renvoie)


def test_a_zip_is_written_straight_through_the_lock():
    out = io.BytesIO()
    with cadenas.Fermer(out, LOCK) as lock, zipfile.ZipFile(lock, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("relais/essai.txt", "bonjour " * 50_000)
    with zipfile.ZipFile(io.BytesIO(opened(out.getvalue()))) as archive:
        assert archive.read("relais/essai.txt").decode() == "bonjour " * 50_000 and archive.testzip() is None


def test_another_key_or_a_damaged_file_is_refused():
    data = os.urandom(CHUNK * 2 + 10)
    blob = shut(data)
    other = cadenas.secrete(os.urandom(32))
    with pytest.raises(cadenas.MauvaiseCle):
        opened(blob, other)
    for damaged in (blob[:-1], blob[:cadenas.taille(CHUNK)], blob[:300] + bytes([blob[300] ^ 1]) + blob[301:], blob + b"x"):
        with pytest.raises(cadenas.CadenasError):
            opened(damaged)
    # l'en-tête aussi est scellé
    with pytest.raises(cadenas.CadenasError):
        opened(blob.replace(b"\n--- ", b"\n-> autre\nAAAA\n--- ", 1))
    for nothing in (b"", b"PK\x03\x04", b"age-encryption.org/v1\n"):
        with pytest.raises(cadenas.CadenasError):
            opened(nothing)


@pytest.mark.parametrize("typed", ["", "bonjour", KEY[:-1], KEY[:-1] + ("A" if KEY[-1] != "A" else "C"), LOCK, KEY[:20] + "b" + KEY[21:]])
def test_a_mistyped_key_is_told_apart(typed):
    with pytest.raises(cadenas.CadenasError, match="clé"):
        cadenas.publique(typed)


def test_a_key_copied_with_its_surroundings_is_accepted():
    assert cadenas.publique(f"  {KEY}\n") == LOCK and cadenas.publique(KEY.lower()) == LOCK
    # le fichier « clé de secours » entier, ou celui d'age-keygen
    assert cadenas.publique(f"# created: 2026-12-25\n# public key: {LOCK}\n{KEY}\n") == LOCK


def test_the_public_half_is_checked():
    assert cadenas.verrou(f" {LOCK} ") == LOCK
    for wrong in ("", "age1", LOCK[:-1], LOCK[:-1] + "q", KEY, "age1pq" + LOCK[4:]):
        with pytest.raises(cadenas.CadenasError):
            cadenas.verrou(wrong)
