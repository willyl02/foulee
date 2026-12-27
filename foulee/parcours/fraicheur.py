"""Où le coureur est déjà passé, pour lui proposer d'abord ce qu'il n'a pas pris depuis trois mois.

Les traces GPS de ses séances sont rangées dans des cases de 30 m : assez petites pour distinguer deux chemins, assez
grandes pour que les quelques mètres d'erreur de la montre ne fassent pas passer un chemin connu pour un nouveau. Seules
comptent les séances dont Foulée a la trace ; les plus anciennes n'ont parfois que leur résumé."""
from __future__ import annotations

import logging
import math
import sqlite3
from collections.abc import Iterable
from datetime import date, timedelta

from .. import fitfile
from . import geo

CELL_M = 30.0
STEP_M = 15.0                # un point tous les 15 m : aucune case sautée
FRESH_DAYS = 90
KEPT_DAYS = 366
ON_FOOT = ("course", "trail", "marche")
GAP_M = 200                  # un trou de plus de 200 m dans la trace : la montre a perdu le GPS, on ne trace pas droit
WIDE = 1 << 22               # assez de colonnes pour faire le tour de la Terre

LOG = logging.getLogger("foulee.parcours")


def cell(lat: float, lon: float, size: float = CELL_M) -> int:
    row = math.floor(lat * geo.M_LAT / size)
    # la largeur d'un degré dépend de la latitude : celle du rang, pour que toute la rangée soit d'accord
    col = math.floor(lon * geo.M_LAT * math.cos(math.radians(row * size / geo.M_LAT)) / size)
    return row * WIDE + col + WIDE // 2


def wider(cells: Iterable[int]) -> set[int]:
    """Ces cases et leurs voisines : la trace d'un même chemin déborde de l'une à l'autre."""
    return {number + row + col for number in cells for row in (-WIDE, 0, WIDE) for col in (-1, 0, 1)}


def place(number: int) -> tuple[float, float]:
    """Le milieu d'une case."""
    row, col = divmod(number, WIDE)
    lat = row * CELL_M / geo.M_LAT
    return (row + 0.5) * CELL_M / geo.M_LAT, (col - WIDE // 2 + 0.5) * CELL_M / (geo.M_LAT * math.cos(math.radians(lat)))


def cells_of(points: list, size: float = CELL_M) -> set[int]:
    out: set[int] = set()
    part: list = []
    for point in [*points, None]:
        if point is None or (part and geo.metres(part[-1], point) > GAP_M):
            out |= {cell(*p, size) for p in geo.resample(part, size / 2)}
            part = []
        if point is not None:
            part.append(point)
    return out


def update(conn: sqlite3.Connection, today: date | None = None) -> int:
    """Range les séances pas encore vues ; rend leur nombre."""
    oldest = ((today or date.today()) - timedelta(days=KEPT_DAYS)).isoformat()
    marks = ",".join("?" * len(ON_FOOT))
    rows = conn.execute(f"SELECT a.id, a.date, s.payload FROM activities a JOIN streams s ON s.activity_id = a.id WHERE "
                        f"a.sport IN ({marks}) AND a.date >= ? AND a.id NOT IN (SELECT activity_id FROM "
                        f"parcours_cases_vues)", (*ON_FOOT, oldest)).fetchall()
    for row in rows:
        try:
            streams = fitfile.unpack_streams(row["payload"])
            points = [(a, b) for a, b in zip(streams.get("lat") or [], streams.get("lon") or [])
                      if isinstance(a, (int, float)) and isinstance(b, (int, float))]
        except (OSError, ValueError, EOFError):
            LOG.warning("Trace illisible pour les parcours : %s", row["id"])
            points = []
        conn.executemany("INSERT OR IGNORE INTO parcours_cases(cellule, jour) VALUES (?, ?)",
                         [(c, row["date"]) for c in cells_of(points)])
        conn.execute("INSERT OR IGNORE INTO parcours_cases_vues(activity_id) VALUES (?)", (row["id"],))
    conn.execute("DELETE FROM parcours_cases WHERE jour < ?", (oldest,))
    return len(rows)


class Carte:
    """Les cases des trois derniers mois, et leurs voisines (la trace d'un même chemin déborde d'une case à l'autre)."""

    def __init__(self, conn: sqlite3.Connection, today: date | None = None) -> None:
        since = ((today or date.today()) - timedelta(days=FRESH_DAYS)).isoformat()
        self.cells = [number for (number,) in conn.execute("SELECT DISTINCT cellule FROM parcours_cases WHERE jour >= ?", (since,))]
        self.known = wider(self.cells)

    def connu(self, point) -> bool:
        return cell(point[0], point[1]) in self.known

    def lieux(self) -> list[tuple[float, float]]:
        """Où il est passé : de quoi composer des boucles sur ses chemins."""
        return [place(number) for number in self.cells]

    def part(self, trace) -> float:
        """La part du tracé (0 à 1) que le coureur n'a pas prise depuis trois mois."""
        points = geo.resample(trace.points, STEP_M)
        return sum(cell(*p) not in self.known for p in points) / len(points) if points else 1.0
