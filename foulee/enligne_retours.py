"""« Un bug, une idée ? » dans Foulée en ligne : le membre écrit et joint ses captures, l'administrateur les lit et répond
de sa page (/admin, « Retours »), le membre voit la réponse ici. Personne d'autre ne les lit. Les captures, qui montrent
souvent des données de santé, s'effacent un mois après la réponse, et tout s'efface avec le compte.

La version installée, elle, passe toujours par GitHub (retours.py) : elle n'a ni compte ni serveur."""

from __future__ import annotations

import base64
import binascii
import io
import logging
import re
import shutil
import sqlite3
import threading
import time
from datetime import timedelta
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Request, Response

from .enligne_compte import _admin, _need
from .relais import notifs, store

log = logging.getLogger("foulee.enligne")

KINDS = {"bug": "un bug", "idee": "une idée", "question": "une question"}
STATES = ("recu", "prevu", "corrige")
MAX_SHOTS = 5
MAX_SHOT = 4_000_000        # le navigateur réduit déjà chaque capture : au-delà, ce n'est pas la nôtre
MAX_BODY = 30_000_000
MAX_SIDE = 2000             # assez pour lire le texte d'une capture de téléphone
PER_DAY = 10
KEEP_DAYS = 30


# ------------------------------------------------------------------ les captures
def folder(account_id: int) -> Path:
    return store.db_path().parent / "retours" / f"compte-{int(account_id)}"


def _files(row: sqlite3.Row) -> list[Path]:
    return [folder(row["compte_id"]) / f"{row['id']}-{n}.jpg" for n in range(1, row["captures"] + 1)]


def _picture(value: Any) -> bytes:
    """Une capture envoyée par le navigateur, réenregistrée : ce qui n'est pas une image ne passe pas, et ce qu'une photo
    dit du lieu et de l'appareil disparaît."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    found = re.fullmatch(r"data:image/(?:png|jpeg|webp);base64,([A-Za-z0-9+/=]+)", value) if isinstance(value, str) else None
    if not found or len(found.group(1)) > MAX_SHOT * 4 / 3:
        raise store.RelayError("Une des captures n'est pas une image, ou elle est trop lourde.")
    try:
        with Image.open(io.BytesIO(base64.b64decode(found.group(1), validate=True)), formats=("PNG", "JPEG", "WEBP")) as image:
            if max(image.size) > 12_000:
                raise store.RelayError("Une des captures est trop grande : recadre-la.")
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail((MAX_SIDE, MAX_SIDE))
            out = io.BytesIO()
            image.save(out, "JPEG", quality=85, optimize=True)
    except (UnidentifiedImageError, OSError, ValueError, binascii.Error, Image.DecompressionBombError) as exc:
        if isinstance(exc, store.RelayError):
            raise
        raise store.RelayError("Une des captures n'est pas une image lisible (PNG, JPEG ou WebP).") from None
    return out.getvalue()


def erase(account_id: int) -> None:
    """Avec le compte : ses captures (ses messages partent de la base avec lui)."""
    shutil.rmtree(folder(account_id), ignore_errors=True)


def purge() -> int:
    """Les captures des messages réglés depuis un mois ; le nombre de messages allégés."""
    limit = (store.local_now() - timedelta(days=KEEP_DAYS)).replace(microsecond=0).isoformat(sep=" ")
    with store.session() as conn:
        rows = conn.execute("SELECT * FROM retours WHERE captures > 0 AND repondu_le < ? AND (reponse IS NOT NULL OR "
                            "statut = 'corrige')", (limit,)).fetchall()
        for row in rows:
            for path in _files(row):
                path.unlink(missing_ok=True)
            conn.execute("UPDATE retours SET captures = 0 WHERE id = ?", (row["id"],))
    return len(rows)


def start_ticker() -> None:
    def loop() -> None:
        while True:
            try:
                purge()
            except Exception:                        # le serveur continue quoi qu'il arrive
                log.exception("Effacement des captures des retours")
            time.sleep(6 * 3600)

    threading.Thread(target=loop, name="retours", daemon=True).start()


# ------------------------------------------------------------------ les messages
def _text(payload: dict, key: str, least: int, most: int, what: str, *, one_line: bool = False) -> str:
    text = str(payload.get(key) or "").strip()
    text = " ".join(text.split()) if one_line else text
    if len(text) < least:
        raise store.RelayError(f"Il manque {what}.")
    if len(text) > most:
        raise store.RelayError(f"Trop long : {most} caractères au plus.")
    return text


def create(conn: sqlite3.Connection, account: dict, payload: dict) -> int:
    kind = payload.get("genre")
    if kind not in KINDS:
        raise store.RelayError("Dis d'abord si c'est un bug, une idée ou une question.")
    title = _text(payload, "titre", 5, 120, "un titre (5 caractères au moins)", one_line=True)
    message = _text(payload, "message", 10, 6000, "quelques mots dans le message")
    infos = str(payload.get("infos") or "").strip()[:1500]
    shots = payload.get("captures") or []
    if not isinstance(shots, list) or len(shots) > MAX_SHOTS:
        raise store.RelayError(f"{MAX_SHOTS} captures au plus.")
    since = (store.local_now() - timedelta(days=1)).replace(microsecond=0).isoformat(sep=" ")
    if conn.execute("SELECT COUNT(*) FROM retours WHERE compte_id = ? AND cree_le > ?",
                    (account["id"], since)).fetchone()[0] >= PER_DAY:
        raise store.RelayError(f"Déjà {PER_DAY} messages aujourd'hui : garde la suite pour demain, ou regroupe-les.")
    pictures = [_picture(shot) for shot in shots]
    row_id = conn.execute("INSERT INTO retours(compte_id, genre, titre, message, infos, captures, cree_le) VALUES (?,?,?,?,?,?,?)",
                          (account["id"], kind, title, message, infos, len(pictures), store.now())).lastrowid
    if pictures:
        folder(account["id"]).mkdir(parents=True, exist_ok=True)
        for n, data in enumerate(pictures, 1):
            (folder(account["id"]) / f"{row_id}-{n}.jpg").write_bytes(data)
    # Le titre seulement : le message, et ses données de santé s'il y en a, ne passent pas par une boîte mail
    admins = [r["id"] for r in conn.execute("SELECT id FROM comptes WHERE admin = 1 AND actif = 1 AND id != ?", (account["id"],))]
    notifs.notify(conn, admins, "retour", f"Foulée : {KINDS[kind]}, par {account['nom']}", title, "Un membre t'écrit.")
    return row_id


def _item(row: sqlite3.Row) -> dict:
    # la sauvegarde du serveur ne garde pas les captures : après une remise en place, elles n'y sont plus
    shots = row["captures"] if all(path.exists() for path in _files(row)) else 0
    return {"id": row["id"], "genre": row["genre"], "titre": row["titre"], "message": row["message"], "infos": row["infos"],
            "captures": shots, "statut": row["statut"], "reponse": row["reponse"], "cree_le": row["cree_le"],
            "repondu_le": row["repondu_le"], "nouveau": bool(row["repondu_le"] and not row["lu_le"])}


def of(conn: sqlite3.Connection, account_id: int) -> list[dict]:
    return [_item(r) for r in conn.execute("SELECT * FROM retours WHERE compte_id = ? ORDER BY id DESC", (account_id,))]


def everything(conn: sqlite3.Connection) -> list[dict]:
    """Pour l'administrateur : ceux qui attendent d'abord, les plus récents en tête."""
    rows = conn.execute("SELECT r.*, c.nom, c.identifiant FROM retours r JOIN comptes c ON c.id = r.compte_id "
                        "ORDER BY r.repondu_le IS NOT NULL, r.id DESC").fetchall()
    return [{**_item(r), "compte": {"id": r["compte_id"], "nom": r["nom"], "identifiant": r["identifiant"]}} for r in rows]


def news(conn: sqlite3.Connection, account: sqlite3.Row) -> dict:
    """Les pastilles : les réponses que le membre n'a pas lues, et pour l'administrateur les messages sans réponse."""
    def count(where: str, *args) -> int:
        return conn.execute(f"SELECT COUNT(*) FROM retours WHERE {where}", args).fetchone()[0]

    out = {"non_lus": count("compte_id = ? AND repondu_le IS NOT NULL AND lu_le IS NULL", account["id"])}
    return {**out, "a_lire": count("repondu_le IS NULL")} if account["admin"] else out


def answer(conn: sqlite3.Connection, row: sqlite3.Row, payload: dict) -> None:
    state = payload.get("statut", row["statut"])
    if state not in STATES:
        raise store.RelayError("Reçu, prévu ou corrigé.")
    text = str(payload.get("reponse", row["reponse"]) or "").strip() or None
    if text and len(text) > 4000:
        raise store.RelayError("Réponse trop longue : 4 000 caractères au plus.")
    if (state, text) == (row["statut"], row["reponse"]):
        return
    conn.execute("UPDATE retours SET statut = ?, reponse = ?, repondu_le = ?, lu_le = NULL WHERE id = ?",
                 (state, text, store.now(), row["id"]))
    notifs.notify(conn, [row["compte_id"]], "retour_reponse", "Foulée : du nouveau sur ton message", f"« {row['titre']} »",
                  "Du nouveau sur ton message.")


def install(app: FastAPI) -> None:
    def refuse(exc: store.RelayError) -> HTTPException:
        return HTTPException(400, str(exc))

    def one(conn: sqlite3.Connection, item_id: int) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM retours WHERE id = ?", (item_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Message introuvable.")
        return row

    def drop(conn: sqlite3.Connection, row: sqlite3.Row) -> None:
        for path in _files(row):
            path.unlink(missing_ok=True)
        conn.execute("DELETE FROM retours WHERE id = ?", (row["id"],))

    @app.get("/api/en-ligne/retours")
    def mine(request: Request) -> dict:
        account = _need(request)
        with store.session() as conn:
            return {"retours": of(conn, account["id"])}

    @app.post("/api/en-ligne/retours")
    def write(request: Request, payload: dict = Body(...)) -> dict:  # noqa: B008
        account = _need(request)
        size = request.headers.get("content-length") or "0"
        if size.isdigit() and int(size) > MAX_BODY:
            raise HTTPException(413, "Tes captures sont trop lourdes : envoies-en moins.")
        with store.session() as conn:
            try:
                create(conn, account, payload)
            except store.RelayError as exc:
                raise refuse(exc) from None
            return {"retours": of(conn, account["id"])}

    @app.put("/api/en-ligne/retours/lus")
    def seen(request: Request) -> dict:
        account = _need(request)
        with store.session() as conn:
            conn.execute("UPDATE retours SET lu_le = ? WHERE compte_id = ? AND repondu_le IS NOT NULL AND lu_le IS NULL",
                         (store.now(), account["id"]))
        return {"ok": True}

    @app.delete("/api/en-ligne/retours/{item_id}")
    def forget(request: Request, item_id: int) -> dict:
        account = _need(request)
        with store.session() as conn:
            row = one(conn, item_id)
            if row["compte_id"] != account["id"]:
                raise HTTPException(404, "Message introuvable.")
            drop(conn, row)
            return {"retours": of(conn, account["id"])}

    @app.get("/api/en-ligne/retours/{item_id}/captures/{number}")
    def shot(request: Request, item_id: int, number: int) -> Response:
        account = _need(request)
        with store.session() as conn:
            row = one(conn, item_id)
        if row["compte_id"] != account["id"]:
            if not account.get("admin"):
                raise HTTPException(404, "Message introuvable.")
            _admin(request)                          # celle d'un membre : seulement depuis l'administration, code donné
        files = _files(row)
        if not 1 <= number <= len(files) or not files[number - 1].exists():
            raise HTTPException(404, "Capture introuvable.")
        return Response(files[number - 1].read_bytes(), media_type="image/jpeg",
                        headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"})

    @app.get("/api/en-ligne/admin/retours")
    def admin_list(request: Request) -> dict:
        _admin(request)
        with store.session() as conn:
            return {"retours": everything(conn)}

    @app.put("/api/en-ligne/admin/retours/{item_id}")
    def admin_answer(request: Request, item_id: int, payload: dict = Body(...)) -> dict:  # noqa: B008
        _admin(request)
        with store.session() as conn:
            try:
                answer(conn, one(conn, item_id), payload)
            except store.RelayError as exc:
                raise refuse(exc) from None
            return {"retours": everything(conn)}

    @app.delete("/api/en-ligne/admin/retours/{item_id}")
    def admin_forget(request: Request, item_id: int) -> dict:
        _admin(request)
        with store.session() as conn:
            drop(conn, one(conn, item_id))
            return {"retours": everything(conn)}
