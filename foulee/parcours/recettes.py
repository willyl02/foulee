"""Mes lieux et mes recettes : les départs qui ont un nom (Maison, Club), et des réglages gardés sous un nom (« Footing du
mardi »), pour ne les faire qu'une fois."""
from __future__ import annotations

import json
import secrets
import sqlite3
from typing import Any

from .. import db
from . import zones
from .moteur import ParcoursError

MAX_PLACES, MAX_RECIPES = 20, 20
# Ce qu'une recette ne garde pas d'office : d'où l'on part. « Toujours depuis ce départ » l'y ajoute
START = ("zone_id", "depart", "depart_nom", "arrivee", "arrivee_nom", "passages")


def _name(raw: Any, what: str) -> str:
    name = " ".join(str((raw or {}).get("nom") or "").split())[:40] if isinstance(raw, dict) else ""
    if not name:
        raise ParcoursError(f"Donne un nom à {what}.")
    return name


def _keep(conn: sqlite3.Connection, table: str, limit: int, raw: dict, values: dict, too_many: str) -> str:
    """Crée la ligne, ou remplace celle du même nom : « Footing du mardi » ne se garde pas deux fois."""
    old = conn.execute(f"SELECT id FROM {table} WHERE id = ? OR nom = ? COLLATE NOCASE", (str(raw.get("id") or ""), values["nom"])).fetchone()
    if old is None and conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] >= limit:
        raise ParcoursError(too_many)
    ident = old["id"] if old else table.split("_")[1][0] + secrets.token_hex(5)    # l… un lieu, r… une recette
    if old:
        conn.execute(f"DELETE FROM {table} WHERE id = ? OR nom = ? COLLATE NOCASE", (ident, values["nom"]))
    names = ", ".join(values)
    conn.execute(f"INSERT INTO {table}(id, cree_le, {names}) VALUES (?, ?, {', '.join('?' * len(values))})",
                 (ident, db.now_iso(), *values.values()))
    return ident


# ------------------------------------------------------------------ mes lieux
def lieux(conn: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT id, nom, lat, lon FROM parcours_lieux ORDER BY nom COLLATE NOCASE")]


def garder_lieu(conn: sqlite3.Connection, raw: Any) -> list[dict]:
    name = _name(raw, "ce lieu")
    lat, lon = zones._point([raw.get("lat"), raw.get("lon")])
    _keep(conn, "parcours_lieux", MAX_PLACES, raw, {"nom": name, "lat": lat, "lon": lon},
          f"{MAX_PLACES} lieux au plus : enlèves-en un.")
    return lieux(conn)


def enlever_lieu(conn: sqlite3.Connection, ident: str) -> list[dict]:
    conn.execute("DELETE FROM parcours_lieux WHERE id = ?", (ident,))
    return lieux(conn)


# ------------------------------------------------------------------ mes recettes
def recettes(conn: sqlite3.Connection) -> list[dict]:
    return [{"id": r["id"], "nom": r["nom"], "reglages": json.loads(r["reglages"])}
            for r in conn.execute("SELECT * FROM parcours_recettes ORDER BY nom COLLATE NOCASE")]


def garder_recette(conn: sqlite3.Connection, raw: Any) -> list[dict]:
    from .page import KEPT                           # ici : page.py se sert déjà de ce module

    name = _name(raw, "cette recette")
    values = raw.get("reglages")
    kept = {k: values[k] for k in KEPT if k in values and (raw.get("depart") is True or k not in START)} \
        if isinstance(values, dict) else {}
    text = json.dumps(kept, ensure_ascii=False)
    if not kept or len(text) > 4000:
        raise ParcoursError("Ces réglages sont illisibles : recharge la page et recommence.")
    _keep(conn, "parcours_recettes", MAX_RECIPES, raw, {"nom": name, "reglages": text},
          f"{MAX_RECIPES} recettes au plus : enlèves-en une.")
    return recettes(conn)


def enlever_recette(conn: sqlite3.Connection, ident: str) -> list[dict]:
    conn.execute("DELETE FROM parcours_recettes WHERE id = ?", (ident,))
    return recettes(conn)
