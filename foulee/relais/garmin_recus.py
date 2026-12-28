"""Ce que Garmin pousse sur le relais : les données des coureurs reliés (Health et Activity API, niveau Starter).

Garmin envoie un POST en HTTPS, en JSON, sur ``/garmin/push/<type>`` (adresses déclarées sur son portail,
« Endpoint Configuration »), à chaque synchro d'une montre. Ses règles :

- répondre 200 tout de suite, avant tout traitement : il attend 30 secondes, puis relance chaque heure pendant
  7 jours ; le traitement se fait donc après la réponse ;
- un même résumé revient, de plus en plus complet (même début, durée égale ou plus longue) : on le remplace ;
- un fichier FIT ne se télécharge qu'une fois, dans les 24 heures, à l'adresse que donne Garmin ;
- quand un coureur se déconnecte (chez Garmin ou en déliant), un avis « deregistrations » arrive : son lien est
  effacé, et ce qu'il a déjà dans son espace y reste (l'effacer, c'est lui qui le demande).

Rien n'est gardé sans l'accord du coureur (``garmin_liens.donnees``, désactivé par défaut) : ce qui arrive pour
un compte qui ne l'a pas donné est jeté aussitôt. Ce qui est gardé va dans l'espace du compte (sa base Foulée,
espaces.py, garmin/officiel.py) ; une copie chiffrée reste 7 jours dans la file, de quoi rejouer un import raté.

Personne d'autre que Garmin n'a à écrire ici : la règle de pare-feu Cloudflare du relais n'ouvre ces adresses
qu'aux plages de Garmin. ``FOULEE_GARMIN_PUSH_IPS`` (plages séparées par des virgules) ajoute le même filtre
dans le relais lui-même.
"""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import logging
import os
import sqlite3
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

import requests

from . import espaces, garmin, store

log = logging.getLogger("foulee.relais.garmin")

# adresse (fin de /garmin/push/…) → clé de la liste dans le JSON de Garmin
TYPES = {
    "activities": "activities",
    "activity-files": "activityFiles",
    "manually-updated-activities": "manuallyUpdatedActivities",
    "deregistrations": "deregistrations",
    "user-permissions": "userPermissionsChange",
    "body-compositions": "bodyComps",
    "dailies": "dailies",
    "hrv": "hrv",
    "hydration": "hydration",
    "pulse-ox": "pulseox",
    "respiration": "allDayRespiration",
    "sleeps": "sleeps",
    "stress-details": "stressDetails",
    "user-metrics": "userMetrics",
}
DATA_KEYS = set(TYPES.values()) - {"deregistrations", "userPermissionsChange"}
MAX_BODY = 16 * 1024 * 1024     # une journée de FC toutes les 15 s pour plusieurs coureurs tient très en dessous
MAX_FIT = 25 * 1024 * 1024      # un FIT d'ultra avec GPS fait quelques Mo
FILE_GAP = 1.3                  # Starter : 50 fichiers par minute au plus pour l'appli, on reste en dessous
FILE_TIMEOUT = 60
KEEP_DAYS = 7                   # la file chiffrée : de quoi rejouer un import raté ; le reste est dans l'espace du compte


class PushRefused(Exception):
    """Une requête qui ne vient pas de Garmin, ou illisible : ``status`` est le code HTTP à répondre."""

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


# --------------------------------------------------------------- à l'arrivée
def allowed_networks() -> list:
    raw = os.environ.get("FOULEE_GARMIN_PUSH_IPS", "").strip()
    networks = []
    for part in raw.replace(";", ",").split(","):
        part = part.strip()
        if part:
            try:
                networks.append(ipaddress.ip_network(part, strict=False))
            except ValueError:
                log.warning("FOULEE_GARMIN_PUSH_IPS : plage illisible ignorée (%s)", part)
    return networks


def check_sender(address: str) -> None:
    """Avec FOULEE_GARMIN_PUSH_IPS, seules ces plages peuvent pousser des données."""
    networks = allowed_networks()
    if not networks:
        return
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        raise PushRefused("Adresse inconnue.", 403) from None
    if not any(ip in net for net in networks):
        log.warning("Réception Garmin refusée pour %s (hors des plages de Garmin)", address)
        raise PushRefused("Réservé à Garmin.", 403)


def read_body(kind: str, body: bytes) -> dict:
    """Le JSON reçu, vérifié avant de répondre 200 (le traitement vient après)."""
    if kind not in TYPES:
        raise PushRefused("Introuvable.", 404)
    if len(body) > MAX_BODY:
        raise PushRefused("Requête trop volumineuse.", 413)
    try:
        data = json.loads(body or b"{}")
    except ValueError:
        raise PushRefused("JSON illisible.", 400) from None
    if not isinstance(data, dict) or not any(isinstance(data.get(key), list) for key in TYPES.values()):
        raise PushRefused("Aucune donnée Garmin reconnue.", 400)
    return data


# --------------------------------------------------------------- traitement
def _day(record: dict) -> str | None:
    """Le jour du résumé : sa « calendarDate », sinon le début à l'heure de la montre."""
    if record.get("calendarDate"):
        return str(record["calendarDate"])[:10]
    start = record.get("startTimeInSeconds")
    if isinstance(start, (int, float)):
        offset = record.get("startTimeOffsetInSeconds") or 0
        moment = datetime.fromtimestamp(start, tz=timezone.utc) + timedelta(seconds=offset if isinstance(
            offset, (int, float)) else 0)
        return moment.date().isoformat()
    return None


def _key(record: dict) -> str:
    if record.get("summaryId"):
        return str(record["summaryId"])
    text = json.dumps(record, sort_keys=True, ensure_ascii=False)
    return "h-" + hashlib.sha256(text.encode()).hexdigest()[:32]


def _links(conn: sqlite3.Connection) -> dict[str, sqlite3.Row]:
    return {row["garmin_user"]: row for row in conn.execute("SELECT * FROM garmin_liens")}


def save(conn: sqlite3.Connection, account_id: int, kind: str, key: str, day: str | None, payload: Any) -> None:
    """Range un résumé (chiffré) ; la version plus récente remplace la précédente."""
    sealed = garmin._cipher().encrypt(json.dumps(payload, ensure_ascii=False).encode()).decode()
    conn.execute("INSERT INTO garmin_recus(compte_id, type, cle, jour, contenu, recu_le) VALUES (?,?,?,?,?,?) "
                 "ON CONFLICT(compte_id, type, cle) DO UPDATE SET jour = excluded.jour, contenu = excluded.contenu, "
                 "recu_le = excluded.recu_le", (account_id, kind, key, day, sealed, store.now()))


def load(row: sqlite3.Row) -> Any:
    """Le contenu d'une ligne de garmin_recus, déchiffré (None si la clé a changé)."""
    from cryptography.fernet import InvalidToken

    try:
        return json.loads(garmin._cipher().decrypt(row["contenu"].encode()))
    except (InvalidToken, ValueError):
        return None


def process(data: dict) -> dict:
    """Traite une notification de Garmin (après la réponse 200). Renvoie les comptes : rangés, jetés, avis."""
    counts: Counter = Counter()
    files: list[tuple[int, dict]] = []
    batches: dict[int, dict[str, list[dict]]] = {}
    with store.session() as conn:
        links = _links(conn)
        # un compte fermé par son membre (departs.py) : ce qui arrive attend, chiffré, qu'il le garde ou qu'il s'efface
        asleep = {row["compte_id"] for row in conn.execute("SELECT compte_id FROM departs")}
        for item in data.get("deregistrations") or []:
            row = links.get(str((item or {}).get("userId") or ""))
            if row is None:
                continue
            if garmin.is_over(conn, row["compte_id"]):
                garmin.forget(conn, row["compte_id"])
                log.info("Compte %s déconnecté chez Garmin : lien effacé, ses données restent", row["compte_id"])
                counts["deconnexions"] += 1
            else:
                log.info("Compte %s : avis de déconnexion d'une ancienne liaison, celle d'aujourd'hui tient", row["compte_id"])
        links = _links(conn)
        for item in data.get("userPermissionsChange") or []:
            row = links.get(str((item or {}).get("userId") or ""))
            granted = garmin.permissions_list((item or {}).get("permissions"))
            if row is not None and granted is not None:
                conn.execute("UPDATE garmin_liens SET autorisations = ? WHERE compte_id = ?",
                             (json.dumps(granted), row["compte_id"]))
                counts["autorisations"] += 1
        for kind in DATA_KEYS:
            for record in data.get(kind) or []:
                if not isinstance(record, dict):
                    continue
                row = links.get(str(record.get("userId") or ""))
                if row is None or not row["donnees"]:
                    counts["jetes"] += 1
                    continue
                save(conn, row["compte_id"], kind, _key(record), _day(record), record)
                counts["ranges"] += 1
                if kind == "activityFiles":
                    files.append((row["compte_id"], record))
                elif row["compte_id"] not in asleep:
                    batches.setdefault(row["compte_id"], {}).setdefault(kind, []).append(record)
        # pour l'administrateur (« foulee relais garmin recus ») : le dernier envoi de Garmin, sans son contenu
        last = {"le": store.now(), "types": sorted(k for k in TYPES.values() if isinstance(data.get(k), list)),
                **counts}
        conn.execute("INSERT INTO meta(key, value) VALUES ('garmin-dernier-envoi', ?) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (json.dumps(last),))
        limit = (store.local_now() - timedelta(days=KEEP_DAYS)).isoformat(sep=" ")
        conn.execute("DELETE FROM garmin_recus WHERE recu_le < ?", (limit,))
    ran = {account_id for account_id, kinds in batches.items() if any("ctivities" in kind for kind in kinds)}
    for account_id, kinds in batches.items():
        import_into_space(account_id, kinds)
    for account_id, record in files:
        if fetch_file(account_id, record):
            counts["fichiers"] += 1
            ran.add(account_id)
    for account_id in ran - asleep:                    # le résumé et le fichier arrivent dans un ordre ou dans l'autre
        _full_file(account_id)
    if counts:
        log.info("Garmin : %s", ", ".join(f"{n} {what}" for what, n in sorted(counts.items())))
    return dict(counts)


# ------------------------------------------------------ l'espace du compte
def import_into_space(account_id: int, kinds: dict[str, list[dict]]) -> None:
    """Range les résumés reçus dans la base Foulée du compte (espaces.py), comme une synchro de la version locale."""
    from ..garmin import officiel
    from .. import db

    try:
        with espaces.using(account_id), db.session() as conn:
            for kind, records in kinds.items():
                officiel.import_records(conn, kind, records)
            officiel.finish(conn, {kind: len(records) for kind, records in kinds.items()})
    except Exception:  # noqa: BLE001 — la file chiffrée garde les résumés quelques jours : on pourra rejouer
        log.exception("Import dans l'espace du compte %s impossible", account_id)


def replay(account_id: int) -> int:
    """Rejoue dans l'espace du compte tout ce que la file garde encore pour lui (après une correction)."""
    with store.session() as conn:
        rows = conn.execute("SELECT * FROM garmin_recus WHERE compte_id = ? ORDER BY recu_le", (account_id,)).fetchall()
    kinds: dict[str, list[dict]] = {}
    fits = []
    for row in rows:
        content = load(row)
        if content is None:
            continue
        if row["type"] == "fit":
            fits.append((row["cle"], content))
        elif row["type"] != "activityFiles":
            kinds.setdefault(row["type"], []).append(content)
    import_into_space(account_id, kinds)
    for key, content in fits:
        _fit_into_space(account_id, key, base64.b64decode(content.get("data") or ""))
    return len(rows)


def _activity_of(key: str, record: dict | None = None) -> str:
    """« 10010727180-file » → « 10010727180 » (l'identifiant de la séance chez Garmin)."""
    if record and record.get("activityId") is not None:
        return str(record["activityId"])
    return key[:-5] if key.endswith("-file") else key


def _fit_into_space(account_id: int, key: str, content: bytes, record: dict | None = None) -> None:
    from ..garmin import officiel
    from .. import db

    try:
        with espaces.using(account_id), db.session() as conn:
            officiel.store_fit(conn, _activity_of(key, record), content)
            officiel.finish(conn, {"fit": 1})
    except Exception:  # noqa: BLE001
        log.exception("Fichier FIT non rangé dans l'espace du compte %s", account_id)


def _full_file(account_id: int) -> None:
    """Garmin retire du fichier les étapes d'une séance créée par une autre appli (Campus, Nolio…). Qui a aussi donné sa clé API
    le reprend en entier tout de suite : les allures visées sont là en rentrant, pas trois heures plus tard."""
    from .. import db, sync
    from ..garmin import seances
    from ..garmin.client import GarminError

    try:
        with espaces.using(account_id):
            with db.session() as conn:
                ready = sync.key_ready(conn)
            if ready and (found := seances.complete()):
                log.info("Garmin : %s fichier(s) complet(s) repris pour le compte %s", found, account_id)
    except GarminError as exc:                         # Garmin ou la clé ne répond pas : la prochaine synchro s'en charge
        log.info("Fichier complet non repris pour le compte %s : %s", account_id, exc)
    except Exception:  # noqa: BLE001
        log.exception("Fichier complet non repris pour le compte %s", account_id)


# ------------------------------------------------------------- fichiers FIT
def _download(url: str, headers: dict) -> tuple[int, bytes]:
    with requests.get(url, headers=headers, timeout=FILE_TIMEOUT, stream=True) as response:
        chunks, size = [], 0
        for chunk in response.iter_content(64 * 1024):
            size += len(chunk)
            if size > MAX_FIT:
                return 413, b""
            chunks.append(chunk)
        return response.status_code, b"".join(chunks)


file_transport = _download  # remplacé par un faux Garmin dans les tests
_last_file = 0.0


def file_url_ok(url: str) -> bool:
    """Seules les adresses de fichiers de Garmin sont suivies (jamais une adresse glissée dans un faux envoi)."""
    expected = urlsplit(garmin._url("FOULEE_GARMIN_API_URL", garmin.API_URL))
    parts = urlsplit(url or "")
    return (parts.scheme == expected.scheme and parts.hostname == expected.hostname and parts.port == expected.port
            and parts.path.startswith("/wellness-api/rest/activityFile") and not parts.username)


def fetch_file(account_id: int, record: dict) -> bool:
    """Télécharge le FIT annoncé (une fois, dans les 24 h) et le range chiffré, à côté de son annonce."""
    global _last_file
    url = str(record.get("callbackURL") or "")
    if not file_url_ok(url):
        log.warning("Fichier Garmin ignoré pour %s : adresse inattendue", account_id)
        return False
    wait = FILE_GAP - (time.monotonic() - _last_file)
    if wait > 0:
        time.sleep(wait)
    _last_file = time.monotonic()
    try:
        with store.session() as conn:
            access = garmin._access(conn, account_id)
        status, content = file_transport(url, {"Authorization": f"Bearer {access}"})
    except (garmin.GarminError, garmin.NeedLink, requests.RequestException) as exc:
        log.warning("Fichier Garmin non téléchargé pour %s : %s", account_id, exc)
        return False
    if status != 200 or not content:
        log.warning("Fichier Garmin non téléchargé pour %s : HTTP %s", account_id, status)
        return False
    with store.session() as conn:
        row = garmin.link_row(conn, account_id)
        asleep = conn.execute("SELECT 1 FROM departs WHERE compte_id = ?", (account_id,)).fetchone()
        if row is None or not row["donnees"]:
            return False  # accord retiré pendant le téléchargement
        save(conn, account_id, "fit", _key(record), _day(record),
             {"fileType": record.get("fileType"), "data": base64.b64encode(content).decode()})
    if not asleep:
        _fit_into_space(account_id, _key(record), content, record)
    return True


# ------------------------------------------------------------------ bilan
def last_push(conn: sqlite3.Connection) -> dict | None:
    row = conn.execute("SELECT value FROM meta WHERE key = 'garmin-dernier-envoi'").fetchone()
    try:
        return json.loads(row["value"]) if row else None
    except ValueError:
        return None


def summary(conn: sqlite3.Connection) -> list[dict]:
    """Pour l'administrateur : combien de résumés par compte et par type (jamais leur contenu)."""
    rows = conn.execute("""SELECT c.identifiant, l.donnees, r.type, COUNT(r.id) AS n, MAX(r.recu_le) AS dernier
                           FROM garmin_liens l JOIN comptes c ON c.id = l.compte_id
                           LEFT JOIN garmin_recus r ON r.compte_id = l.compte_id
                           GROUP BY c.identifiant, r.type ORDER BY c.identifiant, r.type""").fetchall()
    return [dict(row) for row in rows]
