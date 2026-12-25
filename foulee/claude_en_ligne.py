"""Le connecteur Claude de Foulée en ligne.

Les outils du connecteur de Claude Desktop (mcp_server.py), servis en MCP (HTTP « streamable ») sur
https://app.<domaine>/mcp : chaque membre ajoute Foulée comme connecteur personnalisé dans Claude (claude.ai,
l'appli de bureau, le téléphone : le connecteur passe par son compte Claude), se connecte avec son compte Foulée et
autorise Claude. Claude ne lit alors que l'espace de ce compte.

OAuth 2.1, servi par le SDK MCP (/.well-known/…, /register, /authorize, /token, /revoke) :
- Claude s'inscrit lui-même (inscription dynamique) ; seules ses adresses de retour sont acceptées : claude.ai,
  claude.com, et le poste de l'utilisateur pour Claude Code ;
- /authorize renvoie vers /claude/autoriser : le membre s'y connecte s'il ne l'est pas, voit qui demande, autorise
  ou refuse ;
- jeton d'accès d'une heure, jeton de renouvellement de 90 jours changé à chaque renouvellement ; tous gardés en
  empreinte (SHA-256) dans la base du relais. Réglages → Claude montre les connexions et les retire.

L'administrateur peut retirer le connecteur (relais/service.py, « claude », proposé d'office) : retiré, ou le compte
bloqué, plus aucun jeton n'est accepté.
"""

from __future__ import annotations

import asyncio
import functools
import hashlib
import json
import re
import secrets
import time
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import (AccessToken, AuthorizationCode, AuthorizationParams, RefreshToken,
                                      RegistrationError, TokenError, construct_redirect_uri)
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from starlette.routing import Route

from . import __version__
from .relais import espaces, hotes, service, store

SCOPE = "foulee"
ACCESS_SECONDS = 3600
REFRESH_SECONDS = 90 * 86400
CODE_SECONDS = 300
REQUEST_SECONDS = 900
CLIENT_DAYS = 30            # un client inscrit qui n'a plus aucun jeton est oublié au bout de 30 jours
CALLBACKS = ("https://claude.ai/api/mcp/auth_callback", "https://claude.com/api/mcp/auth_callback")
LOOPBACK = re.compile(r"^http://(localhost|127\.0\.0\.1)(:\d{1,5})?/[^\s#]*$")  # Claude Code, sur le poste
# Les adresses servies par le SDK MCP (le reste de app.<domaine> reste à l'appli)
PATHS = ("/mcp", "/authorize", "/token", "/register", "/revoke", "/.well-known/oauth-authorization-server",
         "/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp")
# Outils du connecteur local qui n'ont pas de sens en ligne : les profils (un compte = un espace), et la synchro
# (en ligne, Garmin envoie les données de la montre et le serveur synchronise le reste tout seul)
EXCLUDED = {"utilisateurs", "changer_utilisateur", "synchroniser"}

LOCAL_INTRO = ("Foulée est le hub local de données sport et santé de l'utilisateur (montre Garmin,\n"
               "via l'API personnelle officielle). Les données sont dans une base SQLite sur son PC.")
ONLINE_INTRO = ("Foulée en ligne (app.foulee-coach.com) est le hub de données sport et santé de l'utilisateur\n"
                "(montre Garmin). Ses données sont dans son espace, une base SQLite à lui sur le serveur de\n"
                "Foulée : tu ne vois que son compte, jamais celui des autres membres.")
LOCAL_SYNC = ("- Les données ne datent que de la dernière synchro : regarde statut, et propose\n"
              "  synchroniser si elles sont anciennes.")
ONLINE_SYNC = ("- Garmin envoie les données de la montre à chacune de ses synchros ; le serveur relit le reste\n"
               "  (clé Garmin, Withings, calendrier) tout seul. statut donne la dernière synchro ; si les données\n"
               "  semblent anciennes, l'utilisateur synchronise sa montre (ou « Synchroniser » dans Foulée).")


def origin() -> str:
    return f"https://app.{hotes.domain()}"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def allowed_redirect(uri: str) -> bool:
    return uri in CALLBACKS or bool(LOOPBACK.match(uri))


def open_to(account: dict | None) -> bool:
    """Le connecteur est-il ouvert à ce compte ? (actif, et le connecteur proposé par l'administrateur)"""
    return account is not None and service.enabled(service.cached(store.session), "claude")


def online_instructions() -> str:
    from .mcp_server import INSTRUCTIONS

    if LOCAL_INTRO not in INSTRUCTIONS or LOCAL_SYNC not in INSTRUCTIONS:
        raise RuntimeError("Les consignes du connecteur local ont changé : adapter claude_en_ligne.py.")
    text = INSTRUCTIONS.replace(LOCAL_INTRO, ONLINE_INTRO).replace(LOCAL_SYNC, ONLINE_SYNC)
    return re.sub(r"- Profils : .*?(?=\n- )\n", "", text, flags=re.S)


# ------------------------------------------------------------------- OAuth
def _cleanup(conn) -> None:
    moment = time.time()
    for table in ("claude_demandes", "claude_codes", "claude_jetons"):
        conn.execute(f"DELETE FROM {table} WHERE expire < ?", (moment,))  # noqa: S608 (noms de tables fixes)
    limit = (store.local_now() - timedelta(days=CLIENT_DAYS)).replace(microsecond=0).isoformat(sep=" ")
    conn.execute("""DELETE FROM claude_clients WHERE client_id NOT IN (SELECT client_id FROM claude_jetons)
                    AND cree_le < ?""", (limit,))


def _issue(conn, account_id: int, client_id: str, scopes: list[str], resource: str | None, lot: str,
           since: str) -> OAuthToken:
    access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    moment = time.time()
    for token, kind, life in ((access, "acces", ACCESS_SECONDS), (refresh, "renouvellement", REFRESH_SECONDS)):
        conn.execute("""INSERT INTO claude_jetons(empreinte, compte_id, client_id, genre, lot, scopes, resource, expire,
                        depuis) VALUES (?,?,?,?,?,?,?,?,?)""",
                     (_hash(token), account_id, client_id, kind, lot, " ".join(scopes), resource, moment + life, since))
    return OAuthToken(access_token=access, token_type="Bearer", expires_in=ACCESS_SECONDS, scope=" ".join(scopes),
                      refresh_token=refresh)


def _account(conn, account_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM comptes WHERE id = ?", (account_id,)).fetchone()
    return store.account_dict(row) if row and row["actif"] else None


class Provider:
    """Le serveur d'autorisation (interface OAuthAuthorizationServerProvider du SDK MCP)."""

    def __init__(self, base: str) -> None:
        self.base = base

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        with store.session() as conn:
            row = conn.execute("SELECT infos FROM claude_clients WHERE client_id = ?", (client_id,)).fetchone()
        return OAuthClientInformationFull.model_validate_json(row["infos"]) if row else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        uris = [str(uri) for uri in client_info.redirect_uris or []]
        if not uris or not all(allowed_redirect(uri) for uri in uris):
            raise RegistrationError(error="invalid_redirect_uri",
                                    error_description="Le connecteur de Foulée n'accepte que Claude (claude.ai, "
                                                      "claude.com, ou Claude Code sur ton poste).")
        with store.session() as conn:
            _cleanup(conn)
            conn.execute("INSERT OR REPLACE INTO claude_clients(client_id, infos, cree_le) VALUES (?,?,?)",
                         (client_info.client_id, client_info.model_dump_json(), store.now()))

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        ident = secrets.token_urlsafe(24)
        data = {"state": params.state, "scopes": params.scopes or [SCOPE], "code_challenge": params.code_challenge,
                "redirect_uri": str(params.redirect_uri), "explicite": params.redirect_uri_provided_explicitly,
                "resource": params.resource}
        with store.session() as conn:
            _cleanup(conn)
            conn.execute("INSERT INTO claude_demandes(empreinte, client_id, params, expire) VALUES (?,?,?,?)",
                         (_hash(ident), client.client_id, json.dumps(data), time.time() + REQUEST_SECONDS))
        return f"{self.base}/claude/autoriser?demande={ident}"

    async def load_authorization_code(self, client: OAuthClientInformationFull,
                                      authorization_code: str) -> AuthorizationCode | None:
        with store.session() as conn:
            row = conn.execute("SELECT * FROM claude_codes WHERE empreinte = ?", (_hash(authorization_code),)).fetchone()
        if row is None or row["client_id"] != client.client_id or row["expire"] < time.time():
            return None
        data = json.loads(row["params"])
        return AuthorizationCode(code=authorization_code, scopes=data["scopes"], expires_at=row["expire"],
                                 client_id=row["client_id"], code_challenge=data["code_challenge"],
                                 redirect_uri=data["redirect_uri"], redirect_uri_provided_explicitly=data["explicite"],
                                 resource=data["resource"], subject=str(row["compte_id"]))

    async def exchange_authorization_code(self, client: OAuthClientInformationFull,
                                          authorization_code: AuthorizationCode) -> OAuthToken:
        with store.session() as conn:
            # un code ne sert qu'une fois
            if not conn.execute("DELETE FROM claude_codes WHERE empreinte = ?",
                                (_hash(authorization_code.code),)).rowcount:
                raise TokenError(error="invalid_grant", error_description="Code déjà utilisé ou expiré.")
            account_id = int(authorization_code.subject or 0)
            if not open_to(_account(conn, account_id)):
                raise TokenError(error="invalid_grant", error_description="Le connecteur Claude n'est pas ouvert à ce compte.")
            return _issue(conn, account_id, client.client_id, authorization_code.scopes, authorization_code.resource,
                          secrets.token_hex(8), store.now())

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> RefreshToken | None:
        with store.session() as conn:
            row = conn.execute("SELECT * FROM claude_jetons WHERE empreinte = ? AND genre = 'renouvellement'",
                               (_hash(refresh_token),)).fetchone()
        if row is None or row["client_id"] != client.client_id or row["expire"] < time.time():
            return None
        return RefreshToken(token=refresh_token, client_id=row["client_id"], scopes=row["scopes"].split(),
                            expires_at=int(row["expire"]), resource=row["resource"], subject=str(row["compte_id"]))

    async def exchange_refresh_token(self, client: OAuthClientInformationFull, refresh_token: RefreshToken,
                                     scopes: list[str]) -> OAuthToken:
        with store.session() as conn:
            row = conn.execute("SELECT * FROM claude_jetons WHERE empreinte = ? AND genre = 'renouvellement'",
                               (_hash(refresh_token.token),)).fetchone()
            if row is None:
                raise TokenError(error="invalid_grant", error_description="Jeton de renouvellement inconnu.")
            # Les jetons changent à chaque renouvellement : l'ancienne paire ne sert plus
            conn.execute("DELETE FROM claude_jetons WHERE lot = ?", (row["lot"],))
            if not open_to(_account(conn, row["compte_id"])):
                raise TokenError(error="invalid_grant", error_description="Le connecteur Claude n'est pas ouvert à ce compte.")
            return _issue(conn, row["compte_id"], client.client_id, scopes or refresh_token.scopes,
                          refresh_token.resource, row["lot"], row["depuis"])

    async def load_access_token(self, token: str) -> AccessToken | None:
        with store.session() as conn:
            row = conn.execute("SELECT * FROM claude_jetons WHERE empreinte = ? AND genre = 'acces'",
                               (_hash(token),)).fetchone()
            if row is None or row["expire"] < time.time():
                return None
            if not open_to(_account(conn, row["compte_id"])):
                return None
            stamp = store.now()
            if (row["vu_le"] or "")[:15] != stamp[:15]:  # au plus une écriture toutes les 10 minutes
                conn.execute("UPDATE claude_jetons SET vu_le = ? WHERE lot = ?", (stamp, row["lot"]))
        return AccessToken(token=token, client_id=row["client_id"], scopes=row["scopes"].split(),
                           expires_at=int(row["expire"]), resource=row["resource"], subject=str(row["compte_id"]))

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        with store.session() as conn:
            row = conn.execute("SELECT lot FROM claude_jetons WHERE empreinte = ?", (_hash(token.token),)).fetchone()
            if row:
                conn.execute("DELETE FROM claude_jetons WHERE lot = ?", (row["lot"],))


# ------------------------------------------------------------ consentement
def pending(ident: str) -> dict | None:
    """La demande d'autorisation en attente (et le client qui la fait), ou None si elle a expiré."""
    with store.session() as conn:
        row = conn.execute("SELECT * FROM claude_demandes WHERE empreinte = ? AND expire >= ?",
                           (_hash(ident or ""), time.time())).fetchone()
        client = row and conn.execute("SELECT infos FROM claude_clients WHERE client_id = ?",
                                      (row["client_id"],)).fetchone()
    if not row or not client:
        return None
    return {"client_id": row["client_id"], "params": json.loads(row["params"]), "client": json.loads(client["infos"])}


def answer(ident: str, account: dict | None, accept: bool) -> str | None:
    """Le membre autorise (un code pour Claude) ou refuse : l'adresse de retour vers Claude, None si la demande a
    expiré."""
    found = pending(ident)
    if found is None:
        return None
    data = found["params"]
    with store.session() as conn:
        conn.execute("DELETE FROM claude_demandes WHERE empreinte = ?", (_hash(ident),))
        if not accept or account is None or not open_to(account):
            return construct_redirect_uri(data["redirect_uri"], error="access_denied", state=data["state"],
                                          error_description="Accès refusé dans Foulée.")
        code = secrets.token_urlsafe(32)
        conn.execute("INSERT INTO claude_codes(empreinte, compte_id, client_id, params, expire) VALUES (?,?,?,?,?)",
                     (_hash(code), account["id"], found["client_id"], json.dumps(data), time.time() + CODE_SECONDS))
    return construct_redirect_uri(data["redirect_uri"], code=code, state=data["state"])


def connections(account_id: int) -> list[dict]:
    """Les connexions de Claude à ce compte (une par « Se connecter » dans Claude)."""
    with store.session() as conn:
        rows = conn.execute("""SELECT j.lot, MIN(j.depuis) AS depuis, MAX(j.vu_le) AS vu_le, c.infos
                               FROM claude_jetons j LEFT JOIN claude_clients c ON c.client_id = j.client_id
                               WHERE j.compte_id = ? AND j.expire >= ? GROUP BY j.lot ORDER BY depuis""",
                            (account_id, time.time())).fetchall()
    out = []
    for row in rows:
        infos = json.loads(row["infos"]) if row["infos"] else {}
        uris = infos.get("redirect_uris") or []
        where = "Claude Code" if uris and all(LOOPBACK.match(u) for u in uris) else "Claude"
        out.append({"lot": row["lot"], "client": (infos.get("client_name") or where)[:60], "depuis": row["depuis"],
                    "vu_le": row["vu_le"]})
    return out


def disconnect(account_id: int, lot: str | None = None) -> int:
    with store.session() as conn:
        if lot:
            return conn.execute("DELETE FROM claude_jetons WHERE compte_id = ? AND lot = ?", (account_id, lot)).rowcount
        conn.execute("DELETE FROM claude_codes WHERE compte_id = ?", (account_id,))
        return conn.execute("DELETE FROM claude_jetons WHERE compte_id = ?", (account_id,)).rowcount


# --------------------------------------------------------------- serveur MCP
def _first_name(account_id: int) -> str:
    """Le prénom de l'espace (Réglages → Profil, ou celui de Garmin), sinon celui du compte."""
    from . import db, profile

    with db.session(readonly=True) as conn:
        name = profile.first_name(conn, db.get_settings(conn))
    if name:
        return name
    with store.session() as conn:
        row = conn.execute("SELECT nom FROM comptes WHERE id = ?", (account_id,)).fetchone()
    return (row["nom"].split() or [""])[0] if row else ""


def _online_state(result: dict, account_id: int) -> None:
    """« statut », dit pour un compte en ligne : c'est la montre reliée qui envoie les données, pas une clé. Sans ça,
    Claude répondait « aucune clé API : la synchro est en pause » à un membre dont tout arrivait bien."""
    from . import db, sync
    from .enligne_compte import pills

    result["utilisateur"] = _first_name(account_id)
    result.pop("strava", None)                  # Strava : la version installée seulement
    result["cle_api_garmin"] += " (facultative : la montre reliée suffit)"
    with db.session(readonly=True) as conn:
        states = pills({"id": account_id}, sync.connections(conn))
    result["connexions"] = [{k: s.get(k) for k in ("nom", "etat", "texte", "erreur", "derniere_reussie")} for s in states]
    sent = next((s.get("derniere_reussie") for s in states if s.get("cle") == "garmin"), None)
    known = result["synchro"].get("derniere_reussie")
    result["synchro"]["derniere_reussie"] = max(filter(None, (sent, known)), default=None)


def _in_space(fn, base: str):
    """L'outil du connecteur local, sur l'espace du compte du jeton (et nulle part ailleurs)."""

    @functools.wraps(fn)
    def run(*args, **kwargs):
        token = get_access_token()
        if token is None or not (token.subject or "").isdigit():
            raise ValueError("Connexion à Foulée requise.")
        account_id = int(token.subject)
        with espaces.using(account_id):
            result = fn(*args, **kwargs)
            if fn.__name__ == "statut" and isinstance(result, dict):
                _online_state(result, account_id)
        if isinstance(result, dict) and isinstance(result.get("vue"), dict) and "adresse" in result:
            result["adresse"] = f"{base}/#/vue/{result['vue']['id']}"  # enregistrer_vue : l'adresse en ligne
        return result

    return run


def build_server(base: str) -> MCPServer:
    from . import mcp_server as local

    server = MCPServer(
        name="Foulée", title="Foulée en ligne", instructions=online_instructions(), version=__version__,
        website_url=base, auth_server_provider=Provider(base),
        auth=AuthSettings(issuer_url=base, resource_server_url=f"{base}/mcp", validate_token_resource=False,
                          required_scopes=[SCOPE],
                          client_registration_options=ClientRegistrationOptions(enabled=True, valid_scopes=[SCOPE],
                                                                                default_scopes=[SCOPE]),
                          revocation_options=RevocationOptions(enabled=True)))
    for tool in local.mcp._tool_manager.list_tools():  # noqa: SLF001 (les outils du connecteur local, tels quels)
        if tool.name not in EXCLUDED:
            server.add_tool(_in_space(tool.fn, base), name=tool.name, title=tool.title,
                            description=tool.description, annotations=tool.annotations)
    return server


class Endpoint:
    """Les adresses du connecteur (MCP et OAuth), servies par le SDK MCP. Son gestionnaire de requêtes vit dans la
    boucle d'événements du serveur : démarré à la première requête, une fois par boucle (les tests en ouvrent
    plusieurs)."""

    def __init__(self) -> None:
        self._apps: dict = {}
        self._locks: dict = {}
        self._tasks: dict = {}

    async def __call__(self, scope, receive, send) -> None:
        loop = asyncio.get_running_loop()
        app = self._apps.get(loop)
        if app is None:
            async with self._locks.setdefault(loop, asyncio.Lock()):
                app = self._apps.get(loop) or await self._start(loop)
        await app(scope, receive, send)

    async def _start(self, loop):
        server = build_server(origin())
        # Sans état ni flux : chaque requête se suffit (le tunnel Cloudflare et les redémarrages n'y changent rien) ;
        # le nom d'hôte est déjà trié par relais/hotes.py
        app = server.streamable_http_app(stateless_http=True, json_response=True,
                                         transport_security=TransportSecuritySettings(
                                             enable_dns_rebinding_protection=False))
        ready = asyncio.Event()

        async def keep() -> None:
            async with server.session_manager.run():
                ready.set()
                await asyncio.Event().wait()

        self._tasks[loop] = loop.create_task(keep())
        await ready.wait()
        self._apps[loop] = app
        return app


# ------------------------------------------------------------------ routes
def install(app: FastAPI) -> None:
    """Le connecteur dans l'appli en ligne : les adresses du SDK, la page « Autoriser », et Réglages → Claude."""
    from . import enligne

    endpoint = Endpoint()
    for path in PATHS:
        app.router.routes.append(Route(path, endpoint=endpoint))

    def consent_page(account: dict, found: dict, ident: str) -> HTMLResponse:
        host = urlsplit(found["params"]["redirect_uri"]).hostname or "?"
        where = "Claude Code, sur ton ordinateur" if host in ("localhost", "127.0.0.1") else host
        name = enligne.esc(account["nom"])
        return enligne.page("Autoriser Claude", f"""<div class="card"><h1>Relier Claude à Foulée</h1>
<p>Claude demande à lire les données Foulée de <b>{name}</b> ({enligne.esc(account['identifiant'])}).</p>
<ul class="hint">
<li>Il pourra lire tes séances, ta forme, ton sommeil, tes objectifs, ton calendrier et tes réglages, et créer des vues
ou changer des réglages quand tu le lui demandes.</li>
<li>Il ne voit que ton compte : ni les autres membres, ni ton mot de passe, ni ta clé Garmin.</li>
<li>Tu le déconnectes quand tu veux : Réglages → Application → Claude.</li></ul>
<p class="hint">Retour vers : <b>{enligne.esc(where)}</b></p>
<form method="post" action="/claude/autoriser"><input type="hidden" name="demande" value="{enligne.esc(ident)}">
<button class="primary" type="submit" name="choix" value="oui">Autoriser</button>
<button type="submit" name="choix" value="non" style="margin-top:8px">Refuser</button></form>
<p class="hint">Pas le bon compte ? Choisis-le dans Foulée (menu en haut à droite de l'Accueil), puis relance la
connexion depuis Claude.</p></div>""")

    def same_origin(response: HTMLResponse) -> HTMLResponse:
        # Les pages de Foulée en ligne ne donnent aucun référent (« no-referrer ») : le navigateur enverrait alors
        # « Origin: null » avec le formulaire. Ici, le référent reste sur le site (jamais vers Claude).
        response.headers["Referrer-Policy"] = "same-origin"
        return response

    def closed_page(ident: str) -> HTMLResponse:
        return enligne.page("Claude", f"""<div class="card"><h1>Connecteur Claude fermé</h1>
<p>L'administrateur du club a retiré le connecteur Claude de Foulée en ligne.</p>
<form method="post" action="/claude/autoriser"><input type="hidden" name="demande" value="{enligne.esc(ident)}">
<button type="submit" name="choix" value="non">Revenir à Claude</button></form></div>""", status=403)

    def expired_page() -> HTMLResponse:
        return enligne.page("Claude", """<div class="card"><h1>Demande expirée</h1>
<p>Retourne dans Claude et relance la connexion à Foulée.</p></div>""", status=410)

    @app.get("/claude/autoriser", response_class=HTMLResponse)
    def consent(request: Request, demande: str = ""):
        found = pending(demande)
        if found is None:
            return expired_page()
        account = enligne.account_of(request)
        if account is None:
            return RedirectResponse(f"/connexion?suite=/claude/autoriser?demande={demande}", status_code=303)
        if not open_to(account):
            return same_origin(closed_page(demande))
        return same_origin(consent_page(account, found, demande))

    @app.post("/claude/autoriser")
    def consent_answer(request: Request, demande: str = Form(""), choix: str = Form("non")):
        # Un formulaire posté depuis un autre site est refusé. Le cookie de session (SameSite=Lax) n'y serait de toute
        # façon pas joint ; « Origin: null » (navigateur discret sur le référent) n'est pas une preuve d'un autre site.
        sent_from = request.headers.get("origin")
        if (request.headers.get("sec-fetch-site") == "cross-site"
                or (sent_from and sent_from != "null" and sent_from != enligne.origin(request))):
            return enligne.page("Claude", """<div class="card"><h1>Formulaire refusé</h1>
<p>Ce formulaire ne vient pas de Foulée. Retourne dans Claude et relance la connexion.</p></div>""", status=403)
        account = enligne.account_of(request)
        target = answer(demande, account, accept=choix == "oui" and account is not None)
        if target is None:
            return expired_page()
        return RedirectResponse(target, status_code=303)

    @app.get("/api/en-ligne/claude")
    def claude_state(request: Request) -> dict[str, Any]:
        account = enligne._need(request)  # noqa: SLF001 (même appli)
        return {"ouvert": open_to(account), "adresse": f"{origin()}/mcp",
                "connexions": connections(account["id"])}

    @app.delete("/api/en-ligne/claude")
    def claude_disconnect(request: Request, lot: str | None = None) -> dict[str, Any]:
        account = enligne._need(request)  # noqa: SLF001
        removed = disconnect(account["id"], lot)
        return {"retires": removed, "connexions": connections(account["id"])}
