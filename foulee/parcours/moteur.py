"""BRouter, le moteur qui relie des points par les chemins (un programme à part, sur le serveur : le script
installer-parcours.sh), et le tracé qu'il rend.

Foulée ne lui demande que ça. La zone du coureur lui est donnée comme un mur (« polylines » : une ligne qu'aucun chemin
ne franchit) ; un secteur interdit, comme une surface ; un chemin à éviter, comme un petit rond."""
from __future__ import annotations

import json
import math
import os
import threading
import urllib.error
import urllib.request
import zlib
from collections import Counter, OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cached_property

from . import geo, voies
from .voies import ground  # noqa: F401 (le sol d'une voie, lu ici depuis toujours)

PROFILE = "foulee"           # foulee.brf, à côté de ce fichier
TIMEOUT = 20
FAR_M = 250                  # au-delà, le point demandé n'est pas sur un chemin : le moteur irait le chercher loin
AVOID_M = 15                 # « Ne plus passer ici » : un rond assez petit pour laisser la rue d'à côté
TAKEN_M = 25                 # « déjà pris » : un rond posé de loin en loin sur le tracé, où passer coûte plus cher
RUN_M = 150                  # l'écart entre deux ronds « déjà couru »
HOME_M = 1000                # l'impasse d'où l'on part se refait forcément : pas un passage en double
SPUR_M = 500                 # un aller-retour plus court n'est jamais voulu, même par qui accepte de repasser au même endroit
SAME_M = 1.5                 # au même endroit : l'arrondi des points de la carte
THIN = 0.03                  # un tour plus plat que ça est un aller-retour (geo.roundness)
KEPT = 256                   # réponses gardées (retoucher un tracé redemande souvent les mêmes bouts)
NO_ALTITUDE = -8000          # BRouter écrit -8192 là où il n'a pas l'altitude

GENTLE = 1.5                 # la pente (%) à partir de laquelle une montée se compte, pour qui veut du plat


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
    """Ce que « coûte » un mètre de petite route, de chemin et de grand axe (et de sa traversée d'un ``bourg``, où il a son
    trottoir), ce qu'un mètre de montée ou un ``virage`` à angle droit valent de détour, et ce que coûte en plus un mètre
    dans un rond « déjà pris » : le moteur prend le trajet le moins cher.

    Le reste s'ajoute, en part du coût : 2 rend la voie trois fois plus chère. ``sombre`` sans éclairage, ``boue`` boueuse,
    ``bruit`` bruyante, ``bois`` en forêt, ``clairiere`` hors forêt, ``sec`` loin de l'eau, ``sentier`` étroite, ``piste``
    large. ``pente`` : la pente à partir de laquelle ``montee`` et ``descente`` se paient. ``couru`` : ce que coûte en plus un
    mètre déjà couru un jour, pour qui veut découvrir."""
    route: float = 1.0
    chemin: float = 1.0
    grand: float = 6.0
    bourg: float = 1.0
    virage: float = 0.0
    montee: float = 0.0
    repris: float = 0.0
    sombre: float = 0.0
    boue: float = 0.0
    bruit: float = 0.0
    bois: float = 0.0
    clairiere: float = 0.0
    sec: float = 0.0
    sentier: float = 0.0
    piste: float = 0.0
    descente: float = 0.0
    pente: float = GENTLE
    couru: float = 0.0


EXTRAS = ("sombre", "boue", "bruit", "bois", "clairiere", "sec", "sentier", "piste")


def adresse() -> str | None:
    """Où joindre le moteur (/etc/default/foulee, écrit par installer-parcours.sh) ; None : pas installé."""
    return (os.environ.get("FOULEE_PARCOURS") or "").rstrip("/") or None


def _key(point: Sequence[float]) -> tuple[int, int]:
    return round(point[0] * 1e6), round(point[1] * 1e6)


def _turns(points: Sequence, at: int) -> bool:
    """Le tracé fait-il demi-tour à ce point ? (à 15° près : une rue qui part en épi n'en est pas un)"""
    if not 0 < at < len(points) - 1:
        return False
    a, b, c = points[at - 1], points[at], points[at + 1]
    kx = math.cos(math.radians(b[0]))
    ux, uy, vx, vy = (b[1] - a[1]) * kx, b[0] - a[0], (c[1] - b[1]) * kx, c[0] - b[0]
    return ux * vx + uy * vy < -0.966 * math.hypot(ux, uy) * math.hypot(vx, vy)


@dataclass
class _Retour:
    """Un demi-tour : sur quelle longueur le retour suit l'aller, le dernier point à garder de l'un, le premier de l'autre, et le
    bout de voie qui les relie (None : ils sont au même endroit). ``zigzag`` : il y a un autre demi-tour au bout."""
    size: float
    left: int
    right: int
    part: int | None
    zigzag: bool


def _way_back(points: Sequence, tip: int, kept: set) -> _Retour | None:
    """Suit l'aller et le retour à partir d'un demi-tour, du même pas, tant qu'ils se superposent ; None : ce n'en est pas un.
    Les points de l'un ne sont pas toujours ceux de l'autre : un point de passage peut tomber entre deux carrefours."""
    if not _turns(points, tip) or _key(points[tip]) in kept:
        return None
    left = right = tip
    out = back = size = 0.0                          # ce qu'on a suivi de l'aller, du retour ; jusqu'où ils se superposent
    while left > 0 and right < len(points) - 1:
        a, b, c, d = points[left], points[left - 1], points[right], points[right + 1]
        one, two = geo.metres(a, b), geo.metres(c, d)
        step = min(out + one, back + two)
        far_out, far_back = out + one - step < SAME_M, back + two - step < SAME_M      # lequel arrive à son point suivant
        p = b if far_out else geo.between(a, b, (step - out) / one)
        q = d if far_back else geo.between(c, d, (step - back) / two)
        if geo.metres(p, q) > SAME_M:
            break
        size = step
        if far_out:
            left, out = left - 1, out + one
        if far_back:
            right, back = right + 1, back + two
        if _key(points[left]) in kept or _key(points[right]) in kept:
            break
    if not size:
        return None
    zigzag = _turns(points, left) or _turns(points, right)
    if abs(out - back) < SAME_M:
        return _Retour(size, left, right, None, zigzag)
    if back > out:                                   # le retour s'arrête entre deux points de l'aller
        return _Retour(size, left - 1, right, left - 1, zigzag)
    return _Retour(size, left, right + 1, right, zigzag)


@dataclass(eq=True)
class Trace:
    """Un tracé : ses points (latitude, longitude, altitude ou None), le sol de chaque segment (une lettre), et ses traits
    (un caractère, voies.py) ; pas de traits : on ne les connaît pas (un tout droit, un parcours gardé d'avant)."""
    points: list[tuple[float, float, float | None]]
    sol: str
    traits: str = ""

    def sans_culs_de_sac(self, garder: Sequence[Sequence[float]] = (), courts: float = math.inf, zigzags: bool = True) -> Trace:
        """Sans les allers-retours : un point de passage tombé au bout d'une impasse, ou un peu derrière le précédent, y envoie
        et en ramène. Les lieux à ``garder`` sont ceux que le coureur a demandés : on y va, même au bout d'une impasse.
        ``courts`` : seulement ceux de moins de tant de mètres (l'aller) ; et les ``zigzags``, où la même rue se prend trois
        fois, quelle que soit leur longueur."""
        kept = {_key(min(self.points, key=lambda p, place=place: geo.metres(p, place))) for place in garder}
        points, parts = [self.points[0]], []
        for point, letter, trait in zip(self.points[1:], self.sol, self.traits or " " * len(self.sol)):
            if _key(point) != _key(points[-1]):
                points.append(point)
                parts.append((letter, trait))
        tip = 1
        while tip < len(points) - 1:
            back = _way_back(points, tip, kept)
            if back is None or (back.size >= courts and not (zigzags and back.zigzag)):
                tip += 1
                continue
            left, right = back.left, back.right
            if back.part is None:                    # l'aller et le retour se séparent au même point : un seul reste
                del points[left + 1:right + 1], parts[left:right]
            else:
                letter, trait = parts[back.part]
                if back.part == left and trait != " ":   # ce bout de l'aller ne va plus jusqu'au carrefour qui le finissait
                    trait = voies.LETTERS[voies.FLAGS[trait] & ~voies.CARREFOUR]
                points[left + 1:right], parts[left:right] = [], [(letter, trait)]
            tip = max(1, left - 1)                   # ce qui se touche maintenant peut former un autre demi-tour
        return Trace(points, "".join(a for a, _ in parts), "".join(b for _, b in parts) if self.traits else "")

    def sans_crochets(self, metres: float, garder: Sequence[Sequence[float]] = ()) -> Trace:
        """Sans les petits tours sur soi-même : le tracé quitte sa route, fait le tour d'un pâté de maisons de moins de
        ``metres`` et revient au même carrefour. Un lieu à ``garder`` excuse le détour qui y mène ; un aller-retour n'est pas
        un tour (sans_culs_de_sac dit lesquels rester)."""
        kept = {_key(min(self.points, key=lambda p, place=place: geo.metres(p, place))) for place in garder}
        points, sol, traits = [self.points[0]], [], []
        runs, seen = [0.0], {_key(self.points[0]): 0}
        last = len(self.points) - 1
        for k in range(1, last + 1):
            key = _key(self.points[k])
            points.append(self.points[k])
            sol.append(self.sol[k - 1])
            traits.append(self.traits[k - 1] if self.traits else "")
            runs.append(runs[-1] + geo.metres(self.points[k - 1], self.points[k]))
            at = seen.get(key)
            # un départ et une arrivée au même endroit, c'est une boucle, pas un crochet
            if at is not None and not (at == 0 and k == last) and runs[-1] - runs[at] < metres \
                    and not any(_key(p) in kept for p in points[at + 1:-1]) and geo.roundness(points[at:]) > THIN:
                for p in points[at + 1:-1]:
                    if seen.get(_key(p), -1) > at:
                        del seen[_key(p)]
                del points[at + 1:], sol[at:], traits[at:], runs[at + 1:]
            else:
                seen[key] = len(points) - 1
        return Trace(points, "".join(sol), "".join(traits))

    def sans_la_fin(self, metres: float) -> Trace:
        """Le même, arrêté un peu avant le bout, à un point du tracé (il lui en reste au moins un segment)."""
        at, left = len(self.points) - 1, metres
        while at > 1 and left > 0:
            left -= geo.metres(self.points[at - 1], self.points[at])
            at -= 1
        return Trace(self.points[:at + 1], self.sol[:at], self.traits[:at])

    def inverse(self) -> Trace:
        """Le même, couru dans l'autre sens : le carrefour qui finissait un segment en finit un autre."""
        flags = [voies.FLAGS[t] for t in self.traits]
        cross = [f & voies.CARREFOUR for f in flags]
        turned = [flags[i] & ~voies.CARREFOUR | (cross[i - 1] if i else cross[-1]) for i in range(len(flags) - 1, -1, -1)]
        return Trace(self.points[::-1], self.sol[::-1], "".join(voies.LETTERS[f] for f in turned))

    @cached_property
    def _steps(self) -> list[tuple]:
        """Chaque segment, le même dans un sens ou dans l'autre. Au mètre près, comme un tracé montré ou gardé : il se reconnaît
        ainsi quand il revient de la page."""
        keys = [(round(round(p[0], 5) * 1e5), round(round(p[1], 5) * 1e5)) for p in self.points]
        return [(a, b) if a <= b else (b, a) for a, b in zip(keys, keys[1:])]

    @cached_property
    def segments(self) -> dict[tuple, float]:
        """Chaque segment et sa longueur : ce que deux parcours ont en commun."""
        return {step: geo.metres(p, q) for step, p, q in zip(self._steps, self.points, self.points[1:])}

    def _croisements(self) -> int:
        """Combien de fois le tracé se recoupe, sans compter là où il refait le même chemin : un « 8 » en compte un."""
        often, seen, found = Counter(self._steps), {_key(self.points[0])}, 0
        for i in range(1, len(self.points) - 1):
            key = _key(self.points[i])
            found += key in seen and often[self._steps[i - 1]] == often[self._steps[i]] == 1
            seen.add(key)
        return found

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
        by = dict.fromkeys("csrgi", 0.0)
        for size, letter in zip(sizes, self.sol):
            by[letter] += size
        again = max(0.0, sum(sizes) - sum(self.segments.values()) - min(self._home(), HOME_M))
        altitudes = geo.filled([p[2] for p in self.points])
        up, down = geo.climb(altitudes) if altitudes else (None, None)
        out = {"distance_m": sum(sizes), "dplus": up, "dmoins": down, "chemin": (by["c"] + by["s"]) / total,
               "sentier": by["s"] / total, "route": (by["r"] + by["g"]) / total, "inconnu": by["i"] / total,
               "grand_axe": by["g"] / total, "double": again / total,
               "demi_tours": sum(_turns(self.points, k) for k in range(1, len(self.points) - 1)),
               "virages": geo.corners(self.points), "croisements": self._croisements()}
        if self.traits:
            seen: dict[str, float] = {}
            for size, trait in zip(sizes, self.traits):
                seen[trait] = seen.get(trait, 0.0) + size
            for name, flag in voies.NAMES.items():
                out[name] = sum(size for trait, size in seen.items() if voies.FLAGS[trait] & flag) / total
            out["carrefours"] = sum(voies.FLAGS[t] & voies.CARREFOUR != 0 for t in self.traits)
            out["axe_dehors"] = sum(size for size, letter, trait in zip(sizes, self.sol, self.traits)
                                    if letter == "g" and not voies.FLAGS[trait] & voies.ECLAIRE) / total
        return out

    @cached_property
    def pentes(self) -> list[float]:
        """La pente (%) tout du long, un chiffre tous les 50 m (geo.slopes) ; vide : pas d'altitude."""
        return geo.slopes(self.points)

    @property
    def pente_max(self) -> float | None:
        return max(map(abs, self.pentes), default=None)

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
    node = head.get("NodeTags")
    ends = [((int(r[head["Latitude"]]), int(r[head["Longitude"]])),
             *voies.read(r[head["WayTags"]], r[node] if node is not None else "")) for r in rows[1:]]
    sol, traits, at = [], [], 0
    for point in points[1:]:
        letter, flags = ends[min(at, len(ends) - 1)][1:] if ends else ("i", 0)
        last = at < len(ends) and _key(point) == ends[at][0]
        sol.append(letter)
        traits.append(voies.LETTERS[flags if last else flags & ~voies.CARREFOUR])   # le carrefour est au bout de la voie
        at += last
    return Trace(points, "".join(sol), "".join(traits))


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
        self.sait: set[str] = set()                  # les balises calculées déjà vues : forest, river, noise

    def _question(self, points, mur, interdits, evites, couts: Couts, pris=(), cercle=None, courus=()) -> str:
        costs = [f"profile:route_x={couts.route:.2f}", f"profile:chemin_x={couts.chemin:.2f}",
                 f"profile:grand_x={couts.grand:.2f}", f"profile:bourg_x={couts.bourg:.2f}",
                 f"profile:virage_x={couts.virage:.0f}", f"profile:uphillcost={couts.montee:.0f}",
                 *(f"profile:{name}_x={value:.2f}" for name in EXTRAS if (value := getattr(couts, name)))]
        if couts.descente:
            costs.append(f"profile:downhillcost={couts.descente:.0f}")
        if couts.pente != GENTLE:
            costs += [f"profile:uphillcutoff={couts.pente:.1f}", f"profile:downhillcutoff={couts.pente:.1f}"]
        # BRouter reconnaît un réglage déjà chargé à la SOMME de ses valeurs : « route 1, chemin 20 » et « route 20,
        # chemin 1 » s'y confondent, et il ressert l'ancien. Cette clé, que le profil ignore, les distingue.
        parts = ["lonlats=" + "|".join(_path([p]) for p in points), f"profile={PROFILE}", "alternativeidx=0",
                 "format=geojson", *costs, f"profile:cle={zlib.crc32('&'.join(costs).encode())}"]
        walls = [ring for ring in (mur, geo.circle(*cercle) if cercle else None) if ring]
        if walls:
            parts.append("polylines=" + "|".join(_path([*ring, ring[0]]) for ring in walls))
        if interdits:
            parts.append("polygons=" + "|".join(_path([*p, p[0]]) for p in interdits))
        circles = [f"{_path([p])},{AVOID_M}" for p in evites]
        if couts.repris:
            circles += [f"{_path([p])},{TAKEN_M},{couts.repris:.0f}" for p in pris]
        if couts.couru:                              # un rond tous les RUN_M : son surcoût vaut pour toute la voie
            circles += [f"{_path([p])},{TAKEN_M},{couts.couru * RUN_M / (2 * TAKEN_M):.0f}" for p in courus]
        if circles:
            parts.append("nogos=" + "|".join(circles))
        return f"{self.url}/brouter?" + "&".join(parts)

    def relier(self, points: Sequence[Sequence[float]], *, mur: Sequence | None = None, interdits: Sequence = (),
               evites: Sequence = (), pris: Sequence = (), couts: Couts = Couts(), cercle: tuple | None = None,
               courus: Sequence = (), garder: bool = True) -> Trace:
        """Le tracé qui passe par ``points``, dans l'ordre. ``evites`` : là, jamais ; ``pris`` : là, de préférence ailleurs
        (Couts.repris) ; ``courus`` : pareil, pour ce qui a déjà été couru un jour (Couts.couru). ``cercle`` (son centre, son rayon en mètres) : un second mur, pour rester près du départ.
        ``garder`` : la réponse resservira (retouche à la main)."""
        url = self._question(points, mur, interdits, evites, couts, pris, cercle, courus)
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
        if len(self.sait) < 3:
            self.sait |= voies.estimated(text)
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
