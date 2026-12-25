"""Ce que partagent les parties de l'API : le suivi des synchros, la lecture des dates et des métriques demandées,
les accès réservés, et le contexte que create_app (web.py) donne à chacune."""

from __future__ import annotations

import contextvars
import logging
import os
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request

from .. import access, analysis, coach, config, db, metrics, profile, utilisateurs
from .. import sync as sync_module

STARTED_AT = time.time()  # permet à l'interface de voir que le serveur a redémarré
PENDING_LIFETIME = 900  # secondes pour revenir de la page de Withings ou de Strava
UNKNOWN_PROFILE = ""    # retour illisible ou expiré : le profil n'est pas connu, le message va au premier venu
BUSY_DB = "La base est occupée par une synchro en cours : réessaie dans un instant."


class SyncJob:
    """Une synchro lancée depuis l'interface, suivie par sondage."""

    def __init__(self, after=None) -> None:
        self.lock = threading.Lock()
        self.after = after  # en ligne : la photo Garmin, puis la clé personnelle oubliée (voir create_app)
        self.state: dict[str, Any] = {"en_cours": False, "message": "", "progression": None, "resultat": None,
                                      "erreur": None}

    def start(self, since: date | None = None, sources: list[str] | None = None, forget: bool = False) -> bool:
        with self.lock:
            if self.state["en_cours"] or sync_module.is_running():
                return False
            self._forget = forget
            self.state = {"en_cours": True, "message": "Démarrage…", "progression": 0.0, "resultat": None,
                          "erreur": None, "debut": time.time(), "sources": sources}
        # La synchro vise le profil de celui qui la lance (requête, synchro automatique…)
        context = contextvars.copy_context()
        threading.Thread(target=context.run, args=(self._run, since, sources), name="foulee-synchro",
                         daemon=True).start()
        return True

    def _progress(self, message: str, fraction: float | None = None) -> None:
        with self.lock:
            self.state["message"] = message
            if fraction is not None:
                self.state["progression"] = round(fraction, 3)

    def _run(self, since: date | None, sources: list[str] | None = None) -> None:
        try:
            extra = {"sources": sources} if sources else {}  # par défaut : toutes les sources actives
            result = sync_module.run(since=since, progress=self._progress, **extra)
            self._after()
            with self.lock:
                self.state.update({"en_cours": False, "resultat": result, "message": "Synchro terminée",
                                   "progression": 1.0})
        except Exception as exc:  # affiché tel quel dans l'interface
            self._after()
            with self.lock:
                self.state.update({"en_cours": False, "erreur": str(exc), "message": "Échec de la synchro"})

    def _after(self) -> None:
        if self.after is None:
            return
        try:
            self.after(getattr(self, "_forget", False))
        except Exception:  # noqa: BLE001 — la synchro est faite ; on le note seulement
            logging.getLogger("foulee.web").exception("Après la synchro")

    def snapshot(self) -> dict:
        with self.lock:
            return dict(self.state)


class SyncJobs:
    """Une synchro suivie par profil : deux personnes peuvent synchroniser en même temps."""

    def __init__(self, after=None) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, SyncJob] = {}
        self.after = after

    def get(self, profile_id: str | None = None) -> SyncJob:
        # le profil de la requête (en ligne : l'espace du compte, absent du registre des profils locaux)
        key = profile_id or (config.current_profile() or {}).get("id") or utilisateurs.current()["id"]
        with self._lock:
            return self._jobs.setdefault(key, SyncJob(self.after))


@dataclass
class Contexte:
    """Ce que create_app (web.py) partage avec chaque partie de l'API : l'appli, le compte en ligne, les synchros,
    les compteurs d'essais. Un par appli : deux applis (les tests, la version en ligne) ne se mélangent pas."""

    app: FastAPI
    online: Callable | None  # donne le compte de la requête en ligne ; None pour la version installée
    jobs: SyncJobs
    throttle: access.Throttle = field(default_factory=access.Throttle)       # mots de passe du réseau local
    code_throttle: access.Throttle = field(default_factory=access.Throttle)  # codes de profil : 5 essais, puis une minute
    demo_build: dict = field(default_factory=lambda: {"en_cours": False, "erreur": None})

    def lookup_profile(self, profile_id: str) -> dict | None:
        """Un profil d'après son identifiant : le registre local, ou en ligne l'espace d'un compte (« compte-N »)."""
        if self.online is not None and str(profile_id).startswith("compte-") and str(profile_id)[7:].isdigit():
            from ..relais import espaces

            return espaces.profile(int(str(profile_id)[7:]))
        return utilisateurs.get(profile_id)

    def first_name(self, request: Request, conn: sqlite3.Connection, settings: dict) -> str | None:
        """Le prénom affiché. En ligne, à défaut, celui du compte : on peut passer l'étape de la mise en route où il se
        choisit, et un coach sans montre ne la voit pas."""
        name = profile.first_name(conn, settings)
        if name or self.online is None:
            return name
        return next(iter(request.state.compte["nom"].split()), None)

    def pills(self, request: Request, items: list[dict]) -> list[dict]:
        return request.state.compte["pastilles"](items) if self.online is not None else items

    def require_local(self, request: Request) -> None:
        if self.online is not None:  # en ligne : seules les adresses ouvertes (web.ONLINE_CLOSED) arrivent ici
            return
        if not request.state.local:
            raise HTTPException(403, "Ce réglage se change par Tailscale ou sur le serveur lui-même.")


def _period(start: str | None, end: str | None, days: int | None = None) -> tuple[date, date]:
    try:
        return analysis.resolve_period(start, end, days)
    except ValueError as exc:
        raise HTTPException(400, f"Date illisible : {exc}") from exc


def _metric(key: str) -> str:
    if not metrics.exists(key):
        raise HTTPException(400, f"Métrique inconnue : {key}")
    return key


def _day(text: str | None) -> date | None:
    if not text:
        return None
    try:
        return analysis.to_date(text)
    except ValueError as exc:
        raise HTTPException(400, f"Date illisible : {text}") from exc


def _refresh_in_background() -> None:
    """Recalcule zones, TRIMP et charge de toutes les séances après un changement de réglage."""
    def work() -> None:
        with db.session() as conn:
            analysis.refresh_all_activities(conn, db.get_settings(conn))
            conn.commit()
    context = contextvars.copy_context()  # le profil qui a changé ses réglages
    threading.Thread(target=context.run, args=(work,), name="foulee-recalcul", daemon=True).start()


def update_dir() -> Path | None:
    """Dossier d'échange avec le service de mise à jour du serveur (FOULEE_MAJ), s'il existe."""
    value = os.environ.get("FOULEE_MAJ")
    return Path(value) if value and Path(value).is_dir() else None


def require_principal(request: Request) -> None:
    if not utilisateurs.is_principal(request.state.profil):
        raise HTTPException(403, "Réservé à l'utilisateur principal : ce réglage concerne toute l'installation.")


def coach_call(action):
    # Le mode démo peut se relier aussi : un élève fictif, pour essayer le relais avec des données de test
    try:
        with db.session() as conn:
            return action(conn)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    except coach.CoachError as exc:
        raise HTTPException(exc.status if exc.status in (400, 401, 403, 404, 409, 429) else 502, str(exc)) from None
    except sqlite3.OperationalError:
        raise HTTPException(503, BUSY_DB) from None
