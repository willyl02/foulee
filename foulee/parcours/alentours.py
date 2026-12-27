"""Ce qu'il y a autour des parcours, d'après OpenStreetMap : l'eau, les toilettes, les points de vue ; les chemins et les rues,
pour savoir lesquels on a déjà courus ; les vignes et les vergers, que la carte du moteur prend pour de la forêt.

Demandé à un serveur Overpass ouvert à tous les projets (le serveur principal, lui, est réservé à ceux qui font la carte), par
carreaux fixes d'environ 5 km sur 4, un à la fois, gardés trois mois et partagés entre tous les comptes. Ce serveur voit des
rectangles de carte, jamais qui court, ni la zone de quelqu'un. S'il ne répond pas, le reste de la page marche sans lui."""
from __future__ import annotations

import gzip
import json
import logging
import math
import os
import threading
import time
from collections import Counter
from collections.abc import Iterable, Sequence
from functools import lru_cache
from pathlib import Path

import requests

from .. import __version__, retours
from . import geo
from .fraicheur import cell
from .voies import BOIS, FLAGS, LETTERS

SERVERS = ("https://overpass.private.coffee/api/interpreter", "https://ovp.dresel.systems/api/interpreter")
TILE = 0.05                  # en degrés
MAX_TILES = 48               # une zone de 30 km sur 25 ; au-delà, les carreaux les plus proches du milieu
KEPT_DAYS = 90
PAUSE_S = 1.5                # entre deux carreaux : un service offert ne se presse pas
AGAIN_S = 900                # après un refus, on attend un quart d'heure
VERSION = 2                  # de ce qu'on garde ; changer ici fait tout relire, et la version d'avant sert en attendant

# « c » chemin, « r » rue ou petite route : ce qu'on court. Les trottoirs doublent leur rue, une allée privée ne se court pas.
# « g » : une route passante, une voie de service. On y passe, et la carte de ses passages le dit ; mais aucune ne l'attend
WAYS = {**dict.fromkeys(("track", "path", "footway", "bridleway", "cycleway"), "c"),
        **dict.fromkeys(("residential", "living_street", "unclassified", "pedestrian"), "r"),
        **dict.fromkeys(("tertiary", "secondary", "primary", "service"), "g")}
QUERY = """[out:json][timeout:60][bbox:{box}];
(
  node[amenity~"^(drinking_water|toilets)$"];
  node[amenity=fountain][drinking_water=yes];
  node[man_made=water_tap][drinking_water!=no];
  node[tourism=viewpoint];
  way[amenity~"^(toilets|grave_yard)$"];
  way[landuse=cemetery];
  way[highway~"^({ways})$"][access!~"^(private|no)$"][foot!~"^(private|no)$"][footway!~"^(sidewalk|crossing|traffic_island)$"][service!~"^(driveway|parking_aisle|drive-through|emergency_access)$"][area!=yes];
  way[landuse~"^(vineyard|orchard)$"];
  relation[landuse~"^(vineyard|orchard)$"];
);
out geom qt;"""
LOG = logging.getLogger("foulee.parcours")

Tile = tuple[int, int]
_LOCK = threading.Lock()
_WANTED: list[Tile] = []
_STATE: dict = {"travaille": False, "echec": 0.0, "serveur": None}      # ``serveur`` : le dernier qui a répondu


# ------------------------------------------------------------------ les carreaux
def carreaux(points: Sequence[Sequence[float]]) -> list[Tile]:
    """Les carreaux que touche ce contour, du plus proche de son milieu au plus lointain."""
    south, west, north, east = geo.bounds(points)
    middle = ((south + north) / 2 / TILE - 0.5, (west + east) / 2 / TILE - 0.5)
    rows = range(math.floor(south / TILE), math.floor(north / TILE) + 1)
    cols = range(math.floor(west / TILE), math.floor(east / TILE) + 1)
    found = [(r, c) for r in rows for c in cols] if len(rows) * len(cols) < 4000 else []
    return sorted(found, key=lambda t: (math.hypot(t[0] - middle[0], (t[1] - middle[1]) * 0.66), t))[:MAX_TILES]


def _box(tile: Tile) -> tuple[float, float, float, float]:
    return tuple(round(x * TILE, 6) for x in (tile[0], tile[1], tile[0] + 1, tile[1] + 1))


def _tile_of(point: Sequence[float]) -> Tile:
    return math.floor(point[0] / TILE + 1e-9), math.floor(point[1] / TILE + 1e-9)


def dossier() -> Path:
    from ..relais import store                       # commun à tous les comptes : à côté de leur base, pas dans leur espace

    path = store.db_path().parent / "alentours"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _file(tile: Tile, before: int = 0) -> Path:
    """``before`` : écrit il y a tant de versions."""
    return dossier() / f"{tile[0]}_{tile[1]}.v{VERSION - before}.json.gz"


def _kept(tile: Tile) -> Path:
    """Le fichier de ce carreau : celui de la version d'avant, tant qu'on ne l'a pas relu."""
    path, old = _file(tile), _file(tile, before=1)
    return old if not path.exists() and old.exists() else path


def age(tile: Tile) -> int | None:
    """L'heure où ce carreau a été lu ; None : jamais."""
    try:
        return int(_kept(tile).stat().st_mtime)
    except OSError:
        return None


def _old(tile: Tile) -> bool:
    when = age(tile)
    return when is None or time.time() - when > KEPT_DAYS * 86_400 or not _file(tile).exists()


@lru_cache(maxsize=96)
def _read(path: str, stamp: float) -> dict:
    return json.loads(gzip.decompress(Path(path).read_bytes()))


def lire(tile: Tile) -> dict | None:
    """Ce qu'on sait d'un carreau ; None : pas encore demandé, ou illisible."""
    path = _kept(tile)
    try:
        return _read(str(path), path.stat().st_mtime)
    except (OSError, ValueError, EOFError):
        return None


# ------------------------------------------------------------------ demander
def _servers() -> tuple[str, ...]:
    return tuple(filter(None, (os.environ.get("FOULEE_OVERPASS") or "").split())) or SERVERS


def _ask(server: str, tile: Tile) -> list[dict]:
    query = QUERY.format(box=",".join(f"{x:.6f}" for x in _box(tile)), ways="|".join(WAYS))
    agent = f"Foulee/{__version__} (+https://github.com/willyl02/foulee; {retours.CONTACT_EMAIL})"
    response = requests.post(server, data={"data": query}, headers={"User-Agent": agent}, timeout=75)
    response.raise_for_status()
    answer = response.json()
    if answer.get("remark") and not answer.get("elements"):          # « runtime error » : la requête a été coupée
        raise ValueError(str(answer["remark"])[:200])
    return answer["elements"]


def _line(raw: Iterable) -> list[tuple[float, float]]:
    return [(round(p["lat"], 5), round(p["lon"], 5)) for p in raw or () if p]


def _rings(members: Iterable[dict]) -> list[list]:
    """Les contours d'une grande parcelle, dont le bord est en plusieurs morceaux à raccorder."""
    parts = [line for m in members if m.get("role") != "inner" and len(line := _line(m.get("geometry"))) > 1]
    out = []
    while parts:
        ring = parts.pop()
        while ring[0] != ring[-1]:
            follow = next((k for k, p in enumerate(parts) if ring[-1] in (p[0], p[-1])), None)
            if follow is None:
                break
            part = parts.pop(follow)
            ring = ring + (part if part[0] == ring[-1] else part[::-1])[1:]
        if ring[0] == ring[-1]:                      # un bord incomplet ne dit pas où est l'intérieur
            out.append(ring)
    return out


def _point(tags: dict) -> str | None:
    if tags.get("amenity") == "toilets":
        return "wc" if tags.get("access") not in ("private", "customers") else None
    if tags.get("tourism") == "viewpoint":
        return "vue"
    if tags.get("landuse") == "cemetery" or tags.get("amenity") == "grave_yard":
        return "cimetiere"                           # en France, il y a presque toujours un robinet
    if tags.get("amenity") in ("drinking_water", "fountain") or tags.get("man_made") == "water_tap":
        return "eau"
    return None


def ranger(elements: Iterable[dict], tile: Tile) -> dict:
    """Ce qu'on garde d'une réponse. Une voie à cheval sur deux carreaux est dans les deux : son numéro évite de la compter
    deux fois (``voies``)."""
    points, ways, vines, elements = [], [], [], list(elements)
    links = Counter(n for e in elements if (e.get("tags") or {}).get("highway") in WAYS for n in e.get("nodes") or ())

    def closed(e: dict, line: list) -> list[int]:
        """Les bouts de cette voie qui ne mènent nulle part : [au début, à la fin]. Hors du carreau, on n'en sait rien."""
        ends = e.get("nodes") or [None]
        return [int(ends[k] is not None and links[ends[k]] < 2 and _tile_of(line[k]) == tile) for k in (0, -1)]

    for e in elements:
        tags = e.get("tags") or {}
        if tags.get("landuse") in ("vineyard", "orchard"):
            rings = _rings(e["members"]) if e.get("members") else [_line(e.get("geometry"))]
            vines += [geo.simplify(r, 8) for r in rings if len(r) > 3]
            continue
        line = [(e["lat"], e["lon"])] if e.get("type") == "node" and "lat" in e else _line(e.get("geometry"))
        if not line:
            continue
        if kind := WAYS.get(tags.get("highway")):
            if len(line) > 1:
                ways.append([kind, geo.simplify(line, 5), e.get("id"), *closed(e, line)])
        elif kind := _point(tags):
            place = [round(sum(x) / len(line), 5) for x in zip(*line)]
            if _tile_of(place) == tile:
                name = " ".join(str(tags.get("name") or "").split())[:60]
                points.append({"genre": kind, "lat": place[0], "lon": place[1], **({"nom": name} if name else {})})
    return {"points": points, "voies": ways, "vignes": vines}


def _fetch(tile: Tile) -> bool:
    # celui qui vient de répondre d'abord : un serveur en panne peut faire attendre une minute, à chaque carreau
    for server in sorted(_servers(), key=lambda s: s != _STATE["serveur"]):
        try:
            found = ranger(_ask(server, tile), tile)
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            LOG.info("Alentours : %s ne répond pas (%s)", server.split("/")[2], type(exc).__name__)
            continue
        _STATE["serveur"] = server
        path = _file(tile)
        fresh = path.with_suffix(".tmp")
        fresh.write_bytes(gzip.compress(json.dumps(found, ensure_ascii=False, separators=(",", ":")).encode()))
        fresh.replace(path)
        _file(tile, before=1).unlink(missing_ok=True)
        return True
    return False


def _work() -> None:
    while True:
        with _LOCK:
            if not _WANTED:
                _STATE["travaille"] = False
                return
            tile = _WANTED[0]
        try:
            done = _fetch(tile)
        except Exception:  # noqa: BLE001 — un disque plein ne doit pas laisser la file bloquée
            LOG.exception("Alentours")
            done = False
        with _LOCK:
            if not done:                             # ni l'un ni l'autre : on n'insiste pas, la page suivante redemandera
                _STATE.update(travaille=False, echec=time.time())
                _WANTED.clear()
                return
            _WANTED.remove(tile)
            _STATE["echec"] = 0.0
        time.sleep(PAUSE_S)


def demander(tiles: Sequence[Tile]) -> None:
    """Fait lire, en tâche de fond, les carreaux qui manquent ou qui ont vieilli."""
    old = [t for t in tiles if _old(t)]
    with _LOCK:
        if not old or time.time() - _STATE["echec"] < AGAIN_S:
            return
        _WANTED.extend(t for t in old if t not in _WANTED)
        if _STATE["travaille"]:
            return
        _STATE["travaille"] = True
    threading.Thread(target=_work, name="alentours", daemon=True).start()


def etat(tiles: Sequence[Tile]) -> dict:
    """{"faits", "total", "attente"} ; ``attente`` : la lecture est en route (sinon, ce qui manque manquera pour l'instant)."""
    done = sum(age(t) is not None for t in tiles)
    with _LOCK:
        waiting = _STATE["travaille"] and any(t in _WANTED for t in tiles)
    return {"faits": done, "total": len(tiles), "attente": waiting}


# ------------------------------------------------------------------ s'en servir
def points(tiles: Sequence[Tile], zone: Sequence | None = None) -> list[dict]:
    """L'eau, les toilettes, les points de vue ; dans la zone, et un peu autour (on y passe en la longeant)."""
    found = [p for t in tiles for p in (lire(t) or {}).get("points", ())]
    if not zone:
        return found
    south, west, north, east = geo.bounds(zone)
    return [p for p in found if south - 0.004 <= p["lat"] <= north + 0.004 and west - 0.006 <= p["lon"] <= east + 0.006]


@lru_cache(maxsize=64)
def _vines_of(tile: Tile, stamp: float) -> frozenset[int]:
    out: set[int] = set()
    step = 25 / geo.M_LAT                            # plus serré que les cases de 30 m : aucune sautée
    for ring in (lire(tile) or {}).get("vignes", ()):
        south, west, north, east = geo.bounds(ring)
        wide = step / math.cos(math.radians(south))
        if (north - south) / step * (east - west) / wide > 40_000:   # un domaine entier d'un seul tenant : 25 km²
            continue
        lat = south + step / 2
        while lat < north:
            lon = west + wide / 2
            while lon < east:
                if geo.inside((lat, lon), ring):
                    out.add(cell(lat, lon))
                lon += wide
            lat += step
    return frozenset(out)


def vignes(tiles: Sequence[Tile]) -> frozenset[int]:
    """Les cases plantées de vigne ou d'arbres fruitiers : la carte du moteur y voit de la forêt, le coureur non."""
    return frozenset().union(*(_vines_of(t, when) for t in tiles if (when := age(t)) is not None))


def sans_vignes(trace, cells: frozenset[int]):
    """Le même tracé, sans la « forêt » que la carte du moteur voit dans les vignes et les vergers."""
    if not cells or not trace.traits:
        return trace
    traits = [t if not FLAGS[t] & BOIS or cell((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) not in cells else LETTERS[FLAGS[t] & ~BOIS]
              for t, a, b in zip(trace.traits, trace.points, trace.points[1:])]
    return type(trace)(trace.points, trace.sol, "".join(traits))


def voies(tiles: Sequence[Tile]) -> list[tuple[str, list, bool, bool]]:
    """Chaque voie une seule fois : (genre, points, elle commence en impasse, elle finit en impasse)."""
    seen: dict = {}
    for t in tiles:
        for kind, line, ident, *ends in (lire(t) or {}).get("voies", ()):
            before = seen.get(ident, (kind, line, False, False))
            seen[ident] = (kind, line, *(bool(a or b) for a, b in zip(before[2:], ends)))
    return list(seen.values())
