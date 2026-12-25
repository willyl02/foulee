"""L'adresse tapée → un point de la carte, par le service de géocodage de l'IGN (gratuit, sans clé). C'est le serveur qui
demande : l'IGN voit l'adresse cherchée, pas qui la cherche."""
from __future__ import annotations

from collections.abc import Sequence

import requests

SEARCH = "https://data.geopf.fr/geocodage/search"


def ask(q: str, near: Sequence[float] | None) -> dict:
    params: dict = {"q": q, "limit": 6}
    if near:                       # à quelques kilomètres près : assez pour préférer la rue d'ici à celle de Marseille
        params.update(lat=round(near[0], 1), lon=round(near[1], 1))
    response = requests.get(SEARCH, params=params, timeout=8)
    response.raise_for_status()
    return response.json()


def chercher(q: str, near: Sequence[float] | None = None) -> list[dict]:
    q = " ".join(q.split())[:200]
    if len(q) < 3:                 # le service refuse moins de trois lettres
        return []
    out = []
    for feature in (ask(q, near) or {}).get("features") or []:
        try:
            lon, lat = feature["geometry"]["coordinates"][:2]
            out.append({"nom": str(feature["properties"]["label"]), "lat": round(float(lat), 6), "lon": round(float(lon), 6)})
        except (KeyError, TypeError, ValueError):
            continue
    return out
