"""Composer des boucles : la partie que les moteurs de chemins font mal (ils tournent autour d'un cercle, sans regarder
ni la zone, ni le terrain, ni le dénivelé).

La méthode, mise au point avec le vrai moteur sur une vraie carte de campagne :
- tirer au hasard deux à quatre points de passage dans la zone, rangés par angle pour que la boucle ne se croise pas ;
- les relier par les chemins ; trop long ou trop court, on rapproche ou on éloigne les points du départ ;
- couper les culs-de-sac où un point de passage a pu tomber ;
- apprendre en route, lot après lot : combien les chemins allongent la ligne droite, et ce que doit « coûter » un mètre de
  route ou de chemin pour tomber sur la part de chemin demandée ;
- noter, puis choisir une à une les meilleures assez différentes des précédentes."""
from __future__ import annotations

import math
import random
import statistics
import time
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from . import geo
from .moteur import AVOID_M, HOME_M, Couts, MoteurArrete, ParcoursError, PasDeChemin, Trace

SIX = 6
NEAR = 0.05                  # la distance voulue, à 5 % près
SHARED = 0.5                 # deux propositions ont moins de la moitié de leur tracé en commun
SEEN = 0.7                   # « Encore » : assez loin de ce qui a déjà été montré
DOUBLE = 0.15                # au-delà, on repasse trop au même endroit
DOUBLE_OK = 0.6              # … quand le coureur accepte les passages en double
OFF_SHARE = 0.15             # la part de chemin s'écarte plus que ça de la demande : on le dit
BATCH, BATCHES, ENOUGH = 12, 14, 45
WORKERS = 2                  # le serveur a peu de cœurs, et le moteur n'en prend pas plus
POOL, POOL_S = 4_000, 1.0     # les points de passage possibles, et le temps qu'on passe à les tirer
DISTANCES = (1_000, 60_000)


class DemandeImpossible(ParcoursError):
    """La demande ne peut pas aboutir telle quelle : la phrase dit quoi changer."""


@dataclass
class Demande:
    depart: Sequence[float]
    zone: Sequence[Sequence[float]]
    distance_m: float
    arrivee: Sequence[float] | None = None           # None : une boucle
    part_chemin: float = 0.5
    cran_dplus: int = 3                              # 1 le plus plat … 5 le plus vallonné de la zone
    dplus_m: float | None = None                     # un D+ précis passe avant le cran
    passages: Sequence[Sequence[float]] = ()
    direction: float | None = None                   # degrés : 0 nord, 90 est…
    eviter_grands_axes: bool = True
    accepter_doubles: bool = False
    interdits: Sequence[Sequence[Sequence[float]]] = ()
    evites: Sequence[Sequence[float]] = ()

    def check(self) -> None:
        if len(self.zone) < 3:
            raise DemandeImpossible("Dessine d'abord ta zone : il lui faut au moins trois coins.")
        if not DISTANCES[0] <= self.distance_m <= DISTANCES[1]:
            raise DemandeImpossible("Choisis une distance entre 1 et 60 km.")
        for point, text in [(self.depart, "Ton départ est en dehors de la zone : déplace-le, ou agrandis la zone."),
                            (self.arrivee, "Ton arrivée est en dehors de la zone : déplace-la, ou agrandis la zone."),
                            *((p, "Un lieu où passer est en dehors de la zone : enlève-le, ou agrandis la zone.")
                              for p in self.passages)]:
            if point is not None and not geo.inside(point, self.zone):
                raise DemandeImpossible(text)
            if point is not None and any(geo.inside(point, area) for area in self.interdits):
                raise DemandeImpossible("Ton départ, ton arrivée ou un lieu où passer est dans un secteur à éviter.")
            if point is not None and any(geo.metres(point, e) < 2 * AVOID_M for e in self.evites):
                raise DemandeImpossible("Ton départ, ton arrivée ou un lieu où passer touche un endroit où tu ne veux plus "
                                        "passer : enlève-le de la liste, ou déplace-toi un peu.")

    @property
    def bouts(self) -> list:
        return [self.depart] if self.arrivee is None else [self.depart, self.arrivee]


@dataclass
class Proposition:
    trace: Trace
    mesures: dict
    fraicheur: float | None = None
    note: float = 0.0


@dataclass
class Resultat:
    propositions: list[Proposition] = field(default_factory=list)
    constat: dict | None = None                      # {"quoi", "texte", "valeur"} : ce que la zone ne permet pas


def commun(a: Trace, b: Trace, bouts: Iterable[Sequence[float]], loin: dict | None = None) -> float:
    """La part du plus court des deux tracés qu'ils ont en commun, sans le premier kilomètre autour du départ (et de
    l'arrivée) : on sort de chez soi par les mêmes rues. ``loin`` garde ce qui ne dépend que d'un tracé : choisir en
    compare des milliers de paires."""
    bouts, loin = list(bouts), {} if loin is None else loin

    def far(trace: Trace) -> tuple[dict, float]:
        if id(trace) not in loin:
            kept = {k: size for k, size in trace.segments.items()
                    if all(geo.metres((k[0][0] / 1e6, k[0][1] / 1e6), p) > HOME_M for p in bouts)}
            loin[id(trace)] = kept, sum(kept.values())
        return loin[id(trace)]

    (one, size_one), (two, size_two) = far(a), far(b)
    if not one or not two:                           # tout tient dans le premier kilomètre
        one, two = a.segments, b.segments
        size_one, size_two = sum(one.values()), sum(two.values())
    return sum(size for k, size in one.items() if k in two) / max(1.0, min(size_one, size_two))


def _bearing(a: Sequence[float], b: Sequence[float]) -> float:
    return math.degrees(math.atan2((b[1] - a[1]) * math.cos(math.radians(a[0])), b[0] - a[0])) % 360


class _Recherche:
    def __init__(self, demande: Demande, moteur, rng: random.Random, limite_s: float) -> None:
        self.d, self.moteur, self.rng = demande, moteur, rng
        self.box = geo.bounds(demande.zone)
        self.around = geo.length([*demande.zone, demande.zone[0]])
        self.ratio = 1.3                             # chemin / ligne droite, réappris à chaque lot
        self.tilt = (demande.part_chemin - 0.5) * 2  # vers les chemins (+) ou vers les routes (-)
        self.zigzag = 0                              # des points de plus, tant que la boucle reste trop courte
        self.end = time.monotonic() + limite_s
        self.pool = self._pool()

    # -------------------------------------------------- des points de passage
    def _pool(self) -> list[tuple[float, float]]:
        """Des points au hasard dans la zone, tirés d'avance : dans une zone toute en longueur, ou presque toute
        interdite, il faut des milliers d'essais pour en trouver un, et une recherche en demande des milliers."""
        pool, until = [], time.monotonic() + POOL_S
        while len(pool) < POOL and time.monotonic() < until:
            p = (self.rng.uniform(self.box[0], self.box[2]), self.rng.uniform(self.box[1], self.box[3]))
            if geo.inside(p, self.d.zone) and not any(geo.inside(p, area) for area in self.d.interdits):
                pool.append(p)
        return pool or [tuple(self.d.depart)]

    def _random_point(self) -> tuple[float, float]:
        return self.rng.choice(self.pool)

    def _ordered(self, stops: list) -> list:
        d = self.d
        if d.arrivee is not None:                    # de A vers B : dans l'ordre où on les croise
            kx = math.cos(math.radians(d.depart[0]))
            ax, ay = (d.arrivee[1] - d.depart[1]) * kx, d.arrivee[0] - d.depart[0]
            return sorted(stops, key=lambda p: (p[1] - d.depart[1]) * kx * ax + (p[0] - d.depart[0]) * ay)
        middle = (statistics.mean([d.depart[0], *(p[0] for p in stops)]),
                  statistics.mean([d.depart[1], *(p[1] for p in stops)]))
        first = _bearing(middle, d.depart)
        out = sorted(stops, key=lambda p: (_bearing(middle, p) - first) % 360)
        return out if self.rng.random() < 0.5 else out[::-1]

    def _route(self, stops: Sequence) -> list:
        return [self.d.depart, *stops, self.d.arrivee if self.d.arrivee is not None else self.d.depart]

    def _drafts(self, count: int) -> list[list]:
        """Des suites de points dont la ligne droite, allongée comme les chemins l'allongent, tombe sur la distance ; si
        la zone n'y suffit pas, celles qui s'en approchent le plus."""
        d, found = self.d, []
        fixed = [tuple(p) for p in d.passages]
        need = d.distance_m / self.ratio
        if fixed or (d.arrivee is not None and need < 2 * geo.metres(d.depart, d.arrivee)):
            counts = (0, 1, 2)
        elif need < 0.8 * self.around:
            counts = (2, 3, 3, 4)
        else:                                        # une longue sortie dans une petite zone : elle zigzague
            counts = tuple(n + self.zigzag for n in (4, 5, 6, 7, 8))
        for tried in range(900):
            extra = self.rng.choice(counts)
            stops = self._ordered([*fixed, *(self._random_point() for _ in range(extra))])
            if d.direction is not None and stops and not fixed:
                middle = (statistics.mean(p[0] for p in stops), statistics.mean(p[1] for p in stops))
                if abs((_bearing(d.depart, middle) - d.direction + 180) % 360 - 180) > 50:
                    continue
            route = self._route(stops)
            sizes = [geo.metres(a, b) for a, b in zip(route, route[1:])]
            if not fixed and d.arrivee is None and min(sizes) < need / len(sizes) * 0.25 and tried < 600:
                continue                             # deux points collés : une boucle à deux branches
            found.append((abs(sum(sizes) * self.ratio / d.distance_m - 1), len(found), stops))
            if tried > 60 and sum(gap <= 0.06 for gap, *_ in found[-200:]) >= count:
                break
        good = [stops for gap, _, stops in found if gap <= 0.06]
        return good[:count] if len(good) >= count else [stops for _, _, stops in sorted(found)[:count]]

    # -------------------------------------------------- un essai
    def _costs(self) -> Couts:
        tilt = max(-1.6, min(1.6, self.tilt + self.rng.gauss(0, 0.35)))
        return Couts(route=math.exp(max(0.0, tilt)), chemin=math.exp(max(0.0, -tilt)),
                     grand=6.0 if self.d.eviter_grands_axes else 1.5)

    def _pull(self, point: Sequence[float], factor: float) -> tuple[float, float]:
        """Rapproche ou éloigne un point du départ (ou de la ligne A-B)."""
        base = self.d.depart
        if self.d.arrivee is not None:
            a, b = self.d.depart, self.d.arrivee
            size = (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2
            t = max(0.0, min(1.0, ((point[0] - a[0]) * (b[0] - a[0]) + (point[1] - a[1]) * (b[1] - a[1])) / size)) if size else 0
            base = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
            factor = factor ** 1.6
        return base[0] + (point[0] - base[0]) * factor, base[1] + (point[1] - base[1]) * factor

    def _one(self, job: tuple[list, Couts]) -> tuple[Trace, float] | None:
        """Le tracé le plus proche de la distance voulue en trois essais, et son rapport à la ligne droite."""
        stops, costs = job
        d, best = self.d, None
        fixed = {tuple(p) for p in d.passages}
        for _ in range(3):
            if time.monotonic() > self.end:
                break
            route = self._route(stops)
            try:
                trace = self.moteur.relier(route, mur=d.zone, interdits=d.interdits, evites=d.evites, couts=costs,
                                           garder=False)
            except PasDeChemin as exc:
                if exc.raison == "carte" or (exc.raison == "depart" or (exc.raison == "arrivee" and d.arrivee is None)):
                    raise PasDeChemin("carte" if exc.raison == "carte" else "depart") from None
                if exc.raison == "arrivee":
                    raise
                break
            if not d.accepter_doubles or d.arrivee is not None:
                trace = trace.sans_culs_de_sac(garder=d.passages)
            if len(trace.points) < 4:
                break
            size = trace.mesures()["distance_m"]
            straight = geo.length(route) or 1.0
            if best is None or abs(size - d.distance_m) < abs(best[0].mesures()["distance_m"] - d.distance_m):
                best = trace, size / straight
            factor = d.distance_m / size
            if abs(factor - 1) <= NEAR * 0.8:
                break
            moved = [p if tuple(p) in fixed else self._pull(p, factor) for p in stops]
            if moved == list(stops) or not all(geo.inside(p, d.zone) for p in moved):
                break
            stops = moved
        return best

    # -------------------------------------------------- tous les essais
    def run(self, suivi: Callable[[float], None]) -> list[Trace]:
        d, found, keys = self.d, [], set()
        longest, better = 0.0, 0
        with ThreadPoolExecutor(WORKERS) as pool:
            for batch in range(BATCHES):
                if time.monotonic() > self.end:
                    break
                out = [x for x in pool.map(self._one, [(stops, self._costs()) for stops in self._drafts(BATCH)]) if x]
                for trace, _ in out:
                    key = frozenset(trace.segments)
                    if key not in keys:
                        keys.add(key)
                        found.append(trace)
                if out:
                    self.ratio = max(1.05, min(2.5, 0.4 * self.ratio + 0.6 * statistics.median(r for _, r in out)))
                    mean = statistics.mean(t.mesures()["chemin"] for t, _ in out)
                    self.tilt = max(-1.4, min(1.4, self.tilt + 1.2 * (d.part_chemin - mean)))
                near = sum(self.near(t) for t in found)
                suivi(min(0.99, max((batch + 1) / BATCHES, near / ENOUGH)))
                size = max((t.mesures()["distance_m"] for t in found), default=0.0)
                if size > longest * 1.02:
                    longest, better = size, batch
                if not near and size < d.distance_m:
                    self.zigzag = min(8, self.zigzag + 2)
                if near >= ENOUGH or (not near and batch >= better + 3):
                    break                            # assez pour bien choisir, ou une zone qui n'y suffit pas
        return found

    def near(self, trace: Trace) -> bool:
        return abs(trace.mesures()["distance_m"] / self.d.distance_m - 1) <= NEAR


def _score(good: list[Proposition], d: Demande) -> None:
    """La note : 0 est parfait. Le D+ se juge par rapport aux autres boucles trouvées, sauf s'il est donné en mètres."""
    climbs = sorted((p.mesures["dplus"] or 0) / p.mesures["distance_m"] for p in good)
    for p in good:
        m = p.mesures
        up = m["dplus"] or 0
        if d.dplus_m is not None:
            gap = abs(up - d.dplus_m) / max(50.0, d.dplus_m) * 2
        else:
            rank = climbs.index(up / m["distance_m"]) / max(1, len(climbs) - 1)
            gap = abs(rank - (d.cran_dplus - 1) / 4) * (0.4 if d.cran_dplus == 3 else 1.0)
        p.note = (2 * abs(m["chemin"] - d.part_chemin) + gap + 3 * m["double"] + 0.4 * m["inconnu"]
                  + (4 * m["grand_axe"] if d.eviter_grands_axes else 0)
                  + (0.8 * (1 - p.fraicheur) if p.fraicheur is not None else 0))


def _km(metres: float) -> str:
    return f"{metres / 1000:.1f}".replace(".", ",").removesuffix(",0") + " km"


def _verdict(d: Demande, traces: list[Trace], near: list[Trace], chosen: list[Proposition]) -> dict | None:
    """Ce que la zone ne permet pas, avec le mieux trouvé : jamais une exigence baissée sans le dire."""
    kind = "boucle" if d.arrivee is None else "parcours"
    if not near:
        if not traces:
            return {"quoi": "rien", "valeur": None,
                    "texte": f"Je ne trouve aucun {kind} ici sans sortir de la zone : agrandis-la, ou déplace le départ."
                    if kind == "parcours" else "Je ne trouve aucune boucle ici sans sortir de la zone : agrandis-la, ou "
                                               "déplace le départ."}
        best = min((t.mesures()["distance_m"] for t in traces), key=lambda size: abs(size - d.distance_m))
        word = "Le plus long" if best < d.distance_m else "Le plus court"
        if kind == "boucle":
            word = "La plus longue" if best < d.distance_m else "La plus courte"
        return {"quoi": "distance", "valeur": round(best),
                "texte": f"Dans cette zone, je ne trouve pas de {kind} de {_km(d.distance_m)}. {word} que je trouve : {_km(best)}."}
    if not chosen:
        return {"quoi": "doubles", "valeur": None,
                "texte": f"Je ne trouve pas {_km(d.distance_m)} de plus sans repasser au même endroit : accepte les passages en "
                         "double, ou agrandis la zone."}
    share = min((p.mesures["chemin"] for p in chosen), key=lambda x: abs(x - d.part_chemin))
    if abs(share - d.part_chemin) > OFF_SHARE:
        few, best = ("seulement ", "Le moins") if share > d.part_chemin else ("", "Le mieux")
        return {"quoi": "chemin", "valeur": round(share, 2),
                "texte": f"Dans cette zone, je ne trouve pas {_km(d.distance_m)} avec {few}{round(d.part_chemin * 100)} % de "
                         f"chemin. {best} : {round(share * 100)} %."}
    if d.dplus_m is not None:
        up = min((p.mesures["dplus"] or 0 for p in chosen), key=lambda x: abs(x - d.dplus_m))
        if abs(up - d.dplus_m) > max(20.0, 0.25 * d.dplus_m):
            return {"quoi": "dplus", "valeur": round(up),
                    "texte": f"Dans cette zone, je ne trouve pas {_km(d.distance_m)} avec {round(d.dplus_m)} m de D+. "
                             f"Le mieux : {round(up)} m."}
    return None


def chercher(demande: Demande, moteur, *, rng: random.Random | None = None, frais=None, deja: Sequence[Trace] = (),
             suivi: Callable[[float], None] | None = None, limite_s: float = 30) -> Resultat:
    """Jusqu'à six propositions, et ce que la zone ne permet pas. ``frais`` : un objet dont ``part(trace)`` dit la part
    pas prise depuis trois mois ; ``deja`` : les tracés déjà montrés."""
    demande.check()
    suivi = suivi or (lambda part: None)
    search = _Recherche(demande, moteur, rng or random.Random(), limite_s)
    traces = [t for t in search.run(suivi) if all(geo.inside(p, demande.zone) for p in t.points)]
    near = [t for t in traces if search.near(t)]
    limit = DOUBLE_OK if demande.accepter_doubles else DOUBLE
    good = [Proposition(t, t.mesures(), frais.part(t) if frais else None) for t in near if t.mesures()["double"] <= limit]
    _score(good, demande)
    chosen: list[Proposition] = []
    far: dict = {}
    for p in sorted(good, key=lambda p: p.note):
        if (all(commun(p.trace, q.trace, demande.bouts, far) < SHARED for q in chosen)
                and all(commun(p.trace, old, demande.bouts, far) < SEEN for old in deja)):
            chosen.append(p)
        if len(chosen) == SIX:
            break
    suivi(1)
    if not chosen and good and deja:
        return Resultat([], {"quoi": "fini", "valeur": None,
                             "texte": "J'ai fait le tour pour ces réglages : change la distance, la part de chemin ou la zone "
                                      "pour en voir d'autres."})
    return Resultat(chosen, _verdict(demande, traces, near, chosen))
