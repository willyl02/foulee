"""Qui se sert de Foulée en ligne en ce moment ? Pour ne pas le couper en plein geste : la mise à jour du serveur redémarre
l'appli, et ce qu'on enregistre à cet instant est perdu (scripts/maj_serveur.py regarde avant de commencer).

Une page ouverte puis oubliée ne compte pas : l'interface dit, à chaque requête, depuis combien de secondes on n'a plus rien
touché (en-tête X-Foulee-Geste, static/js/api.js). Ce n'est pas un historique : l'heure du dernier geste de chacun, un quart
d'heure au plus, en mémoire et dans DONNEES/presence.json (des numéros de comptes, pas de noms), que la mise à jour lit.
L'administrateur n'y est pas : c'est lui qui met à jour.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path

from . import store

log = logging.getLogger("foulee.relais")

FILE = "presence.json"
ACTIVE = 5 * 60            # sans un geste depuis cinq minutes, plus personne n'est devant la page (le même dans maj_serveur.py)
KEEP = 10 * 60             # avec le ménage toutes les cinq minutes (``sweep``) : un quart d'heure au plus, comme promis aux membres
WRITE_EVERY = 10           # le fichier : au plus une écriture toutes les dix secondes, même quand tout le club est là
# Ce que le navigateur demande tout seul, page fermée ou non : ce n'est pas un geste
AUTOMATIC = ("/sw.js", "/manifest.webmanifest", "/api/sync", "/api/maj/alerte", "/api/coach/r/nouveautes", "/api/coach/re/nouveautes")

_LOCK = threading.Lock()
_SEEN: dict[int, float] = {}
_WRITTEN = {"at": 0.0}


def path() -> Path:
    return store.db_path().parent / FILE


def saw(account: dict, idle: str | None, where: str) -> None:
    """Une requête de ce compte. ``idle`` : les secondes depuis son dernier geste, dites par l'interface ; sans elles (une page
    qui s'ouvre), c'est maintenant."""
    if account.get("admin") or (idle is None and where in AUTOMATIC):
        return
    now = time.time()
    seconds = int(idle) if idle and idle.isdigit() and len(idle) < 9 else 0
    if seconds >= KEEP:
        return
    with _LOCK:
        _SEEN[account["id"]] = max(_SEEN.get(account["id"], 0.0), now - seconds)
        if now - _WRITTEN["at"] < WRITE_EVERY:
            return
        _WRITTEN["at"] = now
        _write(now)


def _write(now: float) -> None:
    """Oublie les gestes trop vieux, et range les autres dans le fichier (sous le verrou)."""
    for ident in [k for k, at in _SEEN.items() if now - at >= KEEP]:
        del _SEEN[ident]
    target = path()
    try:
        if not _SEEN:
            target.unlink(missing_ok=True)
            return
        temp = target.with_suffix(".tmp")
        temp.write_text(json.dumps({"vus": {str(k): round(at) for k, at in _SEEN.items()}}), encoding="utf-8")
        temp.replace(target)
    except OSError as exc:                             # une mise à jour un peu moins prévenante, rien de plus
        log.info("Présence non écrite : %s", exc)


def sweep() -> None:
    """Toutes les cinq minutes (supervision.py) : même si plus personne ne vient, un vieux geste s'oublie."""
    with _LOCK:
        _write(time.time())


def now_here() -> list[dict]:
    """[{"nom", "depuis_s"}] : qui a fait un geste ces cinq dernières minutes, le plus récent d'abord (page d'administration)."""
    now = time.time()
    with _LOCK:
        active = {k: max(0, round(now - at)) for k, at in _SEEN.items() if now - at < ACTIVE}
    if not active:
        return []
    with store.session() as conn:
        names = {row["id"]: row["nom"] for row in conn.execute(
            f"SELECT id, nom FROM comptes WHERE id IN ({','.join('?' * len(active))})", list(active))}
    return sorted(({"nom": names[k], "depuis_s": s} for k, s in active.items() if k in names), key=lambda who: who["depuis_s"])


def forget() -> None:
    """Les tests : repartir de zéro."""
    with _LOCK:
        _SEEN.clear()
        _WRITTEN["at"] = 0.0
