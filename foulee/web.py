"""Serveur web : l'API JSON de l'interface + les pages elles-mêmes.

Sur le PC, il n'écoute que sur 127.0.0.1 : aucun autre appareil ne peut s'y
connecter. Sur un serveur, Tailscale (« tailscale serve ») relaie l'interface en
HTTPS vers tes seuls appareils ; le serveur peut aussi écouter le réseau local
(FOULEE_ECOUTE=0.0.0.0), et les appareils de la maison passent alors par un mot de
passe (voir access.py). Ce qui arrive de la machine elle-même, dont Tailscale,
n'en demande jamais.

Deux protections en plus contre les sites web malveillants :
- l'en-tête Host doit être une adresse IP, localhost ou un nom de FOULEE_HOTES
  (le nom Tailscale du serveur) : c'est la parade au « DNS rebinding » ;
- toute requête qui modifie quelque chose doit porter l'en-tête X-Foulee,
  ce qu'un autre site ne peut pas ajouter sans autorisation du navigateur.

Profils : chaque requête vise le profil retenu par ce navigateur (cookie signé, voir
utilisateurs.py). Tant qu'aucun profil n'est choisi sur un appareil alors qu'il en faut un,
seules la liste des profils et la page de choix répondent.
"""

from __future__ import annotations

import ipaddress
import mimetypes
import os

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from . import __version__, access, config, db, profile, saisie, telephone, utilisateurs, vault
from .api import coachs, machine, parcours, profils, services, tableau
from .api.commun import Contexte, SyncJobs

LOCAL_HOSTS = ("127.0.0.1", "localhost", "testserver")
PUBLIC_PATHS = {"/connexion", "/api/connexion"}  # seules pages ouvertes avant le mot de passe
# Ce qui répond tant que ce navigateur n'a pas choisi son profil (page « Qui es-tu ? »)
BEFORE_PROFILE = ("/api/bootstrap", "/api/utilisateurs", "/api/connexion", "/api/deconnexion", "/api/retours")

mimetypes.add_type("application/manifest+json", ".webmanifest")


def host_name(header: str | None) -> str:
    """Nom d'hôte d'un en-tête Host, sans le port (« 192.168.0.19:8770 » → « 192.168.0.19 »)."""
    host = (header or "").strip().lower()
    if host.startswith("["):  # IPv6 : [::1]:8770
        return host[1:].split("]", 1)[0]
    if host.count(":") == 1:
        host = host.rsplit(":", 1)[0]
    return host.rstrip(".")


def allowed_hosts() -> set[str]:
    """Noms d'hôte acceptés : la machine elle-même, plus ceux de FOULEE_HOTES (séparés par des virgules)."""
    names = {host_name(name) for name in os.environ.get("FOULEE_HOTES", "").split(",")}
    return set(LOCAL_HOSTS) | {name for name in names if name}


def host_allowed(host: str, names: set[str]) -> bool:
    if host in names:
        return True
    try:
        ipaddress.ip_address(host)  # une adresse IP ne peut pas servir au « DNS rebinding »
        return True
    except ValueError:
        return False


# Version en ligne (enligne.py) : ce qui touche à la machine, aux clés et aux comptes des autres reste fermé ;
# chaque nouvelle adresse de l'API (dossier api/) est classée ici ou dans OPEN de tests/test_enligne.py (un test le vérifie)
ONLINE_CLOSED = ("/api/utilisateurs", "/api/connexion", "/api/deconnexion", "/api/acces-reseau",
                 "/api/telephone", "/api/maj", "/api/github-jeton", "/api/strava", "/strava/", "/api/dossier", "/api/claude", "/api/app",
                 "/api/demo", "/connexion", "/api/garmin/champs",
                 # en ligne, le compte EST le compte du relais (enligne_compte.link_relay) : pas d'autre relais, pas de
                 # déconnexion ; « quitter » efface le compte : en ligne, on quitte son coach par /api/coach/mon-coach
                 "/api/coach/connexion", "/api/coach/inscription", "/api/coach/solo", "/api/coach/quitter")


def online_closed(method: str, path: str) -> bool:
    if path.startswith(ONLINE_CLOSED) or path == "/connexion":
        return True
    return method == "DELETE" and path == "/api/coach"


def create_app(online=None) -> FastAPI:
    """L'interface et l'API de Foulée. ``online`` (version en ligne, enligne.py) : une fonction qui donne le compte
    de la requête (ou None) ; chaque requête vise alors l'espace de ce compte sur le serveur."""
    app = FastAPI(title="Foulée", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    saisie.answer_plainly(app)
    def online_after_sync(forget: bool) -> None:
        """En ligne, après une synchro avec la clé personnelle : la photo du compte Garmin (la première fois), et la
        clé oubliée si le coureur l'a demandé (la suite arrive alors par l'API officielle, relais/garmin_recus.py)."""
        if not vault.has_key():
            return
        with db.session() as conn:
            if not profile.info().get("photo"):
                try:
                    profile.fetch_garmin_photo(conn)
                except Exception:  # noqa: BLE001 — pas de photo : tant pis
                    pass
        if forget:
            vault.delete_key()

    jobs = SyncJobs(after=online_after_sync if online is not None else None)

    app.state.sync_jobs = jobs  # l'application de bureau s'en sert pour la synchro automatique
    app.state.quit = None     # fourni par l'application de bureau : arrêt propre
    if online is None:
        with db.session():
            pass  # crée la base et les vues par défaut si besoin

    hosts = allowed_hosts()

    async def online_guard(request: Request, call_next):
        """Version en ligne : le compte de la session, et son espace ; jamais les réglages de la machine."""
        path = request.url.path
        if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("x-foulee") != "1":
            return JSONResponse({"detail": "En-tête X-Foulee manquant"}, status_code=403)
        if path.startswith("/static/"):  # les mêmes pour tous, sans chercher le compte ; leur cache : statique.py
            return await call_next(request)
        account = online(request)
        if account is None:
            if path in ("/manifest.webmanifest", "/sw.js"):
                return await call_next(request)
            if path.startswith("/api/"):
                return JSONResponse({"detail": "Connexion requise", "connexion": "/connexion"}, status_code=401)
            return RedirectResponse("/connexion", status_code=303)
        if online_closed(request.method, path):
            return JSONResponse({"detail": "Pas dans la version en ligne : c'est un réglage de la version installée."},
                                status_code=403)
        closed = account.get("ferme")  # une fonction retirée par l'administrateur du club (relais/service.py)
        if closed and closed(request.method, path):
            return JSONResponse({"detail": "L'administrateur du club a retiré cette fonction de Foulée en ligne."},
                                status_code=403)
        profile = account["profil"]
        request.state.local = True  # en ligne : HTTPS et un compte connecté (les réglages de la machine restent fermés)
        request.state.profil = profile
        request.state.profil_requis = False
        request.state.compte = account
        token = config.set_profile(profile)
        try:
            response = await call_next(request)
        finally:
            config.reset_profile(token)
        response.headers["Cache-Control"] = "no-store" if path.startswith("/api/") else "no-cache"
        return response

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if online is not None:
            return await online_guard(request, call_next)
        host = host_name(request.headers.get("host"))
        if not host_allowed(host, hosts) and host != telephone.allowed_host():  # Foulée sur ton téléphone
            return JSONResponse({"detail": "Hôte refusé"}, status_code=403)
        if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("x-foulee") != "1":
            return JSONResponse({"detail": "En-tête X-Foulee manquant"}, status_code=403)
        # Tailscale et la console du serveur arrivent par la machine elle-même : pas de mot de passe
        request.state.local = access.is_local_client(request.client.host if request.client else None)
        path = request.url.path
        if not request.state.local and path not in PUBLIC_PATHS:
            if not access.is_enabled():
                if path.startswith("/api/"):
                    return JSONResponse({"detail": "Accès depuis le réseau local désactivé"}, status_code=403)
                return FileResponse(config.STATIC_DIR / "reseau-desactive.html", status_code=403,
                                    headers={"Cache-Control": "no-store"})
            if not access.cookie_valid(request.cookies.get(access.COOKIE)):
                if path.startswith("/api/"):
                    return JSONResponse({"detail": "Connexion requise"}, status_code=401)
                return RedirectResponse("/connexion", status_code=303)
        # Profil de ce navigateur : tout ce que fait la requête vise ses données
        profile, required = utilisateurs.resolve(request.cookies.get(utilisateurs.cookie_name()))
        request.state.profil = profile
        request.state.profil_requis = required
        if required and path.startswith("/api/") and not path.startswith(BEFORE_PROFILE):
            return JSONResponse({"detail": "Choisis d'abord ton profil.", "profil_requis": True}, status_code=409)
        expected = request.headers.get("x-foulee-profil")
        if expected and profile and expected != profile["id"] and path.startswith("/api/"):
            # La page a été ouverte pour un autre profil (changé depuis un autre onglet) : elle se recharge
            return JSONResponse({"detail": "Le profil a changé dans un autre onglet : la page se recharge.",
                                 "profil_requis": True}, status_code=409)
        token = config.set_profile(profile)
        try:
            response = await call_next(request)
        finally:
            config.reset_profile(token)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    # Les adresses, par sujet (dossier api/)
    ctx = Contexte(app=app, online=online, jobs=jobs)
    for part in (tableau, profils, machine, services, coachs, parcours):
        part.install(ctx)
    return app
