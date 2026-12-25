"""La copie de chaque nuit sur le Google Drive de l'administrateur : ce qui reste quand le serveur a disparu.

Tout y est, les secrets compris (sinon chaque membre devrait relier sa montre de nouveau), derrière un cadenas dont le serveur n'a
que la moitié qui ferme (relais/cadenas.py). Elle part après la sauvegarde de 4 h 30 ; les quatorze dernières nuits restent. Deux
nuits manquées de suite, et l'administrateur reçoit un e-mail.

Le jour où il faut s'en servir : « sudo foulee relais drive restaurer ». La clé qui ouvre s'y tape ; elle n'est jamais écrite ici.
"""

from __future__ import annotations

import errno
import json
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import time
import zipfile
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from ..francais import day_text
from . import cadenas, courriel, drive, hotes, sauvegarde, store
from .sauvegarde import BackupError

KEEP = 14                                    # nuits gardées
ALERT_AFTER, REMIND_DAYS = 2, 7              # l'e-mail : après deux nuits manquées, puis une fois par semaine
WAITS = (10, 30, 60, 120, 240)               # minutes avant de réessayer, après chaque échec de la nuit
NAME = re.compile(r"^foulee-sauvegarde-(\d{4}-\d{2}-\d{2})-(\d{2})(\d{2})(\d{2})-[0-9a-z-]+\.zip\.age$")
PRINT = 20                                   # le début de la moitié qui ferme : de quoi reconnaître la clé, pas la refaire
FOOTER = "E-mail envoyé par Foulée, à l'administrateur du serveur."

log = logging.getLogger("foulee.relais")


# ------------------------------------------------------------------ où on en est (drive.json, à côté des sauvegardes)
def _path() -> Path:
    return sauvegarde.folder() / "drive.json"


def state() -> dict:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return data if isinstance(data, dict) else {}


def _note(**changes) -> dict:
    data = {k: v for k, v in {**state(), **changes}.items() if v is not None}
    temporary = _path().with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, _path())
    return data


def use_lock(half: str) -> None:
    """La moitié de clé qui ferme, envoyée par la page où est née l'autre."""
    drive._keep(verrou=cadenas.verrou(half))
    if "depuis" not in state():
        _note(depuis=store.now())


def ready() -> bool:
    data = drive.settings()
    return bool(data.get("jeton") and data.get("verrou"))


# ------------------------------------------------------------------ les nuits
def _slot(moment: datetime) -> datetime:
    """Le dernier 4 h 30."""
    at = moment.replace(hour=sauvegarde.AUTO_AT[0], minute=sauvegarde.AUTO_AT[1], second=0, microsecond=0)
    return at if moment >= at else at - timedelta(days=1)


def missed(moment: datetime | None = None) -> int:
    """Combien de 4 h 30 sont passés sans qu'une copie parte. Sans aucune copie encore (tout juste réglé, ou un serveur qu'on vient de
    remettre), il en manque toujours une : la première n'attend pas la nuit."""
    last, since = (state().get("dernier") or {}).get("le"), state().get("depuis")
    nights = (_slot(moment or store.local_now()) - _slot(datetime.fromisoformat(last or since))).days if last or since else 1
    return max(0 if last else 1, nights)


def due(moment: datetime | None = None) -> bool:
    moment = moment or store.local_now()
    if not ready() or not missed(moment):
        return False
    failed = state().get("erreur")
    if not failed or datetime.fromisoformat(failed["le"]) < _slot(moment):      # une nouvelle nuit repart sans attendre
        return True
    wait = WAITS[min(state().get("essais", 1), len(WAITS)) - 1]
    return moment >= datetime.fromisoformat(failed["le"]) + timedelta(minutes=wait)


def tick() -> None:
    """À chaque tour de l'horloge des sauvegardes (sauvegarde.start_ticker) : la copie de la nuit, si elle reste à faire."""
    if not due():
        return
    try:
        start()
    except BackupError:                                     # un autre travail en cours : au prochain tour
        return
    while sauvegarde.job().get("etat") == "en_cours":
        time.sleep(0.2)


# ------------------------------------------------------------------ envoyer
def start() -> dict:
    data = drive.settings()
    if not data.get("jeton"):
        raise BackupError("Relie d'abord ton Google Drive.")
    if not data.get("verrou"):
        raise BackupError("Crée d'abord ta clé de secours.")
    return sauvegarde._start("envoi", _work)


def _work() -> dict:
    try:
        return _send()
    except Exception as exc:
        if isinstance(exc, (BackupError, drive.DriveError, cadenas.CadenasError)):
            message = str(exc)
        elif isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
            message = "Plus de place sur le disque du serveur : supprime d'anciennes sauvegardes."
        else:
            log.exception("Copie sur le Drive")
            message = f"Erreur inattendue ({type(exc).__name__})."
        _failed(message, getattr(exc, "link", None))
        raise BackupError(message) from None


def _megabytes(size: int) -> str:
    return f"{size / 1e6:.0f}"


def _send() -> dict:
    sauvegarde._progress("Connexion à ton Google Drive…")
    room, where = drive.place()["libre"], drive.folder()
    if room is not None and room < (state().get("dernier") or {}).get("taille", 0):
        raise drive.DriveError("Ton Google Drive est presque plein : fais de la place (et vide sa corbeille).", "https://one.google.com/storage")
    if shutil.disk_usage(sauvegarde.folder()).free < sauvegarde.estimate(sauvegarde.PARTS) * 1.2 + 50_000_000:
        raise BackupError("Pas assez de place sur le disque du serveur pour préparer la copie.")
    lock = drive.settings()["verrou"]
    path = sauvegarde.create(sauvegarde.PARTS, origin="drive", lock=lock)
    try:
        def shown(done: int, total: int) -> None:
            sauvegarde._progress(f"Envoi sur ton Google Drive : {_megabytes(done)} Mo sur {_megabytes(total)}…", done, total)

        shown(0, path.stat().st_size)
        kept = drive.upload(path, path.name.replace("-drive", ""), where["id"], {"foulee": "sauvegarde", "cle": lock[:PRINT]}, shown)
    finally:
        path.unlink(missing_ok=True)
    _note(dernier={"le": store.now(), "taille": kept["taille"], "nom": kept["nom"]}, erreur=None, essais=None, alerte_le=None)
    log.info("Copie envoyée sur le Drive : %s (%s Mo)", kept["nom"], _megabytes(kept["taille"]))
    try:
        _sweep()
    except drive.DriveError as exc:                         # la copie est partie : c'est elle qui compte, le ménage attendra demain
        log.warning("Vieilles copies pas effacées du Drive : %s", exc)
    return {"message": f"Copie envoyée sur ton Google Drive ({_megabytes(kept['taille'])} Mo)."}


def _day(item: dict) -> str:
    found = NAME.match(item["nom"])
    return found[1] if found else str(item["cree_le"])[:10]


def _sweep() -> None:
    """Une par jour, sur les quatorze derniers jours qui en ont une. Celles d'hier et d'aujourd'hui restent toutes : une copie envoyée
    à la main ne doit pas effacer celle de la nuit, quand on vient de casser quelque chose."""
    days: dict[str, list[dict]] = {}
    for item in drive.files():
        days.setdefault(_day(item), []).append(item)
    yesterday = (store.local_now().date() - timedelta(days=1)).isoformat()
    for rank, day in enumerate(sorted(days, reverse=True)):
        keep = 0 if rank >= KEEP else len(days[day]) if day >= yesterday else 1
        for item in days[day][keep:]:
            drive.delete(item["id"])


# ------------------------------------------------------------------ quand ça ne part plus
def _failed(message: str, link: str | None) -> None:
    moment = store.local_now()
    before = state()
    again = before.get("erreur") and datetime.fromisoformat(before["erreur"]["le"]) >= _slot(moment)
    _note(erreur={"le": store.now(), "message": message, "lien": link}, essais=before.get("essais", 0) + 1 if again else 1)
    log.warning("Copie sur le Drive : %s", message)
    try:
        _alert(message, moment)
    except Exception:                                       # l'e-mail en panne ne doit pas cacher la vraie erreur
        log.exception("E-mail « la copie ne part plus »")


def addresses() -> list[str]:
    """À qui le dire : aucune, et une panne passerait inaperçue."""
    from .. import enligne_admin_code

    if not courriel.ready():
        return []
    with store.session() as conn:
        admins = conn.execute("SELECT id FROM comptes WHERE admin = 1 AND actif = 1 ORDER BY id").fetchall()
        return list(dict.fromkeys(a for row in admins if (a := enligne_admin_code.address(conn, row["id"]))))


def _alert(message: str, moment: datetime) -> None:
    nights, told = missed(moment), state().get("alerte_le")
    if nights < ALERT_AFTER or (told and moment < datetime.fromisoformat(told) + timedelta(days=REMIND_DAYS)):
        return
    last = (state().get("dernier") or {}).get("le")
    since = f"tu repartirais de la copie du {day_text(last, weekday=False)}" if last else "tu n'aurais aucune copie pour repartir"
    text = (f"Depuis {nights} nuits, la copie de la sauvegarde ne part plus sur ton Google Drive.\n\nCe que répond le serveur : {message}\n\n"
            f"La sauvegarde de la nuit se fait toujours sur le serveur. Mais s'il disparaissait maintenant, {since}.")
    domain = hotes.domain()
    button = ("Ouvrir les sauvegardes", f"https://app.{domain}/admin#/sauvegardes") if domain else None
    for address in addresses():
        courriel.send(address, "Foulée : la sauvegarde n'arrive plus sur ton Drive", text, footer=FOOTER, button=button)
        _note(alerte_le=store.now())


# ------------------------------------------------------------------ les relire, et s'en servir
def nights() -> list[dict]:
    """Les copies qui sont sur le Drive, la plus récente d'abord."""
    lock = drive.settings().get("verrou") or ""
    return [{**item, "le": _moment(item), "cle_actuelle": bool(item["cle"]) and lock.startswith(item["cle"])} for item in drive.files()]


def _moment(item: dict) -> str:
    found = NAME.match(item["nom"])
    return f"{found[1]} {found[2]}:{found[3]}:{found[4]}" if found else str(item["cree_le"])[:19].replace("T", " ")


def by_hand() -> list[dict]:
    """Les copies téléchargées depuis le Drive et posées dans le dossier des sauvegardes, sans passer par l'accès à Google."""
    found = [{"nom": p.name, "taille": p.stat().st_size, "chemin": str(p), "cree_le": "", "cle": None}
             for p in sauvegarde.folder().glob("*.zip.age") if not p.name.endswith("-drive.zip.age")]
    return sorted(({**item, "le": _moment(item)} for item in found), key=lambda item: item["le"], reverse=True)


def choices() -> list[dict]:
    here = by_hand()
    names = {item["nom"] for item in here}
    return here + [item for item in (nights() if drive.settings().get("jeton") else []) if item["nom"] not in names]


def _opened(item: dict, key: str, target: Path, progress: Callable[[int, int], None] | None) -> None:
    """La copie, rapatriée puis ouverte dans ``target`` (un .zip ordinaire)."""
    half = cadenas.publique(key)                            # une clé mal tapée se voit tout de suite, pas après dix minutes
    if item.get("cle") and not half.startswith(item["cle"]):
        raise cadenas.MauvaiseCle()
    closed = Path(item["chemin"]) if item.get("chemin") else target.with_suffix(".age.tmp")
    try:
        if not item.get("chemin"):
            drive.download(item["id"], closed, item["taille"], progress)
        with open(closed, "rb") as source, open(target, "wb") as out:
            os.chmod(target, 0o600)
            for piece in cadenas.ouvrir(source, key):
                out.write(piece)
    finally:
        if not item.get("chemin"):
            closed.unlink(missing_ok=True)


def check(item: dict, key: str, progress: Callable[[int, int], None] | None = None) -> dict:
    """Ouvre une copie et la lit de bout en bout, sans rien remettre en place."""
    with tempfile.TemporaryDirectory(prefix="verification-", dir=sauvegarde.folder()) as work:
        path = Path(work) / "copie.zip"
        _opened(item, key, path, progress)
        seen = _read(path, key, Path(work))
    _note(verifie_le=store.now())
    return seen


def _read(path: Path, key: str, work: Path) -> dict:
    manifest = sauvegarde._manifest(path)
    seen = {"cree_le": manifest.get("cree_le"), "foulee": manifest.get("foulee"), "espaces": len(manifest.get("espaces", [])),
            "comptes": 0, "seances": 0, "montres": 0, "montres_illisibles": 0}
    with zipfile.ZipFile(path) as archive:
        broken = archive.testzip()
        if broken:
            raise BackupError(f"La copie s'ouvre, mais un fichier y est abîmé : {broken}.")
        vault = sauvegarde._open_secrets(archive, key)
        for name in archive.namelist():
            if not name.endswith(".db") or not sauvegarde._safe_member(name):
                continue
            conn = sqlite3.connect(archive.extract(name, work))
            try:
                if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise BackupError(f"La copie s'ouvre, mais une base y est abîmée : {name}.")
                tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                if name == "relais/relais.db":
                    seen["comptes"] = conn.execute("SELECT COUNT(*) FROM comptes").fetchone()[0]
                    seen["montres"], seen["montres_illisibles"] = _watches(conn, vault)
                elif "activities" in tables:
                    seen["seances"] += conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0]
            finally:
                conn.close()
                (work / name).unlink()
    return {**seen, "secrets": len(vault)}


def _watches(conn: sqlite3.Connection, vault: dict) -> tuple[int, int]:
    """Les montres reliées dont la clé de la copie sait relire l'autorisation, et les autres (déjà perdues sur le serveur). Aucune ne se
    relit ? La base et la clé ne vont pas ensemble : il faudrait toutes les relier."""
    import base64

    from cryptography.fernet import Fernet, InvalidToken

    sealed, fine = [row[0] for row in conn.execute("SELECT jetons FROM garmin_liens")], 0
    if not sealed:
        return 0, 0
    try:
        box = Fernet(base64.b64decode(vault["relais-garmin-cle.txt"]).strip())
    except (KeyError, ValueError):
        box = None
    for token in sealed if box else ():
        try:
            box.decrypt(token.encode())
            fine += 1
        except InvalidToken:
            pass
    if not fine:
        raise BackupError("La copie s'ouvre, mais la clé des montres reliées n'est pas la bonne : chacun devrait relier la sienne.")
    return fine, len(sealed) - fine


def bring(item: dict, key: str, progress: Callable[[int, int], None] | None = None) -> str:
    """Range une copie, ouverte, avec les sauvegardes du serveur ; son nom. Ses secrets, eux, restent fermés par la clé de secours."""
    # téléchargée à la main, elle a pu changer de nom (« … (1).zip.age »)
    stem = re.sub(r"[^0-9a-z-]+", "-", item["nom"].lower().removesuffix(".zip.age")).strip("-")
    target = sauvegarde.folder() / f"{'' if stem.startswith('foulee-sauvegarde-') else 'foulee-sauvegarde-'}{stem}-drive.zip"
    temporary = target.with_suffix(".zip.tmp")
    try:
        _opened(item, key, temporary, progress)
        sauvegarde._manifest(temporary)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target.name
