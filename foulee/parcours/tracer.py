"""Tracer à la main, bout par bout : chaque tronçon va d'un point posé par le coureur au suivant, par les chemins, ou tout
droit là où la carte n'en connaît pas. À la main, la zone ne compte pas : c'est lui qui décide."""
from __future__ import annotations

from dataclasses import replace
from typing import Any

from . import geo, recherches
from .moteur import Couts, MoteurArrete, ParcoursError, PasDeChemin, Trace
from .zones import _point

MAX_LEGS = 50
MAX_AVOID = 120
LONGEST_M = 60_000
# Le plus court ou presque : ni la départementale pour gagner dix mètres, ni trois coins de rue pour en gagner vingt
COSTS = Couts(grand=3.0, virage=20.0)
# Tiré vers une autre route, le tracé la suit au lieu d'y aller et d'en revenir : refaire ce qu'on vient de prendre coûte huit
# fois son prix. Au bout d'une impasse, il fait demi-tour quand même
BACK = 8.0
TAIL_M, TAIL_STEP_M = 900, 60


def _tail(leg: Trace) -> list[tuple[float, float]]:
    """La fin d'un tronçon, de loin en loin, sans les abords du point où il arrive."""
    marks = geo.resample([p[:2] for p in reversed(leg.points)], TAIL_STEP_M)
    return marks[1:round(TAIL_M / TAIL_STEP_M)]


def _way(engine, start, end, avoid: Any, before: Trace | None = None) -> Trace:
    """``avoid`` : les chemins déjà pris, pour rentrer par d'autres. Impossible sans en reprendre un bout : on en laisse
    un sur deux, puis aucun, plutôt que de ne pas rentrer. ``before`` : le tronçon qui arrive ici, à ne pas refaire à l'envers."""
    places = [tuple(_point(p)) for p in (avoid if isinstance(avoid, list) else [])[:MAX_AVOID]]
    while places:
        try:
            return engine.relier([start, end], evites=places, couts=COSTS)
        except PasDeChemin as exc:
            if exc.raison != "chemin":
                raise
            places = places[::2] if len(places) > 4 else []
    if before:
        return engine.relier([start, end], pris=_tail(before), couts=replace(COSTS, repris=BACK))
    return engine.relier([start, end], couts=COSTS)


def legs(raw: Any, engine) -> list[dict]:
    """Les tronçons demandés ; un tronçon impossible dit pourquoi, sans empêcher les autres."""
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_LEGS:
        raise ParcoursError(f"Entre 1 et {MAX_LEGS} bouts de tracé à la fois.")
    out: list[dict] = []
    before: tuple | None = None                      # (le point demandé, là où le chemin l'a accroché, le tronçon)
    for item in raw:
        if not isinstance(item, dict):
            raise ParcoursError("Ce tracé est illisible : recharge la page.")
        start, end = tuple(_point(item.get("de"))), tuple(_point(item.get("vers")))
        asked, last = end, None
        if before and before[0] == start:            # le bout suivant repart exactement d'où finit celui d'avant
            _, start, last = before
        if geo.metres(start, end) > LONGEST_M:
            raise ParcoursError("Ces deux points sont trop loin l'un de l'autre : rapproche-les.")
        if item.get("droit") is True:
            trace = Trace([(*start, None), (*end, None)], "i", "A")
        elif engine is None:
            raise MoteurArrete()
        else:
            try:
                trace = _way(engine, start, end, item.get("eviter"), last)
            except PasDeChemin as exc:
                text = {"arrivee": PasDeChemin.TEXTS["depart"].replace("Le départ", "Ce point"),
                        "depart": PasDeChemin.TEXTS["depart"].replace("Le départ", "Ce point")}.get(exc.raison)
                out.append({"erreur": text or "Aucun chemin ne relie ces deux points : essaie en ligne droite."})
                before = None
                continue
        before = (asked, trace.points[-1][:2], trace)
        out.append(recherches.montrer(trace))
    return out
