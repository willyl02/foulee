"""Un seul relais, trois adresses : le relais (relais.<domaine>), l'appli en ligne (app.<domaine>) et le site public
(<domaine> et www.<domaine>). Le tunnel Cloudflare les amène toutes sur le même port ; le nom demandé choisit.

Le domaine : FOULEE_DOMAINE, sinon celui de l'adresse publique enregistrée avec l'appli Garmin
(https://relais.foulee-coach.com → foulee-coach.com). Sans domaine connu, tout va au relais, comme avant.
"""

from __future__ import annotations

import os
import time
from urllib.parse import urlsplit


_CACHE: dict = {"at": None, "value": None}


def domain() -> str | None:
    forced = (os.environ.get("FOULEE_DOMAINE") or "").strip().lower().rstrip(".")
    if forced:
        return forced
    # « at » vide : rien de lu. Pas 0.0 : time.monotonic() part du démarrage de la machine, et une machine de test
    # tout juste démarrée (GitHub Actions) prenait le cache vide pour une lecture de moins d'une minute.
    if _CACHE["at"] is not None and time.monotonic() - _CACHE["at"] < 60:  # l'adresse du relais change rarement : relue chaque minute au plus
        return _CACHE["value"]
    from . import garmin

    settings = garmin.app_settings()
    host = urlsplit(settings["adresse"]).hostname if settings else None
    value = host.split(".", 1)[1] if host and host.count(".") >= 2 else None
    _CACHE.update(at=time.monotonic(), value=value)
    return value


def forget() -> None:
    _CACHE.update(at=None, value=None)


def host_of(scope: dict) -> str:
    for name, value in scope.get("headers") or []:
        if name == b"host":
            return value.decode("latin-1").split(":", 1)[0].strip().lower().rstrip(".")
    return ""


def kind(host: str, base: str | None) -> str:
    """« app », « site » ou « relais » selon le nom demandé."""
    if not base:
        return "relais"
    if host == f"app.{base}":
        return "app"
    if host in (base, f"www.{base}"):
        return "site"
    return "relais"


class Dispatch:
    """Aiguille chaque requête vers l'appli de son adresse (ASGI)."""

    def __init__(self, relay, online_factory, site_factory) -> None:
        self.relay = relay
        self._factories = {"app": online_factory, "site": site_factory}
        self._apps: dict = {}

    def app_for(self, name: str):
        if name == "relais":
            return self.relay
        if name not in self._apps:
            self._apps[name] = self._factories[name]()
        return self._apps[name]

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.relay(scope, receive, send)  # démarrage et arrêt : le relais
        return await self.app_for(kind(host_of(scope), domain()))(scope, receive, send)
