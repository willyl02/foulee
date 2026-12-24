"""BRouter, le moteur qui relie des points par les chemins (un programme à part, sur le serveur : le script
installer-parcours.sh), et le tracé qu'il rend.

Foulée ne lui demande que ça. La zone du coureur lui est donnée comme un mur (« polylines » : une ligne qu'aucun chemin
ne franchit) ; un secteur interdit, comme une surface ; un chemin à éviter, comme un petit rond."""
from __future__ import annotations

import json
import os
import threading
import urllib.error
import urllib.request
import zlib
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cached_property

from . import geo

PROFILE = "foulee"           # foulee.brf, à côté de ce fichier
TIMEOUT = 20
FAR_M = 250                  # au-delà, le point demandé n'est pas sur un chemin : le moteur irait le chercher loin
AVOID_M = 15                 # « Ne plus passer ici » : un rond assez petit pour laisser la rue d'à côté
TAKEN_M = 25                 # « déjà pris » : un rond posé de loin en loin sur le tracé, où passer coûte plus cher
HOME_M = 1000                # l'impasse d'où l'on part se refait forcément : pas un passage en double
KEPT = 256                   # réponses gardées (retoucher un tracé redemande souvent les mêmes bouts)
NO_ALTITUDE = -8000          # BRouter écrit -8192 là où il n'a pas l'altitude

PAVED = {"asphalt", "paved", "concrete", "paving_stones", "sett", "cobblestone", "wood", "metal"}
MAIN = {"primary", "primary_link", "secondary", "secondary_link"}
ROADS = {"tertiary", "tertiary_link", "unclassified", "residential", "living_street", "road"}
TRAILS = {"track", "path", "bridleway"}


class ParcoursError(ValueError):
    """Demande refusée, expliquée en français."""


class MoteurArrete(ParcoursError):
    """Le moteur ne répond pas, ou n'est pas installé."""

    def __init__(self) -> None:
        super().__init__("Le calcul des parcours est arrêté pour l'instant : réessaie dans quelques minutes.")


class PasDeChemin(ParcoursError):
    """Aucun chemin : ``raison`` vaut depart, arrivee, chemin ou carte."""

    TEXTS = {"depart": "Le départ est trop loin d'un chemin connu de la carte : déplace-le un peu.",
             "arrivee": "L'arrivée est trop loin d'un chemin connu de la carte : déplace-la un peu.",
             "carte": "La carte de ce coin n'est pas encore installée sur le serveur.",
             "chemin": "Aucun chemin ne relie ces points sans sortir de la zone."}

    def __init__(self, raison: str) -> None:
        super().__init__(self.TEXTS[raison])
        self.raison = raison


@dataclass(frozen=True)
class Couts:
    """Ce que « coûte » un mètre de petite route, de chemin et de grand axe, ce qu'un mètre de montée vaut de détour, et ce
    que coûte en plus un mètre dans un rond « déjà pris » : le moteur prend le trajet le moins cher."""
    route: float = 1.0
    chemin: float = 1.0
    grand: float = 6.0
    montee: float = 0.0
    repris: float = 0.0


def adresse() -> str | None:
    """Où joindre le moteur (/etc/default/foulee, écrit par installer-parcours.sh) ; None : pas installé."""
    return (os.environ.get("FOULEE_PARCOURS") or "").rstrip("/") or None


def ground(tags: str) -> str:
    """Le sol d'une voie d'OpenStreetMap : « c » chemin, « r » route, « g » grand axe, « i » inconnu.

    Le revêtement tranche s'il est écrit ; il l'est rarement, et le type de voie en dit alors assez pour une piste ou une
    départementale. Pas pour une voie de service ou une allée : on le dit, au lieu de deviner."""
    known = dict(part.split("=", 1) for part in tags.split() if "=" in part)
    way, surface = known.get("highway"), known.get("surface")
    if way in MAIN:
        return "g"
    if surface:
        return "r" if surface in PAVED else "c"
    if way in ROADS:
        return "r"
    if way in TRAILS:
        return "r" if known.get("tracktype") == "grade1" else "c"
    return "i"


def _key(point: Sequence[float]) -> tuple[int, int]:
    return round(point[0] * 1e6), round(point[1] * 1e6)


@dataclass(eq=True)
class Trace:
    """Un tracé : ses points (latitude, longitude, altitude ou None), et le sol de chaque segment (une lettre)."""
    points: list[tuple[float, float, float | None]]
    sol: str

    def sans_culs_de_sac(self, garder: Sequence[Sequence[float]] = ()) -> Trace:
        """Sans les allers-retours : un point de passage tombé au bout d'une impasse y envoie, et en ramène. Les lieux à
        ``garder`` sont ceux que le coureur a demandés : on y va, même au bout d'une impasse."""
        kept = {_key(min(self.points, key=lambda p, place=place: geo.metres(p, place))) for place in garder}
        points, sol = [self.points[0]], []
        for point, letter in zip(self.points[1:], self.sol):
            if _key(point) == _key(points[-1]):
                continue
            if len(points) > 1 and _key(points[-2]) == _key(point) and _key(points[-1]) not in kept:
                points.pop()
                sol.pop()
            else:
                points.append(point)
                sol.append(letter)
        return Trace(points, "".join(sol))

    @cached_property
    def segments(self) -> dict[tuple, float]:
        """Chaque segment (dans un sens ou l'autre) et sa longueur : ce que deux parcours ont en commun."""
        return {tuple(sorted((_key(a), _key(b)))): geo.metres(a, b) for a, b in zip(self.points, self.points[1:])}

    def _home(self) -> float:
        """La longueur d'impasse au départ, refaite au retour."""
        total, points = 0.0, self.points
        for i in range(len(points) // 2 - 1):
            if _key(points[i]) != _key(points[-1 - i]) or _key(points[i + 1]) != _key(points[-2 - i]):
                break
            total += geo.metres(points[i], points[i + 1])
        return total

    @cached_property
    def _mesures(self) -> dict:
        sizes = [geo.metres(a, b) for a, b in zip(self.points, self.points[1:])]
        total = sum(sizes) or 1.0
        by = {letter: sum(s for s, x in zip(sizes, self.sol) if x == letter) for letter in "crgi"}
        again = max(0.0, sum(sizes) - sum(self.segments.values()) - min(self._home(), HOME_M))
        altitudes = geo.filled([p[2] for p in self.points])
        up, down = geo.climb(altitudes) if altitudes else (None, None)
        return {"distance_m": sum(sizes), "dplus": up, "dmoins": down, "chemin": by["c"] / total,
                "route": (by["r"] + by["g"]) / total, "inconnu": by["i"] / total, "grand_axe": by["g"] / total,
                "double": again / total}

    def mesures(self) -> dict:
        return dict(self._mesures)


def read_answer(text: str) -> Trace:
    """La réponse de BRouter (GeoJSON) : le tracé, et un tableau « messages » dont chaque ligne décrit la voie jusqu'à
    un point du tracé."""
    feature = json.loads(text)["features"][0]
    points = [(lat, lon, None if (alt := (rest or [None])[0]) is None or alt < NO_ALTITUDE else float(alt))
              for lon, lat, *rest in feature["geometry"]["coordinates"]]
    rows = feature["properties"].get("messages") or [[]]
    head = {name: i for i, name in enumerate(rows[0])}
    ends = [((int(r[head["Latitude"]]), int(r[head["Longitude"]])), ground(r[head["WayTags"]])) for r in rows[1:]]
    sol, at = [], 0
    for point in points[1:]:
        sol.append(ends[min(at, len(ends) - 1)][1] if ends else "i")
        if at < len(ends) and _key(point) == ends[at][0]:
            at += 1
    return Trace(points, "".join(sol))


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # sur la machine : jamais par le proxy


def fetch(url: str, timeout: float) -> str:
    """Une question au moteur. Ses refus (400) disent pourquoi, en anglais."""
    try:
        with _OPENER.open(url, timeout=timeout) as answer:
            return answer.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.read().decode("utf-8", "replace")


def _why(text: str) -> str:
    if "datafile" in text and "not found" in text:
        return "carte"
    if "from-position" in text or "start island" in text:
        return "depart"
    if "to-position" in text:
        return "arrivee"
    return "chemin"


def _path(points: Sequence[Sequence[float]]) -> str:
    return ",".join(f"{p[1]:.6f},{p[0]:.6f}" for p in points)


class Moteur:
    def __init__(self, url: str, timeout: float = TIMEOUT) -> None:
        self.url, self.timeout = url.rstrip("/"), timeout
        self._kept: OrderedDict[str, Trace] = OrderedDict()
        self._lock = threading.Lock()

    def _question(self, points, mur, interdits, evites, couts: Couts, pris=()) -> str:
        costs = [f"profile:route_x={couts.route:.2f}", f"profile:chemin_x={couts.chemin:.2f}",
                 f"profile:grand_x={couts.grand:.2f}", f"profile:uphillcost={couts.montee:.0f}"]
        # BRouter reconnaît un réglage déjà chargé à la SOMME de ses valeurs : « route 1, chemin 20 » et « route 20,
        # chemin 1 » s'y confondent, et il ressert l'ancien. Cette clé, que le profil ignore, les distingue.
        parts = ["lonlats=" + "|".join(_path([p]) for p in points), f"profile={PROFILE}", "alternativeidx=0",
                 "format=geojson", *costs, f"profile:cle={zlib.crc32('&'.join(costs).encode())}"]
        if mur:
            parts.append("polylines=" + _path([*mur, mur[0]]))
        if interdits:
            parts.append("polygons=" + "|".join(_path([*p, p[0]]) for p in interdits))
        circles = [f"{_path([p])},{AVOID_M}" for p in evites]
        if couts.repris:
            circles += [f"{_path([p])},{TAKEN_M},{couts.repris:.0f}" for p in pris]
        if circles:
            parts.append("nogos=" + "|".join(circles))
        return f"{self.url}/brouter?" + "&".join(parts)

    def relier(self, points: Sequence[Sequence[float]], *, mur: Sequence | None = None, interdits: Sequence = (),
               evites: Sequence = (), pris: Sequence = (), couts: Couts = Couts(), garder: bool = True) -> Trace:
        """Le tracé qui passe par ``points``, dans l'ordre. ``evites`` : là, jamais ; ``pris`` : là, de préférence ailleurs
        (Couts.repris). ``garder`` : la réponse resservira (retouche à la main)."""
        url = self._question(points, mur, interdits, evites, couts, pris)
        if garder:
            with self._lock:
                if url in self._kept:
                    self._kept.move_to_end(url)
                    return self._kept[url]
        try:
            text = fetch(url, self.timeout)
        except (OSError, urllib.error.URLError) as exc:
            raise MoteurArrete() from exc
        if not text.lstrip().startswith("{"):
            raise PasDeChemin(_why(text))
        trace = read_answer(text)
        # loin de tout chemin, le moteur accroche le point à des kilomètres sans rien dire
        if geo.metres(trace.points[0], points[0]) > FAR_M:
            raise PasDeChemin("depart")
        if geo.metres(trace.points[-1], points[-1]) > FAR_M:
            raise PasDeChemin("arrivee")
        if garder:
            with self._lock:
                self._kept[url] = trace
                while len(self._kept) > KEPT:
                    self._kept.popitem(last=False)
        return trace

    def repond(self) -> bool:
        """Le moteur est-il en marche ? (une question sans réponse possible suffit à le savoir)"""
        try:
            fetch(f"{self.url}/brouter", 3)
        except (OSError, urllib.error.URLError):
            return False
        return True


_ENGINES: dict[str, Moteur] = {}


def actuel() -> Moteur | None:
    """Le moteur de ce serveur (le même objet d'une requête à l'autre, pour ses réponses gardées) ; None : pas installé."""
    url = adresse()
    return _ENGINES.setdefault(url, Moteur(url)) if url else None
