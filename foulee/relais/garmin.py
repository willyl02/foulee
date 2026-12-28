"""Envoyer les séances du coach sur la montre des élèves : la Training API de Garmin, par le relais.

Le relais est « l'application Foulée » inscrite au programme développeur de Garmin (Connect Developer –
Starter). Son Client Secret ne quitte jamais la machine du relais (``foulee relais garmin`` l'y range, dans
un fichier que seul Foulée lit) : ni le dépôt, ni les Foulée des élèves ne le connaissent.

Le parcours d'un élève :
1. « Envoyer sur ma montre » : s'il n'est pas encore relié, le relais prépare l'autorisation (OAuth 2.0 avec
   PKCE) et renvoie l'adresse de Garmin ; l'élève s'y connecte, chez Garmin, et accepte. Il ne tape jamais son
   mot de passe Garmin ailleurs que chez Garmin.
2. Garmin le renvoie sur ``/garmin/retour`` : le relais échange le code contre ses jetons, les range
   **chiffrés** dans sa base (la clé est à part, dans le dossier des secrets), et envoie aussitôt la séance
   qui attendait.
3. Les fois suivantes, la séance part directement : créée dans son compte Garmin Connect, planifiée à sa date
   (aujourd'hui si elle est passée) ; la montre la récupère à sa synchro.

Le coach peut aussi l'envoyer pour l'élève, si celui-ci l'a permis (c'est le réglage par défaut une fois
relié). Une séance renvoyée remplace la précédente ; une séance supprimée par le coach disparaît du calendrier
Garmin. Délier (ou quitter le groupe) retire l'autorisation chez Garmin et efface les jetons du relais.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import logging
import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit

import requests

from .. import garmin_training, vault
from ..francais import day_text
from ..workout_fit import WorkoutError
from . import espaces, store

log = logging.getLogger("foulee.relais.garmin")

AUTHORIZE_URL = "https://connect.garmin.com/oauth2Confirm"
TOKEN_URL = "https://connectapi.garmin.com/di-oauth2-service/oauth/token"   # selon la note PKCE de Garmin
TOKEN_URL_ALT = "https://diauth.garmin.com/di-oauth2-service/oauth/token"  # l'autre adresse publiée par Garmin
API_URL = "https://apis.garmin.com"
CALLBACK_PATH = "/garmin/retour"
PENDING_MINUTES = 15          # le temps de s'identifier chez Garmin et d'accepter
REFRESH_MARGIN = 600          # Garmin : renouveler le jeton au moins 10 minutes avant qu'il expire
TIMEOUT = 20
PERMISSION = "WORKOUT_IMPORT"



class GarminError(store.RelayError):
    """Refus expliqué en français ; ``status`` : le code HTTP à renvoyer à Foulée."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


class NeedLink(Exception):
    """L'élève doit (re)lier son compte Garmin : ``url`` est l'adresse d'autorisation de Garmin."""

    def __init__(self, url: str, reason: str = "") -> None:
        super().__init__(reason or "Relie ton compte Garmin Connect.")
        self.url = url
        self.reason = reason


# ------------------------------------------------------------------ réglages
def _url(name: str, default: str) -> str:
    return (os.environ.get(name) or default).rstrip("/")


def app_settings() -> dict | None:
    """L'appli Garmin du club (Client ID, Client Secret, adresse publique du relais), si elle est réglée."""
    raw = vault.get_secret("relais-garmin-appli")
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not all(data.get(k) for k in ("client_id", "client_secret", "adresse")):
        return None
    return data


def clean_address(value: str | None) -> str:
    """« relais.mon-club.com » → « https://relais.mon-club.com » (HTTPS : Garmin l'exige)."""
    text = (value or "").strip().rstrip("/")
    if text.endswith(CALLBACK_PATH):
        text = text[: -len(CALLBACK_PATH)]
    if "://" not in text:
        text = "https://" + text
    parts = urlsplit(text)
    if parts.scheme != "https" or not parts.hostname or parts.query or parts.fragment or parts.username:
        raise GarminError("Adresse publique du relais illisible : par exemple https://relais.mon-club.com")
    port = f":{parts.port}" if parts.port else ""
    return f"https://{parts.hostname.lower()}{port}{parts.path.rstrip('/')}"


def save_app(client_id: str, client_secret: str, address: str) -> dict:
    client_id, client_secret = (client_id or "").strip(), (client_secret or "").strip()
    if not client_id or len(client_id) > 200 or not client_secret or len(client_secret) > 500:
        raise GarminError("Client ID ou Client Secret manquant.")
    import re
    if not re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", client_id):
        raise GarminError(f"Ce Client ID ne ressemble pas à ceux de Garmin (36 caractères, comme "
                          f"10761fb6-…-8eaddee706dd) : il en compte {len(client_id)}. Collé deux fois ? Recommence.")
    data = {"client_id": client_id, "client_secret": client_secret, "adresse": clean_address(address)}
    vault.set_secret("relais-garmin-appli", json.dumps(data))
    return {"client_id": client_id, "adresse": data["adresse"], "retour": redirect_uri(data)}


def redirect_uri(settings: dict) -> str:
    return settings["adresse"] + CALLBACK_PATH


def configured() -> bool:
    return app_settings() is not None


def _settings() -> dict:
    settings = app_settings()
    if settings is None:
        raise GarminError("L'envoi vers les montres n'est pas encore branché sur ce relais : son administrateur doit "
                          "y enregistrer l'appli Garmin du club (commande « foulee relais garmin »).", 503)
    return settings


# ------------------------------------------------------- chiffrement des jetons
def _cipher():
    from cryptography.fernet import Fernet

    key = vault.get_secret("relais-garmin-cle")
    if not key:
        key = Fernet.generate_key().decode()
        vault.set_secret("relais-garmin-cle", key)
    return Fernet(key.encode())


def _seal(tokens: dict) -> str:
    return _cipher().encrypt(json.dumps(tokens).encode()).decode()


def _open(sealed: str) -> dict | None:
    from cryptography.fernet import InvalidToken

    try:
        return json.loads(_cipher().decrypt(sealed.encode()))
    except (InvalidToken, ValueError):
        return None


# ------------------------------------------------------------- appels à Garmin
def _http(method: str, url: str, *, headers: dict, form: dict | None = None,
          body: Any = None) -> tuple[int, Any]:
    response = requests.request(method, url, headers=headers, data=form, json=body, timeout=TIMEOUT)
    try:
        data = response.json() if response.content else None
    except ValueError:
        data = response.text[:300]
    if response.history and response.request.method != method:
        # une redirection a changé notre POST en GET : rien n'a été enregistré chez Garmin, malgré le « 200 » final
        log.warning("Garmin a redirigé %s (HTTP %s) : rien d'enregistré", method, response.history[0].status_code)
        return 502, {"message": "redirection"}
    return response.status_code, data


transport = _http  # remplacé par un faux Garmin dans les tests


def _call(method: str, url: str, **kwargs) -> tuple[int, Any]:
    try:
        return transport(method, url, **kwargs)
    except requests.RequestException as exc:
        log.warning("Garmin injoignable : %s", exc)
        raise GarminError("Garmin ne répond pas pour l'instant : réessaie dans quelques minutes.", 502) from None


def _token_urls() -> list[str]:
    forced = os.environ.get("FOULEE_GARMIN_TOKEN_URL")
    return [forced.rstrip("/")] if forced else [TOKEN_URL, TOKEN_URL_ALT]


def _token_variants(params: dict, settings: dict):
    """Les façons d'appeler le service des jetons : chaque adresse publiée, identifiants de l'appli dans le
    formulaire (la note PKCE de Garmin) ou en en-tête « Basic » (l'usage OAuth 2.0 courant)."""
    basic = base64.b64encode(f"{settings['client_id']}:{settings['client_secret']}".encode()).decode()
    for url in _token_urls():
        yield url, "formulaire", {"Accept": "application/json"}, \
            {**params, "client_id": settings["client_id"], "client_secret": settings["client_secret"]}
        yield url, "en-tête", {"Accept": "application/json", "Authorization": f"Basic {basic}"}, \
            {**params, "client_id": settings["client_id"]}


def _answered(status: int, data: Any) -> bool:
    """Garmin a-t-il vraiment répondu (un jeton, ou un refus OAuth en JSON), et pas une page d'erreur web ?"""
    return status < 400 or isinstance(data, dict)


def _token_post(params: dict, settings: dict) -> tuple[int, Any]:
    """POST au service des jetons ; tant qu'une variante répond par une page web d'erreur, la suivante. La bonne
    est retenue (meta « garmin-jetons-variante ») pour les appels suivants."""
    variants = list(_token_variants(params, settings))
    remembered = vault.get_secret("relais-garmin-variante")
    variants.sort(key=lambda v: f"{v[0]} {v[1]}" != remembered)
    status, data = 0, None
    for url, kind, headers, form in variants:
        status, data = _call("POST", url, headers=headers, form=form)
        if _answered(status, data):
            if f"{url} {kind}" != remembered:
                vault.set_secret("relais-garmin-variante", f"{url} {kind}")
            break
    return status, data


def _token_request(params: dict) -> dict:
    settings = _settings()
    status, data = _token_post(params, settings)
    if status >= 400 or not isinstance(data, dict) or not data.get("access_token"):
        reason = _reason(data)
        log.warning("Jetons Garmin refusés (HTTP %s) %s", status, reason)
        hint = (" L'appli Garmin enregistrée sur le relais (Client ID ou Client Secret) ne correspond pas à celle du "
                "portail : son administrateur peut le vérifier avec « foulee relais garmin tester »."
                if status == 401 or "client" in reason.lower() else "")
        raise GarminError(f"Garmin a refusé l'autorisation (HTTP {status}{' : ' + reason if reason else ''}).{hint}",
                          401 if status in (400, 401) else 502)
    stamp = datetime.now().timestamp()
    return {"access": data["access_token"], "refresh": data.get("refresh_token"),
            "expire": stamp + int(data.get("expires_in") or 86400),
            "refresh_expire": stamp + int(data.get("refresh_token_expires_in") or 90 * 86400)}


def _reason(data: Any) -> str:
    """Le motif d'un refus de Garmin (« invalid_client »…), jamais rien d'autre de sa réponse."""
    if isinstance(data, dict):
        text = " ".join(str(data.get(k) or "") for k in ("error", "error_description", "message")).strip()
    else:
        text = str(data or "").strip()
        if "<" in text:  # une page web d'erreur : son titre seulement
            import re
            title = re.search(r"<title>(.*?)</title>", text, re.S | re.I)
            text = html.unescape(title.group(1)) if title else "page d'erreur"
    return " ".join(text.split())[:160]


def check_app() -> dict:
    """« foulee relais garmin tester » : Garmin reconnaît-il le Client ID et le Client Secret enregistrés ?

    On demande un jeton avec un jeton de renouvellement bidon, de chaque façon possible : des identifiants faux
    sont refusés comme tels (401, invalid_client) ; des identifiants justes, pour le jeton seulement (400,
    invalid_grant). Rien n'est jamais affiché du secret, que sa longueur."""
    settings = _settings()
    tries = []
    for url, kind, headers, form in _token_variants({"grant_type": "refresh_token", "refresh_token": "essai-foulee"},
                                                    settings):
        status, data = _call("POST", url, headers=headers, form=form)
        reason = _reason(data)
        good = _answered(status, data) and status != 401 and "client" not in reason.lower()
        tries.append({"adresse": urlsplit(url).hostname, "identifiants": kind, "http": status, "motif": reason,
                      "ok": good})
        if good:
            vault.set_secret("relais-garmin-variante", f"{url} {kind}")
            break
    return {"ok": any(t["ok"] for t in tries), "essais": tries, "client_id": settings["client_id"],
            "secret": len(settings["client_secret"]), "retour": redirect_uri(settings)}


def _api(method: str, path: str, access: str, body: Any = None) -> tuple[int, Any]:
    return _call(method, _url("FOULEE_GARMIN_API_URL", API_URL) + path,
                 headers={"Authorization": f"Bearer {access}", "Accept": "application/json"}, body=body)


def _user_api(method: str, name: str, access: str) -> tuple[int, Any]:
    """Les adresses « utilisateur » de Garmin (id, permissions, registration) : /wellness-api/rest/user/…, en
    service, sinon /partner-gateway/rest/user/…, celles de la note OAuth2 de 2026."""
    status, data = _api(method, f"/wellness-api/rest/user/{name}", access)
    if status in (404, 410):
        status, data = _api(method, f"/partner-gateway/rest/user/{name}", access)
    return status, data


def permissions_list(data: Any) -> list[str] | None:
    """Les autorisations du coureur : une liste, ou {"permissions": [...]} selon l'adresse qui a répondu."""
    if isinstance(data, dict):
        data = data.get("permissions")
    return [str(p) for p in data] if isinstance(data, list) else None


# --------------------------------------------------------------- autorisation
def _verifier() -> str:
    return secrets.token_urlsafe(72)[:96]  # 43 à 128 caractères : lettres, chiffres, « - » et « _ »


def _challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


def authorize_url(conn: sqlite3.Connection, account_id: int, proposal_id: int | None = None,
                  vma: float | None = None, back: str | None = None) -> str:
    """Prépare l'autorisation (et la séance qui attend), et renvoie l'adresse de Garmin. ``back`` : la page de Foulée où revenir
    (``hotes.place``)."""
    settings = _settings()
    limit = (store.local_now() - timedelta(minutes=PENDING_MINUTES)).isoformat(sep=" ")
    conn.execute("DELETE FROM garmin_attentes WHERE cree_le < ? OR compte_id = ?", (limit, account_id))
    state, verifier = secrets.token_urlsafe(24), _verifier()
    conn.execute("INSERT INTO garmin_attentes(etat, compte_id, verificateur, proposition_id, vma_kmh, cree_le, retour) "
                 "VALUES (?,?,?,?,?,?,?)", (state, account_id, verifier, proposal_id, vma, store.now(), back))
    query = {"response_type": "code", "client_id": settings["client_id"], "code_challenge": _challenge(verifier),
             "code_challenge_method": "S256", "redirect_uri": redirect_uri(settings), "state": state}
    return f"{_url('FOULEE_GARMIN_AUTHORIZE_URL', AUTHORIZE_URL)}?{urlencode(query)}"


def link_row(conn: sqlite3.Connection, account_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM garmin_liens WHERE compte_id = ?", (account_id,)).fetchone()


def _store_tokens(conn: sqlite3.Connection, account_id: int, tokens: dict) -> None:
    conn.execute("UPDATE garmin_liens SET jetons = ? WHERE compte_id = ?", (_seal(tokens), account_id))
    conn.commit()  # un jeton de renouvellement ne sert qu'une fois : le nouveau ne doit pas se perdre


def _access(conn: sqlite3.Connection, account_id: int, *, force: bool = False) -> str:
    """Un jeton d'accès valable (renouvelé s'il expire bientôt). Sans lien utilisable : NeedLink."""
    row = link_row(conn, account_id)
    tokens = _open(row["jetons"]) if row else None
    if not tokens:
        if row:
            forget(conn, account_id)
        raise NeedLink(authorize_url(conn, account_id))
    if force or tokens["expire"] - REFRESH_MARGIN <= datetime.now().timestamp():
        try:
            tokens = _token_request({"grant_type": "refresh_token", "refresh_token": tokens.get("refresh") or ""})
        except GarminError as exc:
            if exc.status != 401:
                raise
            forget(conn, account_id)  # autorisation retirée chez Garmin, ou plus de 90 jours sans envoi
            raise NeedLink(authorize_url(conn, account_id),
                           "Ton autorisation Garmin a expiré ou a été retirée : relie à nouveau ton compte.") from None
        _store_tokens(conn, account_id, tokens)
    return tokens["access"]


def back_of(conn: sqlite3.Connection, state: str | None) -> str | None:
    """La page de Foulée d'où cette liaison est partie, si elle est connue (à lire avant ``complete``, qui l'oublie)."""
    row = conn.execute("SELECT retour FROM garmin_attentes WHERE etat = ?", (state or "",)).fetchone()
    return row["retour"] if row else None


def complete(conn: sqlite3.Connection, state: str | None, code: str | None, error: str | None) -> dict:
    """Retour de Garmin (après « Accepter » ou « Refuser ») : relie le compte, puis envoie la séance qui attendait.

    Renvoie ce que la page de retour affiche : {"ok", "titre", "texte"}.
    """
    pending = conn.execute("SELECT * FROM garmin_attentes WHERE etat = ?", (state or "",)).fetchone() \
        if state else None
    limit = (store.local_now() - timedelta(minutes=PENDING_MINUTES)).isoformat(sep=" ")
    if pending is None or pending["cree_le"] < limit:
        return {"ok": False, "titre": "Lien expiré",
                "texte": "Cette autorisation a expiré ou a déjà servi. Reviens dans Foulée et recommence."}
    conn.execute("DELETE FROM garmin_attentes WHERE etat = ?", (pending["etat"],))
    if error or not code:
        return {"ok": False, "titre": "Compte Garmin non relié",
                "texte": "Tu as refusé l'accès chez Garmin : rien n'a été relié, rien n'a été envoyé. Tu peux recommencer quand "
                         "tu veux depuis Foulée."}
    account_id = pending["compte_id"]
    tokens = _token_request({"grant_type": "authorization_code", "code": code,
                             "code_verifier": pending["verificateur"], "redirect_uri": redirect_uri(_settings())})
    status, data = _user_api("GET", "id", tokens["access"])
    user = str((data or {}).get("userId") or "") if isinstance(data, dict) else ""
    if status >= 400 or not user:
        raise GarminError(f"Garmin n'a pas donné ton identifiant (HTTP {status}) : réessaie dans un instant.", 502)
    status, data = _user_api("GET", "permissions", tokens["access"])
    granted = permissions_list(data) if status < 400 else None
    if granted is not None and PERMISSION not in granted:
        _user_api("DELETE", "registration", tokens["access"])
        return {"ok": False, "titre": "Autorisation incomplète",
                "texte": "Garmin n'a pas donné à Foulée le droit d'ajouter des entraînements à ton compte. "
                         "Recommence depuis Foulée, et laisse cochée l'autorisation des entraînements (« Workout import ») sur "
                         "la page de Garmin."}
    previous = link_row(conn, account_id)
    if previous is not None and previous["garmin_user"] != user:
        _leave_other(conn, account_id, previous)
    # Un compte Garmin ne se relie qu'à un seul compte du relais : l'ancien lien est remplacé
    conn.execute("DELETE FROM garmin_liens WHERE garmin_user = ? AND compte_id != ?", (user, account_id))
    conn.execute("INSERT INTO garmin_liens(compte_id, garmin_user, jetons, relie_le, autorisations) VALUES (?,?,?,?,?) "
                 "ON CONFLICT(compte_id) DO UPDATE SET garmin_user = excluded.garmin_user, jetons = excluded.jetons, "
                 "relie_le = excluded.relie_le, autorisations = excluded.autorisations",
                 (account_id, user, _seal(tokens), store.now(), json.dumps(granted) if granted is not None else None))
    conn.commit()
    log.info("Compte %s relié à Garmin", account_id)
    done = {"ok": True, "titre": "Compte Garmin relié",
            "texte": "C'est fait : les prochaines séances partiront directement sur ta montre."}
    if pending["proposition_id"]:
        row = conn.execute("SELECT * FROM propositions WHERE id = ? AND eleve_id = ?",
                           (pending["proposition_id"], account_id)).fetchone()
        if row is not None:
            try:
                sent = send(conn, row, pending["vma_kmh"], by="eleve")
            except (GarminError, NeedLink, WorkoutError) as exc:
                done["texte"] += f" La séance « {row['titre']} » n'est pas partie : {exc} Réessaie depuis Foulée."
            else:
                done["texte"] = (f"Ton compte est relié, et la séance « {row['titre']} » est dans ton calendrier "
                                 f"Garmin Connect pour le {day_text(sent['date'], weekday=False)}. Synchronise ta montre "
                                 f"(appli Garmin Connect ouverte) : elle l'y trouvera.")
    return done


def _leave_other(conn: sqlite3.Connection, account_id: int, previous: sqlite3.Row) -> None:
    """Changer de compte Garmin sans délier : l'autorisation de l'ancien est retirée chez Garmin (si Garmin répond),
    et ce qui le concernait ici est oublié (ses envois, sa file). L'espace du compte (séances, vues, réglages) reste."""
    tokens = _open(previous["jetons"])
    if tokens:
        try:
            _user_api("DELETE", "registration", _access(conn, account_id))
        except (GarminError, NeedLink) as exc:
            log.info("Ancien compte Garmin de %s non retiré chez Garmin : %s", account_id, exc)
    conn.execute("DELETE FROM garmin_envois WHERE compte_id = ?", (account_id,))
    conn.execute("DELETE FROM garmin_envois_perso WHERE compte_id = ?", (account_id,))
    conn.execute("DELETE FROM garmin_parcours WHERE compte_id = ?", (account_id,))
    conn.execute("DELETE FROM garmin_recus WHERE compte_id = ?", (account_id,))
    log.info("Compte %s : changement de compte Garmin", account_id)


def forget(conn: sqlite3.Connection, account_id: int) -> None:
    conn.execute("DELETE FROM garmin_liens WHERE compte_id = ?", (account_id,))
    conn.execute("DELETE FROM garmin_envois WHERE compte_id = ?", (account_id,))
    conn.execute("DELETE FROM garmin_envois_perso WHERE compte_id = ?", (account_id,))
    conn.execute("DELETE FROM garmin_parcours WHERE compte_id = ?", (account_id,))


def unlink(conn: sqlite3.Connection, account_id: int) -> None:
    """Délier : l'autorisation est retirée chez Garmin (si Garmin répond), et les jetons effacés du relais."""
    row = link_row(conn, account_id)
    if row is None:
        return
    tokens = _open(row["jetons"])
    if tokens and configured():
        try:
            access = _access(conn, account_id)
            _user_api("DELETE", "registration", access)
        except (GarminError, NeedLink) as exc:
            log.info("Retrait chez Garmin impossible pour %s : %s", account_id, exc)
    forget(conn, account_id)
    conn.execute("DELETE FROM garmin_recus WHERE compte_id = ?", (account_id,))  # délier = ne plus rien garder
    erase_data(conn, account_id)
    log.info("Compte %s délié de Garmin", account_id)


def unlink_all(conn: sqlite3.Connection, account_id: int) -> None:
    """Avant d'effacer un compte (et, pour un coach, ses élèves) : chacun est délié de Garmin."""
    ids = [account_id] + [r["id"] for r in conn.execute("SELECT id FROM comptes WHERE coach_id = ?", (account_id,))]
    for linked in ids:
        if link_row(conn, linked) is not None:
            unlink(conn, linked)


# ---------------------------------------------------------------------- envoi
def _item(row: sqlite3.Row) -> dict:
    content = json.loads(row["contenu"])
    return {"id": row["id"], "date": row["date"], "titre": row["titre"], "sport": row["sport"],
            "blocs": content.get("blocs", []), "consigne": content.get("consigne"),
            **({"circuit": content["circuit"]} if content.get("circuit") else {})}  # renfo en circuit


def _shared_vma(conn: sqlite3.Connection, student_id: int) -> float | None:
    from . import club

    content, _ = club.shared(conn, student_id)
    shared_vma = content.get("profil", {}).get("vma_kmh")
    if shared_vma:
        return shared_vma
    # sans VMA partagée : celle que le coach a mesurée au club, si elle est notée
    row = conn.execute("SELECT vma_test FROM eleves_suivi WHERE eleve_id = ?", (student_id,)).fetchone()
    return row["vma_test"] if row and row["vma_test"] else None


def _with_retry(conn: sqlite3.Connection, account_id: int, method: str, path: str, body: Any = None):
    """Un appel à la Training API ; jeton renouvelé une fois si Garmin le refuse."""
    status, data = _api(method, path, _access(conn, account_id), body)
    if status == 401:
        status, data = _api(method, path, _access(conn, account_id, force=True), body)
    if status == 401:
        forget(conn, account_id)
        raise NeedLink(authorize_url(conn, account_id), "Garmin ne reconnaît plus ton autorisation : relie à nouveau "
                                                       "ton compte.")
    if status == 403:
        if _still_allowed(conn, account_id):
            log.warning("Garmin refuse %s %s (HTTP 403) alors que l'autorisation est là : lien gardé", method, path)
            raise GarminError("Garmin refuse pour l'instant, alors que ton autorisation est bien là : réessaie dans "
                              "quelques minutes. Ta montre reste reliée.", 502)
        forget(conn, account_id)
        raise NeedLink(authorize_url(conn, account_id), "Foulée n'a pas le droit d'ajouter des entraînements à ton "
                                                       "compte Garmin : relie-le à nouveau en laissant cochée "
                                                       "l'autorisation des entraînements.")
    if status == 429:
        raise GarminError("Garmin limite le nombre d'envois : réessaie dans quelques minutes.", 429)
    return status, data


def _still_allowed(conn: sqlite3.Connection, account_id: int) -> bool:
    """Un 403 peut n'être qu'un incident chez Garmin : on ne délie que si Garmin dit lui-même que l'autorisation des
    entraînements n'est plus là (absente de la liste, ou jeton refusé). Dans le doute, le lien reste."""
    status, data = _user_api("GET", "permissions", _access(conn, account_id))
    if status == 401:
        return False
    granted = permissions_list(data) if status < 400 else None
    return granted is None or PERMISSION in granted


def _schedule_id(data: Any) -> int | None:
    """Le numéro de la planification, tel que Garmin le rend (seul, ou dans un objet)."""
    value = (data.get("scheduleId") or data.get("workoutScheduleId")) if isinstance(data, dict) else data
    return int(value) if isinstance(value, (int, float, str)) and str(value).isdigit() else None


def _confirmed(conn: sqlite3.Connection, account_id: int, schedule_id: int | None, day: str) -> bool | None:
    """Relit chez Garmin la planification qu'on vient de créer : True (elle y est, au bon jour), False (elle n'y est
    pas), None (Garmin ne l'a pas dit). Jamais une erreur : la séance, elle, est partie."""
    if schedule_id is None:
        return None
    try:
        # sans _with_retry : un refus de lire (403) ne doit pas délier la montre
        status, data = _api("GET", f"/training-api/schedule/{schedule_id}", _access(conn, account_id))
    except (GarminError, NeedLink):
        return None
    found = data.get("date") if status < 300 and isinstance(data, dict) else None
    log.info("Planification %s relue chez Garmin : HTTP %s, date %s (attendue : %s)", schedule_id, status, found, day)
    if status == 404:
        return False
    return str(found)[:10] == day if found else None


def planned(conn: sqlite3.Connection, account_id: int, start: str, end: str) -> list[dict]:
    """Ce que Garmin a de planifié par Foulée entre deux jours (diagnostic : « foulee relais garmin planning »)."""
    access = _access(conn, account_id)
    status, data = _api("GET", f"/training-api/schedule?startDate={start}&endDate={end}", access)
    if status >= 300 or not isinstance(data, list):
        raise GarminError(f"Garmin n'a pas donné le planning (HTTP {status}).", 502)
    out = []
    for item in (x for x in data if isinstance(x, dict)):
        code, workout = _api("GET", f"/training-api/workout/v2/{item.get('workoutId')}", access)
        workout = workout if code < 300 and isinstance(workout, dict) else {}
        out.append({"date": str(item.get("date") or "")[:10], "titre": workout.get("workoutName"),
                    "sport": workout.get("sport"), "http": code})
    return sorted(out, key=lambda x: x["date"])


def _remove_remote(conn: sqlite3.Connection, sent: sqlite3.Row) -> None:
    """Retire de Garmin une séance déjà envoyée (planification, puis séance) ; déjà partie : pas une erreur."""
    if sent["schedule_id"]:
        _with_retry(conn, sent["compte_id"], "DELETE", f"/training-api/schedule/{sent['schedule_id']}")
    if sent["workout_id"]:
        _with_retry(conn, sent["compte_id"], "DELETE", f"/training-api/workout/v2/{sent['workout_id']}")


def send(conn: sqlite3.Connection, row: sqlite3.Row, vma: float | None, *, by: str) -> dict:
    """Envoie une séance proposée sur le compte Garmin de son élève (et remplace l'envoi précédent)."""
    student_id = row["eleve_id"]
    if link_row(conn, student_id) is None:
        raise NeedLink(authorize_url(conn, student_id, row["id"], vma))
    vma = vma or _shared_vma(conn, student_id)
    item = _item(row)
    garmin_training.build(item, vma)                         # illisible pour Garmin : on le sait avant de retirer l'ancienne
    previous = conn.execute("SELECT * FROM garmin_envois WHERE proposition_id = ?", (row["id"],)).fetchone()
    if previous is not None:
        _remove_remote(conn, previous)
    status, data = _create(conn, student_id, item, vma)
    workout_id = data.get("workoutId") if isinstance(data, dict) else None
    if status >= 400 or not workout_id:
        log.warning("Séance refusée par Garmin (HTTP %s) : %s", status, str(data)[:300])
        raise GarminError(f"Garmin a refusé la séance (HTTP {status}).", 502)
    day = max(row["date"], store.local_now().date().isoformat())
    status, data = _with_retry(conn, student_id, "POST", "/training-api/schedule/",
                               {"workoutId": workout_id, "date": day})
    if status >= 400:
        _with_retry(conn, student_id, "DELETE", f"/training-api/workout/v2/{workout_id}")
        raise GarminError(f"Garmin n'a pas pu planifier la séance au {day_text(day, weekday=False)} (HTTP {status}).", 502)
    schedule_id = _schedule_id(data)
    stamp = store.now()
    conn.execute("INSERT INTO garmin_envois(proposition_id, compte_id, workout_id, schedule_id, date, envoye_le, par, "
                 "version, vma_kmh, erreur) VALUES (?,?,?,?,?,?,?,?,?,NULL) ON CONFLICT(proposition_id) DO UPDATE SET "
                 "workout_id = excluded.workout_id, schedule_id = excluded.schedule_id, date = excluded.date, "
                 "envoye_le = excluded.envoye_le, par = excluded.par, version = excluded.version, "
                 "vma_kmh = excluded.vma_kmh, erreur = NULL",
                 (row["id"], student_id, int(workout_id), schedule_id, day, stamp, by, row["modifie_le"], vma))
    log.info("Séance %s envoyée sur le compte Garmin de %s (%s)", row["id"], student_id, by)
    return {"date": day, "envoye_le": stamp, "par": by}


def _create(conn: sqlite3.Connection, account_id: int, item: dict, vma: float | None) -> tuple[int, Any]:
    """Crée la séance chez Garmin. Refusée (HTTP 400), elle repart plus simple, et ce qu'on enlève reste écrit dans ses
    étapes : sans les cibles en zone de FC, sans les exercices de la base de Garmin, enfin avec un nom court et sans le
    déroulé en commentaire. Mieux vaut une séance sobre sur la montre que pas de séance."""
    workout = garmin_training.build(item, vma)
    without = {**({"zones": False} if garmin_training.has_zones(workout) else {}),
               **({"exercises": False} if garmin_training.has_exercises(workout) else {})}
    tries = [workout, *([garmin_training.build(item, vma, **without)] if without else []),
             garmin_training.build(item, vma, **without, sobre=True)]
    status, data = 0, None
    for step, body in enumerate(tries):
        status, data = _with_retry(conn, account_id, "POST", "/workoutportal/workout/v2", body)
        if status != 400:
            break
        log.info("Séance refusée par Garmin (essai %s sur %s, HTTP 400) : %s", step + 1, len(tries), str(data)[:200])
    return status, data


def withdraw(conn: sqlite3.Connection, proposal_id: int) -> None:
    """Le coach supprime une séance : elle quitte aussi le calendrier Garmin de l'élève (si Garmin répond)."""
    sent = conn.execute("SELECT * FROM garmin_envois WHERE proposition_id = ?", (proposal_id,)).fetchone()
    if sent is None:
        return
    try:
        _remove_remote(conn, sent)
    except (GarminError, NeedLink) as exc:
        log.info("Séance %s non retirée de Garmin : %s", proposal_id, exc)
    conn.execute("DELETE FROM garmin_envois WHERE proposition_id = ?", (proposal_id,))


def follow_update(conn: sqlite3.Connection, proposal_id: int) -> None:
    """Le coach modifie une séance déjà envoyée : elle est renvoyée (ou marquée « à renvoyer » si ça échoue)."""
    sent = conn.execute("SELECT * FROM garmin_envois WHERE proposition_id = ?", (proposal_id,)).fetchone()
    row = conn.execute("SELECT * FROM propositions WHERE id = ?", (proposal_id,)).fetchone()
    if sent is None or row is None:
        return
    try:
        send(conn, row, sent["vma_kmh"], by=sent["par"])
    except (GarminError, NeedLink, WorkoutError) as exc:
        message = exc.reason if isinstance(exc, NeedLink) and exc.reason else str(exc)
        conn.execute("UPDATE garmin_envois SET erreur = ? WHERE proposition_id = ?", (message[:300], proposal_id))


# ------------------------------------------------------------- ce que voit Foulée
def sent_map(conn: sqlite3.Connection, student_id: int) -> dict[int, dict]:
    rows = conn.execute("SELECT g.*, p.modifie_le FROM garmin_envois g JOIN propositions p ON p.id = g.proposition_id "
                        "WHERE g.compte_id = ?", (student_id,)).fetchall()
    return {r["proposition_id"]: {"date": r["date"], "envoye_le": r["envoye_le"], "par": r["par"],
                                  "a_jour": r["version"] == r["modifie_le"] and not r["erreur"],
                                  "erreur": r["erreur"]} for r in rows}


def decorate(conn: sqlite3.Connection, student_id: int, items: list[dict]) -> None:
    """Ajoute à chaque séance proposée son envoi sur la montre (« montre »)."""
    sent = sent_map(conn, student_id)
    for item in items:
        item["montre"] = sent.get(item["id"])


def status(conn: sqlite3.Connection, account: sqlite3.Row) -> dict:
    row = link_row(conn, account["id"])
    received = conn.execute("SELECT COUNT(*) AS n FROM garmin_recus WHERE compte_id = ?",
                            (account["id"],)).fetchone()["n"]
    return {"disponible": configured(), "relie": row is not None, "relie_le": row["relie_le"] if row else None,
            "coach_peut_envoyer": bool(row["coach_peut_envoyer"]) if row else True,
            "donnees": bool(row and row["donnees"]), "recus": received}


def student_flags(conn: sqlite3.Connection, student_id: int) -> dict:
    """Pour le coach : l'élève est-il relié, et le laisse-t-il envoyer ?"""
    row = link_row(conn, student_id)
    return {"relie": row is not None, "coach_peut_envoyer": bool(row and row["coach_peut_envoyer"])}


def set_coach_allowed(conn: sqlite3.Connection, account_id: int, allowed: bool) -> None:
    conn.execute("UPDATE garmin_liens SET coach_peut_envoyer = ? WHERE compte_id = ?", (int(allowed), account_id))


DATA_PERMISSIONS = ("HEALTH_EXPORT", "ACTIVITY_EXPORT")


def check_permissions(conn: sqlite3.Connection, account_id: int) -> list[str]:
    """Ce que le coureur a permis à Foulée chez Garmin, demandé à Garmin (et gardé dans son lien)."""
    status, data = _user_api("GET", "permissions", _access(conn, account_id))
    granted = permissions_list(data) if status < 400 else None
    if granted is None:
        raise GarminError(f"Garmin n'a pas donné les autorisations (HTTP {status}).", 502)
    conn.execute("UPDATE garmin_liens SET autorisations = ? WHERE compte_id = ?", (json.dumps(granted), account_id))
    return granted


def set_data_consent(conn: sqlite3.Connection, account_id: int, accepted: bool) -> None:
    """« Recevoir mes données Garmin » (désactivé par défaut) : sans cet accord, ce que Garmin pousse pour le coureur
    est jeté à l'arrivée. Le retirer efface tout ce qui avait été reçu."""
    if link_row(conn, account_id) is None:
        raise store.RelayError("Relie d'abord ton compte Garmin Connect.")
    conn.execute("UPDATE garmin_liens SET donnees = ? WHERE compte_id = ?", (int(accepted), account_id))
    if not accepted:
        conn.execute("DELETE FROM garmin_recus WHERE compte_id = ?", (account_id,))
        erase_data(conn, account_id)


def erase_data(conn: sqlite3.Connection, account_id: int) -> None:
    """Garmin ne doit plus rien laisser. Sans autre montre, c'est tout l'espace ; à qui a aussi une montre COROS, on ne prend que ce
    qui vient de Garmin : le reste ne lui appartient pas."""
    if conn.execute("SELECT 1 FROM coros_liens WHERE compte_id = ?", (account_id,)).fetchone():
        espaces.erase_source(account_id, "garmin")
    else:
        espaces.erase(account_id)


def student_send(conn: sqlite3.Connection, student: sqlite3.Row, proposal_id: int, vma: Any) -> dict:
    """« Envoyer sur ma montre » : envoyée, ou l'adresse de Garmin pour relier le compte d'abord."""
    row = conn.execute("SELECT * FROM propositions WHERE id = ? AND eleve_id = ?",
                       (proposal_id, student["id"])).fetchone()
    if row is None:
        raise GarminError("Séance introuvable : ton coach l'a peut-être supprimée.", 404)
    try:
        vma_value = float(vma) if vma not in (None, "") else None
    except (TypeError, ValueError):
        vma_value = None
    if vma_value is not None and not 8 <= vma_value <= 30:
        vma_value = None
    try:
        return {"envoi": send(conn, row, vma_value, by="eleve")}
    except NeedLink as need:
        # la séance attend la fin de la liaison : elle part dès le retour de Garmin
        url = authorize_url(conn, student["id"], proposal_id, vma_value)
        return {"a_relier": True, "adresse": url, "raison": need.reason or None}
    except WorkoutError as exc:
        raise GarminError(str(exc)) from None


def personal_item(payload: Any) -> tuple[dict, str, float | None]:
    """Une séance composée par le membre, contrôlée : (la séance, son jour, sa VMA). Une date passée devient aujourd'hui."""
    from . import club

    if not isinstance(payload, dict):
        raise GarminError("Séance illisible.")
    try:
        title = club._txt(payload.get("titre"), 80)
        if not title:
            raise GarminError("Donne un nom à ta séance.")
        item = {"titre": title, "sport": payload.get("sport") if payload.get("sport") in garmin_training.SPORTS else "renfo",
                "blocs": club.clean_blocks(payload.get("blocs")), "consigne": club._txt(payload.get("consigne"), 1500)}
        circuit = payload.get("circuit")
        if isinstance(circuit, dict) and club._num(circuit.get("tours"), 2, 10, 0):
            item["circuit"] = {"tours": int(club._num(circuit.get("tours"), 2, 10, 0)),
                               "repos_min": club._num(circuit.get("repos_min"), 0, 10, 2) or 0}
    except store.RelayError as exc:
        raise GarminError(str(exc)) from None
    today = store.local_now().date().isoformat()
    day = max(club._day(payload.get("date")) or today, today)
    try:
        vma = float(payload.get("vma_kmh") or 0)
    except (TypeError, ValueError):
        vma = 0.0
    return item, day, vma if 8 <= vma <= 30 else None


def personal_send(conn: sqlite3.Connection, account: sqlite3.Row, payload: dict) -> dict:
    """Une séance que l'élève s'est composée lui-même (dans l'Atelier : son renfo, son fractionné…) : dans son
    calendrier Garmin, à sa date, les % de VMA en allures calculées sur la VMA qu'il envoie (« vma_kmh »). Elle n'est
    pas gardée sur le relais ; renvoyée pour le même jour (même séance, ou même nom), elle remplace la précédente."""
    item, day, vma = personal_item(payload)
    title = item["titre"]
    if link_row(conn, account["id"]) is None:
        return {"a_relier": True, "adresse": authorize_url(conn, account["id"])}
    try:
        status, data = _create(conn, account["id"], item, vma)
    except WorkoutError as exc:
        raise GarminError(str(exc)) from None
    except NeedLink as need:
        return {"a_relier": True, "adresse": need.url, "raison": need.reason or None}
    workout_id = data.get("workoutId") if isinstance(data, dict) else None
    if status >= 400 or not workout_id:
        log.warning("Séance perso refusée par Garmin (HTTP %s) : %s", status, str(data)[:300])
        raise GarminError(f"Garmin a refusé la séance (HTTP {status}).", 502)
    status, data = _with_retry(conn, account["id"], "POST", "/training-api/schedule/", {"workoutId": workout_id, "date": day})
    if status >= 400:
        _with_retry(conn, account["id"], "DELETE", f"/training-api/workout/v2/{workout_id}")
        raise GarminError(f"Garmin n'a pas pu planifier la séance au {day_text(day, weekday=False)} (HTTP {status}).", 502)
    schedule_id = _schedule_id(data)
    log.info("Séance perso envoyée sur le compte Garmin de %s : séance %s, planification %s (HTTP %s)", account["id"],
             workout_id, schedule_id if schedule_id is not None else f"sans numéro ({str(data)[:120]})", status)
    replaced = _replace_personal(conn, account["id"], _personal_key(payload), title, day, int(workout_id), schedule_id)
    _remember_sent(account["id"], title, item, day)
    return {"envoi": {"date": day, "envoye_le": store.now(), "par": "eleve", "remplace": replaced,
                      "confirme": _confirmed(conn, account["id"], schedule_id, day)}}


def _personal_key(payload: dict) -> str | None:
    key = str(payload.get("cle") or "")
    return key if re.fullmatch(r"[A-Za-z0-9_-]{6,24}", key) else None


def _replace_personal(conn: sqlite3.Connection, account_id: int, key: str | None, title: str, day: str,
                      workout_id: int, schedule_id: int | None) -> bool:
    """La séance vient d'arriver chez Garmin : celle envoyée avant elle pour le même jour (la même séance de l'Atelier,
    même renommée, ou une séance sans clé du même nom) en est retirée. La nouvelle d'abord : un échec ici ne laisse pas le jour vide."""
    old = conn.execute("SELECT * FROM garmin_envois_perso WHERE compte_id = ? AND date = ? AND (cle = ? OR "
                       "(titre = ? AND (cle IS NULL OR ? IS NULL)))", (account_id, day, key, title, key)).fetchall()
    replaced = False
    for sent in old:
        try:
            _remove_remote(conn, sent)
        except (GarminError, NeedLink) as exc:  # déjà retirée, ou Garmin occupé : la nouvelle est là, c'est l'essentiel
            log.info("Séance %s non retirée de Garmin : %s", sent["workout_id"], exc)
            continue
        conn.execute("DELETE FROM garmin_envois_perso WHERE id = ?", (sent["id"],))
        replaced = True
    conn.execute("INSERT INTO garmin_envois_perso(compte_id, cle, titre, date, workout_id, schedule_id, envoye_le) "
                 "VALUES (?,?,?,?,?,?,?)", (account_id, key, title, day, workout_id, schedule_id, store.now()))
    limit = (store.local_now().date() - timedelta(days=30)).isoformat()
    conn.execute("DELETE FROM garmin_envois_perso WHERE date < ?", (limit,))
    return replaced


def _remember_sent(account_id: int, title: str, item: dict, day: str) -> None:
    """Dans l'espace du compte : le sport et les blocs de la séance envoyée, que le calendrier de Garmin ne rendra pas."""
    from .. import calendrier, db
    from . import espaces

    try:
        with espaces.using(account_id), db.session() as conn:
            calendrier.remember_sent(conn, title, item["sport"], day, item["blocs"])
            conn.commit()
    except Exception:  # la séance est partie : ne pas la retenir ne doit pas faire croire à un échec
        log.exception("Séance envoyée non retenue dans l'espace %s", account_id)


def coach_send(conn: sqlite3.Connection, coach: sqlite3.Row, proposal_ids: list[Any]) -> dict:
    """Le coach envoie des séances proposées sur la montre de ses élèves (ceux qui sont reliés et le permettent)."""
    ids = [int(i) for i in proposal_ids if str(i).isdigit()][:60]
    if not ids:
        raise GarminError("Aucune séance à envoyer.")
    _settings()
    result = {"envoyees": [], "non_reliees": [], "refusees": [], "passees": [], "erreurs": []}
    today = store.local_now().date().isoformat()
    for proposal_id in dict.fromkeys(ids):
        row = conn.execute("SELECT p.*, c.nom AS eleve_nom FROM propositions p JOIN comptes c ON c.id = p.eleve_id "
                           "WHERE p.id = ? AND p.coach_id = ?", (proposal_id, coach["id"])).fetchone()
        if row is None:
            continue
        name = row["eleve_nom"]
        if row["date"] < today:  # une semaine de plan déjà commencée : Garmin mettrait la séance passée à aujourd'hui
            result["passees"].append(name)
            continue
        link = link_row(conn, row["eleve_id"])
        if link is None:
            result["non_reliees"].append(name)
            continue
        if not link["coach_peut_envoyer"]:
            result["refusees"].append(name)
            continue
        try:
            send(conn, row, None, by="coach")
            result["envoyees"].append(name)
        except NeedLink:
            result["non_reliees"].append(name)
        except (GarminError, WorkoutError) as exc:
            result["erreurs"].append(f"{name} : {exc}")
    return result


# ------------------------------------------------------------------ page de retour
def _logo() -> str:
    """Le petit logo de Garmin, écrit dans la page : elle n'a le droit de rien aller chercher."""
    path = Path(__file__).resolve().parents[1] / "static" / "img" / "marques" / "garmin-petit.png"
    return f'<img alt="" height="17" src="data:image/png;base64,{base64.b64encode(path.read_bytes()).decode()}">'


def page(result: dict, back: str | None = None) -> str:
    """La page que l'élève voit dans son navigateur au retour de Garmin. ``back`` : l'adresse où continuer dans Foulée ; sans elle,
    Foulée l'attend dans une autre fenêtre."""
    way = f'<p><a href="{html.escape(back)}">Revenir dans Foulée</a></p>' if back else \
        "<p>Tu peux fermer cette page et revenir dans Foulée.</p>"
    color = "#1f8a4c" if result.get("ok") else "#d3263a"
    mark = "✓" if result.get("ok") else "!"
    return f"""<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">
<meta name="referrer" content="no-referrer"><title>Foulée · Garmin Connect</title>
<style>:root{{color-scheme:light dark;--ink:#15201b;--muted:#5d6a64;--page:#f2f5f3;--card:#fcfdfc;--hair:#dce3df}}
@media (prefers-color-scheme:dark){{:root{{--ink:#e8eeeb;--muted:#a7b3ad;--page:#101614;--card:#182020;--hair:#2a3532}}}}
body{{margin:0;min-height:100vh;display:grid;place-items:center;padding:24px 16px;background:var(--page);
color:var(--ink);font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}}
main{{max-width:480px;background:var(--card);border:1px solid var(--hair);border-radius:14px;padding:28px 26px}}
.brand{{display:flex;align-items:center;gap:10px;font-weight:600;font-size:19px;margin-bottom:18px}}
.mark{{display:inline-grid;place-items:center;width:30px;height:30px;border-radius:50%;background:{color};color:#fff;
font-weight:700;margin-right:8px;vertical-align:-6px}}h1{{font-size:21px;margin:0 0 10px}}p{{margin:0 0 12px;color:var(--muted)}}
h1 img{{margin:0 6px 0 2px;vertical-align:-1px}}
a{{display:block;margin-top:18px;padding:11px 16px;border-radius:10px;background:var(--ink);color:var(--page);font-weight:600;
text-align:center;text-decoration:none}}
</style></head><body><main>
<div class="brand"><svg width="28" height="28" viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="7"
fill="#182020"/><rect x="8" y="6" width="5.5" height="20" rx="1.2" fill="#fff"/><rect x="8" y="6" width="16.5"
height="5.5" rx="1.2" fill="#fff"/><rect x="8" y="14.5" width="12.5" height="5.5" rx="1.2" fill="#d3263a"/></svg>Foulée</div>
<h1><span class="mark">{mark}</span>{html.escape(result.get("titre") or "").replace("Garmin", _logo() + "Garmin", 1)}</h1>
<p>{html.escape(result.get("texte") or "")}</p>
{way}</main></body></html>"""
