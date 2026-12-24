"""Mes passages sur un parcours : chaque fois que je l'ai couru, le temps, l'allure et le cœur.

Une sortie compte quand elle suit le parcours d'un bout à l'autre, ou presque (85 %), sans beaucoup d'à-côtés ; ce qu'on court
avant et après n'entre pas dans le temps. Une boucle peut se prendre de n'importe où, dans les deux sens, et plusieurs fois."""
from __future__ import annotations

import json
import logging
import sqlite3
import time
from bisect import bisect_right
from collections.abc import Sequence
from typing import Any

from .. import fitfile
from . import geo
from .fraicheur import ON_FOOT, WIDE, cell

MARK_M = 50.0                # un repère tous les 50 m du parcours
NEAR_M = 35.0                # passer à moins de 35 m d'un repère, c'est y passer (GPS de la montre, trottoir d'en face)
COVER = 0.85                 # le parcours couru à 85 % au moins…
EXTRA = 1.15                 # … en 15 % de plus que sa longueur au plus : au-delà, c'est une autre sortie
SKIP = 6                     # 300 m sans repère : il est parti ailleurs, puis il est revenu
PAUSE_S = 10                 # un trou de plus de 10 s dans la montre : elle était en pause
BUDGET_S = 3.0
LOG = logging.getLogger("foulee.parcours")


class Repere:
    """Un parcours, prêt à être reconnu dans une sortie."""

    def __init__(self, points: Sequence) -> None:
        self.marks = geo.resample(points, MARK_M)
        self.size = geo.length(points)
        self.loop = geo.metres(points[0], points[-1]) < 2 * NEAR_M
        if self.loop:                                # le départ et l'arrivée sont le même repère
            self.marks = self.marks[:-1]
        self.box = geo.bounds(points)

    def close(self, lat: float | None, lon: float | None, reach: float) -> bool:
        """Une sortie partie d'ici a-t-elle pu l'atteindre ? (sans départ connu : peut-être)"""
        if lat is None or lon is None:
            return True
        near = min(max(lat, self.box[0]), self.box[2]), min(max(lon, self.box[1]), self.box[3])
        return geo.metres((lat, lon), near) <= reach


def _visits(marks: Sequence, lats: Sequence, lons: Sequence) -> list[list[int]]:
    """Pour chaque repère, les moments où la sortie y passe (l'instant le plus proche de chaque passage)."""
    grid: dict[int, list[int]] = {}
    for i, (lat, lon) in enumerate(zip(lats, lons)):
        if lat is not None and lon is not None:
            grid.setdefault(cell(lat, lon), []).append(i)
    out = []
    for mark in marks:
        here = cell(*mark)
        # deux cases de chaque côté : les colonnes de deux rangs ne tombent pas tout à fait en face
        near = sorted(i for row in (-WIDE, 0, WIDE) for col in range(-2, 3) for i in grid.get(here + row + col, ())
                      if geo.metres(mark, (lats[i], lons[i])) <= NEAR_M)
        found, group = [], []
        for i in [*near, None]:
            if group and (i is None or i - group[-1] > 45):
                found.append(min(group, key=lambda k: geo.metres(mark, (lats[k], lons[k]))))
                group = []
            if i is not None:
                group.append(i)
        out.append(found)
    return out


def _walk(visits: list[list[int]], order: list[int], start: int, dist: Sequence[float]) -> list[tuple[int, int]]:
    """Suit les repères dans cet ordre à partir d'un passage au premier : [(rang du repère, instant)]."""
    path, now, missed = [(0, start)], start, 0
    for rank in range(1, len(order)):
        times = visits[order[rank]]
        at = bisect_right(times, now)
        ahead = MARK_M * (missed + 1) * 1.6 + 2 * NEAR_M   # ce qu'il a pu courir depuis, sans se perdre en route
        if at < len(times) and dist[times[at]] - dist[now] <= ahead:
            now, missed = times[at], 0
            path.append((rank, now))
        else:
            missed += 1
            if missed > SKIP:
                break
    return path


def reconnaitre(repere: Repere, streams: dict) -> list[dict]:
    """Les passages d'une sortie sur ce parcours : {"secondes", "distance_m", "allure_s", "fc", "sens"}."""
    lats, lons, clock = (streams.get(k) or [] for k in ("lat", "lon", "t"))
    if len(repere.marks) < 3 or len(lats) != len(lons) or len(clock) != len(lats) or len(lats) < 10:
        return []
    dist, run, last = [], 0.0, None
    watch = streams.get("dist") or []
    watch = watch if len(watch) == len(lats) and sum(x is not None for x in watch) > 0.9 * len(watch) else None
    for i, (lat, lon) in enumerate(zip(lats, lons)):
        if watch:                                    # la distance de la montre : le zigzag du GPS ajoute quelques pour cent
            run = max(run, watch[i] or 0.0)
        elif lat is not None and lon is not None:
            run += geo.metres(last, (lat, lon)) if last else 0.0
            last = (lat, lon)
        dist.append(run)
    visits, count = _visits(repere.marks, lats, lons), len(repere.marks)
    if sum(bool(v) for v in visits) < COVER * count:
        return []
    turns = []
    met = min((v[0], k) for k, v in enumerate(visits) if v)[1]       # le premier repère qu'il croise
    for way in (1, -1):
        marks = list(range(count))[::way]
        # une boucle se prend de n'importe où : d'où il y entre, et de quatre endroits pour les tours suivants
        for shift in ({0, count // 4, count // 2, 3 * count // 4, met if way > 0 else count - 1 - met} if repere.loop else {0}):
            order = marks[shift:] + marks[:shift]
            if repere.loop:
                order.append(order[0])               # la boucle se referme où elle a commencé
            head = next((k for k in range(min(SKIP, len(order))) if visits[order[k]]), None)
            for start in visits[order[head]] if head is not None else []:
                path = _walk(visits, order[head:], start, dist)
                first, end = path[0][1], path[-1][1]
                size = dist[end] - dist[first]
                if len(path) >= COVER * len(order) and size <= EXTRA * repere.size and path[-1][0] + head >= len(order) - SKIP:
                    turns.append((len(path) / len(order), first, end, way, size))
    out, taken = [], []
    for part, first, end, way, size in sorted(turns, key=lambda x: (-round(x[0], 2), x[1])):
        if any(min(end, b) - max(first, a) > 0.1 * min(end - first, b - a) for a, b in taken):   # le même tour, pris d'un autre repère
            continue
        taken.append((first, end))
        beats = [x for x in (streams.get("hr") or [])[first:end + 1] if isinstance(x, (int, float)) and x > 30]
        steps = [b - a for a, b in zip(clock[first:end], clock[first + 1:end + 1])]
        seconds = sum(s for s in steps if 0 < s <= PAUSE_S)
        if seconds < 60 or size < 100:
            continue
        out.append({"debut": first, "secondes": round(seconds), "distance_m": round(size), "allure_s": round(seconds / size * 1000),
                    "fc": round(sum(beats) / len(beats)) if len(beats) > 30 else None, "sens": way, "part": round(part, 2)})
    return sorted(out, key=lambda x: x["debut"])


# ------------------------------------------------------------------ toutes les sorties
def update(conn: sqlite3.Connection, idents: Sequence[str] | None = None, budget_s: float = BUDGET_S) -> bool:
    """Cherche les parcours gardés (ou ``idents``) dans les sorties pas encore regardées ; False : il en reste pour la
    prochaine fois, la page n'attend pas."""
    until = time.monotonic() + budget_s
    rows = conn.execute("SELECT id, points FROM parcours").fetchall()
    routes = {r["id"]: Repere(json.loads(r["points"])) for r in rows if idents is None or r["id"] in idents}
    if not routes:
        return True
    done = {(r["parcours_id"], r["activity_id"]) for r in conn.execute("SELECT parcours_id, activity_id FROM parcours_passages")}
    marks = ",".join("?" * len(ON_FOOT))
    outings = conn.execute(f"SELECT a.id, a.distance_m, a.start_lat, a.start_lon FROM activities a JOIN streams s ON s.activity_id = a.id "
                           f"WHERE a.sport IN ({marks}) ORDER BY a.date DESC, a.start_local DESC", ON_FOOT).fetchall()
    for outing in outings:
        size = outing["distance_m"] or 0
        wanted = [k for k, r in routes.items() if (k, outing["id"]) not in done and size >= 0.8 * r.size
                  and r.close(outing["start_lat"], outing["start_lon"], size)]
        if not wanted:
            continue
        if time.monotonic() > until:
            return False
        try:
            streams = fitfile.unpack_streams(conn.execute("SELECT payload FROM streams WHERE activity_id = ?", (outing["id"],)).fetchone()[0])
        except (OSError, ValueError, EOFError):
            LOG.warning("Trace illisible pour les passages : %s", outing["id"])
            streams = {}
        for ident in wanted:
            found = reconnaitre(routes[ident], streams)
            conn.execute("INSERT OR REPLACE INTO parcours_passages(parcours_id, activity_id, contenu) VALUES (?,?,?)",
                         (ident, outing["id"], json.dumps(found) if found else None))
    return True


def forget(conn: sqlite3.Connection, ident: str) -> None:
    """Supprimé ou retouché : ses passages d'avant ne sont plus les siens."""
    conn.execute("DELETE FROM parcours_passages WHERE parcours_id = ?", (ident,))


def liste(conn: sqlite3.Connection, ident: str) -> list[dict[str, Any]]:
    """Les passages sur ce parcours, du plus récent au plus ancien."""
    rows = conn.execute("SELECT a.id, a.date, a.name, p.contenu FROM parcours_passages p JOIN activities a ON a.id = p.activity_id "
                        "WHERE p.parcours_id = ? AND p.contenu IS NOT NULL ORDER BY a.date DESC, a.start_local DESC", (ident,)).fetchall()
    return [{"activite": r["id"], "date": r["date"], "nom": r["name"], **{k: turn[k] for k in ("secondes", "distance_m", "allure_s", "fc", "sens")}}
            for r in rows for turn in reversed(json.loads(r["contenu"]))]


def resume(conn: sqlite3.Connection) -> dict[str, dict]:
    """{parcours : combien de fois, la dernière, le meilleur temps} : pour la liste « Mes parcours »."""
    out: dict[str, dict] = {}
    for r in conn.execute("SELECT p.parcours_id, p.contenu, a.date FROM parcours_passages p JOIN activities a ON a.id = p.activity_id "
                          "WHERE p.contenu IS NOT NULL"):
        turns, item = json.loads(r["contenu"]), out.setdefault(r["parcours_id"], {"nombre": 0, "dernier": "", "meilleur_s": None})
        item["nombre"] += len(turns)
        item["dernier"] = max(item["dernier"], r["date"])
        item["meilleur_s"] = min([x["secondes"] for x in turns] + ([item["meilleur_s"]] if item["meilleur_s"] else []))
    return out
