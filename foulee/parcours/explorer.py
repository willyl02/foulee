"""Explorer : par où le coureur est vraiment passé, et les chemins de sa zone qui l'attendent encore.

Ses sorties de toujours sont gardées comme la montre les a tracées, à un mètre près : la carte de chaleur les dessine l'une sur
l'autre, sans les ramener aux rues d'un plan. Les chemins et les rues, eux, viennent des alentours (OpenStreetMap) ; l'un d'eux
est « couru » si une sortie l'a longé de près et dans le même sens. Le croiser, ou courir dans la rue d'à côté, ne compte pas."""
from __future__ import annotations

import hashlib
import json
import logging
import math
import sqlite3
import statistics
import time
from collections.abc import Sequence
from itertools import groupby

from .. import db, fitfile
from . import alentours, fraicheur, geo
from .fraicheur import ON_FOOT, STEP_M, WIDE, cell, wider
from .moteur import RUN_M

CUT_M = 50                   # deux points plus éloignés que ça : le GPS était perdu, on ne relie pas des endroits jamais courus
TRUE_M = 1                   # la trace gardée, à un mètre près : de tout près, les virages restent ronds
STEP = 25.0                  # une voie se lit tous les 25 m
FINE_M = 10.0                # d'une fois à l'autre, une montre se trompe de moins de 15 m : à une case de 10 m près, c'est la même rue
HEADINGS = 8                 # le cap d'une trace et celui d'une voie, sans distinguer l'aller du retour : au huitième de demi-tour
CROSSED_M = 75               # filer un moment à côté d'un chemin n'est pas le prendre : moins de 75 m d'affilée ne comptent pas…
MISSED_M = 50                # … et un trou de moins de 50 m est un caprice du GPS
WORTH_M, PIECE_M = 120, 600  # un bout plus court ne vaut pas le détour ; un plus long se prend par morceaux
BUDGET_S = 3.0
TOTALS, WAITING = "parcours_explorer", "parcours_attendent"        # le dernier bilan, et de quoi savoir s'il tient encore ; les voies jamais prises
LOG = logging.getLogger("foulee.parcours")


# ------------------------------------------------------------------ les traces
def _parts(payload: bytes) -> list[list]:
    """La trace d'une sortie, en bouts d'un seul tenant."""
    streams = fitfile.unpack_streams(payload)
    points = [p for p in zip(streams.get("lat") or [], streams.get("lon") or []) if all(isinstance(x, (int, float)) for x in p)]
    steps = [geo.metres(a, b) for a, b in zip(points, points[1:])]
    # une montre qui économise sa batterie ne note un point que toutes les minutes : ce ne sont pas des trous
    hole = max(CUT_M, 4 * statistics.median(steps)) if steps else 0.0
    parts = [points[:1]]
    for point, step in zip(points[1:], steps):
        if step > hole:
            parts.append([])
        parts[-1].append(point)
    return [geo.simplify(part, TRUE_M) for part in parts if len(part) > 1]


def _pack(part: list) -> list[int]:
    """Un bout de trace, au plus court : son premier point en cent-millièmes de degré, puis l'écart de chaque point au précédent."""
    flat = [round(x * 1e5) for point in part for x in point]
    return flat[:2] + [b - a for a, b in zip(flat, flat[2:])]


def _heading(a: geo.Point, b: geo.Point) -> int:
    turn = math.atan2((b[1] - a[1]) * math.cos(math.radians(a[0])), b[0] - a[0]) % math.pi
    return int(turn / math.pi * HEADINGS) % HEADINGS


def _followed(part: list) -> set[int]:
    """Où est passé ce bout de trace, et avec quel cap."""
    marks = geo.resample(part, FINE_M)
    return {cell(*p, FINE_M) * HEADINGS + _heading(a, b) for a, p, b in zip([marks[0], *marks], marks, [*marks[1:], marks[-1]])}


def update(conn: sqlite3.Connection, budget_s: float = BUDGET_S) -> bool:
    """Garde la trace des sorties de toujours pas encore lues ; False : il en reste, la page n'attend pas."""
    until, marks = time.monotonic() + budget_s, ",".join("?" * len(ON_FOOT))
    rows = conn.execute(f"SELECT a.id, a.date FROM activities a JOIN streams s ON s.activity_id = a.id WHERE a.sport IN ({marks}) AND "
                        "a.id NOT IN (SELECT activity_id FROM parcours_traces) ORDER BY a.date", ON_FOOT).fetchall()
    for row in rows:
        if time.monotonic() > until:
            return False
        try:
            parts = _parts(conn.execute("SELECT payload FROM streams WHERE activity_id = ?", (row["id"],)).fetchone()[0])
        except (OSError, ValueError, EOFError):
            LOG.warning("Trace illisible pour « Explorer » : %s", row["id"])
            parts = []
        told = json.dumps([_pack(part) for part in parts], separators=(",", ":"))
        if not conn.execute("INSERT OR IGNORE INTO parcours_traces(activity_id, contenu) VALUES (?, ?)", (row["id"], told)).rowcount:
            continue                                 # une autre page ouverte vient de la garder : elle ne compte pas deux fois
        conn.executemany("INSERT INTO parcours_decouvertes(cellule, jour, fois) VALUES (?, ?, 1) ON CONFLICT(cellule) DO UPDATE SET fois = fois + 1",
                         [(c, row["date"]) for c in {cell(*p) for part in parts for p in geo.resample(part, STEP_M)}])
        conn.executemany("INSERT OR IGNORE INTO parcours_sens(cellule) VALUES (?)", [(c,) for c in set().union(*map(_followed, parts))])
    return True


def sans_trace(conn: sqlite3.Connection) -> int:
    """Combien de sorties courues dehors n'ont que leur résumé : leur trace n'a jamais été demandée à Garmin (garmin/sync.py)."""
    marks = ",".join("?" * len(ON_FOOT))
    return conn.execute(f"SELECT COUNT(*) FROM activities WHERE source = 'garmin' AND has_streams = 0 AND start_lat IS NOT NULL AND sport IN ({marks})",
                        ON_FOOT).fetchone()[0]


# ------------------------------------------------------------------ les chemins et les rues
def _taken(a: geo.Point, b: geo.Point, known: set[int]) -> bool:
    """Une sortie a-t-elle longé ce bout de voie, de près et dans le même sens ?"""
    here, heading = cell((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, FINE_M), _heading(a, b)
    return any((here + row + col) * HEADINGS + (heading + turn) % HEADINGS in known
               for row in (0, -WIDE, WIDE) for col in (0, -1, 1) for turn in (0, 1, -1))


def _runs(marks: list[bool], size: float) -> list[tuple[bool, int]]:
    """Les bouts courus et pas courus d'une voie, sans les miettes : ce qu'on a seulement croisé, ce que le GPS a manqué."""
    runs = [[done, len(list(group))] for done, group in groupby(marks)]
    whole = size * len(marks)

    def crumb(i: int, flag: bool) -> bool:
        done, count = runs[i]
        if done is not flag or len(runs) < 2:
            return False
        if flag:
            return count * size < min(CROSSED_M, 0.6 * whole)
        # au bout d'une voie, ce n'est un trou que si presque tout le reste est couru : sinon, on est juste passé devant
        end = i in (0, len(runs) - 1)
        return count * size < MISSED_M and (not end or runs[1 if i == 0 else i - 1][1] >= 3 * count)

    for flag in (False, True):
        small = [crumb(i, flag) for i in range(len(runs))]
        runs = [[done, sum(count for _, count in group)] for done, group in (
            (k, list(g)) for k, g in groupby([[done is not turn, count] for turn, (done, count) in zip(small, runs)], key=lambda r: r[0]))]
    return [(done, count) for done, count in runs]


def _voies(conn: sqlite3.Connection, zone: dict, tiles: Sequence[alentours.Tile]) -> tuple[list[tuple], dict]:
    """Les voies de la zone, bout par bout : [(genre, courue ?, points, finit en impasse ?)] ; et leurs totaux, en mètres."""
    contour, holes = zone["contour"], zone.get("interdits") or []
    south, _, north, _ = geo.bounds(contour)
    band = [(math.floor(lat * geo.M_LAT / FINE_M) + more) * WIDE * HEADINGS for lat, more in ((south, -1), (north, 2))]
    known = {number for (number,) in conn.execute("SELECT cellule FROM parcours_sens WHERE cellule BETWEEN ? AND ?", band)}
    total = {k: {"total_m": 0.0, "courus_m": 0.0} for k in "crg"}
    lines = []
    for kind, line, *closed in alentours.voies(tiles):
        marks = geo.resample(line, STEP)
        within = [geo.inside(p, contour) and not any(geo.inside(p, h) for h in holes) for p in marks[:-1]]
        if not any(within):
            continue
        size = geo.length(line) / max(1, len(marks) - 1)
        for inside, group in groupby(range(len(within)), key=within.__getitem__):
            if not inside:
                continue
            part = list(group)
            at = part[0]
            for yes, count in _runs([_taken(marks[i], marks[i + 1], known) for i in part], size):
                if kind != "g" or yes:               # une route passante ne se propose pas : elle ne compte que là où il y est passé
                    total[kind]["total_m"] += count * size
                    total[kind]["courus_m"] += count * size * yes
                    blind = (closed[0] and at == 0) or (closed[1] and at + count >= len(marks) - 1)
                    lines.append((kind, yes, [[round(a, 5), round(b, 5)] for a, b in geo.simplify(marks[at:at + count + 1], 5)], blind))
                at += count
    return lines, {name: {k: round(v) for k, v in total[kind].items()} for name, kind in (("chemins", "c"), ("rues", "r"))}


def bilan(conn: sqlite3.Connection, zone: dict, tiles: Sequence[alentours.Tile]) -> dict:
    """Les totaux de la zone, et de côté les voies jamais prises : gardés tant que ni la zone, ni les sorties, ni la carte n'ont changé."""
    seen = conn.execute("SELECT COUNT(*) FROM parcours_traces").fetchone()[0]
    # la règle en fait partie : si elle change, ce qui a été compté avant elle ne tient plus
    told = json.dumps([FINE_M, CROSSED_M, zone["contour"], zone.get("interdits") or [], seen, [alentours.age(t) for t in tiles]])
    mark = hashlib.sha256(told.encode()).hexdigest()[:20]
    try:
        kept = json.loads(db.get_meta(conn, TOTALS) or "{}")
    except ValueError:
        kept = {}
    if kept.get("marque") != mark:
        lines, totals = _voies(conn, zone, tiles)
        kept = {"marque": mark, **totals}
        db.set_meta(conn, TOTALS, json.dumps(kept))
        db.set_meta(conn, WAITING, json.dumps([line for _, yes, line, _ in lines if not yes], separators=(",", ":")))
    return {k: kept[k] for k in ("chemins", "rues")}


def carte(conn: sqlite3.Connection, zone: dict, tiles: Sequence[alentours.Tile]) -> dict:
    """Ce que montre « Explorer » : les ``traces``, sortie par sortie (``_pack``) ; ``plus``, le nombre de sorties passées à l'endroit
    le plus couru ; ``voies``, les chemins et les rues de la zone jamais pris ; et ses totaux."""
    totals = bilan(conn, zone, tiles)                # d'abord lui : il remet les voies à jour s'il le faut
    traces = [json.loads(told) for (told,) in conn.execute("SELECT contenu FROM parcours_traces WHERE contenu != '[]'")]
    most = conn.execute("SELECT MAX(fois) FROM parcours_decouvertes").fetchone()[0] or 0
    return {"traces": traces, "plus": most, "voies": json.loads(db.get_meta(conn, WAITING) or "[]"), **totals}


class Carte(fraicheur.Carte):
    """Pour « un parcours qui en découvre » : neuf veut dire jamais couru, et les boucles visent ce qui manque."""

    def __init__(self, conn: sqlite3.Connection, zone: dict, tiles: Sequence[alentours.Tile]) -> None:
        self.cells = [number for (number,) in conn.execute("SELECT cellule FROM parcours_decouvertes")]
        self.known = wider(self.cells)
        lines, _ = _voies(conn, zone, tiles)
        self._runs = [p for _, done, line, _ in lines if done for p in geo.resample(line, RUN_M)]
        self._pieces = []
        for _, done, line, blind in lines:
            # une impasse demande un aller-retour, et les boucles n'en font pas : elle se court à la main, ou jamais
            if not done and not blind and geo.length(line) >= WORTH_M:
                marks = geo.resample(line, PIECE_M)
                self._pieces += list(zip(marks, marks[1:])) if len(marks) > 2 else [(marks[0], marks[-1])]

    def a_decouvrir(self) -> list[tuple]:
        """Des bouts jamais courus, par leurs deux extrémités : passer par l'une puis l'autre les prend en entier."""
        return self._pieces

    def deja_courus(self) -> list[tuple[float, float]]:
        return self._runs
