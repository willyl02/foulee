"""Le cadenas des sauvegardes qui quittent le serveur (sur le Google Drive de l'administrateur, relais/drive.py).

Deux moitiés de clé : celle qui ferme (« age1… ») est sur le serveur ; celle qui ouvre (« AGE-SECRET-KEY-1… ») naît dans le navigateur
de l'administrateur, qui la garde. Le serveur ne la voit que le jour d'une restauration : qui le vole, ou vole le Drive, ne lit
aucune ancienne sauvegarde.

Le format est « age » (age-encryption.org/v1, https://c2sp.org/age), pas un format à nous : sans Foulée, le programme du même nom
ouvre aussi ces fichiers (« age -d -i ma-cle.txt sauvegarde.zip.age »). Une clé tirée au hasard pour chaque fichier, enveloppée par
X25519 ; puis des morceaux de 64 Ko (ChaCha20-Poly1305), numérotés et le dernier marqué : un fichier coupé ou retouché se voit.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import os
import re
from collections.abc import Iterator
from typing import BinaryIO

VERSION = b"age-encryption.org/v1"
CHUNK, TAG = 64 * 1024, 16
PUBLIC, SECRET = "age", "age-secret-key-"
ALPHABET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"


class CadenasError(Exception):
    """Une clé mal tapée, un fichier abîmé : expliqué en français."""


class MauvaiseCle(CadenasError):
    def __init__(self) -> None:
        super().__init__("Cette clé n'ouvre pas cette sauvegarde : elle a été fermée pour une autre.")


# ------------------------------------------------------------------ l'écriture des clés (Bech32, BIP 173)
def _checksum(values: list[int]) -> int:
    total = 1
    for value in values:
        top = total >> 25
        total = (total & 0x1FFFFFF) << 5 ^ value
        for bit, factor in enumerate((0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)):
            total ^= factor if top >> bit & 1 else 0
    return total


def _prefix(name: str) -> list[int]:
    return [ord(c) >> 5 for c in name] + [0] + [ord(c) & 31 for c in name]


def _regroup(data, size: int, into: int, pad: bool) -> list[int] | None:
    held, bits, out = 0, 0, []
    for value in data:
        held, bits = held << size | value, bits + size
        while bits >= into:
            bits -= into
            out.append(held >> bits & (1 << into) - 1)
        held &= (1 << bits) - 1
    if pad:
        return [*out, held << into - bits] if bits else out
    return None if bits >= size or held else out


def _write(name: str, raw: bytes) -> str:
    words = _regroup(raw, 8, 5, True)
    total = _checksum([*_prefix(name), *words, *[0] * 6]) ^ 1
    return f"{name}1{''.join(ALPHABET[w] for w in [*words, *(total >> 5 * (5 - i) & 31 for i in range(6))])}"


def _read(name: str, text: str) -> bytes | None:
    if text not in (text.lower(), text.upper()):            # l'un ou l'autre, jamais mêlés
        return None
    text = text.lower()
    if not text.startswith(f"{name}1") or any(c not in ALPHABET for c in text[len(name) + 1:]):
        return None
    words = [ALPHABET.index(c) for c in text[len(name) + 1:]]
    if len(words) < 6 or _checksum([*_prefix(name), *words]) != 1:
        return None
    raw = _regroup(words[:-6], 5, 8, False)
    return bytes(raw) if raw is not None and len(raw) == 32 else None


def secrete(raw: bytes) -> str:
    """Les 32 octets de la clé qui ouvre, tels qu'on les garde (« AGE-SECRET-KEY-1… »)."""
    return _write(SECRET, raw).upper()


def _identity(typed: str) -> bytes:
    """La clé telle que l'administrateur la redonne : seule, ou au milieu du fichier où il l'a rangée."""
    found = re.search(r"age-secret-key-1[0-9a-z]+", typed or "", re.I)
    raw = _read(SECRET, found[0]) if found else None
    if raw is None:
        raise CadenasError("Ce n'est pas ta clé de secours, ou il en manque un bout : elle commence par AGE-SECRET-KEY-1, et se copie en entier.")
    return raw


def publique(typed: str) -> str:
    """La moitié qui ferme, retrouvée depuis celle qui ouvre."""
    return _write(PUBLIC, _point(_private(_identity(typed))))


def verrou(text: str) -> str:
    """La moitié qui ferme, vérifiée : une lettre perdue, et plus personne n'ouvrirait les sauvegardes."""
    text = (text or "").strip()
    if _read(PUBLIC, text) is None:
        raise CadenasError("Ce n'est pas une moitié de clé qui ferme (age1…).")
    return text


# ------------------------------------------------------------------ les pièces du format
def _private(raw: bytes):
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

    return X25519PrivateKey.from_private_bytes(raw)


def _point(private) -> bytes:
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    return private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def _derive(secret: bytes, salt: bytes, info: bytes) -> bytes:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    return HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=info).derive(secret)


def _box(key: bytes):
    from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305

    return ChaCha20Poly1305(key)


def _shared(private, theirs: bytes) -> bytes:
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey

    return private.exchange(X25519PublicKey.from_public_bytes(theirs))      # refuse de lui-même un résultat nul


def _wrapping(shared: bytes, share: bytes, recipient: bytes) -> bytes:
    return _derive(shared, share + recipient, VERSION + b"/X25519")


def _seal(file_key: bytes, header: bytes) -> bytes:
    return hmac.new(_derive(file_key, b"", b"header"), header, hashlib.sha256).digest()


def _b64(raw: bytes) -> bytes:
    return base64.b64encode(raw).rstrip(b"=")


def _unb64(text: bytes) -> bytes:
    raw = base64.b64decode(text + b"=" * (-len(text) % 4), validate=True)
    if _b64(raw) != text:                                   # une seule écriture possible, comme l'exige le format
        raise ValueError("base64")
    return raw


def _count(number: int, last: bool) -> bytes:
    return number.to_bytes(11, "big") + (b"\x01" if last else b"\x00")


HEADER = len(VERSION) + 1 + len(b"-> X25519 \n") + 43 + 43 + 1 + len(b"--- \n") + 43


def taille(size: int) -> int:
    """La taille du fichier fermé, pour ``size`` octets."""
    return HEADER + 16 + size + TAG * max(1, -(-size // CHUNK))


# ------------------------------------------------------------------ fermer
class Fermer(io.RawIOBase):
    """Un fichier où l'on écrit en clair, et dont il ne sort que du chiffré : rien de lisible ne passe par le disque."""

    def __init__(self, target: BinaryIO, recipient: str) -> None:
        self._target, self._held, self._number = target, bytearray(), 0
        self._md5, self.size = hashlib.md5(usedforsecurity=False), 0         # celui que Google calcule de son côté
        theirs, file_key, private = _read(PUBLIC, verrou(recipient)), os.urandom(16), _private(os.urandom(32))
        share = _point(private)
        wrapped = _box(_wrapping(_shared(private, theirs), share, theirs)).encrypt(bytes(12), file_key, None)
        header = b"\n".join((VERSION, b"-> X25519 " + _b64(share), _b64(wrapped), b"---"))
        nonce = os.urandom(16)
        self._send(header + b" " + _b64(_seal(file_key, header)) + b"\n" + nonce)
        self._cipher = _box(_derive(file_key, nonce, b"payload"))

    @property
    def md5(self) -> str:
        return self._md5.hexdigest()

    def _send(self, data: bytes) -> None:
        self._target.write(data)
        self._md5.update(data)
        self.size += len(data)

    def _shut(self, data: bytes, last: bool) -> None:
        self._send(self._cipher.encrypt(_count(self._number, last), data, None))
        self._number += 1

    def writable(self) -> bool:
        return True

    def write(self, data) -> int:
        self._held += data
        while len(self._held) > CHUNK:                      # le dernier morceau attend : lui seul est marqué
            self._shut(bytes(self._held[:CHUNK]), False)
            del self._held[:CHUNK]
        return len(data)

    def close(self) -> None:
        if not self.closed:
            self._shut(bytes(self._held), True)
        super().close()

    def __exit__(self, kind, *rest) -> None:
        if kind is not None:                                # une erreur en route : pas de marque de fin, le fichier reste refusé
            super().close()
        else:
            self.close()


# ------------------------------------------------------------------ ouvrir
def _lines(source: BinaryIO) -> Iterator[bytes]:
    for _ in range(200):                                    # l'en-tête d'un vrai fichier en a quatre
        line = source.readline(4096)
        if not line.endswith(b"\n"):
            break
        yield line[:-1]
    raise CadenasError("Ce n'est pas une sauvegarde fermée par Foulée (un fichier .age), ou elle est abîmée.")


def _file_key(source: BinaryIO, identity: bytes) -> bytes:
    """Lit l'en-tête : la clé de ce fichier, si ``identity`` est la bonne."""
    private = _private(identity)
    mine, lines, header, found = _point(private), _lines(source), [], None
    if next(lines) != VERSION:
        raise CadenasError("Ce n'est pas une sauvegarde fermée par Foulée (un fichier .age).")
    header.append(VERSION)
    line = next(lines)
    while line.startswith(b"-> "):
        words, body = line[3:].split(b" "), b""
        header.append(line)
        while True:                                         # le corps s'arrête à sa première ligne courte
            line = next(lines)
            header.append(line)
            body += line
            if len(line) < 64:
                break
        if words[0] == b"X25519" and len(words) == 2 and found is None:
            found = _unwrap(private, mine, words[1], body)
        line = next(lines)
    try:
        mark, sealed = line.split(b" ")
        seal = _unb64(sealed)
    except ValueError:
        mark, seal = b"", b""
    if mark != b"---":
        raise CadenasError("Cette sauvegarde est abîmée : son en-tête ne se lit pas.")
    if found is None:
        raise MauvaiseCle()
    if not hmac.compare_digest(_seal(found, b"\n".join([*header, b"---"])), seal):
        raise CadenasError("Cette sauvegarde est abîmée : son en-tête a changé.")
    return found


def _unwrap(private, mine: bytes, share_text: bytes, body: bytes) -> bytes | None:
    from cryptography.exceptions import InvalidTag

    try:
        share, wrapped = _unb64(share_text), _unb64(body)
        if len(share) != 32 or len(wrapped) != 32:
            raise ValueError("taille")
        return _box(_wrapping(_shared(private, share), share, mine)).decrypt(bytes(12), wrapped, None)
    except InvalidTag:
        return None                                         # fermé pour une autre clé
    except ValueError:
        raise CadenasError("Cette sauvegarde est abîmée : son en-tête ne se lit pas.") from None


def ouvrir(source: BinaryIO, typed: str) -> Iterator[bytes]:
    """Le contenu, morceau par morceau. Une erreur en route (fichier coupé, retouché) : ce qui est déjà sorti ne vaut rien."""
    from cryptography.exceptions import InvalidTag

    file_key = _file_key(source, _identity(typed))
    nonce = _exactly(source, 16)
    if len(nonce) != 16:
        raise CadenasError("Cette sauvegarde est abîmée : il en manque la fin.")
    cipher = _box(_derive(file_key, nonce, b"payload"))
    piece, number = _exactly(source, CHUNK + TAG), 0
    while True:
        following = _exactly(source, CHUNK + TAG) if len(piece) == CHUNK + TAG else b""
        try:
            data = cipher.decrypt(_count(number, not following), piece, None)
        except (InvalidTag, ValueError):
            raise CadenasError("Cette sauvegarde est abîmée : il en manque un bout, ou elle a changé.") from None
        if not data and number:
            raise CadenasError("Cette sauvegarde est abîmée : elle finit mal.")
        yield data
        if not following:
            return
        piece, number = following, number + 1


def _exactly(source: BinaryIO, size: int) -> bytes:
    """``size`` octets, sauf à la fin : une lecture peut en rendre moins sans que ce soit la fin."""
    out = bytearray()
    while len(out) < size and (piece := source.read(size - len(out))):
        out += piece
    return bytes(out)
