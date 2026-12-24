"""Les zones du coureur : le mur que ses parcours ne franchissent pas. La première se déduit de ses sorties ; il la corrige,
en dessine d'autres, y interdit des secteurs, et retire un chemin d'un geste (« Ne plus passer ici »)."""
from __future__ import annotations

import json
import math
import secrets
import sqlite3
from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Any

from .. import db
from . import geo
from .fraicheur import KEPT_DAYS, ON_FOOT, place
from .moteur import ParcoursError

MAX_ZONES, MAX_CORNERS, MAX_AREAS, MAX_AVOIDED = 12, 60, 12, 200
WIDEST_M, SMALLEST_KM2 = 60_000, 0.1
TILE_M = 250                 # le grain de la zone habituelle
REACH_M = 15_000             # une sortie plus loin que ça de chez soi est une autre zone
SIMPLE = 12                  # au-delà, le contour se corrige mal à la main


def _point(raw: Any) -> list[float]:
    try:
        lat, lon = float(raw[0]), float(raw[1])
    except (TypeError, ValueError, IndexError, KeyError):
        raise ParcoursError("Un point de la carte est illisible : recommence le dessin.") from None
    if not (-85 <= lat <= 85 and -180 <= lon <= 180):
        raise ParcoursError("Un point de la carte est illisible : recommence le dessin.")
    return [round(lat, 6), round(lon, 6)]


def clean_outline(raw: Any, what: str = "La zone") -> list[list[float]]:
    if not isinstance(raw, list) or len(raw) < 3:
        raise ParcoursError(f"{what} doit avoir au moins trois coins : pose-les en touchant la carte.")
    if len(raw) > MAX_CORNERS:
        raise ParcoursError(f"{what} a trop de coins ({MAX_CORNERS} au plus) : enlèves-en quelques-uns.")
    outline = [_point(p) for p in raw]
    if geo.self_crossing(outline):
        raise ParcoursError(f"{what} se croise elle-même : déplace un coin pour que le contour ne se coupe pas."
                            if what == "La zone" else f"{what} se croise lui-même : déplace un de ses coins.")
    return outline


def clean(raw: Any) -> dict:
    if not isinstance(raw, dict):
        raise ParcoursError("Cette zone est illisible : recommence le dessin.")
    outline = clean_outline(raw.get("contour"))
    south, west, north, east = geo.bounds(outline)
    if max(geo.metres((south, west), (north, west)), geo.metres((south, west), (south, east))) > WIDEST_M:
        raise ParcoursError("La zone est trop grande : 60 km de large au plus. Fais-en plutôt deux.")
    if geo.area_km2(outline) < SMALLEST_KM2:
        raise ParcoursError("La zone est trop petite pour y courir : écarte ses coins.")
    areas = raw.get("interdits") or []
    if not isinstance(areas, list) or len(areas) > MAX_AREAS:
        raise ParcoursError(f"{MAX_AREAS} secteurs à éviter au plus.")
    start = _point(raw["depart"]) if raw.get("depart") else None
    if start and not geo.inside(start, outline):
        raise ParcoursError("Le départ habituel est en dehors de la zone : déplace-le, ou agrandis la zone.")
    return {"nom": (str(raw.get("nom") or "").strip() or "Ma zone")[:40], "contour": outline, "depart": start,
            "interdits": [clean_outline(a, "Un secteur à éviter") for a in areas]}


def _row(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "nom": row["nom"], "contour": json.loads(row["contour"]),
            "depart": json.loads(row["depart"]) if row["depart"] else None, "interdits": json.loads(row["interdits"])}


def liste(conn: sqlite3.Connection) -> list[dict]:
    return [_row(r) for r in conn.execute("SELECT * FROM parcours_zones ORDER BY cree_le, id")]


def save(conn: sqlite3.Connection, raw: Any) -> dict:
    zone = clean(raw)
    ident = str(raw.get("id") or "")
    old = conn.execute("SELECT id FROM parcours_zones WHERE id = ?", (ident,)).fetchone()
    now = db.now_iso()
    if old is None:
        if conn.execute("SELECT COUNT(*) FROM parcours_zones").fetchone()[0] >= MAX_ZONES:
            raise ParcoursError(f"{MAX_ZONES} zones au plus : supprime celles qui ne servent plus.")
        ident = "z" + secrets.token_hex(5)
        conn.execute("INSERT INTO parcours_zones(id, nom, contour, depart, interdits, cree_le, modifie_le) "
                     "VALUES (?,?,?,?,?,?,?)", (ident, zone["nom"], json.dumps(zone["contour"]),
                                                json.dumps(zone["depart"]) if zone["depart"] else None,
                                                json.dumps(zone["interdits"]), now, now))
    else:
        conn.execute("UPDATE parcours_zones SET nom = ?, contour = ?, depart = ?, interdits = ?, modifie_le = ? WHERE id = ?",
                     (zone["nom"], json.dumps(zone["contour"]), json.dumps(zone["depart"]) if zone["depart"] else None,
                      json.dumps(zone["interdits"]), now, ident))
    return {"id": ident, **zone}


def delete(conn: sqlite3.Connection, ident: str) -> None:
    conn.execute("DELETE FROM parcours_zones WHERE id = ?", (ident,))


# ------------------------------------------------------------------ « Ne plus passer ici »
def avoided(conn: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT id, lat, lon, cree_le FROM parcours_evites ORDER BY cree_le, id")]


def avoid(conn: sqlite3.Connection, lat: Any, lon: Any) -> dict:
    point = _point([lat, lon])
    places = avoided(conn)
    for known in places:
        if geo.metres((known["lat"], known["lon"]), point) < 10:
            return known
    if len(places) >= MAX_AVOIDED:
        raise ParcoursError(f"{MAX_AVOIDED} endroits à éviter au plus : enlèves-en, ou interdis tout un secteur dans ta zone.")
    ident = "e" + secrets.token_hex(5)
    conn.execute("INSERT INTO parcours_evites(id, lat, lon, cree_le) VALUES (?,?,?,?)", (ident, *point, db.now_iso()))
    return {"id": ident, "lat": point[0], "lon": point[1]}


def allow(conn: sqlite3.Connection, ident: str) -> None:
    conn.execute("DELETE FROM parcours_evites WHERE id = ?", (ident,))


# ------------------------------------------------------------------ la zone habituelle
def usual_start(conn: sqlite3.Connection, today: date) -> list[float] | None:
    """Le départ le plus fréquent de l'année (à 500 m près), au milieu de ceux de ce coin-là."""
    marks = ",".join("?" * len(ON_FOOT))
    rows = conn.execute(f"SELECT start_lat, start_lon FROM activities WHERE sport IN ({marks}) AND start_lat IS NOT NULL "
                        f"AND start_lon IS NOT NULL AND date >= ?",
                        (*ON_FOOT, (today - timedelta(days=KEPT_DAYS)).isoformat())).fetchall()
    if not rows:
        return None
    groups = defaultdict(list)
    for r in rows:
        groups[round(r["start_lat"] * 200), round(r["start_lon"] * 140)].append((r["start_lat"], r["start_lon"]))
    best = max(groups.values(), key=len)
    middle = len(best) // 2
    return [round(sorted(p[0] for p in best)[middle], 5), round(sorted(p[1] for p in best)[middle], 5)]


def _outline(tiles: set[tuple[int, int]]) -> list[tuple[int, int]]:
    """Le tour d'un paquet de carreaux : leurs bords extérieurs, mis bout à bout (le plus long tour : pas les trous)."""
    edges: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
    for r, c in tiles:
        for a, b, near in (((r, c), (r, c + 1), (r - 1, c)), ((r, c + 1), (r + 1, c + 1), (r, c + 1)),
                           ((r + 1, c + 1), (r + 1, c), (r + 1, c)), ((r + 1, c), (r, c), (r, c - 1))):
            if near not in tiles:
                edges[a].append(b)
    best: list = []
    while edges:
        start = next(iter(edges))
        ring, at = [start], start
        while True:
            ends = edges[at]
            to = ends.pop()
            if not ends:
                del edges[at]
            if to == start:
                break
            ring.append(to)
            at = to
        if len(ring) > len(best):
            best = ring
    return best


def _around(tiles: set[tuple[int, int]]) -> set[tuple[int, int]]:
    return {(r + dr, c + dc) for r, c in tiles for dr in (-1, 0, 1) for dc in (-1, 0, 1)}


def habitual(conn: sqlite3.Connection, today: date | None = None) -> dict | None:
    """La zone où il court d'habitude : là où il est passé au moins deux jours différents dans l'année, d'un seul tenant
    autour de son départ. ``contour`` None : pas assez de traces, il la dessine. None : aucune sortie localisée."""
    today = today or date.today()
    start = usual_start(conn, today)
    if start is None:
        return None
    kx = geo.M_LAT * math.cos(math.radians(start[0]))
    tile = lambda p: (math.floor((p[0] - start[0]) * geo.M_LAT / TILE_M), math.floor((p[1] - start[1]) * kx / TILE_M))  # noqa: E731
    days: Counter = Counter()
    for row in conn.execute("SELECT cellule, jour FROM parcours_cases WHERE jour >= ? GROUP BY cellule, jour",
                            ((today - timedelta(days=KEPT_DAYS)).isoformat(),)):
        point = place(row["cellule"])
        if geo.metres(point, start) <= REACH_M:
            days[tile(point), row["jour"]] += 1
    seen = Counter(t for t, _ in days)
    known = {t for t, n in seen.items() if n >= 2}
    empty = {"nom": "Ma zone", "contour": None, "depart": start, "interdits": []}
    if len(known) < 3:
        return empty
    wide = _around(known)
    # d'un seul tenant autour du départ : la sortie de vacances est une autre zone
    todo, whole = [t for t in wide if max(abs(t[0]), abs(t[1])) <= 2], set()
    while todo:
        t = todo.pop()
        if t in whole:
            continue
        whole.add(t)
        todo += [n for n in ((t[0] + 1, t[1]), (t[0] - 1, t[1]), (t[0], t[1] + 1), (t[0], t[1] - 1)) if n in wide]
    ring = _outline(whole) if whole else []
    if len(ring) < 4:
        return empty
    points = [(start[0] + r * TILE_M / geo.M_LAT, start[1] + c * TILE_M / kx) for r, c in ring]
    tolerance = 120.0
    while True:  # de moins en moins de coins, jusqu'à ce que le contour se corrige bien à la main
        simple = geo.simplify([*points, points[0]], tolerance)[:-1]
        if len(simple) <= SIMPLE or tolerance > 1500:
            break
        tolerance *= 1.25
    if len(simple) < 3 or geo.self_crossing(simple) or not geo.inside(start, simple):
        return empty
    return {**empty, "contour": [[round(a, 5), round(b, 5)] for a, b in simple]}
