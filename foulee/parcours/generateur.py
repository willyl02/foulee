"""Composer des boucles : la partie que les moteurs de chemins font mal (ils tournent autour d'un cercle, sans regarder
ni la zone, ni le terrain, ni le dénivelé).

La méthode, mise au point avec le vrai moteur sur une vraie carte de campagne :
- tirer au hasard deux à quatre points de passage dans la zone, rangés par angle pour que la boucle ne se croise pas ;
- les relier étape par étape, chaque étape évitant ce que les précédentes ont pris : demandée d'un coup, la boucle va à un
  point et en revient par le même chemin, et plus de la moitié du tracé partait en culs-de-sac ;
- couper les culs-de-sac qui restent ;
- trop long ou trop court : pousser un côté de la boucle, ou rapprocher ou éloigner ses points du départ ;
- apprendre en route, lot après lot : combien les chemins allongent la ligne droite, et ce que doit « coûter » un mètre de
  route ou de chemin pour tomber sur la part de chemin demandée ;
- noter la fidélité à la demande d'abord (le sol, le relief), la fraîcheur ensuite ;
- écarter ce qui s'en éloigne quand il y a mieux, puis choisir une à une les meilleures assez différentes des précédentes.

À la campagne, une demande tranchée (tout route, tout chemin) n'a souvent que deux ou trois réponses : mieux vaut les montrer
seules, et dire ce qui en donnerait d'autres, que compléter avec des boucles qui n'ont rien à voir."""
from __future__ import annotations

import math
import random
import statistics
import time
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from . import geo
from .moteur import AVOID_M, HOME_M, TAKEN_M, Couts, ParcoursError, PasDeChemin, Trace

SIX = 6
NEAR = 0.05                  # la distance voulue, à 5 % près
SHARED = 0.5                 # deux propositions ont moins de la moitié de leur tracé en commun…
SHARED_MORE = 0.65           # … ou un peu plus quand il n'y en a pas six : c'est toujours un autre parcours
SEEN = 0.7                   # « Encore » : assez loin de ce qui a déjà été montré
DOUBLE = 0.15                # au-delà, on repasse trop au même endroit
DOUBLE_OK = 0.6              # … quand le coureur accepte les passages en double
OFF_SHARE = 0.10             # la part de chemin s'écarte plus que ça de la demande : on le dit
SOL = 0.15                   # une boucle tient la demande : sa part de chemin est à 15 points près…
AXES = 0.10                  # … elle ne fait que croiser les grands axes, ou en sortir (« éviter les grands axes »)…
RELIEF = 0.35                # … et son relief est au bon endroit, de la plus plate trouvée (0) à la plus vallonnée (1)
SLOPE = 10.0                 # moins de 10 m de D+ par km entre ces deux-là : le relief ne départage presque plus
STEEP = 3.0                  # la voie dont on ne veut pas coûte jusqu'à vingt fois l'autre (exponentielle de 3)
FEW = 3                      # moins de trois propositions : on dit ce qui en donnerait d'autres
BATCH, BATCHES = 12, 14
SOON, LATER = 3, 8           # six propositions : on s'arrête au 3e lot si elles sont excellentes, au 8e sinon
FINE = 0.2                   # « excellentes » : leur note moyenne (0 est parfait)
LONG_S = 14                  # au-delà, on s'en tient à ce qu'on a trouvé
TRIES = 5                    # une boucle se corrige jusqu'à cinq fois pour tomber sur la distance
STEP_M = 120                 # l'écart entre deux ronds « déjà pris »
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
        wish = 2 * demande.part_chemin - 1           # vers les chemins (+) ou vers les routes (-), franc aux deux bouts
        self.tilt = math.copysign(abs(wish) ** 1.5 * STEEP, wish)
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
        """Les coûts d'un essai : autour de ce qu'on a appris, mais jamais tout à fait les mêmes, pour varier les boucles."""
        d, rng = self.d, self.rng
        tilt = max(-STEEP, min(STEEP, self.tilt + rng.gauss(0, 0.4)))
        route = math.exp(max(0.0, tilt))
        if d.dplus_m is not None:
            climb = rng.choice((0.0, 0.0, 40.0, 100.0))   # un D+ en mètres : on ne sait pas s'il est haut ou bas pour la zone
        else:
            climb = {1: rng.uniform(60, 120), 2: rng.uniform(25, 80)}.get(d.cran_dplus, 0.0)
        # un grand axe reste toujours pire qu'une petite route, même quand on ne veut que des chemins
        return Couts(route=route, chemin=math.exp(max(0.0, -tilt)), montee=climb,
                     grand=route * (rng.choice((6.0, 20.0)) if d.eviter_grands_axes else 1.5),
                     repris=0.0 if d.accepter_doubles else rng.choice((6, 12, 25)) * self._step() / (2 * TAKEN_M))

    def _step(self) -> float:
        """L'écart entre deux ronds « déjà pris » : plus grand sur une longue sortie, car le moteur les relit tous à chaque
        embranchement. Leur surcoût grandit d'autant."""
        return max(STEP_M, self.d.distance_m / 80)

    def _loop(self, stops: Sequence, costs: Couts) -> Trace:
        """Le tracé par ces points, étape par étape."""
        d, route = self.d, self._route(stops)
        points, sol, taken = [], "", []
        for i, place in enumerate(route[1:]):
            here, last = points[-1] if points else route[0], i == len(route) - 2
            # près de chez soi, on repasse forcément par sa rue
            avoid = [p for p in taken if geo.metres(p, here) > STEP_M and not (last and geo.metres(p, place) < HOME_M / 2)]
            try:
                leg = self.moteur.relier([here[:2], place], mur=d.zone, interdits=d.interdits, evites=d.evites, pris=avoid,
                                         couts=costs, garder=False)
            except PasDeChemin as exc:
                if exc.raison == "arrivee" and not last:
                    continue                         # ce point n'est sur aucune voie : la boucle s'en passe
                raise PasDeChemin("chemin") if exc.raison == "depart" and points else exc
            points += leg.points[1:] if points else leg.points
            sol += leg.sol
            taken += geo.resample([p[:2] for p in leg.points], self._step())
        return Trace(points, sol)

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

    def _side(self, trace: Trace, rng: random.Random) -> list[tuple[float, float]]:
        """Quatre à six points de la boucle, donc sur des voies qui passent, dont un côté poussé vers l'extérieur (trop
        courte) ou vers l'intérieur (trop longue) : le reste de la boucle est gardé."""
        d = self.d
        count = rng.choice((4, 5, 6))
        size = trace.mesures()["distance_m"]
        goals = [size * (k + 1 + rng.uniform(-0.25, 0.25)) / (count + 1) for k in range(count)]
        marks, run = [], 0.0
        for a, b in zip(trace.points, trace.points[1:]):
            run += geo.metres(a, b)
            while len(marks) < count and run >= goals[len(marks)]:
                marks.append(b[:2])
        middle = statistics.mean(p[0] for p in marks), statistics.mean(p[1] for p in marks)
        push = (d.distance_m - size) / self.ratio / 2 * rng.uniform(0.6, 1.2)
        side = rng.randrange(len(marks) - 1)
        for k in (side, side + 1):
            away = geo.metres(middle, marks[k]) or 1.0
            factor = max(0.1, 1 + push / away)
            marks[k] = tuple(m + (x - m) * factor for m, x in zip(middle, marks[k]))
        return marks

    def _next(self, stops: list, trace: Trace, rng: random.Random) -> list:
        """D'autres points de passage, pour s'approcher de la distance."""
        d = self.d
        if not d.passages and d.arrivee is None and rng.random() < 0.6:
            moved = self._side(trace, rng)
        else:
            fixed = {tuple(p) for p in d.passages}
            factor = d.distance_m / trace.mesures()["distance_m"]
            moved = [p if tuple(p) in fixed else self._pull(p, factor) for p in stops]
        return [p for p in moved if geo.inside(p, d.zone) and not any(geo.inside(p, area) for area in d.interdits)]

    def _one(self, job: tuple[list, Couts, random.Random]) -> list[tuple[Trace, float]]:
        """Une boucle, corrigée jusqu'à tomber sur la distance voulue ; toutes celles essayées, avec leur rapport à la ligne
        droite. Chaque essai a son propre hasard : ils tournent en parallèle, et une recherche doit pouvoir se rejouer."""
        stops, costs, rng = job
        d, out = self.d, []
        for _ in range(TRIES):
            if time.monotonic() > self.end:
                break
            try:
                trace = self._loop(stops, costs)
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
            out.append((trace, size / (geo.length(self._route(stops)) or 1.0)))
            if abs(d.distance_m / size - 1) <= NEAR * 0.8:
                break
            moved = self._next(stops, trace, rng)
            if moved == list(stops) or len(moved) < (2 if d.arrivee is None and not d.passages else 1):
                break
            stops = moved
        return out

    # -------------------------------------------------- tous les essais
    def run(self, suivi: Callable[[float], None], choix: Callable[[list[Trace]], list[Proposition]]) -> list[Trace]:
        """Toutes les boucles essayées. ``choix`` dit, lot après lot, ce qu'on en montrerait : c'est lui qui dit quand
        s'arrêter, pas le nombre de boucles de la bonne longueur."""
        d, found, keys = self.d, [], set()
        longest, better, shown, began = 0.0, 0, 0, time.monotonic()
        with ThreadPoolExecutor(WORKERS) as pool:
            for batch in range(BATCHES):
                if time.monotonic() > self.end:
                    break
                jobs = [(stops, self._costs(), random.Random(self.rng.random())) for stops in self._drafts(BATCH)]
                out = [x for tries in pool.map(self._one, jobs) for x in tries]
                for trace, _ in out:
                    key = frozenset(trace.segments)
                    if key not in keys:
                        keys.add(key)
                        found.append(trace)
                if out:
                    self.ratio = max(1.05, min(2.5, 0.4 * self.ratio + 0.6 * statistics.median(r for _, r in out)))
                    mean = statistics.mean(t.mesures()["chemin"] for t, _ in out)
                    self.tilt = max(-STEEP, min(STEEP, self.tilt + 1.2 * (d.part_chemin - mean)))
                near = [t for t in found if self.near(t)]
                picked = choix(near)
                shown = max(shown, len(picked))
                suivi(min(0.99, max((batch + 1) / BATCHES, (time.monotonic() - began) / LONG_S, 0.9 * shown / SIX)))
                size = max((t.mesures()["distance_m"] for t in found), default=0.0)
                if size > longest * 1.02:
                    longest, better = size, batch
                if not near and size < d.distance_m:
                    self.zigzag = min(8, self.zigzag + 2)
                if not near and batch >= better + 3:
                    break                            # la zone n'y suffit pas
                if len(picked) == SIX and (batch + 1 >= LATER or (batch + 1 >= SOON and
                                                                  statistics.mean(p.note for p in picked) < FINE)):
                    break
        return found

    def near(self, trace: Trace) -> bool:
        return abs(trace.mesures()["distance_m"] / self.d.distance_m - 1) <= NEAR


def _ground_gap(m: dict, d: Demande) -> float:
    return abs(m["chemin"] - d.part_chemin)


def _climb_gap(good: list[Proposition], d: Demande) -> Callable[[Proposition], float]:
    """L'écart au relief demandé. En mètres, il se mesure ; sur le curseur, il se compare aux boucles trouvées, et dans un
    seul sens : pour qui veut du plat, plus plat n'est jamais un défaut."""
    slope = lambda p: (p.mesures["dplus"] or 0) / p.mesures["distance_m"] * 1000  # noqa: E731
    low = min(map(slope, good), default=0.0)
    span = max(SLOPE, max(map(slope, good), default=0.0) - low)

    def gap(p: Proposition) -> float:
        if d.dplus_m is not None:
            return abs((p.mesures["dplus"] or 0) - d.dplus_m) / max(50.0, d.dplus_m)
        place = (slope(p) - low) / span              # 0 : la plus plate trouvée ; 1 : la plus vallonnée
        return max(0.0, {1: place, 2: place - 0.25, 4: 0.75 - place, 5: 1 - place}.get(d.cran_dplus, 0.0))
    return gap


def _score(good: list[Proposition], d: Demande) -> None:
    """La note : 0 est parfait. Ce que le coureur a demandé pèse le plus lourd ; la fraîcheur départage."""
    climb = _climb_gap(good, d)
    for p in good:
        m = p.mesures
        p.note = (4 * max(0.0, _ground_gap(m, d) - 0.03) + 1.5 * climb(p) + 3 * m["double"] + 0.4 * m["inconnu"]
                  + (4 * m["grand_axe"] if d.eviter_grands_axes else 0)
                  + (0.6 * (1 - p.fraicheur) if p.fraicheur is not None else 0))


def _fideles(good: list[Proposition], d: Demande) -> list[Proposition]:
    """Les boucles qui tiennent la demande ou, si la zone ne le permet pas, celles qui s'en approchent le plus. Une boucle à
    moitié dans les bois n'a rien à faire dans une demande de route quand il y en a une à 10 %."""
    for gap, fine, more in ((lambda p: p.mesures["grand_axe"] if d.eviter_grands_axes else 0.0, AXES, 0.05),
                            (lambda p: _ground_gap(p.mesures, d), SOL, 0.10), (_climb_gap(good, d), RELIEF, 0.20)):
        limit = max(fine, min(map(gap, good), default=0.0) + more)
        good = [p for p in good if gap(p) <= limit]
    return good


def _km(metres: float) -> str:
    return f"{metres / 1000:.1f}".replace(".", ",").removesuffix(",0") + " km"


def _levers(d: Demande, near: list[Trace], gap: float) -> list[dict]:
    """Ce qui rapprocherait nettement de la part de chemin demandée, d'après les boucles trouvées : accepter les grands axes,
    ou de repasser au même endroit. Chacun avec la part de chemin qu'il donne."""
    def best(axes: bool, double: bool) -> float | None:
        shares = [t.mesures()["chemin"] for t in near if (axes or t.mesures()["grand_axe"] <= AXES)
                  and t.mesures()["double"] <= (DOUBLE_OK if double else DOUBLE)]
        return min(shares, key=lambda x: abs(x - d.part_chemin), default=None)

    out = []
    for quoi, open_, share in (("grands_axes", d.eviter_grands_axes, best(True, d.accepter_doubles)),
                               ("doubles", not d.accepter_doubles, best(not d.eviter_grands_axes, True))):
        if open_ and share is not None and abs(share - d.part_chemin) < gap - 0.08:
            out.append({"quoi": quoi, "valeur": round(share, 2)})
    return out


def _others(d: Demande, near: list[Trace]) -> list[dict]:
    """Quand il y a peu de propositions : ce qui en écarte d'autres, dont le sol convient."""
    fine = [t.mesures() for t in near if _ground_gap(t.mesures(), d) <= SOL]
    out = []
    if d.eviter_grands_axes and any(m["grand_axe"] > AXES and m["double"] <= DOUBLE for m in fine):
        out.append({"quoi": "grands_axes"})
    if not d.accepter_doubles and any(DOUBLE < m["double"] <= DOUBLE_OK and m["grand_axe"] <= AXES for m in fine):
        out.append({"quoi": "doubles"})
    return out


LEVERS = {"grands_axes": "En acceptant les grands axes", "doubles": "En acceptant de repasser au même endroit"}


def _verdict(d: Demande, traces: list[Trace], near: list[Trace], fair: list[Proposition], chosen: list[Proposition],
             again: bool = False) -> dict | None:
    """Ce que la zone ne permet pas, avec le mieux trouvé et ce qui le permettrait : jamais une exigence baissée sans le
    dire. ``fair`` : toutes les boucles fidèles, déjà montrées ou non ; ``again`` : c'est un « Encore »."""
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
        other = ("d'autre boucle de " if kind == "boucle" else "d'autre parcours de ") if again else ""
        return {"quoi": "doubles", "valeur": None,
                "texte": f"Je ne trouve pas {other}{_km(d.distance_m)} sans repasser au même endroit : accepte les passages en "
                         "double, ou agrandis la zone."}
    share = min((p.mesures["chemin"] for p in fair), key=lambda x: abs(x - d.part_chemin))
    gap = abs(share - d.part_chemin)
    levers = _levers(d, near, gap)
    if gap > OFF_SHARE:
        few, best = ("seulement ", "Le moins") if share > d.part_chemin else ("", "Le mieux")
        return {"quoi": "chemin", "valeur": round(share, 2), "leviers": levers,
                "texte": f"Dans cette zone, je ne trouve pas {_km(d.distance_m)} avec {few}{round(d.part_chemin * 100)} % de "
                         f"chemin. {best} : {round(share * 100)} %."
                         + "".join(f" {LEVERS[x['quoi']]} : {round(x['valeur'] * 100)} %." for x in levers)}
    if d.dplus_m is not None:
        up = min((p.mesures["dplus"] or 0 for p in fair), key=lambda x: abs(x - d.dplus_m))
        if abs(up - d.dplus_m) > max(20.0, 0.25 * d.dplus_m):
            return {"quoi": "dplus", "valeur": round(up),
                    "texte": f"Dans cette zone, je ne trouve pas {_km(d.distance_m)} avec {round(d.dplus_m)} m de D+. "
                             f"Le mieux : {round(up)} m."}
    if len(chosen) < FEW and not again:
        others = _others(d, near)
        found = (("Je ne trouve qu'une boucle qui tient" if kind == "boucle" else "Je ne trouve qu'un parcours qui tient")
                 if len(chosen) == 1 else f"Je ne trouve que {len(chosen)} {'boucles' if kind == 'boucle' else 'parcours'} "
                                          "qui tiennent")
        return {"quoi": "peu", "valeur": None, "leviers": others,
                "texte": f"{found} ta demande dans cette zone. "
                         + (" ".join(f"{LEVERS[x['quoi']]}, il y en a d'autres." for x in others)
                            or "Agrandis-la, ou change un peu la demande, pour en voir d'autres.")}
    return None


class _Choix:
    """Des boucles trouvées aux propositions. Interrogé à chaque lot, il garde ce qui ne dépend que d'une boucle."""

    def __init__(self, demande: Demande, frais, deja: Sequence[Trace]) -> None:
        self.d, self.frais, self.deja = demande, frais, deja
        self.kept: dict[int, Proposition] = {}
        self.old: dict[int, bool] = {}
        self.far: dict = {}

    def _shared(self, a: Trace, b: Trace) -> float:
        return commun(a, b, self.d.bouts, self.far)

    def _seen(self, trace: Trace) -> bool:
        """« Encore » : trop proche d'un parcours déjà montré."""
        if id(trace) not in self.old:
            self.old[id(trace)] = any(self._shared(trace, old) >= SEEN for old in self.deja)
        return self.old[id(trace)]

    def fair(self, near: list[Trace]) -> list[Proposition]:
        """Toutes celles qui tiennent la demande, déjà montrées ou non, notées."""
        limit = DOUBLE_OK if self.d.accepter_doubles else DOUBLE
        for t in near:
            if id(t) not in self.kept and t.mesures()["double"] <= limit:
                self.kept[id(t)] = Proposition(t, t.mesures(), self.frais.part(t) if self.frais else None)
        good = [self.kept[id(t)] for t in near if id(t) in self.kept]
        _score(good, self.d)
        return _fideles(good, self.d)

    def pick(self, near: list[Trace], limits: Sequence[float] = (SHARED,)) -> list[Proposition]:
        """Les six meilleures assez différentes ; à défaut de six, un peu moins différentes."""
        new = [p for p in sorted(self.fair(near), key=lambda p: p.note) if not self._seen(p.trace)]
        chosen: list[Proposition] = []
        for limit in limits:
            for p in new:
                if len(chosen) < SIX and p not in chosen and all(self._shared(p.trace, q.trace) < limit for q in chosen):
                    chosen.append(p)
        return sorted(chosen, key=lambda p: p.note)


def chercher(demande: Demande, moteur, *, rng: random.Random | None = None, frais=None, deja: Sequence[Trace] = (),
             suivi: Callable[[float], None] | None = None, limite_s: float = LONG_S) -> Resultat:
    """Jusqu'à six propositions, et ce que la zone ne permet pas. ``frais`` : un objet dont ``part(trace)`` dit la part
    pas prise depuis trois mois ; ``deja`` : les tracés déjà montrés."""
    demande.check()
    suivi = suivi or (lambda part: None)
    search, choix = _Recherche(demande, moteur, rng or random.Random(), limite_s), _Choix(demande, frais, deja)
    traces = [t for t in search.run(suivi, choix.pick) if all(geo.inside(p, demande.zone) for p in t.points)]
    near = [t for t in traces if search.near(t)]
    fair, chosen = choix.fair(near), choix.pick(near, (SHARED, SHARED_MORE))
    suivi(1)
    if not chosen and fair and deja:
        return Resultat([], {"quoi": "fini", "valeur": None,
                             "texte": "J'ai fait le tour pour ces réglages : change la distance, la part de chemin ou la zone "
                                      "pour en voir d'autres."})
    return Resultat(chosen, _verdict(demande, traces, near, fair, chosen, bool(deja)))
