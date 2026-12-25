"""Les sauvegardes du relais (page d'administration) : une archive .zip, complète ou partielle, que l'administrateur
télécharge chez lui ; et la restauration, complète ou partielle, depuis une archive gardée sur le serveur ou envoyée.

Les parties :
- « relais » : la base du relais (comptes, coachs, codes, séances proposées, messages, groupes, notifications, file
  Garmin, connexions Claude) ;
- « reglages » : les réglages du service (fonctions proposées, inscriptions, maintenance, version du serveur…), seuls ;
- « espaces » : l'espace de chaque membre (sa base Foulée, ses fichiers) ; à la restauration, tous ou certains ;
- « secrets » : les clés du coffre (appli Garmin du club et clé qui chiffre les autorisations des élèves, service
  d'e-mail, clés et liens des membres), chiffrées par un mot de passe que seul l'administrateur connaît.

Les bases SQLite se copient par l'API de sauvegarde de SQLite : une image cohérente, même pendant que le relais écrit,
et une restauration qui remplace les pages de la base en place (les connexions suivantes voient la base restaurée).
Avant toute restauration, une sauvegarde de sécurité est faite. Un seul travail à la fois, dans un fil à part : une
grosse archive dépasserait le délai d'une requête (100 s chez Cloudflare).

Chaque nuit à 4 h 30, une sauvegarde automatique (tout, sauf les secrets : leur mot de passe n'est connu que de
l'administrateur). Une seule est gardée, la dernière ; celles faites à la main et celles de sécurité ne bougent pas.
Puis une copie chiffrée, secrets compris, part sur son Google Drive s'il l'a relié (copies.py).
"""
from __future__ import annotations

import base64
import contextlib
import io
import json
import logging
import os
import re
import secrets as _secrets
import shutil
import sqlite3
import tempfile
import threading
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from .. import __version__, config
from . import cadenas, departs, espaces, service, store

FORMAT = 1
PARTS = {
    "relais": "Comptes et relais",
    "reglages": "Réglages du service",
    "espaces": "Données des membres",
    "secrets": "Clés et secrets",
}
PART_HELP = {
    "relais": "Comptes, coachs, codes d'inscription, séances proposées, messages, groupes de niveau, notifications, "
              "file Garmin, connexions Claude.",
    "reglages": "Fonctions proposées, inscriptions, maintenance, version du serveur : sans toucher aux comptes.",
    "espaces": "L'espace de chaque membre : ses séances, sa santé, ses vues, ses fichiers.",
    "secrets": "Appli Garmin du club (et la clé de ses autorisations), service d'e-mail, clés et liens des membres. "
               "Chiffrés par un mot de passe à toi : sans lui, ils sont illisibles.",
}
VOLATILE_META = {"garmin-dernier-envoi", "schema"}
NAME = re.compile(r"^foulee-sauvegarde-[0-9a-z-]+\.zip$")
MIN_PASSPHRASE = 10
AUTO_AT = (4, 30)                                  # l'heure du serveur du club ; la mise à jour passe après (4 h 45)
AUTO_PARTS = ("relais", "reglages", "espaces")
AUTO_NAME = re.compile(r"-auto(-\d+)?\.zip$")
RETRY = 600                                        # après un échec (disque plein, autre travail en cours) : 10 min

log = logging.getLogger("foulee.relais")


class BackupError(Exception):
    pass


def folder() -> Path:
    path = store.db_path().parent / "sauvegardes"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def _secrets_dir() -> Path:
    return config.secrets_dir()


# ------------------------------------------------------------------ chiffrement des secrets
def _key(passphrase: str, salt: bytes) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

    return Scrypt(salt=salt, length=32, n=2 ** 15, r=8, p=1).derive(passphrase.encode("utf-8"))


def _seal(data: bytes, passphrase: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    salt, nonce = os.urandom(16), os.urandom(12)
    return b"FOULEE1" + salt + nonce + AESGCM(_key(passphrase, salt)).encrypt(nonce, data, b"foulee-secrets")


def _open(blob: bytes, passphrase: str) -> bytes:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not blob.startswith(b"FOULEE1"):
        raise BackupError("Secrets illisibles : archive abîmée.")
    salt, nonce, body = blob[7:23], blob[23:35], blob[35:]
    try:
        return AESGCM(_key(passphrase, salt)).decrypt(nonce, body, b"foulee-secrets")
    except InvalidTag:
        raise BackupError("Mot de passe des secrets incorrect.") from None


LOCKED = "secrets/secrets.age"                     # dans une copie du Drive : fermés par la clé de secours (cadenas.py)


def _open_secrets(archive: zipfile.ZipFile, passphrase: str | None) -> dict:
    """Les secrets d'une archive, ouverts par leur mot de passe, ou par la clé de secours s'ils reviennent du Drive."""
    if LOCKED not in archive.namelist():
        return json.loads(_open(archive.read("secrets/secrets.bin"), passphrase))
    try:
        return json.loads(b"".join(cadenas.ouvrir(io.BytesIO(archive.read(LOCKED)), passphrase)))
    except cadenas.CadenasError as exc:
        raise BackupError(f"Les secrets de cette copie s'ouvrent avec ta clé de secours. {exc}") from None


# ------------------------------------------------------------------ le travail en cours
_JOB: dict = {"etat": "libre"}
_JOB_LOCK = threading.Lock()


def job() -> dict:
    return dict(_JOB)


def _start(action: str, work) -> dict:
    with _JOB_LOCK:
        if _JOB.get("etat") == "en_cours":
            raise BackupError("Un travail est déjà en cours : attends qu'il se termine.")
        _JOB.clear()
        _JOB.update(etat="en_cours", action=action, message="Préparation…", debut=store.now(), fait=0, total=0)

    def run():
        try:
            result = work()
            _JOB.update(etat="termine", fin=store.now(), **(result or {}))
        except BackupError as exc:
            _JOB.update(etat="erreur", message=str(exc), fin=store.now())
        except Exception as exc:  # noqa: BLE001 — le message va à l'administrateur
            _JOB.update(etat="erreur", message=f"Erreur inattendue : {exc}", fin=store.now())
    thread = threading.Thread(target=run, name=f"foulee-{action}", daemon=True)
    thread.start()
    return job()


def wait(timeout: float = 60) -> dict:
    """Les tests : attendre la fin du travail."""
    end = time.monotonic() + timeout
    while _JOB.get("etat") == "en_cours" and time.monotonic() < end:
        time.sleep(0.05)
    return job()


def _progress(message: str, done: int | None = None, total: int | None = None) -> None:
    _JOB["message"] = message
    if done is not None:
        _JOB["fait"] = done
    if total is not None:
        _JOB["total"] = total


# ------------------------------------------------------------------ sauvegarder
def _snapshot(source: Path, target: Path) -> None:
    """Une image cohérente d'une base SQLite, même ouverte et en écriture."""
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True, timeout=30)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def _accounts() -> list[dict]:
    with store.session() as conn:
        return [{"id": r["id"], "identifiant": r["identifiant"], "nom": r["nom"], "role": r["role"]}
                for r in conn.execute("SELECT id, identifiant, nom, role FROM comptes ORDER BY nom")]


def _space_files(account_folder: Path) -> list[Path]:
    return [p for p in sorted(account_folder.rglob("*")) if p.is_file()
            and not p.name.endswith(("-wal", "-shm", "-journal", ".tmp"))]


def clean_parts(parts) -> list[str]:
    chosen = [p for p in PARTS if p in (parts or [])]
    if not chosen:
        raise BackupError("Choisis au moins une partie.")
    return chosen


def create(parts, passphrase: str | None = None, *, origin: str = "manuelle", lock: str | None = None) -> Path:
    """Fait l'archive (dans le fil appelant) et renvoie son chemin. ``lock`` : fermée par ce cadenas (un .zip.age), sans rien
    écrire de lisible sur le disque ; les secrets y ont le même, à eux."""
    parts = clean_parts(parts)
    if "secrets" in parts and not lock and len(passphrase or "") < MIN_PASSPHRASE:
        raise BackupError(f"Les secrets se chiffrent par un mot de passe de {MIN_PASSPHRASE} caractères au moins.")
    stamp = store.local_now().strftime("%Y-%m-%d-%H%M%S")      # l'heure du club : la nuit d'une copie se lit dans son nom
    kind = "complete" if set(parts) >= {"relais", "espaces"} else "partielle"
    suffix = {"manuelle": "", "securite": "-avant-restauration", "auto": "-auto", "drive": "-drive"}.get(origin, "")
    name = f"foulee-sauvegarde-{stamp}-{kind}{suffix}.zip{'.age' if lock else ''}"
    target, n = folder() / name, 1
    while target.exists():                 # deux sauvegardes dans la même seconde
        n += 1
        target = folder() / name.replace(".zip", f"-{n}.zip")
    temporary = target.with_name(target.name + ".tmp")
    try:
        _write(temporary, parts, passphrase, origin, lock)
        os.chmod(temporary, 0o600)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)               # ratée en route : son reste ne remplit pas le disque
    return target


def _write(temporary: Path, parts: list[str], passphrase: str | None, origin: str, lock: str | None) -> None:
    base = store.db_path().parent
    manifest = {"format": FORMAT, "foulee": __version__, "cree_le": store.now(), "parties": parts,
                "origine": origin, "comptes": _accounts(), "espaces": []}
    with tempfile.TemporaryDirectory(prefix="foulee-sauvegarde-") as work, open(temporary, "wb") as raw, \
            (cadenas.Fermer(raw, lock) if lock else contextlib.nullcontext(raw)) as out, \
            zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        work = Path(work)
        if "relais" in parts:
            _progress("Copie de la base du relais…")
            _snapshot(store.db_path(), work / "relais.db")
            archive.write(work / "relais.db", "relais/relais.db")
            archive.writestr("relais/departs.json", departs.export())
        if "reglages" in parts:
            with store.session() as conn:
                meta = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM meta")
                        if r["key"] not in VOLATILE_META}
            archive.writestr("reglages/meta.json", json.dumps(meta, ensure_ascii=False, indent=1))
        if "espaces" in parts:
            spaces = sorted(p for p in (base / "comptes").glob("compte-*") if p.is_dir()) \
                if (base / "comptes").exists() else []
            for index, space in enumerate(spaces, 1):
                _progress(f"Espaces des membres : {index} sur {len(spaces)}…", index - 1, len(spaces))
                files = _space_files(space)
                for path in files:
                    relative = path.relative_to(base / "comptes").as_posix()
                    if path.suffix == ".db":
                        copy = work / f"{space.name}-{path.name}"
                        _snapshot(path, copy)
                        archive.write(copy, f"espaces/{relative}")
                        copy.unlink()
                    else:
                        archive.write(path, f"espaces/{relative}")
                manifest["espaces"].append({"dossier": space.name, "fichiers": len(files),
                                            "taille": sum(p.stat().st_size for p in files)})
            _progress("Espaces des membres copiés.", len(spaces), len(spaces))
        if "secrets" in parts:
            vault = {p.name: base64.b64encode(p.read_bytes()).decode("ascii")
                     for p in sorted(_secrets_dir().glob("*")) if p.is_file()}
            if lock:
                closed = io.BytesIO()
                with cadenas.Fermer(closed, lock) as inner:
                    inner.write(json.dumps(vault).encode("utf-8"))
                archive.writestr(LOCKED, closed.getvalue())
            else:
                archive.writestr("secrets/secrets.bin", _seal(json.dumps(vault).encode("utf-8"), passphrase))
            manifest["secrets"] = len(vault)
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))


def start_backup(parts, passphrase: str | None = None) -> dict:
    parts = clean_parts(parts)
    if "secrets" in parts and len(passphrase or "") < MIN_PASSPHRASE:
        raise BackupError(f"Les secrets se chiffrent par un mot de passe de {MIN_PASSPHRASE} caractères au moins.")
    needed = estimate(parts)
    if shutil.disk_usage(folder()).free < needed * 1.2 + 50_000_000:
        raise BackupError("Pas assez de place sur le disque du serveur : supprime d'anciennes sauvegardes.")

    def work():
        path = create(parts, passphrase)
        return {"message": f"Sauvegarde prête : {path.name}", "fichier": path.name}
    return _start("sauvegarde", work)


def auto_due(moment: datetime | None = None) -> bool:
    """La sauvegarde de la nuit est-elle à faire ? Oui si aucune n'a été faite depuis le dernier 4 h 30 : un serveur
    éteint ou redémarré à cette heure-là se rattrape dès qu'il revient."""
    moment = moment or store.local_now()
    slot = moment.replace(hour=AUTO_AT[0], minute=AUTO_AT[1], second=0, microsecond=0)
    if moment < slot:
        slot -= timedelta(days=1)
    return not any(AUTO_NAME.search(b["nom"]) and str(b["cree_le"] or "") >= slot.isoformat(sep=" ") for b in listing())


def start_auto() -> dict:
    """La sauvegarde de la nuit ; la précédente n'est effacée qu'une fois la nouvelle finie."""
    if shutil.disk_usage(folder()).free < estimate(AUTO_PARTS) * 1.2 + 50_000_000:
        raise BackupError("Pas assez de place sur le disque du serveur pour la sauvegarde automatique.")

    def work():
        path = create(AUTO_PARTS, origin="auto")
        for old in folder().glob("foulee-sauvegarde-*.zip"):
            if old != path and AUTO_NAME.search(old.name):
                old.unlink(missing_ok=True)
        log.info("Sauvegarde automatique faite : %s", path.name)
        return {"message": f"Sauvegarde automatique prête : {path.name}", "fichier": path.name}
    return _start("sauvegarde", work)


def clean_leftovers() -> None:
    """Ce qu'un redémarrage a coupé en route : cela va être refait. Une copie du Drive posée là à la main (.zip.age) ne bouge pas."""
    for pattern in ("*.zip.tmp", "*.age.tmp", "*-drive.zip.age"):
        for leftover in folder().glob(pattern):
            leftover.unlink(missing_ok=True)
    for work in folder().glob("verification-*"):
        shutil.rmtree(work, ignore_errors=True)


def start_ticker(every: int = 60) -> None:
    """Le tour des sauvegardes de la nuit, en tâche de fond, pendant que le relais tourne : ici, puis sur le Drive."""
    from . import copies

    def loop() -> None:
        clean_leftovers()
        while True:
            pause = every
            try:
                if auto_due():
                    start_auto()
                    while job().get("etat") == "en_cours":
                        time.sleep(1)
                    if job().get("etat") == "erreur":
                        raise BackupError(job().get("message") or "échec")
            except BackupError as exc:
                log.warning("Sauvegarde automatique : %s", exc)
                pause = RETRY
            except Exception:  # le relais continue quoi qu'il arrive
                log.exception("Sauvegarde automatique")
                pause = RETRY
            try:
                copies.tick()
            except Exception:
                log.exception("Copie sur le Drive")
            time.sleep(pause)

    threading.Thread(target=loop, name="sauvegarde-auto", daemon=True).start()


def estimate(parts) -> int:
    base = store.db_path().parent
    size = 0
    if "relais" in parts:
        size += store.db_path().stat().st_size if store.db_path().exists() else 0
    if "espaces" in parts and (base / "comptes").exists():
        size += sum(p.stat().st_size for p in (base / "comptes").rglob("*") if p.is_file())
    return size


# ------------------------------------------------------------------ la liste
def _manifest(path: Path) -> dict:
    try:
        with zipfile.ZipFile(path) as archive:
            data = json.loads(archive.read("manifest.json"))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as exc:
        raise BackupError(f"Ce n'est pas une sauvegarde de Foulée : {exc}") from None
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise BackupError("Format de sauvegarde inconnu.")
    return data


def listing() -> list[dict]:
    out = []
    for path in sorted(folder().glob("foulee-sauvegarde-*.zip"), reverse=True):
        try:
            data = _manifest(path)
        except BackupError:
            continue
        out.append({"nom": path.name, "taille": path.stat().st_size, "cree_le": data.get("cree_le"),
                    "foulee": data.get("foulee"), "parties": data.get("parties", []), "origine": data.get("origine"),
                    "comptes": len(data.get("comptes", [])), "espaces": len(data.get("espaces", [])),
                    "membres": [{"id": c["id"], "nom": c["nom"], "identifiant": c["identifiant"]}
                                for c in data.get("comptes", []) if any(
                                    e["dossier"] == f"compte-{c['id']}" for e in data.get("espaces", []))]})
    return out


def path_of(name: str) -> Path:
    if not NAME.match(name or ""):
        raise BackupError("Nom de sauvegarde invalide.")
    path = folder() / name
    if not path.exists():
        raise BackupError("Cette sauvegarde n'existe plus.")
    return path


def delete(name: str) -> None:
    path_of(name).unlink()


def receive(chunks, original: str) -> str:
    """Une archive envoyée depuis l'ordinateur de l'administrateur : gardée avec les autres si elle est valable."""
    stem = re.sub(r"[^0-9a-z-]+", "-", Path(original or "").stem.lower()).strip("-")[:60] or "envoyee"
    # une sauvegarde automatique renvoyée depuis l'ordinateur : gardée, celle de la nuit ne l'efface pas
    stem = re.sub(r"-auto(-\d+)?$", "-auto-renvoyee", stem)
    if not stem.startswith("foulee-sauvegarde-"):
        stem = f"foulee-sauvegarde-{stem}"
    target = folder() / f"{stem}.zip"
    if target.exists():
        target = folder() / f"{stem}-{time.strftime('%H%M%S')}.zip"
    temporary = target.with_suffix(".zip.tmp")
    with open(temporary, "wb") as handle:
        for chunk in chunks:
            handle.write(chunk)
    try:
        _manifest(temporary)
    except BackupError:
        temporary.unlink(missing_ok=True)
        raise
    os.chmod(temporary, 0o600)
    os.replace(temporary, target)
    return target.name


# ------------------------------------------------------------------ restaurer
def _version(text: str) -> tuple:
    numbers = re.findall(r"\d+", (text or "0").split("b")[0])
    return tuple(int(n) for n in numbers[:3])


def _safe_member(name: str) -> bool:
    return not (name.startswith(("/", "\\")) or ".." in Path(name).parts or ":" in name)


def restore(name: str, parts, *, accounts=None, passphrase: str | None = None) -> dict:
    """Restaure (dans le fil appelant) ; renvoie ce qui a été fait. `accounts` : les espaces à restaurer (None : tous)."""
    path = path_of(name)
    data = _manifest(path)
    parts = clean_parts(parts)
    missing = [PARTS[p] for p in parts if p not in data.get("parties", [])]
    if missing:
        raise BackupError(f"Cette sauvegarde ne contient pas : {', '.join(missing)}.")
    if _version(data.get("foulee", "0")) > _version(__version__):
        raise BackupError(f"Sauvegarde faite avec Foulée {data.get('foulee')}, plus récent que ce serveur "
                          f"({__version__}) : mets d'abord le serveur à jour.")
    if "secrets" in parts and not passphrase:
        raise BackupError("Le mot de passe des secrets est demandé.")
    base = store.db_path().parent
    done: dict = {"parties": parts, "espaces": 0, "ignores": []}
    with zipfile.ZipFile(path) as archive, tempfile.TemporaryDirectory(prefix="foulee-restauration-") as work:
        work = Path(work)
        names = [n for n in archive.namelist() if _safe_member(n)]
        vault = _open_secrets(archive, passphrase) if "secrets" in parts else None      # avant de rien toucher
        if "relais" in parts:
            _progress("Restauration de la base du relais…")
            archive.extract("relais/relais.db", work)
            src = sqlite3.connect(work / "relais" / "relais.db")
            dst = sqlite3.connect(store.db_path(), timeout=30)
            try:
                src.backup(dst)
            finally:
                dst.close()
                src.close()
            with store.session():        # le schéma d'une sauvegarde plus ancienne se complète ici
                pass
            if "relais/departs.json" in names:
                departs.adopt(archive.read("relais/departs.json").decode("utf-8"))
        if "reglages" in parts:
            meta = json.loads(archive.read("reglages/meta.json"))
            with store.session() as conn:
                # Les réglages comme dans la sauvegarde : un réglage absent alors reprend sa valeur par défaut
                for (key,) in conn.execute("SELECT key FROM meta").fetchall():
                    if key not in VOLATILE_META and key not in meta:
                        conn.execute("DELETE FROM meta WHERE key = ?", (key,))
                for key, value in meta.items():
                    if key not in VOLATILE_META:
                        conn.execute("INSERT INTO meta(key, value) VALUES (?, ?) "
                                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))
        if "relais" in parts or "reglages" in parts:
            service.forget_cache()
            with store.session() as conn:
                service.write_channel(base, service.get(conn).get("canal", ""))
        if "espaces" in parts:
            with store.session() as conn:
                live = {r["id"] for r in conn.execute("SELECT id FROM comptes")}
            wanted = None if accounts is None else {int(a) for a in accounts}
            spaces = sorted({n.split("/")[1] for n in names if n.startswith("espaces/compte-") and n.count("/") >= 2})
            for index, space in enumerate(spaces, 1):
                account_id = int(space.split("-", 1)[1])
                if wanted is not None and account_id not in wanted:
                    continue
                if account_id not in live:
                    done["ignores"].append(account_id)
                    continue
                _progress(f"Espaces des membres : {index} sur {len(spaces)}…", index - 1, len(spaces))
                target = espaces.folder(account_id)
                target.mkdir(parents=True, exist_ok=True)
                for member in (n for n in names if n.startswith(f"espaces/{space}/") and not n.endswith("/")):
                    relative = Path(member).relative_to(f"espaces/{space}")
                    destination = target / relative
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    if destination.suffix == ".db":
                        archive.extract(member, work)
                        src = sqlite3.connect(work / member)
                        dst = sqlite3.connect(destination, timeout=30)
                        try:
                            src.backup(dst)
                        finally:
                            dst.close()
                            src.close()
                    else:
                        with archive.open(member) as source, open(destination, "wb") as out:
                            shutil.copyfileobj(source, out)
                done["espaces"] += 1
        if vault is not None:
            _progress("Restauration des secrets…")
            target = _secrets_dir()
            for file_name, content in vault.items():
                if "/" in file_name or "\\" in file_name or file_name.startswith("."):
                    continue
                path_ = target / file_name
                path_.write_bytes(base64.b64decode(content))
                os.chmod(path_, 0o600)
            done["secrets"] = len(vault)
    if "relais" in parts:
        departs.reapply()
    return done


def start_restore(name: str, parts, *, accounts=None, passphrase: str | None = None) -> dict:
    """Vérifie, fait une sauvegarde de sécurité de ce qui va être remplacé, passe le service en maintenance le temps
    de restaurer, puis le remet comme il était."""
    data = _manifest(path_of(name))
    parts = clean_parts(parts)
    missing = [PARTS[p] for p in parts if p not in data.get("parties", [])]
    if missing:
        raise BackupError(f"Cette sauvegarde ne contient pas : {', '.join(missing)}.")
    if "secrets" in parts and not passphrase:
        raise BackupError("Le mot de passe des secrets est demandé.")
    if "secrets" in parts:
        with zipfile.ZipFile(path_of(name)) as archive:
            _open_secrets(archive, passphrase)      # mauvais mot de passe : refus tout de suite

    def work():
        _progress("Sauvegarde de sécurité de l'état actuel…")
        safety_parts = [p for p in parts if p != "secrets" or passphrase]
        safety = create(safety_parts, passphrase if "secrets" in safety_parts else None, origin="securite")
        with store.session() as conn:
            was = service.get(conn).get("maintenance", False)
            service.update(conn, {"maintenance": True})
        try:
            result = restore(name, parts, accounts=accounts, passphrase=passphrase)
        finally:
            with store.session() as conn:
                service.update(conn, {"maintenance": was})
        ignored = result["ignores"]
        what = ", ".join(PARTS[p] for p in parts)
        if "espaces" in parts:
            what += f", {result['espaces']} espace(s)"
        message = f"Restauration terminée ({what}). Sauvegarde de sécurité : {safety.name}."
        if ignored:
            message += f" Espaces ignorés (comptes absents) : {', '.join(str(i) for i in ignored)}."
        return {"message": message, "securite": safety.name}
    return _start("restauration", work)


def new_secret_hint() -> str:
    """Une suggestion de mot de passe pour les secrets (la page la propose)."""
    return "-".join(_secrets.token_hex(3) for _ in range(4))
