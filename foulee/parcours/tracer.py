"""Tracer à la main, bout par bout : chaque tronçon va d'un point posé par le coureur au suivant, par les chemins, ou tout
droit là où la carte n'en connaît pas. Et tirer un tracé vers une autre route, sans toucher au reste du parcours. À la main,
la zone ne compte pas : c'est lui qui décide."""
from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import replace
from itertools import product
from typing import Any

from . import geo, recherches, voies
from .mes_parcours import read_trace
from .moteur import Couts, MoteurArrete, ParcoursError, PasDeChemin, Trace
from .zones import _point

MAX_LEGS = 50
MAX_AVOID = 120
LONGEST_M = 60_000
# Le plus court ou presque : ni la départementale pour gagner dix mètres, ni trois coins de rue pour en gagner vingt
COSTS = Couts(grand=3.0, virage=20.0)
SKIP_M = 50.0                # le bout de rue que le moteur saute parfois (31 m au pire, sur 2 400 essais)
# Tiré vers une autre route, le tracé la suit au lieu d'y aller et d'en revenir : refaire ce qu'on vient de prendre coûte huit
# fois son prix. Au bout d'une impasse, il fait demi-tour quand même
BACK = 8.0
TAIL_M, TAIL_STEP_M = 900, 60
# Ce qu'un geste refait : 400 m de chaque côté de la main, ou deux fois ce qu'elle a tiré ; et trois fois plus loin tant que le
# tracé ferait un aller-retour. Refait d'un point à l'autre, il changeait une fois sur cinq là où l'on n'avait rien touché
NEAR_M, PULLED, WIDER = 400.0, 2.0, 3.0
AGAIN = 5.0                  # un aller-retour se voit : 100 m refaits à l'envers valent 500 m de tracé changé
TRIES, PATIENCE_S = 3, 1.0   # la main attend la réponse : passé une seconde, le mieux trouvé jusque-là
HOOK_M = 60.0                # plus court, un aller-retour n'est pas voulu : lâché un peu après le carrefour, ou devant une allée


def _why(exc: PasDeChemin) -> str:
    """À la main, les deux bouts d'un tronçon sont des points comme les autres."""
    return PasDeChemin.TEXTS["depart"].replace("Le départ", "Ce point") if exc.raison in ("depart", "arrivee") \
        else "Aucun chemin ne relie ces deux points : essaie en ligne droite."


def _near(start, end) -> None:
    if geo.metres(start, end) > LONGEST_M:
        raise ParcoursError("Ces deux points sont trop loin l'un de l'autre : rapproche-les.")


def _tied(trace: Trace, end) -> Trace:
    """Le même, qui finit exactement à ``end``. Pour un point posé au milieu d'un bout de rue, le moteur s'arrête parfois au
    carrefour d'avant, et le tracé laissait un trou : on remet ce bout-là, au même sol. Plus loin, ce n'est plus lui : le
    raccord est tout droit, et son sol inconnu."""
    gap = geo.metres(end, trace.points[-1])
    if gap <= 1:
        return Trace([*trace.points[:-1], end], trace.sol, trace.traits)
    same = gap <= SKIP_M
    trait = trace.traits and (voies.LETTERS[voies.FLAGS[trace.traits[-1]] & ~voies.CARREFOUR] if same else voies.LETTERS[0])
    return Trace([*trace.points, end], trace.sol + (trace.sol[-1] if same else "i"), trace.traits + trait)


# ------------------------------------------------------------------ d'un point au suivant
def _way(engine, start, end, avoid: Any) -> Trace:
    """``avoid`` : les chemins déjà pris, pour rentrer par d'autres. Impossible sans en reprendre un bout : on en laisse
    un sur deux, puis aucun, plutôt que de ne pas rentrer."""
    places = [tuple(_point(p)) for p in (avoid if isinstance(avoid, list) else [])[:MAX_AVOID]]
    while places:
        try:
            return engine.relier([start, end], evites=places, couts=COSTS)
        except PasDeChemin as exc:
            if exc.raison != "chemin":
                raise
            places = places[::2] if len(places) > 4 else []
    return engine.relier([start, end], couts=COSTS)


def legs(raw: Any, engine) -> list[dict]:
    """Les tronçons demandés ; un tronçon impossible dit pourquoi, sans empêcher les autres."""
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_LEGS:
        raise ParcoursError(f"Entre 1 et {MAX_LEGS} bouts de tracé à la fois.")
    out: list[dict] = []
    before: tuple | None = None                      # (le point demandé, là où le chemin l'a accroché)
    for item in raw:
        if not isinstance(item, dict):
            raise ParcoursError("Ce tracé est illisible : recharge la page.")
        start, end = tuple(_point(item.get("de"))), tuple(_point(item.get("vers")))
        asked, tied = end, None
        if before and before[0] == start:            # le bout suivant repart exactement d'où finit celui d'avant
            tied = before[1]
            start = tied[:2]
        _near(start, end)
        if item.get("droit") is True:
            trace = Trace([(*start, None), (*end, None)], "i", "A")
        elif engine is None:
            raise MoteurArrete()
        else:
            try:
                trace = _way(engine, start, end, item.get("eviter"))
                if tied:
                    trace = _tied(trace.inverse(), tied).inverse()
            except PasDeChemin as exc:
                out.append({"erreur": _why(exc)})
                before = None
                continue
        before = (asked, trace.points[-1])
        out.append(recherches.montrer(trace))
    return out


# ------------------------------------------------------------------ tirer le tracé
# Le tracé qu'on tire, ce sont deux moitiés qui partent de la main : celle qui y arrivait, retournée, et celle qui en repartait.
def _key(point: Sequence[float]) -> tuple[float, float]:
    """Au mètre près, comme un tracé montré : il se reconnaît quand il revient de la page."""
    return round(point[0], 5), round(point[1], 5)


def _half(engine, old: Trace, place, reach: float, other: Trace | None = None) -> Trace:
    """De la main (``place``) à l'ancien tracé, qui reprend dès que le nouveau le retrouve : il n'en change que le bout tiré.
    ``other`` : l'autre moitié, d'où l'on repart et qu'on ne refait pas à l'envers."""
    end, run = 0, 0.0
    while end < len(old.points) - 1 and run < reach:
        run += geo.metres(old.points[end], old.points[end + 1])
        end += 1
    taken = {"pris": geo.resample([p[:2] for p in other.points], TAIL_STEP_M)[1:round(TAIL_M / TAIL_STEP_M)],
             "couts": replace(COSTS, repris=BACK)} if other else {"couts": COSTS}
    start = other.points[0] if other else place
    new = _tied(engine.relier([start[:2], old.points[end][:2]], **taken), old.points[end])
    if other:
        new = _tied(new.inverse(), start).inverse()
    ranks: dict = {}
    for i, p in enumerate(old.points):
        ranks.setdefault(_key(p), i)
    i, j = min((ranks[_key(p)], -j) for j, p in enumerate(new.points) if _key(p) in ranks)     # au moins au bout (_tied)
    j = -j
    # venu de l'autre côté, il remontait l'ancien jusque-là pour en repartir aussitôt : l'ancien reprend là où il l'a rejoint
    while j and i + 1 < len(old.points) and _key(new.points[j - 1]) == _key(old.points[i + 1]):
        i, j = i + 1, j - 1
    return Trace([*new.points[:j + 1], *old.points[i + 1:]], new.sol[:j] + old.sol[i:], new.traits[:j] + old.traits[i:] if old.traits else "")


def _known(halves: Sequence[Trace]) -> tuple[dict, float, float]:
    """Les segments de ces moitiés, leur longueur, et ce qu'elles font deux fois."""
    steps = {step: size for half in halves for step, size in half.segments.items()}
    total = sum(geo.length(half.points) for half in halves)
    return steps, total, total - sum(steps.values())


def _unhook(halves: list[Trace]) -> list[Trace]:
    """Sans le petit crochet au bout duquel la main a lâché : les deux moitiés en partent par le même bout de rue."""
    if len(halves) < 2:
        return halves
    one, two = (half.points for half in halves)
    n = 0
    while n + 2 < min(len(one), len(two)) and _key(one[n + 1]) == _key(two[n + 1]):
        n += 1
    if geo.length(one[:n + 1]) > HOOK_M:
        return halves
    return [Trace(half.points[n:], half.sol[n:], half.traits[n:]) for half in halves]


def pull(raw: Any, engine) -> dict:
    """Le tracé tiré par la main jusqu'à ``vers`` : ``avant``, le bout qui arrivait là où elle l'a pris, et ``apres``, celui qui
    en repartait (l'un des deux manque au bout d'un tracé). Rend les mêmes, refaits près d'elle et recousus."""
    if not isinstance(raw, dict) or not (raw.get("avant") or raw.get("apres")):
        raise ParcoursError("Ce tracé est illisible : recharge la page.")
    place = tuple(_point(raw.get("vers")))
    before, after = (read_trace(raw[side], 0) if raw.get(side) else None for side in ("avant", "apres"))
    halves = [half for half in (before and before.inverse(), after) if half]
    hand = halves[0].points[0]
    _near(hand, place)
    if engine is None:
        raise MoteurArrete()
    old, size, was = _known(halves)
    reaches = [max(NEAR_M, PULLED * geo.metres(hand, place))]
    while len(reaches) < TRIES and reaches[-1] < max(geo.length(half.points) for half in halves):
        reaches.append(reaches[-1] * WIDER)
    best, wrong, until = None, None, time.monotonic() + PATIENCE_S
    # dans les deux sens : c'est la seconde moitié qui évite la première, et l'une des deux s'en tire souvent mieux
    for reach, first in product(reaches, range(len(halves))):
        try:
            lead = _half(engine, halves[first], place, reach)
            new = [lead if k == first else _half(engine, half, place, reach, lead) for k, half in enumerate(halves)]
        except PasDeChemin as exc:
            wrong = exc
            if exc.raison == "depart":               # la main elle-même est loin de tout : ailleurs, ce serait pareil
                break
            continue
        steps, total, twice = _known(new)
        again = max(0.0, twice - was)
        cost = AGAIN * again + sum(metres for step, metres in old.items() if step not in steps) + max(0.0, total - size)
        if best is None or cost < best[0]:
            best = cost, new
        if again <= HOOK_M or time.monotonic() > until:
            break
    if best is None:
        return {"erreur": _why(wrong)}
    done = _unhook(best[1])
    return {"avant": recherches.montrer(done[0].inverse()) if before else None, "apres": recherches.montrer(done[-1]) if after else None}
