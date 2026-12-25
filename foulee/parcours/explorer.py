"""Explorer : quels chemins et quelles rues de sa zone le coureur a déjà pris, un jour ou l'autre, et ceux qui l'attendent.

Ses sorties de toujours sont rangées dans les mêmes cases de 30 m que la fraîcheur ; les voies viennent des alentours
(OpenStreetMap). Une voie est « courue » là où ses sorties sont passées, au GPS près."""
from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import time
from collections.abc import Sequence
from itertools import groupby

from .. import db, fitfile
from . import alentours, fraicheur, geo
from .fraicheur import ON_FOOT, WIDE, cell, cells_of
from .moteur import RUN_M

STEP = 25.0                  # une voie se lit tous les 25 m
CROSSED_M = 130              # croiser un chemin n'est pas le courir : moins de 130 m d'affilée ne comptent pas…
MISSED_M = 50                # … et un trou de moins de 50 m est un caprice du GPS
WORTH_M, PIECE_M = 120, 600  # un bout plus court ne vaut pas le détour ; un plus long se prend par morceaux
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
        try:
            streams = fitfile.unpack_streams(conn.execute("SELECT payload FROM streams WHERE activity_id = ?", (row["id"],)).fetchone()[0])
            points = [(a, b) for a, b in zip(streams.get("lat") or [], streams.get("lon") or [])
                      if isinstance(a, (int, float)) and isinstance(b, (int, float))]
        except (OSError, ValueError, EOFError):
            LOG.warning("Trace illisible pour « Explorer » : %s", row["id"])
            points = []
        conn.executemany("INSERT OR IGNORE INTO parcours_decouvertes(cellule, jour) VALUES (?, ?)", [(c, row["date"]) for c in cells_of(points)])
        conn.execute("INSERT OR IGNORE INTO parcours_decouvertes_vues(activity_id) VALUES (?)", (row["id"],))
    return True


def _known(conn: sqlite3.Connection) -> set[int]:
    out: set[int] = set()
    for (number,) in conn.execute("SELECT cellule FROM parcours_decouvertes"):
        for row in (-WIDE, 0, WIDE):
            out.update((number + row - 1, number + row, number + row + 1))
    return out


def _runs(marks: list[bool], size: float) -> list[tuple[bool, int]]:
    """Les bouts courus et pas courus d'une voie, sans les miettes : ce qu'on a seulement croisé, ce que le GPS a manqué."""
    runs = [[done, len(list(group))] for done, group in groupby(marks)]
    whole = size * len(marks)
    for flag, limit in ((False, MISSED_M), (True, min(CROSSED_M, 0.6 * whole))):
        for run in runs:
            if len(runs) > 1 and run[0] is flag and run[1] * size < limit:
                run[0] = not flag
        runs = [[done, sum(r[1] for r in group)] for done, group in ((k, list(g)) for k, g in groupby(runs, key=lambda r: r[0]))]
    return [(done, count) for done, count in runs]


def carte(conn: sqlite3.Connection, zone: dict, tiles: Sequence[alentours.Tile]) -> dict:
    """Les voies de la zone, en bouts courus ou non : {"voies": [[genre, couru, points, finit en impasse]], "chemins", "rues"}
    (en mètres)."""
    known, contour, holes = _known(conn), zone["contour"], zone.get("interdits") or []
    total = {k: {"total_m": 0.0, "courus_m": 0.0} for k in "cr"}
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
            done = [cell((marks[i][0] + marks[i + 1][0]) / 2, (marks[i][1] + marks[i + 1][1]) / 2) in known for i in part]
            at = part[0]
            for yes, count in _runs(done, size):
                total[kind]["total_m"] += count * size
                total[kind]["courus_m"] += count * size * yes
                blind = (closed[0] and at == 0) or (closed[1] and at + count >= len(marks) - 1)
                lines.append([kind, int(yes), [[round(a, 5), round(b, 5)] for a, b in geo.simplify(marks[at:at + count + 1], 5)], int(blind)])
                at += count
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
        self.known = _known(conn)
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
