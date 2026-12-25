"""Tracer à la main, bout par bout : chaque tronçon va d'un point posé par le coureur au suivant, par les chemins, ou tout
droit là où la carte n'en connaît pas. À la main, la zone ne compte pas : c'est lui qui décide."""
from __future__ import annotations

from typing import Any

from . import geo, recherches
from .moteur import Couts, MoteurArrete, ParcoursError, PasDeChemin, Trace
from .zones import _point

MAX_LEGS = 50
MAX_AVOID = 120
LONGEST_M = 60_000
COSTS = Couts(grand=3.0)     # le plus court ou presque, sans prendre la départementale pour gagner dix mètres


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
        asked = end
        if before and before[0] == start:            # le bout suivant repart exactement d'où finit celui d'avant
            start = before[1]
        if geo.metres(start, end) > LONGEST_M:
            raise ParcoursError("Ces deux points sont trop loin l'un de l'autre : rapproche-les.")
        if item.get("droit") is True:
            trace = Trace([(*start, None), (*end, None)], "i", "A")
        elif engine is None:
            raise MoteurArrete()
        else:
            try:
                trace = _way(engine, start, end, item.get("eviter"))
            except PasDeChemin as exc:
                text = {"arrivee": PasDeChemin.TEXTS["depart"].replace("Le départ", "Ce point"),
                        "depart": PasDeChemin.TEXTS["depart"].replace("Le départ", "Ce point")}.get(exc.raison)
                out.append({"erreur": text or "Aucun chemin ne relie ces deux points : essaie en ligne droite."})
                before = None
                continue
        before = (asked, trace.points[-1][:2])
        out.append(recherches.montrer(trace))
    return out
