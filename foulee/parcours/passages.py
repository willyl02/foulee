"""Mes passages sur un parcours : chaque fois que je l'ai couru, le temps, l'allure et le cœur.

Une sortie compte quand elle suit le parcours d'un bout à l'autre, ou presque (85 %), sans beaucoup d'à-côtés ; ce qu'on court
avant et après n'entre pas dans le temps. Une boucle peut se prendre de n'importe où, dans les deux sens, et plusieurs fois."""
from __future__ import annotations

import json
import logging
import sqlite3
import time
from collections.abc import Iterator, Sequence
from datetime import date
from functools import cached_property
from typing import Any

from .. import fitfile
from . import geo
from .fraicheur import ON_FOOT, WIDE, cell

MARK_M = 50.0                # un repère tous les 50 m du parcours
NEAR_M = 35.0                # passer à moins de 35 m d'un repère, c'est y passer (GPS de la montre, trottoir d'en face)
COVER = 0.85                 # le parcours couru à 85 % au moins…
EXTRA = 1.15                 # … en 15 % de plus que sa longueur au plus : au-delà, c'est une autre sortie
SKIP = 6                     # jusqu'à 300 m de suite sans repère : il a coupé, ou le GPS s'est égaré
DETOUR = 0.2                 # 50 m de détour coûtent un cinquième de repère : on n'en compte un que s'il en fait retrouver d'autres
PAUSE_S = 10                 # un trou de plus de 10 s dans la montre : elle était en pause
BUDGET_S = 3.0
LOG = logging.getLogger("foulee.parcours")


class Repere:
    """Un parcours, prêt à être reconnu dans une sortie."""

    def __init__(self, points: Sequence) -> None:
        self.points, self.size = points, geo.length(points)
        self.loop = geo.metres(points[0], points[-1]) < 2 * NEAR_M
        self.box = geo.bounds(points)

    @cached_property
    def marks(self) -> list:
        marks = geo.resample(self.points, MARK_M)
        return marks[:-1] if self.loop else marks    # d'une boucle, le départ et l'arrivée sont le même repère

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


def _follow(visits: list[list[int]], order: list[int], dist: Sequence[float], spare: float) -> list[tuple[int, int, int]]:
    """Suit les repères dans cet ordre, d'un bout à l'autre : [(repères retrouvés, premier instant, dernier instant)], un par tour.
    À chaque passage sur un repère, la meilleure façon d'y être arrivé : le plus de repères, le moins de détours (``spare`` mètres
    en tout, au plus). Prendre simplement le passage suivant perdait ceux qui refont un pâté de maisons avant de rentrer."""
    ways: list[dict[int, tuple[float, int, float, int]]] = []        # par rang, {instant : (note, repères, détours, début)}
    for rank, mark in enumerate(order):
        here = {}
        for now in visits[mark]:
            best = (1.0, 1, 0.0, now) if rank < SKIP else None
            for back in range(1, min(rank, SKIP + 1) + 1):
                for before, (note, taken, lost, start) in ways[rank - back].items():
                    more = max(0.0, dist[now] - dist[before] - back * MARK_M)
                    score = note + 1 - DETOUR * more / MARK_M
                    if before < now and lost + more <= spare and (best is None or score > best[0]):
                        best = score, taken + 1, lost + more, start
            if best:
                here[now] = best
        ways.append(here)
    ends: dict[int, tuple[float, int, int]] = {}                     # de chaque début, la meilleure arrivée
    for here in ways[-SKIP:]:
        for now, (note, taken, _, start) in here.items():
            if start not in ends or note > ends[start][0]:
                ends[start] = note, taken, now
    return [(taken, start, end) for start, (_, taken, end) in ends.items()]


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
            for taken, first, end in _follow(visits, order, dist, (EXTRA - 1) * repere.size):
                size = dist[end] - dist[first]
                if taken >= COVER * len(order) and size <= EXTRA * repere.size:
                    turns.append((taken / len(order), first, end, way, size))
    out, kept = [], []
    for part, first, end, way, size in sorted(turns, key=lambda x: (-round(x[0], 2), x[1])):
        if any(min(end, b) - max(first, a) > 0.1 * min(end - first, b - a) for a, b in kept):    # le même tour, pris d'un autre repère
            continue
        kept.append((first, end))
        beats = [x for x in (streams.get("hr") or [])[first:end + 1] if isinstance(x, (int, float)) and x > 30]
        steps = [b - a for a, b in zip(clock[first:end], clock[first + 1:end + 1])]
        seconds = sum(s for s in steps if 0 < s <= PAUSE_S)
        if seconds < 60 or size < 100:
            continue
        out.append({"debut": first, "secondes": round(seconds), "distance_m": round(size), "allure_s": round(seconds / size * 1000),
                    "fc": round(sum(beats) / len(beats)) if len(beats) > 30 else None, "sens": way, "part": round(part, 2)})
    return sorted(out, key=lambda x: x["debut"])


# ------------------------------------------------------------------ toutes les sorties
def _left(conn: sqlite3.Connection, idents: Sequence[str] | None = None, sortie: str | None = None) -> Iterator[tuple[str, dict[str, Repere]]]:
    """Les sorties pas encore regardées, de la plus récente à la plus ancienne, avec les parcours qu'elles ont pu suivre."""
    rows = conn.execute("SELECT id, points FROM parcours").fetchall()
    routes = {r["id"]: Repere(json.loads(r["points"])) for r in rows if idents is None or r["id"] in idents}
    if not routes:
        return
    done = {(r["parcours_id"], r["activity_id"]) for r in conn.execute("SELECT parcours_id, activity_id FROM parcours_passages")}
    marks = ",".join("?" * len(ON_FOOT))
    outings = conn.execute(f"SELECT a.id, a.distance_m, a.start_lat, a.start_lon FROM activities a JOIN streams s ON s.activity_id = a.id "
                           f"WHERE a.sport IN ({marks}) AND (? IS NULL OR a.id = ?) ORDER BY a.date DESC, a.start_local DESC",
                           (*ON_FOOT, sortie, sortie)).fetchall()
    for outing in outings:
        size = outing["distance_m"] or 0
        wanted = {k: r for k, r in routes.items() if (k, outing["id"]) not in done and size >= 0.8 * r.size
                  and r.close(outing["start_lat"], outing["start_lon"], size)}
        if wanted:
            yield outing["id"], wanted


def reste(conn: sqlite3.Connection) -> bool:
    """Y a-t-il des sorties où personne n'a encore cherché mes parcours ?"""
    return next(_left(conn), None) is not None


def update(conn: sqlite3.Connection, idents: Sequence[str] | None = None, budget_s: float = BUDGET_S, sortie: str | None = None) -> bool:
    """Cherche les parcours gardés (ou ``idents``) dans les sorties pas encore regardées (ou ``sortie``) ; False : il en reste
    pour la prochaine fois, la page n'attend pas."""
    until = time.monotonic() + budget_s
    for outing, wanted in _left(conn, idents, sortie):
        if time.monotonic() > until:
            return False
        try:
            streams = fitfile.unpack_streams(conn.execute("SELECT payload FROM streams WHERE activity_id = ?", (outing,)).fetchone()[0])
        except (OSError, ValueError, EOFError):
            LOG.warning("Trace illisible pour les passages : %s", outing)
            streams = {}
        for ident, route in wanted.items():
            found = reconnaitre(route, streams)
            conn.execute("INSERT OR REPLACE INTO parcours_passages(parcours_id, activity_id, contenu) VALUES (?,?,?)",
                         (ident, outing, json.dumps(found) if found else None))
    return True


def arrivee(conn: sqlite3.Connection, sortie: str) -> None:
    """Une sortie arrive de la montre, ou se relit : quels parcours a-t-elle suivis ? Le calendrier le dit alors aussitôt."""
    try:
        conn.execute("DELETE FROM parcours_passages WHERE activity_id = ?", (sortie,))
        update(conn, sortie=sortie)
    except Exception:  # noqa: BLE001 — ce n'est qu'un plus : la sortie, elle, doit être gardée
        LOG.exception("Parcours suivi introuvable pour %s", sortie)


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


def suivis(conn: sqlite3.Connection, start: date, end: date, sortie: str | None = None) -> dict[str, dict]:
    """{sortie : le parcours gardé qu'elle a suivi}, pour le calendrier. De deux parcours presque pareils, celui qui était prévu ce
    jour-là, sinon celui qui explique le plus de kilomètres."""
    try:
        rows = conn.execute("SELECT x.activity_id, x.contenu, a.date, p.id, p.nom, p.date_prevue FROM parcours_passages x "
                            "JOIN parcours p ON p.id = x.parcours_id JOIN activities a ON a.id = x.activity_id "
                            "WHERE x.contenu IS NOT NULL AND a.date BETWEEN ? AND ? AND (? IS NULL OR a.id = ?)",
                            (start.isoformat(), end.isoformat(), sortie, sortie)).fetchall()
    except sqlite3.OperationalError:                 # l'espace d'un autre profil, pas encore mis à niveau
        return {}
    best: dict[str, tuple] = {}
    for r in rows:
        turns = json.loads(r["contenu"])
        rank = r["date_prevue"] == r["date"], sum(t["distance_m"] for t in turns), r["id"]
        if r["activity_id"] not in best or rank > best[r["activity_id"]][0]:
            best[r["activity_id"]] = rank, {"id": r["id"], "nom": r["nom"], "tours": len(turns), "secondes": min(t["secondes"] for t in turns)}
    return {ident: route for ident, (_, route) in best.items()}
