"""« Celui-là, mais… » : un parcours presque bon, changé d'un mot (plus court, plus plat, plus de chemin…) et gardé autant que
possible. Quelques points du tracé restent en place, le côté qui gêne se déplace : la montée si on le veut plus plat, le bout
de route si on veut du chemin."""
from __future__ import annotations

import math
import random
from collections.abc import Callable, Sequence
from dataclasses import replace

from . import calage, geo, jugement
from .demande import BALANCED, Demande
from .generateur import Resultat, _Recherche, commun
from .jugement import DOUBLE, DOUBLE_OK, Proposition
from .moteur import ParcoursError, Trace

# Pour chacun : ce qu'on dit quand il n'y en a pas, ce qu'on vise, et le moins qui vaille la peine d'être montré
MAIS = {"court": ("plus courte", 0.15, 0.07), "long": ("plus longue", 0.18, 0.08), "plat": ("plus plate", 0.4, 0.12),
        "chemin": ("avec plus de chemin", 0.2, 0.07), "route": ("avec plus de route", 0.2, 0.07),
        "ailleurs": ("qui passe ailleurs", 0.5, 0.25)}
FOUND = 5                    # assez pour choisir ; le parcours de départ reste en tête
LONG_S = 9
CLOSED_M = 60                # départ et arrivée confondus : une boucle
KIN = 0.3                    # en dessous, ce n'est plus « celui-là »
ALIKE, SEEN = 0.85, 0.93     # deux variantes trop semblables ; une variante déjà montrée


def demande_pour(d: Demande, base: Trace, mais: str) -> Demande:
    """La demande du coureur, ramenée à ce parcours-là : sa longueur, sa part de chemin, son départ… et ce qui doit changer."""
    if mais not in MAIS:
        raise ParcoursError("Ce changement n'existe pas : recharge la page.")
    m, start, end = base.mesures(), base.points[0][:2], base.points[-1][:2]
    factor = {"court": 1 - MAIS["court"][1], "long": 1 + MAIS["long"][1]}.get(mais, 1.0)
    share = min(1.0, max(0.0, m["chemin"] + {"chemin": MAIS["chemin"][1], "route": -MAIS["route"][1]}.get(mais, 0.0)))
    zone, radius = d.zone, d.rayon_m
    if not all(geo.inside(p, zone) for p in base.points):    # venu d'ailleurs (une course, une sortie de vacances)
        middle = tuple(sum(x) / 2 for x in zip(geo.bounds(base.points)[:2], geo.bounds(base.points)[2:]))
        zone = geo.circle(middle, 1.25 * max(geo.metres(middle, p) for p in base.points) + 300)
    if radius and any(geo.metres(start, p) > radius for p in base.points):
        radius = None
    return replace(d, depart=start, arrivee=None if geo.metres(start, end) < CLOSED_M else end, zone=zone, rayon_m=radius,
                   distance_m=m["distance_m"] * factor, part_chemin=share, cran_dplus=1 if mais == "plat" else 3, dplus_m=None,
                   passages=[p for p in d.passages if min(geo.metres(p, q) for q in base.points) < CLOSED_M], direction=None,
                   nouveaute=BALANCED, accepter_doubles=d.accepter_doubles or m["double"] > DOUBLE, allure_s=None, courbe=None)


def gain(mais: str, base: Trace, trace: Trace, shared: float) -> float:
    """De combien on va dans le sens demandé."""
    old, new = base.mesures(), trace.mesures()
    if mais in ("court", "long"):
        more = new["distance_m"] / old["distance_m"] - 1
        return more if mais == "long" else -more
    if mais == "plat":
        return ((old["dplus"] or 0) - (new["dplus"] or 0)) / max(30.0, old["dplus"] or 0)
    if mais == "ailleurs":
        return 1 - shared
    return new[mais] - old[mais]


def drift(mais: str, base: Trace, trace: Trace) -> float:
    """Ce qui a changé sans qu'on le demande : « plus court » ne veut pas dire « tout en route »."""
    old, new = base.mesures(), trace.mesures()
    ground = 0.0 if mais in ("chemin", "route") else max(0.0, abs(new["chemin"] - old["chemin"]) - 0.05)
    hills = 0.0 if mais == "plat" else max(0.0, abs((new["dplus"] or 0) / new["distance_m"] - (old["dplus"] or 0) / old["distance_m"]) * 1000 - 3)
    return 2.5 * ground + 0.06 * hills


class _Autour(_Recherche):
    """Une recherche qui part d'un tracé au lieu de partir de points au hasard."""

    def __init__(self, demande: Demande, moteur, rng: random.Random, limite_s: float, base: Trace, mais: str) -> None:
        self.base, self.mais = base, mais
        super().__init__(demande, moteur, rng, limite_s)
        self.wanted = FOUND
        self.blame = self._blame()

    def _pool(self) -> list:
        return [tuple(self.d.depart)]

    def _blame(self) -> list[float]:
        """Ce qu'on reproche au tracé, par vingtième : ses montées, sa route, ses chemins… ; rien : 1 partout."""
        size, run = self.base.mesures()["distance_m"], 0.0
        out = [0.0] * 20
        heights = geo.filled([p[2] for p in self.base.points]) or [0.0] * len(self.base.points)
        for i, letter in enumerate(self.base.sol):
            step = geo.metres(self.base.points[i], self.base.points[i + 1])
            fault = {"plat": max(0.0, heights[i + 1] - heights[i]), "chemin": step * (letter in "rg"), "route": step * (letter in "cs")}
            out[min(19, int(run / size * 20))] += fault.get(self.mais, step)
            run += step
        total = sum(out)
        return [0.02 + x / total for x in out] if total else [1.0] * 20

    def _marks(self, count: int) -> list[tuple[float, float]]:
        """``count`` points du tracé, régulièrement espacés à un quart de pas près, et leur place (0 à 1)."""
        size = self.base.mesures()["distance_m"]
        goals = [(k + 1 + self.rng.uniform(-0.25, 0.25)) / (count + 1) for k in range(count)]
        marks, run = [], 0.0
        for a, b in zip(self.base.points, self.base.points[1:]):
            run += geo.metres(a, b)
            while len(marks) < count and run >= goals[len(marks)] * size:
                marks.append((b[:2], goals[len(marks)]))
        return marks

    def _drafts(self, count: int) -> list[list]:
        return [self._moved() for _ in range(count)]

    def _moved(self) -> list:
        rng, d = self.rng, self.d
        if self.mais in ("court", "long") and d.arrivee is None and rng.random() < 0.7:
            out = self._side(self.base, rng)
        else:
            marks = self._marks(rng.choice((4, 5, 6, 7)))
            if rng.random() < 0.8:                   # sinon les mêmes points, par d'autres voies : les coûts ont changé
                weights = [self.blame[min(19, int(at * 20))] for _, at in marks]
                k = rng.choices(range(len(marks)), weights)[0]
                if rng.random() < 0.35:
                    del marks[k]
                else:
                    away, angle = d.distance_m * rng.uniform(0.03, 0.11), rng.uniform(0, 2 * math.pi)
                    lat, lon = marks[k][0]
                    marks[k] = ((lat + away * math.cos(angle) / geo.M_LAT,
                                 lon + away * math.sin(angle) / (geo.M_LAT * math.cos(math.radians(lat)))), marks[k][1])
            out = [p for p, _ in marks]
        out = [tuple(p) for p in out if d.permis(p)]
        for place in d.passages:                     # un lieu voulu reste sur le parcours, à la place du point le plus proche
            near = min(range(len(out)), key=lambda i, place=place: geo.metres(out[i], place), default=None)
            if near is None:
                out.append(tuple(place))
            else:
                out[near] = tuple(place)
        return out


def varier(base: Trace, mais: str, demande: Demande, moteur, *, rng: random.Random | None = None, frais=None,
           deja: Sequence[Trace] = (), suivi: Callable[[float], None] | None = None, limite_s: float = LONG_S) -> Resultat:
    """Le parcours de départ, puis jusqu'à cinq variantes, de la plus proche de ce qu'on demande à la moins proche."""
    d = demande_pour(demande, base, mais)
    d.check()
    search = _Autour(d, moteur, rng or random.Random(), limite_s, base, mais)
    word, goal, least = MAIS[mais]
    limit, bouts, far, known = DOUBLE_OK if d.accepter_doubles else DOUBLE, d.bouts, {}, {}

    def judged(trace: Trace) -> Proposition | None:
        """Notée, si elle va dans le bon sens et reste parente du parcours de départ."""
        if id(trace) not in known:
            shared, p = commun(trace, base, bouts, far), None
            better = gain(mais, base, trace, shared)
            if better >= least and shared >= KIN and trace.mesures()["double"] <= limit + 0.05 \
                    and all(commun(trace, old, bouts, far) < SEEN for old in deja):
                p = Proposition(trace, trace.mesures(), frais.part(trace) if frais else None,
                                calage=calage.placer(trace, d.seance, d.arrivee is None) if d.seance else None)
                # plus plat se cherche loin : le parcours qui y gagne le plus passe avant celui qui ressemble le plus
                p.note = ((2.2 if mais == "plat" else 1.5) * max(0.0, goal - better) / goal + (0 if mais == "ailleurs" else 1 - shared) + 3 * p.mesures["double"]
                          + drift(mais, base, trace)
                          + (4 * jugement.main_road(p.mesures) if d.eviter_grands_axes else 0) + jugement.block_gap(p, d)
                          + sum(w.poids * w.ecart(p.mesures) for w in jugement.envies(d)))
            known[id(trace)] = p
        return known[id(trace)]

    def pick(near: list[Trace]) -> list[Proposition]:
        chosen: list[Proposition] = []
        for p in sorted((p for t in near if (p := judged(t))), key=lambda p: p.note):
            if len(chosen) < FOUND and all(commun(p.trace, q.trace, bouts, far) < ALIKE for q in chosen):
                chosen.append(p)
        return chosen

    traces = search.run(suivi or (lambda part: None), pick)
    chosen = pick([t for t in traces if search.near(t) and all(geo.inside(p, d.zone) for p in t.points)])
    if not chosen:
        some = "d'autre" if deja else "de"
        return Resultat([], {"quoi": "fini", "valeur": None,
                             "texte": f"Autour de ce parcours, je ne trouve pas {some} variante {word}. Change les réglages pour chercher "
                                      "des parcours tout neufs."})
    first = Proposition(base, base.mesures(), frais.part(base) if frais else None,
                        calage=calage.placer(base, d.seance, False) if d.seance else None)
    out = Resultat([first, *chosen])
    for p in out.propositions:
        if p.calage and p.calage["sens"] < 0:
            p.trace = p.trace.inverse()
            p.mesures = p.trace.mesures()
        p.mesures["pente_max"] = p.trace.pente_max
    return out
