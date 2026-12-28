"""Le serveur que COROS ouvre aux applications : s'y inscrire, faire donner l'accord du membre, appeler ses outils.

C'est un serveur MCP, pensé pour les assistants. Foulée s'en sert comme d'une API : du JSON-RPC sur une seule adresse, sans
session à garder, avec le jeton du membre. Tout ce qui suit vient de la documentation de COROS (github.com/coroslab/COROS-MCP)
et de son propre programme en ligne de commande (npm « coros-mcp »).

1. **L'inscription.** Une application s'inscrit elle-même (OAuth, « dynamic client registration ») et reçoit un numéro public,
   sans secret : la preuve, c'est le PKCE de chaque demande. Une fois pour tout le serveur.
2. **L'accord.** Le membre se connecte chez COROS, qui le renvoie sur ``/coros/retour`` avec un code, échangé contre un jeton
   d'accès (environ 30 jours) et un jeton de renouvellement, remplacé à chaque fois.
3. **Les appels.** COROS répond en texte ; quelques outils rendent du JSON ou un fichier.

Trois pièges, relevés chez ceux qui s'en servent déjà :
- une erreur arrive parfois comme une réponse normale (« temporarily unavailable ») : ``problem`` la reconnaît ;
- les outils changent de nom sans prévenir (six, le 17 décembre 2026) : ``CorosError.missing`` le dit tout de suite ;
- une création qui n'a pas répondu à temps a pu aboutir : à celui qui envoie de vérifier avant de recommencer.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable
from urllib.parse import urlencode

import requests

LOG = logging.getLogger("foulee.coros")

SERVER = "https://mcpeu.coros.com"        # les comptes ouverts en Europe y sont ; mcp.coros.com choisirait d'après l'adresse
                                          # du serveur de Foulée, pas d'après celle du membre
SCOPES = "openid offline_access mcp.tools"
CLIENT_NAME = "Foulée"
PROTOCOL = "2025-06-18"
TIMEOUT = 45
MAX_REPLY = 40 * 1024 * 1024              # un fichier .fit d'ultra arrive dans la réponse, en base 64


class CorosError(Exception):
    """Refus de COROS, expliqué en français.

    ``access_refused`` : il n'accepte plus l'accès de Foulée (le membre doit relier son compte à nouveau) ;
    ``missing`` : l'outil demandé n'existe plus, COROS a changé sa liste ; ``quota`` : trop de fichiers pour aujourd'hui ;
    ``unsure`` : pas de réponse, mais la demande a pu aboutir ; ``detail`` : ce que dit COROS, sans jeton."""

    def __init__(self, message: str, *, status: int | None = None, detail: str = "", access_refused: bool = False,
                 missing: bool = False, quota: bool = False, unsure: bool = False) -> None:
        super().__init__(message)
        self.status, self.detail, self.access_refused = status, detail, access_refused
        self.missing, self.quota, self.unsure = missing, quota, unsure


@dataclass
class Reply:
    """Ce qu'un outil a répondu : son texte, ses données quand il en rend (JSON), ses fichiers (nom, contenu)."""

    text: str = ""
    data: Any = None
    files: list[tuple[str, bytes]] = field(default_factory=list)


def server() -> str:
    return (os.environ.get("FOULEE_COROS_SERVEUR") or SERVER).rstrip("/")


# --------------------------------------------------------------- le réseau
def _http(method: str, url: str, *, headers: dict, form: dict | None = None, body: Any = None) -> tuple[int, str]:
    # sans suivre les redirections : ce serveur n'en a pas à faire, et le jeton ne doit partir nulle part ailleurs
    with requests.request(method, url, headers=headers, data=form, json=body, timeout=TIMEOUT, stream=True,
                          allow_redirects=False) as response:
        chunks, size = [], 0
        for chunk in response.iter_content(256 * 1024):
            size += len(chunk)
            if size > MAX_REPLY:
                return 413, ""
            chunks.append(chunk)
        return response.status_code, b"".join(chunks).decode("utf-8", "replace")


transport = _http  # remplacé par un faux COROS dans les tests


def _send(method: str, path: str, *, headers: dict | None = None, form: dict | None = None, body: Any = None) -> tuple[int, str]:
    try:
        return transport(method, server() + path, headers={"Accept": "application/json, text/event-stream", **(headers or {})},
                         form=form, body=body)
    except requests.RequestException as exc:
        # la demande est-elle partie ? Alors elle a pu aboutir sans qu'on le sache
        gone = not isinstance(exc, requests.exceptions.ConnectTimeout)
        slow = isinstance(exc, requests.Timeout) and gone
        LOG.info("COROS %s : %s", "n'a pas répondu à temps" if slow else "injoignable", type(exc).__name__)
        raise CorosError("COROS met trop de temps à répondre : réessaie dans quelques minutes." if slow
                         else "COROS ne répond pas pour l'instant : réessaie dans quelques minutes.", unsure=gone) from None


def _json(text: str) -> Any:
    """Le JSON d'une réponse, seule ou en flux (« data: … », le dernier message compte)."""
    text = text.strip()
    if not text:
        return None
    if text[0] in "{[":
        try:
            return json.loads(text)
        except ValueError:
            return None
    events, current = [], []
    for line in [*text.splitlines(), ""]:
        if line.startswith("data:"):
            current.append(line[5:].lstrip())
        elif not line and current:
            events.append("\n".join(current))
            current = []
    for event in reversed(events):
        try:
            return json.loads(event)
        except ValueError:
            continue
    return None


# --------------------------------------------------------------- l'accord
def register(redirect: str) -> str:
    """Inscrit Foulée auprès de COROS : son numéro public, qui sert à tous les membres."""
    status, text = _send("POST", "/connect/register", body={
        "client_name": CLIENT_NAME, "redirect_uris": [redirect], "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"], "scope": SCOPES, "token_endpoint_auth_method": "none"})
    data = _json(text)
    client_id = data.get("client_id") if isinstance(data, dict) else None
    if status not in (200, 201) or not client_id:
        raise CorosError(f"COROS n'a pas voulu inscrire Foulée (HTTP {status}{_why(data)}).", status=status)
    return str(client_id)


def verifier() -> str:
    return secrets.token_urlsafe(64)[:86]


def authorize_url(client_id: str, redirect: str, state: str, check: str) -> str:
    challenge = base64.urlsafe_b64encode(hashlib.sha256(check.encode()).digest()).decode().rstrip("=")
    return f"{server()}/oauth2/authorize?" + urlencode({
        "response_type": "code", "client_id": client_id, "redirect_uri": redirect, "scope": SCOPES, "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256", "resource": f"{server()}/mcp"})


def _why(data: Any) -> str:
    """Le motif d'un refus (« invalid_grant »), jamais le reste de la réponse."""
    if not isinstance(data, dict):
        return ""
    text = " ".join(str(data.get(k) or "") for k in ("error", "error_description", "message") if not isinstance(data.get(k), dict))
    return f" : {' '.join(text.split())[:160]}" if text.strip() else ""


def _tokens(params: dict, client_id: str, previous: str | None = None) -> dict:
    status, text = _send("POST", "/oauth2/token", form={**params, "client_id": client_id})
    data = _json(text)
    if status >= 400 or not isinstance(data, dict) or not data.get("access_token"):
        LOG.info("Jetons COROS refusés (HTTP %s)%s", status, _why(data))
        raise CorosError("COROS n'a pas donné l'accès" + (f" (HTTP {status}{_why(data)})." if status >= 400 else "."),
                         status=status, access_refused=status in (400, 401, 403))
    return {"access": str(data["access_token"]), "refresh": str(data.get("refresh_token") or previous or ""),
            "expire": datetime.now().timestamp() + int(data.get("expires_in") or 3600), "client_id": client_id,
            "serveur": server()}


def exchange(client_id: str, redirect: str, code: str, check: str) -> dict:
    return _tokens({"grant_type": "authorization_code", "code": code, "redirect_uri": redirect, "code_verifier": check}, client_id)


def refresh(tokens: dict) -> dict:
    return _tokens({"grant_type": "refresh_token", "refresh_token": tokens.get("refresh") or ""}, tokens["client_id"],
                   tokens.get("refresh"))


def revoke(tokens: dict) -> None:
    """Rend l'accord à COROS. Qu'il réponde ou non, Foulée oublie ses jetons."""
    for name in ("refresh", "access"):
        if tokens.get(name):
            _send("POST", "/oauth2/revoke", form={"token": tokens[name], "client_id": tokens.get("client_id") or ""})


# --------------------------------------------------------------- les outils
REFUSED = re.compile(r"\b(credentials?|access token|authori[sz]ation|identity|session)\b.{0,40}"
                     r"\b(missing|expired|invalid|mismatch(ed)?|revoked)\b|\bnot authori[sz]ed\b|\btoken expired\b", re.I | re.S)
QUOTA = re.compile(r"\b(limit|quota)\b.{0,30}\b(exceeded|reached)\b|\btoo many requests\b|\bdaily .{0,20}(limit|quota)\b", re.I | re.S)
FAILED = re.compile(r"\btemporarily unavailable\b|\btool call anomal|^\W*error\b|\binternal (server )?error\b|\btry again later\b", re.I)


def problem(text: str) -> CorosError | None:
    """Une erreur qui se présente comme une réponse : COROS les rend avec un code de succès. Une vraie réponse est longue, ou
    parle d'autre chose ; on ne juge donc que les textes courts."""
    said = " ".join(text.split())
    if not said or len(said) > 400:
        return None
    if REFUSED.search(said):
        return CorosError("COROS n'accepte plus l'accès de Foulée : relie ton compte à nouveau.", detail=said[:200], access_refused=True)
    if QUOTA.search(said):
        return CorosError("COROS limite le nombre de demandes : la suite viendra demain.", detail=said[:200], quota=True)
    if FAILED.search(said):
        return CorosError("COROS a un souci passager : réessaie dans quelques minutes.", detail=said[:200])
    return None


def unquote(text: str) -> str:
    """Certains textes arrivent écrits deux fois : une chaîne JSON, entre guillemets, dans la réponse."""
    clean = text.strip()
    if clean[:1] == '"':
        try:
            inner = json.loads(clean)
        except ValueError:
            return text
        return inner if isinstance(inner, str) else text
    return text


def read_result(result: dict) -> Reply:
    reply, texts = Reply(data=result.get("structuredContent")), []
    for part in result.get("content") or []:
        if not isinstance(part, dict):
            continue
        resource = part.get("resource") if isinstance(part.get("resource"), dict) else None
        if part.get("type") == "text" and part.get("text"):
            texts.append(unquote(str(part["text"])))
        elif resource and resource.get("blob"):
            try:
                content = base64.b64decode(resource["blob"])
            except ValueError:
                continue
            reply.files.append((str(resource.get("uri") or "").rsplit("/", 1)[-1][:120], content))
        elif resource and resource.get("text"):
            texts.append(unquote(str(resource["text"])))
    reply.text = "\n".join(texts)
    if reply.data is None and reply.text.lstrip()[:1] in ("{", "["):
        try:
            reply.data = json.loads(reply.text)
        except ValueError:
            pass
    return reply


class CorosSession:
    """Les appels d'un membre. ``access(force)`` rend un jeton valable ; ``force`` : le précédent vient d'être refusé."""

    def __init__(self, access: Callable[[bool], str]) -> None:
        self.access, self.calls, self._token = access, 0, ""

    def _rpc(self, method: str, params: dict) -> dict:
        self.calls += 1
        status, text = _send("POST", "/mcp", headers={"Authorization": f"Bearer {self._token}"},
                             body={"jsonrpc": "2.0", "id": self.calls, "method": method, "params": params})
        data = _json(text)
        if status in (401, 403):
            raise CorosError("COROS n'accepte plus l'accès de Foulée : relie ton compte à nouveau.", status=status, access_refused=True)
        if status == 429:
            raise CorosError("COROS limite le nombre de demandes : réessaie dans quelques minutes.", status=status, quota=True)
        error = data.get("error") if isinstance(data, dict) else None
        if isinstance(error, dict):
            said = " ".join(str(error.get("message") or "").split())[:200]
            missing = error.get("code") == -32601 or bool(re.search(r"unknown tool|tool not found|invalid_tool_name", said, re.I))
            raise CorosError("COROS a changé ses outils : Foulée doit être mis à jour." if missing
                             else f"COROS a refusé la demande : {said or 'sans dire pourquoi'}.", status=status, detail=said, missing=missing)
        if status >= 400 or not isinstance(data, dict) or not isinstance(data.get("result"), dict):
            raise CorosError(f"COROS a répondu de travers (HTTP {status}) : réessaie dans quelques minutes.", status=status,
                             unsure=status >= 500)
        return data["result"]

    def _open(self, force: bool = False) -> None:
        self._token = self.access(force)
        self._rpc("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                 "clientInfo": {"name": CLIENT_NAME, "version": "1.0"}})

    def _with_token(self, action: Callable[[], Any]) -> Any:
        """L'appel ; si COROS refuse le jeton, une seule reprise avec un jeton neuf."""
        try:
            if not self._token:
                self._open()
            return action()
        except CorosError as exc:
            if not exc.access_refused:
                raise
        self._open(force=True)
        return action()

    def call(self, tool: str, **arguments: Any) -> Reply:
        def once() -> Reply:
            result = self._rpc("tools/call", {"name": tool, "arguments": {k: v for k, v in arguments.items() if v is not None}})
            reply = read_result(result)
            trouble = problem(reply.text) if not reply.files else None
            if trouble is None and result.get("isError"):
                said = " ".join(reply.text.split())[:200]
                trouble = CorosError(f"COROS a refusé la demande : {said or 'sans dire pourquoi'}.", detail=said,
                                     missing=bool(re.search(r"unknown tool", said, re.I)))
            if trouble is not None:
                raise trouble
            return reply
        return self._with_token(once)

    def tools(self) -> list[dict]:
        """Les outils que COROS propose aujourd'hui (nom, description, paramètres)."""
        def once() -> list[dict]:
            found, cursor = [], None
            for _ in range(10):                      # garde-fou : la liste tient en une page
                result = self._rpc("tools/list", {"cursor": cursor} if cursor else {})
                found += [t for t in result.get("tools") or [] if isinstance(t, dict)]
                cursor = result.get("nextCursor")
                if not cursor:
                    break
            return found
        return self._with_token(once)
