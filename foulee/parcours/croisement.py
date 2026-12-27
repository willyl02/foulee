"""Croiser des parcours : le début de l'un, la fin d'un autre, là où leurs chemins se rejoignent.

Le moteur ne sait que relier des points. À la campagne, une boucle sur dix tombe à la bonne longueur, et les autres ne
servaient à rien. Leurs morceaux, si : chacun va quelque part par la voie la plus simple. Deux boucles qui se croisent en
donnent d'autres, sans rien redemander au moteur, et l'on peut alors choisir : la plus fluide, celle qui reste sur la route."""
from __future__ import annotations

import random
from bisect import bisect_left, insort
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from itertools import accumulate

from . import geo
from .moteur import Trace, _key

TWICE = 0.25                 # au-delà, les deux morceaux refont le même chemin
DRAWS = 40                   # tirages pour une boucle gardée


@dataclass
class _Morceaux:
    """Un parcours, prêt à être coupé à n'importe lequel de ses points."""
    trace: Trace
    keys: list[tuple]
    steps: list[tuple]                               # chaque segment, le même dans les deux sens
    sizes: list[float]
    run: list[float]                                 # ce qu'on a couru en arrivant à chaque point
    soft: list[float]                                # … dont en chemin
    turns: list[int]                                 # … et combien de fois on a tourné
    origin: int                                      # le parcours d'où il vient : à l'envers, c'est le même


class Croisement:
    """``boucle`` : le départ est aussi l'arrivée, et un morceau se court dans les deux sens."""

    def __init__(self, boucle: bool) -> None:
        self.boucle = boucle
        self.all: list[_Morceaux] = []
        # par lieu : ce qui reste à courir jusqu'au bout, de quel parcours, à partir de quel point (rangé, pour y chercher vite)
        self.places: dict[tuple, list[tuple[float, int, int]]] = defaultdict(list)
        self.seen: set[tuple] = set()
        self.origins = 0

    def ajouter(self, trace: Trace, taille: float | None = None) -> None:
        """``taille`` : ce que ce parcours « mesure » pour qui a demandé un temps ; chacun de ses morceaux en garde sa part."""
        for one in (trace, trace.inverse()) if self.boucle else (trace,):
            keys = [_key(p) for p in one.points]
            sizes = [geo.metres(a, b) for a, b in zip(one.points, one.points[1:])]
            factor = taille / (sum(sizes) or 1.0) if taille else 1.0
            run = [0.0, *accumulate(size * factor for size in sizes)]
            soft = [0.0, *accumulate(size * factor * (letter in "cs") for size, letter in zip(sizes, one.sol))]
            piece = _Morceaux(one, keys, [(a, b) if a <= b else (b, a) for a, b in zip(keys, keys[1:])], sizes, run, soft,
                              list(accumulate(geo.bends(one.points))), self.origins)
            for i in range(1, len(keys) - 1):
                insort(self.places[keys[i]], (run[-1] - run[i], len(self.all), i))
            self.all.append(piece)
        self.origins += 1

    def _one(self, rng: random.Random, low: float, high: float) -> tuple[float, float, float, tuple] | None:
        """Un tirage : (part de chemin, part refaite, virages au kilomètre, de quoi l'assembler) ; None : ces deux-là ne vont pas
        ensemble."""
        first_number = rng.randrange(len(self.all))
        a = self.all[first_number]
        if len(a.keys) < 3:
            return None
        i = rng.randrange(1, len(a.keys) - 1)
        row = self.places[a.keys[i]]
        first, last = bisect_left(row, (low - a.run[i],)), bisect_left(row, (high - a.run[i],))
        if first == last:
            return None
        rest, number, j = row[rng.randrange(first, last)]
        b = self.all[number]
        # le même parcours, le même chemin un peu plus loin, ou un demi-tour
        if b.origin == a.origin or b.keys[j + 1] in (a.keys[i + 1], a.keys[i - 1]):
            return None
        mark = (first_number, i, number, j)
        if mark in self.seen:
            return None
        self.seen.add(mark)
        begun = set(a.steps[:i])
        total = a.run[i] + rest
        twice = sum(size for step, size in zip(b.steps[j:], b.sizes[j:]) if step in begun) / total
        if twice > TWICE:
            return None
        return ((a.soft[i] + b.soft[-1] - b.soft[j]) / total, twice, (a.turns[i] + b.turns[-1] - b.turns[j]) / total * 1000,
                (a.trace, i, b.trace, j))

    def tirer(self, rng: random.Random, cible: float, marge: float, combien: int,
              note: Callable[[float, float, float], float]) -> list[Trace]:
        """Jusqu'à ``combien`` parcours neufs, longs de ``cible`` à ``marge`` près, les mieux notés d'abord. ``note(part de chemin,
        part refaite, virages au kilomètre)`` : 0 est parfait."""
        if len(self.all) < 2 or not combien:
            return []
        drawn = [x for _ in range(combien * DRAWS) if (x := self._one(rng, cible * (1 - marge), cible * (1 + marge)))]
        drawn.sort(key=lambda x: note(*x[:3]))
        out, steps = [], set()
        for *_, (one, i, two, j) in drawn:
            trace = Trace([*one.points[:i + 1], *two.points[j + 1:]], one.sol[:i] + two.sol[j:], one.traits[:i] + two.traits[j:])
            mark = frozenset(trace.segments)
            if mark not in steps:                    # le même, coupé ailleurs
                steps.add(mark)
                out.append(trace)
            if len(out) == combien:
                break
        return out
