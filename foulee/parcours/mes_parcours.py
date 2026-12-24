"""Mes parcours : ceux que le coureur garde, avec un nom, une note et une étoile ; et le fichier GPX."""
from __future__ import annotations

import json
import re
import secrets
import sqlite3
from typing import Any
from xml.sax.saxutils import escape

from .. import db
from .moteur import ParcoursError, Trace

MAX_ROUTES, MAX_POINTS = 300, 20_000


def read_trace(raw: Any) -> Trace:
    """Le tracé qu'envoie la page, contrôlé point par point."""
    wrong = ParcoursError("Ce parcours est illisible : recharge la page et recommence.")
    points, sol = (raw.get("points"), raw.get("sol")) if isinstance(raw, dict) else (None, None)
    if not isinstance(points, list) or not isinstance(sol, str) or not 2 <= len(points) <= MAX_POINTS \
            or len(sol) != len(points) - 1 or not re.fullmatch(r"[crgi]+", sol):
        raise wrong
    out = []
    try:
        for p in points:
            lat, lon = float(p[0]), float(p[1])
            alt = float(p[2]) if len(p) > 2 and p[2] is not None else None
            if not (-85 <= lat <= 85 and -180 <= lon <= 180) or (alt is not None and not -500 <= alt <= 9000):
                raise wrong
            out.append((round(lat, 6), round(lon, 6), None if alt is None else round(alt, 1)))
    except (TypeError, ValueError, IndexError):
        raise wrong from None
    trace = Trace(out, sol)
    if not 100 <= trace.mesures()["distance_m"] <= 200_000:
        raise ParcoursError("Un parcours fait entre 100 m et 200 km.")
    return trace


def _row(row: sqlite3.Row, points: bool = False) -> dict:
    item = {"id": row["id"], "nom": row["nom"], "note": row["note"] or "", "favori": bool(row["favori"]),
            "mesures": json.loads(row["mesures"]), "date_prevue": row["date_prevue"], "seance": row["seance"],
            "envoi": json.loads(row["envoi"]) if row["envoi"] else None, "cree_le": row["cree_le"]}
    if points:
        item.update(points=json.loads(row["points"]), sol=row["sol"])
    return item


def liste(conn: sqlite3.Connection) -> list[dict]:
    return [_row(r) for r in conn.execute("SELECT * FROM parcours ORDER BY cree_le DESC, id")]


def get(conn: sqlite3.Connection, ident: str) -> dict:
    row = conn.execute("SELECT * FROM parcours WHERE id = ?", (ident,)).fetchone()
    if row is None:
        raise ParcoursError("Ce parcours n'est plus dans ta liste.")
    return _row(row, points=True)


def save(conn: sqlite3.Connection, raw: Any) -> dict:
    """Enregistre un nouveau parcours, ou ce qui change dans un parcours gardé (son nom, sa note, son étoile, son tracé)."""
    if not isinstance(raw, dict):
        raise ParcoursError("Ce parcours est illisible : recharge la page et recommence.")
    now = db.now_iso()
    old = get(conn, str(raw["id"])) if raw.get("id") else None
    name = str(raw["nom"] if "nom" in raw else (old or {}).get("nom") or "").strip()[:80]
    if not name:
        raise ParcoursError("Donne un nom à ton parcours.")
    note = str(raw["note"] if "note" in raw else (old or {}).get("note") or "").strip()[:1000]
    star = bool(raw["favori"] if "favori" in raw else (old or {}).get("favori"))
    if old and "points" not in raw:
        conn.execute("UPDATE parcours SET nom = ?, note = ?, favori = ?, modifie_le = ? WHERE id = ?",
                     (name, note, star, now, old["id"]))
        return get(conn, old["id"])
    trace = read_trace(raw)
    values = (name, note, star, json.dumps(trace.points), trace.sol, json.dumps(trace.mesures()), now)
    if old:
        conn.execute("UPDATE parcours SET nom = ?, note = ?, favori = ?, points = ?, sol = ?, mesures = ?, modifie_le = ? "
                     "WHERE id = ?", (*values, old["id"]))
        return get(conn, old["id"])
    if conn.execute("SELECT COUNT(*) FROM parcours").fetchone()[0] >= MAX_ROUTES:
        raise ParcoursError(f"{MAX_ROUTES} parcours au plus : supprime ceux qui ne servent plus.")
    ident = "p" + secrets.token_hex(6)
    conn.execute("INSERT INTO parcours(nom, note, favori, points, sol, mesures, modifie_le, cree_le, id) "
                 "VALUES (?,?,?,?,?,?,?,?,?)", (*values, now, ident))
    return get(conn, ident)


def delete(conn: sqlite3.Connection, ident: str) -> None:
    conn.execute("DELETE FROM parcours WHERE id = ?", (ident,))


def gpx(trace: Trace, name: str) -> str:
    rows = "\n".join(f'      <trkpt lat="{lat}" lon="{lon}">' + (f"<ele>{alt}</ele>" if alt is not None else "") + "</trkpt>"
                     for lat, lon, alt in trace.points)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<gpx version="1.1" creator="Foulée" xmlns="http://www.topografix.com/GPX/1/1">\n'
            f"  <metadata><name>{escape(name)}</name>"
            '<copyright author="OpenStreetMap contributors"><license>https://www.openstreetmap.org/copyright</license>'
            "</copyright></metadata>\n"
            f"  <trk><name>{escape(name)}</name><type>running</type><trkseg>\n{rows}\n  </trkseg></trk>\n</gpx>\n")


def file_name(name: str, ext: str) -> str:
    """Un nom de fichier qu'aucun ordinateur ne refuse."""
    clean = re.sub(r"\s+", " ", re.sub(r"[^\w .-]", " ", name)).strip(" .")
    return f"{(clean or 'parcours')[:60]}.{ext}"
