"""Un parcours venu d'ailleurs : le fichier GPX d'une course ou d'un ami, ou l'une de ses propres sorties.

Un tracé GPS ne dit ni le sol, ni les carrefours, et ses points zigzaguent. On le suit donc bout par bout sur la carte : là où
une voie l'épouse, c'est elle qu'on garde (son sol, son altitude) ; ailleurs, le tracé reste tel quel, au sol inconnu."""
from __future__ import annotations

import math
import sqlite3
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from xml.etree import ElementTree

from .. import fitfile
from . import geo, voies
from .moteur import Couts, MoteurArrete, ParcoursError, PasDeChemin, Trace

MAX_FILE = 12_000_000        # un ultra à un point par seconde tient dedans
MAX_POINTS = 200_000
LONGEST_M, SHORTEST_M = 200_000, 100
LEG_M, SMALL_M = 250.0, 60.0  # on suit la carte par bouts de 250 m, recoupés jusqu'à 60 m quand elle ne colle pas
NEAR_M = 25.0                # l'écart ordinaire d'une montre ; au-delà, c'est une autre voie
SPUR_M = 40.0                # un crochet de moins de 40 m, aller et retour, est une erreur du GPS
STRAIGHT_M = 0.6             # un point ajouté par la coupe est sur la voie, à l'arrondi près
STILL_M = 4.0                # à l'arrêt, la montre fait des pelotes
LIMIT_S = 15
FOLLOW = Couts(grand=1.0)    # il y est passé : toutes les voies se valent, la plus courte est la sienne

Points = list[tuple[float, float, float | None]]


# ------------------------------------------------------------------ d'où il vient
def _number(text: str | None) -> float | None:
    try:
        return float(text) if text else None
    except ValueError:
        return None


def lire_gpx(text: str) -> tuple[str, Points]:
    """Le nom et les points d'un fichier GPX : sa trace la plus longue, à défaut sa route."""
    wrong = ParcoursError("Je ne lis pas ce fichier : il me faut un GPX avec un tracé (celui d'un site de course, de Garmin "
                          "Connect, d'une autre appli…).")
    if not isinstance(text, str) or len(text) > MAX_FILE:
        raise ParcoursError("Ce fichier est trop gros pour un parcours.") if isinstance(text, str) else wrong
    # un GPX n'a jamais besoin d'entités : en refuser d'office ferme la porte aux fichiers piégés
    if "<!DOCTYPE" in text[:200_000].upper() or "<!ENTITY" in text.upper():
        raise wrong
    try:
        root = ElementTree.fromstring(text.lstrip("\ufeff \r\n\t").encode("utf-8"))
    except (ElementTree.ParseError, ValueError):
        raise wrong from None
    local = lambda el: el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""  # noqa: E731
    if local(root) != "gpx":
        raise wrong
    best: tuple[str, Points] = "", []
    for kind, point in (("trk", "trkpt"), ("rte", "rtept")):
        for line in (el for el in root if local(el) == kind):
            found: Points = []
            for el in line.iter():
                if local(el) != point or len(found) >= MAX_POINTS:
                    continue
                lat, lon = _number(el.get("lat")), _number(el.get("lon"))
                if lat is None or lon is None or not (-85 <= lat <= 85 and -180 <= lon <= 180):
                    continue
                alt = _number(next((x.text for x in el if local(x) == "ele"), None))
                found.append((lat, lon, alt if alt is not None and -500 <= alt <= 9000 else None))
            if len(found) > len(best[1]):
                best = next((x.text or "" for x in line if local(x) == "name"), ""), found
        if best[1]:
            break
    if len(best[1]) < 2:
        raise wrong
    name = best[0] or next((x.text or "" for el in root if local(el) == "metadata" for x in el if local(x) == "name"), "")
    return " ".join(name.split())[:80], best[1]


def lire_sortie(conn: sqlite3.Connection, ident: str) -> tuple[str, Points]:
    """Le tracé d'une de ses séances."""
    row = conn.execute("SELECT a.name, a.date, s.payload FROM activities a JOIN streams s ON s.activity_id = a.id WHERE a.id = ?",
                       (str(ident),)).fetchone()
    if row is None:
        raise ParcoursError("Cette séance n'a pas de tracé GPS dans Foulée.")
    try:
        streams = fitfile.unpack_streams(row["payload"])
    except (OSError, ValueError, EOFError):
        raise ParcoursError("Le tracé de cette séance est illisible.") from None
    lat, lon, alt = (streams.get(k) or [] for k in ("lat", "lon", "alt"))
    alt = alt if len(alt) == len(lat) else [None] * len(lat)
    points = [(a, b, z if isinstance(z, (int, float)) else None) for a, b, z in zip(lat, lon, alt)
              if isinstance(a, (int, float)) and isinstance(b, (int, float))]
    if len(points) < 2:
        raise ParcoursError("Cette séance n'a pas de tracé GPS dans Foulée.")
    day = f"{int(row['date'][8:])}/{row['date'][5:7]}"
    return f"{(row['name'] or 'Sortie')[:70]} du {day}", points


# ------------------------------------------------------------------ sur la carte
def _tidy(points: Points) -> Points:
    """Sans les arrêts ni les points de trop : un tous les 4 m au moins, puis la même forme en moins de points."""
    out = [points[0]]
    for p in points[1:]:
        if geo.metres(out[-1], p) >= STILL_M:
            out.append(p)
    if len(out) < 2:
        return out
    heights = {p[:2]: p[2] for p in out}
    return [(a, b, heights[(a, b)]) for a, b, *_ in geo.simplify(out, 3.0)]


def _cut(points: Points, step_m: float) -> list[Points]:
    """Le tracé en bouts de ``step_m`` mètres, chacun repartant d'où finit celui d'avant."""
    parts, part, run = [], [points[0]], 0.0
    for a, b in zip(points, points[1:]):
        size = geo.metres(a, b)
        while run + size > step_m:
            t = (step_m - run) / size
            alt = None if a[2] is None or b[2] is None else round(a[2] + (b[2] - a[2]) * t, 1)
            a = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, alt)
            parts.append([*part, a])
            part, run, size = [a], 0.0, geo.metres(a, b)
        if size:
            part.append(b)
            run += size
    return [*parts, part] if len(part) > 1 else parts


def _away(point: Sequence[float], line: Sequence) -> float:
    """À combien de mètres de cette ligne ?"""
    kx = geo.M_LAT * math.cos(math.radians(point[0]))
    best = 1e9
    for a, b in zip(line, line[1:]):
        ax, ay, bx, by = (a[1] - point[1]) * kx, (a[0] - point[0]) * geo.M_LAT, (b[1] - point[1]) * kx, (b[0] - point[0]) * geo.M_LAT
        dx, dy = bx - ax, by - ay
        size = dx * dx + dy * dy
        t = max(0.0, min(1.0, -(ax * dx + ay * dy) / size)) if size else 0.0
        best = min(best, (ax + t * dx) ** 2 + (ay + t * dy) ** 2)
    return best ** 0.5


def _same(way: Trace, part: Points) -> bool:
    size, other = geo.length(part), way.mesures()["distance_m"]
    if len(way.points) < 2 or not 0.75 * size - NEAR_M <= other <= 1.2 * size + NEAR_M:
        return False
    return (all(_away(p, part) <= NEAR_M for p in geo.resample(way.points, 25))
            and all(_away(p, way.points) <= NEAR_M for p in geo.resample(part, 25)))


def _follow(part: Points, engine, until: float) -> list[Trace]:
    raw = Trace(part, "i" * (len(part) - 1), voies.LETTERS[0] * (len(part) - 1))
    size = geo.length(part)
    if engine is None or size < 10 or time.monotonic() > until:
        return [raw]
    try:
        way = engine.relier([part[0][:2], part[-1][:2]], couts=FOLLOW, garder=False)
        if _same(way, part):
            return [way]
    except PasDeChemin:                              # la carte n'y connaît rien : le tracé fera foi
        pass
    if size < 2 * SMALL_M:
        return [raw]
    return [x for half in _cut(part, size / 2 + 0.01) for x in _follow(half, engine, until)]


def _join(parts: list[Trace]) -> Trace:
    """Les bouts mis bout à bout. Là où l'on a coupé, le point ajouté au milieu d'une voie s'enlève : le tracé reprend les points
    de la carte, et se reconnaît face à un autre parcours."""
    points, sol, traits, cuts = list(parts[0].points), parts[0].sol, parts[0].traits, set()
    for part in parts[1:]:
        gap = geo.metres(points[-1], part.points[0])
        if gap >= 1:                                 # d'une voie à la trace, ou l'inverse : quelques mètres à relier
            points.append(part.points[0])
            sol += part.sol[0]
            traits += voies.LETTERS[0]
        else:
            cuts.add(len(points) - 1)
        points += part.points[1:]
        sol, traits = sol + part.sol, traits + part.traits
    gone = {k for k in cuts if 0 < k < len(points) - 1 and sol[k - 1] == sol[k]
            and _away(points[k], [points[k - 1], points[k + 1]]) < STRAIGHT_M}
    return Trace([p for k, p in enumerate(points) if k not in gone], "".join(x for k, x in enumerate(sol) if k + 1 not in gone),
                 "".join(x for k, x in enumerate(traits) if k + 1 not in gone))


def _without_spurs(trace: Trace) -> Trace:
    """Sans les petits crochets (une voie voisine accrochée au passage) ; un vrai aller-retour, lui, reste."""
    points, sol, traits = trace.points, trace.sol, trace.traits
    key = [(round(p[0], 5), round(p[1], 5)) for p in points]
    keep, i = [True] * len(points), 1
    while i < len(points) - 1:
        reach, size = 0, 0.0
        while i - reach - 1 >= 0 and i + reach + 1 < len(points) and key[i - reach - 1] == key[i + reach + 1]:
            size += geo.metres(points[i - reach - 1], points[i - reach])
            reach += 1
        if reach and size <= SPUR_M:
            for k in range(i - reach + 1, i + reach + 1):
                keep[k] = False
            i += reach
        i += 1
    kept = [k for k, yes in enumerate(keep) if yes]
    return Trace([points[k] for k in kept], "".join(sol[k - 1] for k in kept[1:]), "".join(traits[k - 1] for k in kept[1:]))


def reconnaitre(points: Points, engine, limite_s: float = LIMIT_S) -> Trace:
    """Le tracé, posé sur les voies de la carte partout où elles le suivent."""
    points = _tidy(points)
    size = geo.length(points)
    if len(points) < 2 or not SHORTEST_M <= size <= LONGEST_M:
        raise ParcoursError("Un parcours fait entre 100 m et 200 km.")
    parts, until = _cut(points, LEG_M), time.monotonic() + limite_s
    try:
        with ThreadPoolExecutor(2) as pool:
            found = [x for legs in pool.map(lambda part: _follow(part, engine, until), parts) for x in legs]
    except MoteurArrete:                             # le sol attendra : le tracé, lui, est bon à prendre
        found = [Trace(points, "i" * (len(points) - 1), voies.LETTERS[0] * (len(points) - 1))]
    trace = _without_spurs(_join(found))
    return trace if len(trace.points) > 1 else Trace(points, "i" * (len(points) - 1), voies.LETTERS[0] * (len(points) - 1))
