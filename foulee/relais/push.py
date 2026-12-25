"""« M'avertir sur ce téléphone » : les notifications du navigateur (Web Push), sans autre appli que Foulée.

Le navigateur d'un membre donne une adresse chez celui qui le fait (Google, Apple, Mozilla, Microsoft) et deux clés. Foulée dépose à
cette adresse un message chiffré pour ce navigateur seul (RFC 8291) : le service qui le porte ne peut pas le lire. Une
signature (VAPID, RFC 8292) prouve qu'il vient de Foulée ; sa clé est avec les autres secrets du relais, tirée au premier besoin.

L'abonnement suit la session du navigateur : se déconnecter, changer de mot de passe ou fermer son compte rend l'appareil
muet. Le téléphone le perd parfois de lui-même (un iPhone surtout) : Foulée se réabonne en s'ouvrant (static/js/avertir.js).

Les heures calmes : ce service-là ne sait pas attendre, contrairement à ntfy. Foulée garde la notification jusqu'à leur fin
(push_attente), et au matin une séance modifiée trois fois, ou une conversation, ne sonne qu'une fois.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import os
import sqlite3
import struct
import time
from datetime import datetime
from typing import Any, Callable
from urllib.parse import urlsplit

import requests

from .. import reseau, vault
from . import store

log = logging.getLogger("foulee.relais")

KEY = "relais-push-cle"
MAGIC = 8030                    # un navigateur récent (iOS 18.4) montre alors le message lui-même, sans réveiller Foulée
TTL = 3 * 86400                 # un téléphone éteint le reçoit en se rallumant, trois jours au plus
MAX_DEVICES = 10
MAX_BODY = 600                  # la place est comptée : 4 Ko, chiffrement compris
TIMEOUT = 10
SIGNED_FOR, SIGN_AGAIN = 12 * 3600, 6 * 3600     # Apple refuse plus d'un jour, et plus d'une nouvelle signature par heure
_SIGNED: dict[tuple[str, str], tuple[float, str]] = {}


def _transport(url: str, headers: dict, body: bytes) -> tuple[int, str]:
    reseau.check(url)           # l'adresse vient d'un navigateur : jamais un service interne du serveur
    response = requests.post(url, data=body, headers=headers, timeout=TIMEOUT, allow_redirects=False)
    return response.status_code, response.text[:300]


TRANSPORT: Callable[[str, dict, bytes], tuple[int, str]] = _transport  # remplacé par les tests


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _unb64(text: Any) -> bytes:
    text = str(text or "").strip().rstrip("=")
    return base64.b64decode(text.replace("-", "+").replace("_", "/") + "=" * (-len(text) % 4), validate=True)


# ------------------------------------------------------------------ la clé de Foulée
def _private_key():
    from cryptography.hazmat.primitives.asymmetric import ec

    saved = vault.get_secret(KEY)
    if not saved:
        number = ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value
        saved = _b64(number.to_bytes(32, "big"))
        vault.set_secret(KEY, saved)
    return ec.derive_private_key(int.from_bytes(_unb64(saved), "big"), ec.SECP256R1())


def _point(private) -> bytes:
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    return private.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def public_key() -> str:
    """Ce que le navigateur retient en s'abonnant : il n'acceptera que les messages signés par la clé qui va avec."""
    return _b64(_point(_private_key()))


def _contact() -> str:
    from .. import retours
    from . import hotes

    domain = hotes.domain()
    return f"https://{domain}" if domain else f"mailto:{retours.CONTACT_EMAIL.strip()}"


def authorization(endpoint: str) -> str:
    """L'en-tête qui signe un envoi vers ce service."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

    parts = urlsplit(endpoint)
    audience, private = f"{parts.scheme}://{parts.netloc}", _private_key()
    public = _b64(_point(private))
    made, value = _SIGNED.get((audience, public), (0.0, ""))
    if value and time.time() - made < SIGN_AGAIN:
        return value
    head = _b64(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    claims = _b64(json.dumps({"aud": audience, "exp": int(time.time()) + SIGNED_FOR, "sub": _contact()}, separators=(",", ":")).encode())
    r, s = decode_dss_signature(private.sign(f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256())))
    value = f"vapid t={head}.{claims}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={public}"
    _SIGNED[(audience, public)] = (time.time(), value)
    return value


# ------------------------------------------------------------------ le chiffrement
def seal(text: bytes, p256dh: str, auth: str, *, private=None, salt: bytes | None = None) -> bytes:
    """Le message, lisible par ce navigateur seul (RFC 8291 et 8188, « aes128gcm »). ``private`` et ``salt`` : pour vérifier
    l'exemple de la norme ; sinon tirés au hasard à chaque envoi."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    def derive(salted: bytes, secret: bytes, info: bytes, length: int) -> bytes:
        return HKDF(algorithm=hashes.SHA256(), length=length, salt=salted, info=info).derive(secret)

    theirs, secret = _unb64(p256dh), _unb64(auth)
    private = private or ec.generate_private_key(ec.SECP256R1())
    salt = salt or os.urandom(16)
    mine = _point(private)
    shared = private.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs))
    key = derive(secret, shared, b"WebPush: info\x00" + theirs + mine, 32)
    sealed = AESGCM(derive(salt, key, b"Content-Encoding: aes128gcm\x00", 16)).encrypt(
        derive(salt, key, b"Content-Encoding: nonce\x00", 12), text + b"\x02", None)
    return salt + struct.pack("!IB", 4096, len(mine)) + mine + sealed


# ------------------------------------------------------------------ les appareils
def subscribe(conn: sqlite3.Connection, account_id: int, session: str, payload: Any, *, name: str, site: str) -> None:
    """Garde l'abonnement que ce navigateur vient de donner (ou le redit : il est relu à chaque ouverture de Foulée)."""
    from cryptography.hazmat.primitives.asymmetric import ec

    payload = payload if isinstance(payload, dict) else {}
    keys = payload.get("keys") if isinstance(payload.get("keys"), dict) else {}
    endpoint = str(payload.get("endpoint") or "")
    try:
        parts = urlsplit(endpoint)
        if parts.scheme != "https" or not parts.hostname or len(endpoint) > 1000:
            raise ValueError("adresse")
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), _unb64(keys.get("p256dh")))
        if len(_unb64(keys.get("auth"))) != 16:
            raise ValueError("secret")
        reseau.check(endpoint)
    except (ValueError, binascii.Error):         # une adresse interne aussi (reseau.InternalAddress)
        raise store.RelayError("Ce navigateur n'a pas donné d'abonnement utilisable : recharge la page, puis réessaie.") from None
    stamp = store.now()
    conn.execute("""INSERT INTO push_abonnements(compte_id, session, adresse, cle, secret, appareil, site, cree_le, vu_le)
                    VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(compte_id, adresse) DO UPDATE SET session = excluded.session, cle = excluded.cle,
                    secret = excluded.secret, appareil = excluded.appareil, site = excluded.site, vu_le = excluded.vu_le""",
                 (account_id, session, endpoint, keys["p256dh"], keys["auth"], name[:80], site, stamp, stamp))
    # une seule adresse par navigateur (celle d'avant ne sonne plus), et dix appareils au plus : le plus ancien laisse sa place
    conn.execute("DELETE FROM push_abonnements WHERE compte_id = ? AND session = ? AND adresse != ?", (account_id, session, endpoint))
    conn.execute("DELETE FROM push_abonnements WHERE compte_id = ? AND id NOT IN (SELECT id FROM push_abonnements WHERE compte_id = ? "
                 "ORDER BY vu_le DESC, id DESC LIMIT ?)", (account_id, account_id, MAX_DEVICES))


def devices(conn: sqlite3.Connection, account_id: int, session: str | None = None) -> list[sqlite3.Row]:
    """Les appareils avertis de ce compte ; ``session`` : celui-là seulement."""
    return conn.execute("SELECT * FROM push_abonnements WHERE compte_id = ?" + (" AND session = ?" if session else "") + " ORDER BY id",
                        (account_id, session) if session else (account_id,)).fetchall()


def forget(conn: sqlite3.Connection, account_id: int, *, session: str | None = None, device: int | None = None) -> int | None:
    """Cet appareil n'est plus averti pour ce compte. Renvoie combien d'autres comptes s'en servent encore (un parent et son
    enfant sur le même téléphone) ; None : cet appareil n'est pas à lui."""
    row = conn.execute("SELECT * FROM push_abonnements WHERE compte_id = ? AND " + ("session = ?" if session else "id = ?"),
                       (account_id, session or device)).fetchone()
    if row is None:
        return None
    conn.execute("DELETE FROM push_abonnements WHERE id = ?", (row["id"],))
    return conn.execute("SELECT COUNT(*) FROM push_abonnements WHERE adresse = ?", (row["adresse"],)).fetchone()[0]


# ------------------------------------------------------------------ envoyer
def _packet(device: sqlite3.Row | dict, content: dict) -> bytes:
    link = content.get("lien") or "#/"
    body = content["texte"]
    said = {"title": content["titre"][:200], "body": body if len(body) <= MAX_BODY else body[:MAX_BODY - 1] + "…", "lang": "fr",
            "navigate": device["site"] + (link if link.startswith("/") else f"/{link}")}
    if content.get("etiquette"):
        said["tag"] = content["etiquette"]
    return json.dumps({"web_push": MAGIC, "notification": said}, ensure_ascii=False).encode()


def deliver(account_id: int, event: str, device: dict, content: dict) -> None:
    """Un envoi vers un appareil, noté au journal des notifications."""
    from . import notifs

    endpoint = device["adresse"]
    host = urlsplit(endpoint).hostname
    try:
        body = seal(_packet(device, content), device["cle"], device["secret"])
        status, _ = TRANSPORT(endpoint, {"Authorization": authorization(endpoint), "Content-Encoding": "aes128gcm",
                                         "Content-Type": "application/octet-stream", "TTL": str(TTL), "Urgency": "high"}, body)
    except (requests.RequestException, reseau.InternalAddress) as exc:
        log.warning("Notification impossible (%s, %s) : %s", event, host, type(exc).__name__)
        notifs._log(account_id, "push", event, "echec", "Le service de notifications du téléphone est injoignable.")
        return
    if status in (404, 410):           # Foulée retiré du téléphone, autorisation reprise, ou abonnement perdu
        with store.session() as conn:
            conn.execute("DELETE FROM push_abonnements WHERE id = ?", (device["id"],))
        notifs._log(account_id, "push", event, "echec", f"{device['appareil']} n'est plus abonné : rouvre Foulée dessus, il se réabonne.")
    elif status >= 300:
        log.warning("Notification refusée (%s, HTTP %s)", host, status)
        notifs._log(account_id, "push", event, "echec", f"Le service de notifications a répondu HTTP {status}.")
    else:
        notifs._log(account_id, "push", event, "ok")


def send(conn: sqlite3.Connection, account_id: int, event: str, content: dict, *, group: str | None = None,
         later: datetime | None = None, session: str | None = None) -> int:
    """Vers tous les appareils du compte (``session`` : un seul, pour l'essai), ou à la fin des heures calmes (``later``) ; renvoie le
    nombre d'envois. ``group`` : la séance ou la conversation, pour ne sonner qu'une fois au matin."""
    from . import notifs

    targets = [dict(row) for row in devices(conn, account_id, session)]
    if not targets:
        return 0
    if later:
        conn.execute("INSERT INTO push_attente(compte_id, evenement, contenu, groupe, a_envoyer_le, cree_le) VALUES (?,?,?,?,?,?)",
                     (account_id, event, json.dumps(content, ensure_ascii=False), group, later.isoformat(sep=" ", timespec="seconds"), store.now()))
        return len(targets)
    for device in targets:
        notifs._queue(conn, lambda d=device: deliver(account_id, event, d, content))
    return len(targets)


def flush_due() -> int:
    """Les notifications retenues par les heures calmes dont l'heure est venue ; renvoie le nombre d'envois tentés."""
    jobs = []
    with store.session() as conn:
        waiting: dict[tuple, list[sqlite3.Row]] = {}
        for row in conn.execute("SELECT * FROM push_attente WHERE a_envoyer_le <= ? ORDER BY id", (store.now(),)).fetchall():
            waiting.setdefault((row["compte_id"], row["groupe"] or row["id"]), []).append(row)
            conn.execute("DELETE FROM push_attente WHERE id = ?", (row["id"],))
        for (account_id, _), rows in waiting.items():
            content = json.loads(rows[-1]["contenu"])                 # la séance dans son dernier état, le dernier message du fil
            others = len(rows) - 1
            if others and rows[-1]["evenement"] == "message":
                content["texte"] += f"\net {others} autre{'s' if others > 1 else ''} message{'s' if others > 1 else ''}"
            jobs += [(account_id, rows[-1]["evenement"], dict(device), content) for device in devices(conn, account_id)]
    for job in jobs:
        deliver(*job)
    return len(jobs)
