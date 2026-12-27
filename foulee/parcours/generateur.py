"""Composer des boucles : la partie que les moteurs de chemins font mal (ils tournent autour d'un cercle, sans regarder
ni la zone, ni le terrain, ni le dénivelé).

La méthode, mise au point avec le vrai moteur sur une vraie carte de campagne :
- tirer au hasard deux à quatre points de passage dans la zone, rangés par angle pour que la boucle ne se croise pas ;
- les relier étape par étape, chaque étape évitant ce que les précédentes ont pris : demandée d'un coup, la boucle va à un
  point et en revient par le même chemin, et plus de la moitié du tracé partait en culs-de-sac ;
- ne pas aller jusqu'à ces points : ils attirent, et l'on repart vers le suivant un peu avant. Un point tiré au hasard tombe
  dans une ruelle ou sur un sentier, et la boucle y faisait un crochet ;
- couper les culs-de-sac et les tours sur soi-même qui restent ;
- trop long ou trop court : pousser un côté de la boucle, ou rapprocher ou éloigner ses points du départ ;
- croiser entre elles les boucles trouvées, bonnes ou non (croisement.py) : elles en donnent dix fois plus, sans moteur ;
- apprendre en route, lot après lot : combien les chemins allongent la ligne droite, et ce que doit « coûter » un mètre de
  route ou de chemin pour tomber sur la part de chemin demandée ;
- noter la fidélité à la demande d'abord (le sol, le relief ; sur route, peu de virages), la fraîcheur ensuite ;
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

from . import alentours, allure, calage, geo
from .croisement import Croisement
from .demande import BALANCED, NEW, USUAL, Demande
from .jugement import DOUBLE, DOUBLE_OK, SIX, SOME, Proposition, draft_note, fideles, score, verdict
from .moteur import FAR_M, HOME_M, SPUR_M, TAKEN_M, Couts, PasDeChemin, Trace

NEAR = 0.05                  # la distance voulue, à 5 % près
SHARED = 0.5                 # deux propositions ont moins de la moitié de leur tracé en commun…
SHARED_MORE = 0.65           # … ou un peu plus quand il n'y en a pas six : c'est toujours un autre parcours
SEEN = 0.7                   # « Encore » : assez loin de ce qui a déjà été montré
STEEP = 3.0                  # la voie dont on ne veut pas coûte jusqu'à vingt fois l'autre (exponentielle de 3)
BATCH, BATCHES = 12, 14
CROSSED = 100                # à chaque lot, tant de boucles neuves faites avec les morceaux des autres
SAME_PLACE_M = 20            # elles passent aux lieux demandés, à ça près
SOON, LATER = 2, 8           # six propositions : on s'arrête au 2e lot si elles sont excellentes, au 8e sinon
FINE = 0.2                   # « excellentes » : leur note moyenne (0 est parfait)
LONG_S = 14                  # au-delà, on s'en tient à ce qu'on a trouvé
TRIES = 5                    # une boucle se corrige jusqu'à cinq fois pour tomber sur la distance
AROUND = 150                 # au plus tant de ronds « déjà couru » par étape
STEP_M = 120                 # l'écart entre deux ronds « déjà pris »
SOFT_M = 400                 # un point de passage attire : on le quitte des yeux tant de mètres avant d'y être
HOOK_M = 1000                # sur route, un tour sur soi-même plus court que ça n'est qu'un crochet
TURN_M, TURN_ROAD_M = 15, 100   # tourner à angle droit vaut tant de mètres de détour, en trail et sur route
WORKERS = 2                  # le serveur a peu de cœurs, et le moteur n'en prend pas plus
POOL, POOL_S = 4_000, 1.0     # les points de passage possibles, et le temps qu'on passe à les tirer

# Où en est la recherche : sa part faite (0 à 1), les parcours comparés, et ceux qu'on montrerait déjà
Suivi = Callable[[float, int, int], None]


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
                    if all(geo.metres((k[0][0] / 1e5, k[0][1] / 1e5), p) > HOME_M for p in bouts)}
            loin[id(trace)] = kept, sum(kept.values())
        return loin[id(trace)]

    (one, size_one), (two, size_two) = far(a), far(b)
    if not one or not two:                           # tout tient dans le premier kilomètre
        one, two = a.segments, b.segments
        size_one, size_two = sum(one.values()), sum(two.values())
    return sum(size for k, size in one.items() if k in two) / max(1.0, min(size_one, size_two))


class _Recherche:
    def __init__(self, demande: Demande, moteur, rng: random.Random, limite_s: float, frais=None) -> None:
        self.d, self.moteur, self.rng, self.frais = demande, moteur, rng, frais
        self.box = geo.bounds(demande.zone)
        self.around = geo.length([*demande.zone, demande.zone[0]])
        if demande.rayon_m:                          # rester près : le tour du cercle, s'il est plus court
            box = geo.bounds(geo.circle(*demande.cercle))
            self.box = (*map(max, self.box[:2], box[:2]), *map(min, self.box[2:], box[2:]))
            self.around = min(self.around, 2 * math.pi * demande.rayon_m)
        self.ratio = 1.3                             # chemin / ligne droite, réappris à chaque lot
        # vers les chemins (+) ou vers les routes (-), franc aux deux bouts ; la nuit, vers les rues, sans s'y obliger
        wish = -0.5 if demande.nuit else 0.0 if demande.decouvrir else 2 * demande.part_chemin - 1
        self.tilt = math.copysign(abs(wish) ** 1.5 * STEEP, wish)
        self.wanted = SIX                            # combien en montrer
        self.cross = Croisement(demande.arrivee is None)
        self.closest = [float(FAR_M)] * len(demande.passages)       # à combien de chaque lieu demandé passent les voies
        self.zigzag = 0                              # des points de plus, tant que la boucle reste trop courte
        self.end = time.monotonic() + limite_s
        self.pool = self._pool()
        # « un parcours qui en découvre » (explorer.Carte) : il vise les voies jamais courues, et celles qui le sont coûtent plus
        # cher, sauf au départ, où l'on n'a pas le choix
        pieces, runs = getattr(frais, "a_decouvrir", None), getattr(frais, "deja_courus", None)
        self.pieces = [x for x in pieces() if demande.permis(x[0]) and demande.permis(x[1])] if pieces else []
        self.runs = [p for p in runs() if geo.metres(p, demande.depart) > HOME_M / 2] if runs else []

    # -------------------------------------------------- des points de passage
    def _pool(self) -> list[tuple[float, float]]:
        """Des points au hasard dans la zone, tirés d'avance : dans une zone toute en longueur, ou presque toute
        interdite, il faut des milliers d'essais pour en trouver un, et une recherche en demande des milliers."""
        d, pool, until = self.d, [], time.monotonic() + POOL_S
        known = getattr(self.frais, "connu", None)
        old, new = d.nouveaute < BALANCED, d.nouveaute > BALANCED
        if known and old:                            # mes classiques : passer par là où je passe
            places = [p for p in self.frais.lieux() if d.permis(p)]
            pool = [self.rng.choice(places) for _ in range(POOL // (1 if d.nouveaute == USUAL else 2))] if places else []
        while len(pool) < POOL and time.monotonic() < until:
            p = (self.rng.uniform(self.box[0], self.box[2]), self.rng.uniform(self.box[1], self.box[3]))
            # que du neuf : un point déjà couru n'est gardé qu'une fois sur dix
            if d.permis(p) and not (known and new and known(p) and self.rng.random() < (0.9 if d.nouveaute == NEW else 0.6)):
                pool.append(p)
        return pool or [tuple(d.depart)]

    def _some(self, count: int) -> list[tuple[float, float]]:
        """``count`` points de passage. Pour découvrir : les deux bouts d'une voie jamais courue, et de ses voisines."""
        if not self.pieces or not count:
            return [self.rng.choice(self.pool) for _ in range(count)]
        first = self.rng.choice(self.pieces)
        near = [x for x in self.rng.sample(self.pieces, min(60, len(self.pieces)))
                if x is not first and geo.metres(x[0], first[0]) < 0.2 * self.d.distance_m]
        out = list(first)
        while len(out) < count:
            out += near.pop() if near else [self.rng.choice(self.pool)]
        return out[:max(2, count)]

    def _ordered(self, stops: list) -> list:
        d = self.d
        if d.arrivee is not None:                    # de A vers B : dans l'ordre où on les croise
            kx = math.cos(math.radians(d.depart[0]))
            ax, ay = (d.arrivee[1] - d.depart[1]) * kx, d.arrivee[0] - d.depart[0]
            return sorted(stops, key=lambda p: (p[1] - d.depart[1]) * kx * ax + (p[0] - d.depart[0]) * ay)
        middle = (statistics.mean([d.depart[0], *(p[0] for p in stops)]),
                  statistics.mean([d.depart[1], *(p[1] for p in stops)]))
        first = geo.bearing(middle, d.depart)
        out = sorted(stops, key=lambda p: (geo.bearing(middle, p) - first) % 360)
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
            stops = self._ordered([*fixed, *self._some(extra)])
            if d.direction is not None and stops and not fixed:
                middle = (statistics.mean(p[0] for p in stops), statistics.mean(p[1] for p in stops))
                if abs((geo.bearing(d.depart, middle) - d.direction + 180) % 360 - 180) > 50:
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

    def size(self, trace: Trace) -> float:
        """Ce qui doit tomber juste : la distance ou, en mode « Temps », la distance à plat qui prend le même temps."""
        if not self.d.courbe:
            return trace.mesures()["distance_m"]
        if "effort_m" not in trace.__dict__:         # calculé une fois : chaque boucle est relue à chaque lot
            trace.__dict__["effort_m"] = allure.equivalent(trace, self.d.courbe)
        return trace.__dict__["effort_m"]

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
        extras = {name: size * rng.uniform(0.6, 1.4) for name, size in self._wishes().items()}
        if self.runs:
            extras["couru"] = rng.choice((1.0, 2.0, 4.0))
        if d.pente_max:                              # passer sous la pente voulue : au-delà, tout mètre se paie cher
            steep = rng.choice((150.0, 300.0))
            extras |= {"descente": steep, "pente": float(d.pente_max), "montee": steep} if not climb else {"montee": climb + 60}
        # un grand axe reste toujours pire qu'une petite route, même quand on ne veut que des chemins ; là où il traverse un
        # bourg, c'est la grand-rue, et la plus droite : on n'en sort pas pour se faufiler par les rues d'à côté
        return Couts(route=route, chemin=math.exp(max(0.0, -tilt)), **{"montee": climb, **extras},
                     grand=route * (rng.choice((6.0, 20.0)) if d.eviter_grands_axes else 1.5),
                     bourg=route * (1.6 if d.eviter_grands_axes else 1.0),
                     virage=(TURN_M + (TURN_ROAD_M - TURN_M) * d.fluide) * rng.uniform(0.5, 1.5),
                     repris=0.0 if d.accepter_doubles else rng.choice((6, 12, 25)) * self._step() / (2 * TAKEN_M))

    def _wishes(self) -> dict[str, float]:
        """Ce que chaque envie fait payer aux voies qui ne lui vont pas (Couts)."""
        d, out = self.d, {}
        for on, costs in ((d.nuit, {"sombre": 4, "bois": 2}), (d.pluie, {"boue": 5}), ("calme" in d.ambiance, {"bruit": 4}),
                          ("foret" in d.ambiance, {"clairiere": 1.5}), ("sans_bois" in d.ambiance, {"bois": 6}),
                          ("eau" in d.ambiance, {"sec": 1.5}), (d.chemins == "roulants", {"sentier": 4}),
                          (d.chemins == "sentiers" and not d.nuit, {"piste": 2})):
            if on:
                out.update({name: out.get(name, 0) + size for name, size in costs.items()})
        return out

    def _step(self) -> float:
        """L'écart entre deux ronds « déjà pris » : plus grand sur une longue sortie, car le moteur les relit tous à chaque
        embranchement. Leur surcoût grandit d'autant."""
        return max(STEP_M, self.d.distance_m / 80)

    def _run_around(self, a: Sequence[float], b: Sequence[float]) -> list:
        """Les voies déjà courues autour d'une étape : le moteur relit chaque rond à chaque embranchement, on lui épargne le reste."""
        if not self.runs:
            return []
        middle, reach = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), geo.metres(a, b) / 2 + 400
        near = sorted((away, p) for p in self.runs if (away := geo.metres(p, middle)) < reach)
        return [p for _, p in near[:AROUND]]

    def _loop(self, stops: Sequence, costs: Couts) -> Trace:
        """Le tracé par ces points, étape par étape."""
        d, route = self.d, self._route(stops)
        points, sol, traits, taken, asked = [], "", "", [], {tuple(p) for p in d.passages}
        for i, place in enumerate(route[1:]):
            here, last = points[-1] if points else route[0], i == len(route) - 2
            # près de chez soi, on repasse forcément par sa rue
            avoid = [p for p in taken if geo.metres(p, here) > STEP_M and not (last and geo.metres(p, place) < HOME_M / 2)]
            try:
                leg = self.moteur.relier([here[:2], place], mur=d.zone, interdits=d.interdits, evites=d.evites, pris=avoid,
                                         couts=costs, cercle=d.cercle, courus=self._run_around(here, place), garder=False)
            except PasDeChemin as exc:
                if exc.raison == "arrivee" and not last:
                    continue                         # ce point n'est sur aucune voie : la boucle s'en passe
                raise PasDeChemin("chemin") if exc.raison == "depart" and points else exc
            if not last and tuple(place) not in asked:
                leg = leg.sans_la_fin(min(SOFT_M, geo.length(leg.points) / 3))
            points += leg.points[1:] if points else leg.points
            sol, traits = sol + leg.sol, traits + leg.traits
            taken += geo.resample([p[:2] for p in leg.points], self._step())
        return alentours.sans_vignes(Trace(points, sol, traits), d.vignes)

    def _clean(self, trace: Trace) -> Trace:
        """Sans les détours que personne ne demande. Accepter de repasser au même endroit, ce n'est pas demander de petits
        allers-retours ; et sur route, on ne fait pas le tour d'un pâté de maisons pour revenir au même carrefour."""
        d = self.d
        trace = trace.sans_culs_de_sac(garder=d.passages, courts=SPUR_M if d.accepter_doubles and d.arrivee is None else math.inf)
        return trace.sans_crochets(HOOK_M * d.fluide, garder=d.passages) if d.fluide else trace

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
        push = (d.distance_m - self.size(trace)) / self.ratio / 2 * rng.uniform(0.6, 1.2)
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
            factor = d.distance_m / self.size(trace)
            moved = [p if tuple(p) in fixed else self._pull(p, factor) for p in stops]
        return [p for p in moved if d.permis(p)]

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
            trace = self._clean(trace)
            if len(trace.points) < 4:
                break
            size = self.size(trace)
            out.append((trace, size / (geo.length(self._route(stops)) or 1.0)))
            if abs(d.distance_m / size - 1) <= NEAR * 0.8:
                break
            moved = self._next(stops, trace, rng)
            if moved == list(stops) or len(moved) < (2 if d.arrivee is None and not d.passages else 1):
                break
            stops = moved
        return out

    # -------------------------------------------------- tous les essais
    def run(self, suivi: Suivi, choix: Callable[[list[Trace]], list[Proposition]]) -> list[Trace]:
        """Toutes les boucles essayées. ``choix`` dit, lot après lot, ce qu'on en montrerait : c'est lui qui dit quand
        s'arrêter, pas le nombre de boucles de la bonne longueur."""
        d, found, keys, bred = self.d, [], set(), set()
        longest, better, done, began = 0.0, 0, 0.0, time.monotonic()
        patient = BATCHES if self.pieces else LATER                # découvrir se mérite : on cherche jusqu'au bout
        with ThreadPoolExecutor(WORKERS) as pool:
            for batch in range(BATCHES):
                if time.monotonic() > self.end:
                    break
                jobs = [(stops, self._costs(), random.Random(self.rng.random())) for stops in self._drafts(BATCH)]
                out = [x for tries in pool.map(self._one, jobs) for x in tries]
                self._keep([t for t, _ in out], found, keys)
                if out:
                    self.ratio = max(1.05, min(2.5, 0.4 * self.ratio + 0.6 * statistics.median(r for _, r in out)))
                    if not d.sol_libre:
                        away = d.part_chemin - statistics.mean(t.mesures()["chemin"] for t, _ in out)
                        # près d'un bout du curseur, moins de chemin (ou plus) que demandé convient très bien
                        if not (d.part_chemin <= SOME and away > 0 or d.part_chemin >= 1 - SOME and away < 0):
                            self.tilt = max(-STEEP, min(STEEP, self.tilt + 1.2 * away))
                near = [t for t in found if self.near(t)]
                picked = choix(near)
                for p in picked:                     # les meilleures se croisent à leur tour : elles s'améliorent de lot en lot
                    if id(p.trace) not in bred:
                        bred.add(id(p.trace))
                        self.cross.ajouter(p.trace, self.size(p.trace) if d.courbe else None)
                # ce qu'il reste vraiment à attendre : le compte y est souvent dès le 2e lot, et l'on cherche encore mieux jusqu'au 8e
                left = patient if len(picked) == self.wanted else BATCHES
                done = min(0.99, max(done, (batch + 1) / left, (time.monotonic() - began) / LONG_S))
                suivi(done, len(found), len(picked))
                size = max(map(self.size, found), default=0.0)
                if size > longest * 1.02:
                    longest, better = size, batch
                if not near and size < d.distance_m:
                    self.zigzag = min(8, self.zigzag + 2)
                if not near and batch >= better + 3:
                    break                            # la zone n'y suffit pas
                if len(picked) == self.wanted and (batch + 1 >= patient or (batch + 1 >= SOON and
                                                                            statistics.mean(p.note for p in picked) < FINE)):
                    break
        return found

    def _keep(self, traces: Sequence[Trace], found: list[Trace], keys: set) -> None:
        """Garde les boucles neuves, et celles que leurs croisements donnent."""
        fresh = []
        for trace in traces:
            key = frozenset(trace.segments)
            if key not in keys:
                keys.add(key)
                fresh.append(trace)
        found += fresh
        for trace in fresh:
            self.cross.ajouter(trace, self.size(trace) if self.d.courbe else None)
            self.closest = list(map(min, self.closest, self._away(trace)))
        for crossed in self.cross.tirer(self.rng, self.d.distance_m, NEAR, CROSSED, draft_note(self.d)):
            trace = self._clean(crossed)
            key = frozenset(trace.segments)
            if key not in keys and self._goes(trace):
                keys.add(key)
                found.append(trace)

    def _away(self, trace: Trace) -> list[float]:
        return [min(geo.metres(p, place) for p in trace.points) for place in self.d.passages]

    def _goes(self, trace: Trace) -> bool:
        """Une boucle née d'un croisement passe-t-elle toujours là où il l'a demandé, et vers où il l'a demandé ?"""
        d = self.d
        if any(away > known + SAME_PLACE_M for away, known in zip(self._away(trace), self.closest)):
            return False
        if d.direction is None or d.passages:
            return True
        south, west, north, east = geo.bounds(trace.points)
        middle = (south + north) / 2, (west + east) / 2
        return abs((geo.bearing(d.depart, middle) - d.direction + 180) % 360 - 180) <= 50

    def near(self, trace: Trace) -> bool:
        return abs(self.size(trace) / self.d.distance_m - 1) <= NEAR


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
                measures = t.mesures()
                if self.d.pente_max:
                    measures["pente_max"] = t.pente_max
                self.kept[id(t)] = Proposition(t, measures, self.frais.part(t) if self.frais else None,
                                               calage=calage.placer(t, self.d.seance, self.d.arrivee is None) if self.d.seance else None)
        good = [self.kept[id(t)] for t in near if id(t) in self.kept]
        score(good, self.d)
        return fideles(good, self.d)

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
             suivi: Suivi | None = None, limite_s: float = LONG_S) -> Resultat:
    """Jusqu'à six propositions, et ce que la zone ne permet pas. ``frais`` : un objet dont ``part(trace)`` dit la part
    pas prise depuis trois mois ; ``deja`` : les tracés déjà montrés."""
    demande.check()
    suivi = suivi or (lambda part, tried, kept: None)
    search, choix = _Recherche(demande, moteur, rng or random.Random(), limite_s, frais), _Choix(demande, frais, deja)
    traces = [t for t in search.run(suivi, choix.pick) if all(geo.inside(p, demande.zone) for p in t.points)]
    near = [t for t in traces if search.near(t)]
    fair, chosen = choix.fair(near), choix.pick(near, (SHARED, SHARED_MORE))
    suivi(1, len(traces), len(chosen))
    if not chosen and fair and deja:
        return Resultat([], {"quoi": "fini", "valeur": None,
                             "texte": "J'ai fait le tour pour ces réglages : change la distance, la part de chemin ou la zone "
                                      "pour en voir d'autres."})
    said = verdict(demande, traces, near, fair, chosen, bool(deja), getattr(moteur, "sait", None), search.size)
    for p in chosen:
        if p.calage and p.calage["sens"] < 0:        # les blocs tombent mieux dans l'autre sens : la boucle se court ainsi
            p.trace = p.trace.inverse()
            p.mesures = p.trace.mesures()
        p.mesures["pente_max"] = p.trace.pente_max   # montrée sur la fiche, demandée ou non
    return Resultat(chosen, said)
