"""Un seul relais, trois adresses : le relais (relais.<domaine>), l'appli en ligne (app.<domaine>) et le site public
(<domaine> et www.<domaine>). Le tunnel Cloudflare les amène toutes sur le même port ; le nom demandé choisit. Un visiteur venu
en http est renvoyé en https.

Le domaine : FOULEE_DOMAINE, sinon celui de l'adresse publique enregistrée avec l'appli Garmin
(https://relais.foulee-coach.com → foulee-coach.com). Sans domaine connu, tout va au relais, comme avant.
"""

from __future__ import annotations

import os
import re
import time
from urllib.parse import quote, urlsplit

from starlette.responses import Response

HSTS = b"max-age=31536000"   # un an sans plus jamais essayer http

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


def _header(scope: dict, wanted: bytes) -> str:
    return next((value.decode("latin-1") for name, value in scope.get("headers") or [] if name == wanted), "")


# Une page de l'interface, comme l'écrit la barre d'adresse (« #/mise-en-route?seule=montre »), et rien d'autre
_PLACE = re.compile(r"#/(?:[a-z0-9-]{1,40}(?:/[a-z0-9-]{1,40}){0,3})?"
                    r"(?:\?[a-z_]{1,20}=[a-z0-9_-]{1,40}(?:&[a-z_]{1,20}=[a-z0-9_-]{1,40}){0,4})?")


def place(raw) -> str | None:
    """L'endroit de Foulée d'où l'on part relier sa montre, pour y revenir ensuite. Il vient du navigateur : tout ce qui n'est pas
    une page de Foulée ramène à l'accueil, sinon un lien préparé par un autre pourrait emmener ailleurs. None : aucun endroit donné."""
    if raw is None:
        return None
    return raw if isinstance(raw, str) and _PLACE.fullmatch(raw) else "#/"


def linked(where: str, brand: str) -> str:
    """Cette même page, avec le mot qui lui fait dire « c'est fait » (static/js/relier.js le lit, et l'enlève)."""
    return f"/{where}{'&' if '?' in where else '?'}relie={brand}"


def host_of(scope: dict) -> str:
    return _header(scope, b"host").split(":", 1)[0].strip().lower().rstrip(".")


def scheme_of(scope: dict) -> str | None:
    """« http » ou « https » : par où le visiteur est venu, d'après Cloudflare ; None sans lui (la machine se parle à
    elle-même). Le tunnel, lui, parle toujours http à la machine : au moindre « https », c'est https, sinon un visiteur
    tournerait en rond."""
    said = re.findall(r"https?", f"{_header(scope, b'cf-visitor')} {_header(scope, b'x-forwarded-proto')}".lower())
    return ("https" if "https" in said else "http") if said else None


def _to_https(scope: dict, host: str) -> Response:
    """La même page en https. En http, une connexion n'aboutit pas (la session a un cookie « Secure », que le navigateur
    refuse d'y garder), et le mot de passe part en clair. 308 : un formulaire est renvoyé tel quel."""
    path = scope["raw_path"].decode("latin-1") if scope.get("raw_path") else quote(scope["path"])
    query = scope.get("query_string", b"").decode("latin-1")
    return Response(status_code=308, headers={"Location": f"https://{host}{path}{f'?{query}' if query else ''}"})


def _keep_https(send):
    async def wrapped(message):
        if message["type"] == "http.response.start":
            message = {**message, "headers": [*message.get("headers", []), (b"strict-transport-security", HSTS)]}
        await send(message)
    return wrapped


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
        host, base = host_of(scope), domain()
        if scope["type"] == "http" and base and (host == base or host.endswith(f".{base}")):
            scheme = scheme_of(scope)
            if scheme == "http":
                return await _to_https(scope, host)(scope, receive, send)
            if scheme == "https":
                send = _keep_https(send)
        return await self.app_for(kind(host, base))(scope, receive, send)
