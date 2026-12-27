"""Une recherche de parcours, lancée puis suivie : une à la fois par membre, deux sur tout le serveur (le moteur n'en fait
pas plus sans ralentir les autres). Les propositions restent en mémoire une heure : la page rouverte les retrouve."""
from __future__ import annotations

import contextvars
import logging
import secrets
import threading
import time
from collections.abc import Sequence
from typing import Any

from .demande import Demande
from .generateur import chercher
from .moteur import ParcoursError, Trace
from .variantes import demande_pour, varier

AT_ONCE = 2
KEPT_S = 3600
SHOWN = 90                   # ce qu'« Encore » se rappelle avoir montré : quinze fois six
LOG = logging.getLogger("foulee.parcours")

_LOCK = threading.Lock()
_TURN = threading.Semaphore(AT_ONCE)
_JOBS: dict[str, dict] = {}


class DejaEnCours(ParcoursError):
    def __init__(self) -> None:
        super().__init__("Une recherche est déjà en cours : attends qu'elle finisse.")


def a_son_tour() -> threading.Semaphore:
    """Une place parmi les recherches du serveur : ce qui tourne en tâche de fond attend la sienne, comme tout le monde."""
    return _TURN


def _blank() -> dict[str, Any]:
    return {"en_cours": False, "attend": False, "progression": 0.0, "essais": 0, "retenus": 0, "propositions": [], "constat": None, "erreur": None}


def oublier() -> None:
    with _LOCK:
        _JOBS.clear()


def etat(key: str) -> dict:
    with _LOCK:
        job = _JOBS.get(key)
        return dict(job["etat"]) if job and not job["ferme"] else _blank()


def fermer(key: str, ferme: bool = True) -> None:
    """Des propositions fermées ne reviennent pas quand la page se rouvre. Mises de côté, pas effacées : un clic par erreur se
    rattrape. Une recherche en cours n'a encore rien montré : elle va au bout."""
    with _LOCK:
        job = _JOBS.get(key)
        if job and not job["etat"]["en_cours"]:
            job["ferme"] = ferme


def montrer(trace: Trace, **more: Any) -> dict:
    """Un tracé pour la page : 5 décimales (1 m) suffisent, et l'allègent de moitié."""
    return {**more, "points": [[round(a, 5), round(b, 5), z] for a, b, z in trace.points], "sol": trace.sol,
            "traits": trace.traits, "mesures": {**trace.mesures(), "pente_max": trace.pente_max}}


def lancer(key: str, demande: Demande, moteur, frais, encore: bool = False, montres: Sequence[Trace] = (),
           base: Trace | None = None, mais: str = "") -> None:
    """``encore`` : sans remontrer ce qui l'a déjà été, ni ``montres`` (les parcours préparés la veille). ``base`` et ``mais`` :
    « celui-là, mais plus court » (variantes.py)."""
    (demande_pour(demande, base, mais) if base else demande).check()     # une demande impossible se dit tout de suite
    now = time.time()
    with _LOCK:
        for old in [k for k, job in _JOBS.items() if now - job["le"] > KEPT_S and not job["etat"]["en_cours"]]:
            del _JOBS[old]
        job = _JOBS.get(key)
        if job and job["etat"]["en_cours"]:
            raise DejaEnCours()
        shown = [*(job["montres"] if job and encore else ()), *montres]
        job = _JOBS[key] = {"le": now, "montres": shown, "ferme": False, "etat": {**_blank(), "en_cours": True, "attend": True}}

    def tell(**values: Any) -> None:
        with _LOCK:
            job["etat"].update(values)

    def run() -> None:
        try:
            with _TURN:
                tell(attend=False)
                options = {"frais": frais, "deja": list(shown), "suivi": lambda part, tried, kept: tell(progression=round(part, 2), essais=tried, retenus=kept)}
                found = varier(base, mais, demande, moteur, **options) if base else chercher(demande, moteur, **options)
            shown.extend(p.trace for p in found.propositions[1 if base else 0:])
            del shown[:-SHOWN]
            batch = secrets.token_hex(3)
            tell(constat=found.constat, propositions=[
                montrer(p.trace, id=f"{batch}-{n}", fraicheur=p.fraicheur, calage=p.calage, **({"origine": True} if base and not n else {}),
                        **({"jamais": True} if hasattr(frais, "a_decouvrir") else {}))
                for n, p in enumerate(found.propositions)])
        except ParcoursError as exc:
            tell(erreur=str(exc))
        except Exception:  # noqa: BLE001 — une panne d'ici ne doit pas laisser la page tourner sans fin
            LOG.exception("Recherche de parcours")
            tell(erreur="La recherche a échoué : réessaie, ou change un réglage.")
        finally:
            tell(en_cours=False, attend=False, progression=1.0)

    threading.Thread(target=contextvars.copy_context().run, args=(run,), name="foulee-parcours", daemon=True).start()
