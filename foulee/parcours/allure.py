"""Le temps qu'il faut vraiment. La pente ralentit, et chacun à sa façon : on le lit dans ses sorties de l'année (son allure en
montée et en descente, rapportée à son allure à plat du même jour), mêlé à une courbe de référence tant qu'il y a peu de
mesures. Sert au temps d'un parcours, à la recherche « en temps » et au plan d'allure d'une course."""
from __future__ import annotations

import json
import logging
import sqlite3
import statistics
from bisect import bisect_right
from collections.abc import Sequence
from datetime import date, timedelta
from functools import lru_cache

from .. import fitfile
from . import geo

# Le facteur de temps au kilomètre selon la pente (%), à effort égal : 1 à plat. Une descente raide ne fait plus gagner
REFERENCE = ((-15, 1.03), (-10, 0.94), (-7, 0.92), (-4, 0.93), (-2, 0.965), (0, 1.0), (2, 1.06), (4, 1.14), (7, 1.30),
             (10, 1.50), (15, 1.90), (22, 2.60))
SLOPES = tuple(p for p, _ in REFERENCE)
STEP_M = 100.0
FLAT = 1.5                   # en dessous, c'est du plat
STEADY = 0.12                # une sortie à allure régulière : un fractionné ne dirait rien de la pente
TRUST = 25                   # autant de bouts de 100 m mesurés pèsent autant que la référence
YEAR, AT_ONCE = 365, 40      # les sorties d'un an, quarante à la fois : la page ne doit pas attendre
LOG = logging.getLogger("foulee.parcours")

Courbe = Sequence[tuple[float, float]]


def facteur(courbe: Courbe, slope: float) -> float:
    if slope <= courbe[0][0]:
        return courbe[0][1]
    if slope >= courbe[-1][0]:
        return courbe[-1][1]
    at = bisect_right([p for p, _ in courbe], slope)
    (a, x), (b, y) = courbe[at - 1], courbe[at]
    return x + (y - x) * (slope - a) / (b - a)


@lru_cache(maxsize=64)
def _table(courbe: tuple) -> list[float]:
    """Le facteur de -30 à 30 %, tous les demi-points : une recherche le demande des centaines de milliers de fois."""
    return [facteur(courbe, k / 2) for k in range(-60, 61)]


def equivalent(trace, courbe: Courbe) -> float:
    """La distance à plat qui prendrait le même temps, en mètres."""
    slopes = trace.pentes
    size = trace.mesures()["distance_m"]
    if not slopes:
        return size
    table = _table(tuple(map(tuple, courbe)))
    known = len(slopes) * geo.SLOPE_STEP
    return sum(table[max(0, min(120, round(p * 2) + 60))] for p in slopes) * geo.SLOPE_STEP + max(0.0, size - known)


def splits(points: Sequence, courbe: Courbe, seconds: float, step_m: float = 1000.0) -> list[dict]:
    """Le plan d'allure d'un parcours pour un temps visé : à effort égal, plus lent dans les côtes, plus vite en descente."""
    slopes = geo.slopes(points) or [0.0] * int(geo.length(points) // geo.SLOPE_STEP)
    total = geo.length(points)
    sizes = [geo.SLOPE_STEP] * len(slopes)
    if total > sum(sizes):                           # le dernier bout, plus court qu'un pas
        slopes, sizes = [*slopes, slopes[-1] if slopes else 0.0], [*sizes, total - sum(sizes)]
    weights = [size * facteur(courbe, p) for size, p in zip(sizes, slopes)]
    unit = seconds / (sum(weights) or 1.0)
    levels = geo.heights(points)
    out, run, spent = [], 0.0, 0.0
    part = {"m": 0.0, "s": 0.0, "plus": 0.0, "moins": 0.0}
    for k, (size, weight) in enumerate(zip(sizes, weights)):
        rise = levels[k + 1] - levels[k] if k + 1 < len(levels) else 0.0
        part["m"] += size
        part["s"] += weight * unit
        part["plus" if rise > 0 else "moins"] += abs(rise)
        run += size
        spent += weight * unit
        if part["m"] >= step_m - 1e-6 or k == len(sizes) - 1:
            out.append({"km": round(run / 1000, 2), "m": round(part["m"]), "secondes": round(part["s"], 1), "cumul": round(spent),
                        "allure_s": round(part["s"] / part["m"] * 1000), "plus": round(part["plus"]), "moins": round(part["moins"])})
            part = dict.fromkeys(part, 0.0)
    return out


# ------------------------------------------------------------------ ce que disent ses sorties
def read(streams: dict) -> dict[int, list[float]]:
    """{pente : facteurs mesurés} d'une sortie, un par bout de 100 m ; vide si elle n'est pas régulière, ou trop plate."""
    rows = [(t, d, z) for t, d, z in zip(streams.get("t") or [], streams.get("dist") or [], streams.get("alt") or [])
            if all(isinstance(x, (int, float)) for x in (t, d, z))]
    marks, goal = [], 0.0
    for t, d, z in rows:                             # l'instant et l'altitude tous les 50 m
        if d >= goal:
            marks.append((t, d, z))
            goal = d + STEP_M / 2
    parts = []
    for i in range(1, len(marks) - 3):               # la vitesse sur 100 m, la pente sur les 200 m qui l'entourent
        (t0, d0, _), (t1, d1, _) = marks[i], marks[i + 2]
        size = marks[i + 3][1] - marks[i - 1][1]
        if d1 - d0 > 50 and t1 > t0 and size > 100:
            slope, pace = (marks[i + 3][2] - marks[i - 1][2]) / size * 100, (t1 - t0) / (d1 - d0)
            if 0.12 <= pace <= 0.9 and abs(slope) <= 30:     # de 2:00 à 15:00 au km : ni un défaut du GPS, ni un arrêt
                parts.append((slope, pace))
    flat = [pace for slope, pace in parts if abs(slope) <= FLAT]
    if len(flat) < 10:
        return {}
    usual = statistics.median(flat)
    if statistics.median(abs(p - usual) for p in flat) / usual > STEADY:
        return {}
    out: dict[int, list[float]] = {}
    for slope, pace in parts:
        near = min(SLOPES, key=lambda p: abs(p - slope))
        if near and 0.5 <= pace / usual <= 4:
            out.setdefault(near, []).append(round(pace / usual, 3))
    return out


def update(conn: sqlite3.Connection, today: date | None = None) -> int:
    """Lit les sorties pas encore lues, les plus récentes d'abord ; rend combien."""
    since = ((today or date.today()) - timedelta(days=YEAR)).isoformat()
    rows = conn.execute("SELECT a.id, a.date, s.payload FROM activities a JOIN streams s ON s.activity_id = a.id WHERE a.sport IN "
                        "('course', 'trail') AND a.date >= ? AND a.id NOT IN (SELECT activity_id FROM parcours_pentes) "
                        "ORDER BY a.date DESC LIMIT ?", (since, AT_ONCE)).fetchall()
    for row in rows:
        try:
            found = read(fitfile.unpack_streams(row["payload"]))
        except (OSError, ValueError, EOFError, TypeError):
            LOG.warning("Allures illisibles pour les parcours : %s", row["id"])
            found = {}
        kept = {str(slope): [len(x), round(statistics.median(x), 3)] for slope, x in found.items()}
        conn.execute("INSERT OR REPLACE INTO parcours_pentes(activity_id, jour, contenu) VALUES (?,?,?)",
                     (row["id"], row["date"], json.dumps(kept)))
    conn.execute("DELETE FROM parcours_pentes WHERE jour < ?", (since,))
    return len(rows)


def courbe(conn: sqlite3.Connection) -> list[tuple[float, float]]:
    """Sa courbe : la référence, corrigée par ses propres mesures à mesure qu'il y en a."""
    seen: dict[int, list[tuple[int, float]]] = {}
    for (text,) in conn.execute("SELECT contenu FROM parcours_pentes"):
        for slope, (count, middle) in json.loads(text).items():
            seen.setdefault(int(slope), []).append((count, middle))
    out = []
    for slope, usual in REFERENCE:
        rows = seen.get(slope, [])
        count = sum(n for n, _ in rows)
        mine = sum(n * x for n, x in rows) / count if count else usual
        value = (count * mine + TRUST * usual) / (count + TRUST) if slope else 1.0
        if slope > 0:                                # une côte plus raide n'est jamais plus rapide : le reste est du hasard
            value = max(value, out[-1][1])
        out.append((slope, round(value, 3)))
    return out
