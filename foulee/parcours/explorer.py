"""Explorer : quels chemins et quelles rues de sa zone le coureur a déjà pris, combien de fois, et ceux qui l'attendent.

Ses sorties de toujours sont rangées dans les mêmes cases de 30 m que la fraîcheur ; les voies viennent des alentours
(OpenStreetMap). Une voie est « courue » là où ses sorties sont passées, au GPS près ; la carte la montre d'autant plus foncée
qu'il y est passé souvent."""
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
from .fraicheur import ON_FOOT, cell, cells_of, wider
from .moteur import RUN_M

STEP = 25.0                  # une voie se lit tous les 25 m
FINE_M = 20.0                # des cases plus petites que pour la fraîcheur : passer devant une ruelle n'est pas l'avoir prise
CROSSED_M = 130              # croiser un chemin n'est pas le courir : moins de 130 m d'affilée ne comptent pas…
MISSED_M = 50                # … et un trou de moins de 50 m est un caprice du GPS
WORTH_M, PIECE_M = 120, 600  # un bout plus court ne vaut pas le détour ; un plus long se prend par morceaux
TINT_M = 100                 # une nuance se tient sur au moins 100 m : d'un pas à l'autre, le GPS en ferait un pointillé
BUDGET_S = 3.0
TOTALS = "parcours_explorer"         # le dernier bilan, et de quoi savoir s'il tient encore
LOG = logging.getLogger("foulee.parcours")


def update(conn: sqlite3.Connection, budget_s: float = BUDGET_S) -> bool:
    """Range les sorties de toujours pas encore vues ; False : il en reste, la page n'attend pas."""
    until, marks = time.monotonic() + budget_s, ",".join("?" * len(ON_FOOT))
    rows = conn.execute(f"SELECT a.id, a.date FROM activities a JOIN streams s ON s.activity_id = a.id WHERE a.sport IN ({marks}) AND "
                        "a.id NOT IN (SELECT activity_id FROM parcours_decouvertes_vues) ORDER BY a.date", ON_FOOT).fetchall()
    for row in rows:
        if time.monotonic() > until:
            return False
        if not conn.execute("INSERT OR IGNORE INTO parcours_decouvertes_vues(activity_id) VALUES (?)", (row["id"],)).rowcount:
            continue                                 # une autre page ouverte vient de la ranger : elle ne compte pas deux fois
        try:
            streams = fitfile.unpack_streams(conn.execute("SELECT payload FROM streams WHERE activity_id = ?", (row["id"],)).fetchone()[0])
            points = [(a, b) for a, b in zip(streams.get("lat") or [], streams.get("lon") or [])
                      if isinstance(a, (int, float)) and isinstance(b, (int, float))]
        except (OSError, ValueError, EOFError):
            LOG.warning("Trace illisible pour « Explorer » : %s", row["id"])
            points = []
        conn.executemany("INSERT OR IGNORE INTO parcours_decouvertes(cellule, jour) VALUES (?, ?)", [(c, row["date"]) for c in cells_of(points)])
        conn.executemany("INSERT INTO parcours_frequence(cellule, fois) VALUES (?, 1) ON CONFLICT(cellule) DO UPDATE SET fois = fois + 1",
                         [(c,) for c in wider(cells_of(points, FINE_M))])
    return True


def _times(conn: sqlite3.Connection) -> dict[int, int]:
    """Combien de sorties sont passées par chaque petite case, ou juste à côté."""
    return dict(conn.execute("SELECT cellule, fois FROM parcours_frequence").fetchall())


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


def _tint(times: float) -> int:
    """La nuance d'un nombre de passages : deux par doublement. De 1 à 2 fois, ça se voit ; de 41 à 42, non."""
    return round(2 * math.log2(max(1.0, times)))


def _tints(times: list[int], size: float) -> list[tuple[int, int]]:
    """Un bout couru, en morceaux de même nuance : [(combien de fois, combien de pas)]."""
    known = [n for n in times if n] or [1]
    level = known[0]
    filled = [level := n or level for n in times]    # un trou du GPS : comme juste avant
    smooth = [statistics.median(filled[max(0, i - 2):i + 3]) for i in range(len(filled))]
    runs = [list(group) for _, group in groupby(smooth, key=_tint)]
    while len(runs) > 1:
        short = min(range(len(runs)), key=lambda i: len(runs[i]))
        if len(runs[short]) * size >= TINT_M:
            break
        sides = [i for i in (short - 1, short + 1) if 0 <= i < len(runs)]
        near = min(sides, key=lambda i: abs(statistics.median(runs[i]) - statistics.median(runs[short])))
        first, last = sorted((short, near))
        runs[first:last + 1] = [runs[first] + runs[last]]
    return [(max(1, round(statistics.median(run))), len(run)) for run in runs]


def carte(conn: sqlite3.Connection, zone: dict, tiles: Sequence[alentours.Tile]) -> dict:
    """Les voies de la zone, bout par bout : {"voies": [[genre, combien de fois couru (0 : jamais), points, finit en impasse]],
    "chemins", "rues"} (en mètres)."""
    known, contour, holes = _times(conn), zone["contour"], zone.get("interdits") or []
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
            times = [known.get(cell((marks[i][0] + marks[i + 1][0]) / 2, (marks[i][1] + marks[i + 1][1]) / 2, FINE_M), 0) for i in part]
            at = part[0]
            for yes, count in _runs([n > 0 for n in times], size):
                if kind == "g" and not yes:          # une route passante ne se montre que là où il y est passé
                    at += count
                    continue
                total[kind]["total_m"] += count * size
                total[kind]["courus_m"] += count * size * yes
                blind = (closed[0] and at == 0) or (closed[1] and at + count >= len(marks) - 1)
                for often, steps in _tints(times[at - part[0]:at - part[0] + count], size) if yes else [(0, count)]:
                    lines.append([kind, often, [[round(a, 5), round(b, 5)] for a, b in geo.simplify(marks[at:at + steps + 1], 5)], int(blind)])
                    at += steps
    return {"voies": lines, "chemins": {k: round(v) for k, v in total["c"].items()}, "rues": {k: round(v) for k, v in total["r"].items()}}


def bilan(conn: sqlite3.Connection, zone: dict, tiles: Sequence[alentours.Tile]) -> dict:
    """Seulement les totaux : gardés tant que ni la zone, ni les sorties, ni la carte n'ont changé."""
    seen = conn.execute("SELECT COUNT(*) FROM parcours_decouvertes").fetchone()[0]
    told = json.dumps([zone["contour"], zone.get("interdits") or [], seen, [alentours.age(t) for t in tiles]])
    mark = hashlib.sha256(told.encode()).hexdigest()[:20]
    try:
        kept = json.loads(db.get_meta(conn, TOTALS) or "{}")
    except ValueError:
        kept = {}
    if kept.get("marque") != mark:
        kept = {"marque": mark, **{k: v for k, v in carte(conn, zone, tiles).items() if k != "voies"}}
        db.set_meta(conn, TOTALS, json.dumps(kept))
    return {k: kept[k] for k in ("chemins", "rues")}


class Carte(fraicheur.Carte):
    """Pour « un parcours qui en découvre » : neuf veut dire jamais couru, et les boucles visent ce qui manque."""

    def __init__(self, conn: sqlite3.Connection, zone: dict, tiles: Sequence[alentours.Tile]) -> None:
        self.cells = [number for (number,) in conn.execute("SELECT cellule FROM parcours_decouvertes")]
        self.known = wider(self.cells)
        lines = carte(conn, zone, tiles)["voies"]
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
