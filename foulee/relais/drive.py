"""Le Google Drive de l'administrateur, où partent les sauvegardes chiffrées (relais/copies.py).

Foulée n'y voit que les fichiers qu'il y a mis (autorisation « drive.file ») : ni le reste du Drive, ni les e-mails. L'accès se
crée chez Google, en mode « Personnel » : pour ce seul compte, sans vérification de Google ni coupure au bout de sept jours.
L'identifiant et le secret se tapent dans « sudo foulee relais drive » ; ils vont au coffre, avec le jeton qui sert chaque nuit et
la moitié de clé qui ferme les sauvegardes. Rien de tout cela ne va dans la base, ni dans un journal.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import secrets
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlencode

import requests

from .. import vault

SECRET = "relais-drive"
AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
REVOKE = "https://oauth2.googleapis.com/revoke"
API = "https://www.googleapis.com/drive/v3"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
SCOPE = "https://www.googleapis.com/auth/drive.file"
COMMAND = "sudo foulee relais drive"
FOLDER = "Foulée"
CHUNK = 8 * 1024 * 1024                 # un multiple de 256 Ko : Google n'en veut pas d'autre
TRIES, TIMEOUT = 6, (10, 120)           # la nuit, il a le temps
TRIES_BRIEF, TIMEOUT_BRIEF = 2, (5, 15) # devant la page, quelqu'un attend
ASK_SECONDS = 15 * 60                   # le temps d'accepter sur la page de Google
FIELDS = "id,name,size,createdTime,md5Checksum,appProperties"
CLIENT_ID = re.compile(r"(\d{6,20})-[0-9a-z]+\.apps\.googleusercontent\.com")

log = logging.getLogger("foulee.relais")


class DriveError(Exception):
    """Un refus ou une panne, expliqué en français ; ``link`` : la page de Google où cela se règle."""

    def __init__(self, message: str, link: str | None = None) -> None:
        super().__init__(message)
        self.link = link


class NeedLink(DriveError):
    def __init__(self) -> None:
        super().__init__("Google ne laisse plus entrer Foulée dans ton Drive : l'accès a été retiré, ou il a expiré. Relie-le de nouveau.")


# ------------------------------------------------------------------ l'accès, au coffre
def settings() -> dict:
    try:
        data = json.loads(vault.get_secret(SECRET) or "{}")
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def _keep(**changes) -> dict:
    data = {k: v for k, v in {**settings(), **changes}.items() if v}
    vault.set_secret(SECRET, json.dumps(data))
    return data


def public() -> dict:
    """Ce qui peut se montrer : jamais le secret, ni le jeton."""
    data = settings()
    found = CLIENT_ID.fullmatch(data.get("client_id") or "")
    return {"client_id": data.get("client_id"), "projet": found[1] if found else None, "relie": bool(data.get("jeton")),
            "compte": data.get("compte"), "cle": data.get("verrou")}


def save_app(client_id: str, client_secret: str) -> None:
    client_id, client_secret = (client_id or "").strip(), (client_secret or "").strip()
    if not client_id or not client_secret:
        raise DriveError("Il manque l'identifiant ou le secret.")
    if not CLIENT_ID.fullmatch(client_id):
        raise DriveError("Ce n'est pas l'identifiant : chez Google, il finit par .apps.googleusercontent.com.")
    if CLIENT_ID.fullmatch(client_secret):
        raise DriveError("Tu as donné deux fois l'identifiant : le secret est juste en dessous, et commence en général par GOCSPX-.")
    same = client_id == settings().get("client_id")
    forget_access()
    _keep(client_id=client_id, client_secret=client_secret, **({} if same else {"jeton": None, "compte": None}))


def forget() -> None:
    forget_access()
    vault.delete_secret(SECRET)


# ------------------------------------------------------------------ les appels
_HURRY = threading.local()


@contextmanager
def briefly() -> Iterator[None]:
    """Ce qu'on demande pour l'afficher : un seul nouvel essai, des délais courts. Si Google est muet, autant le dire tout de suite."""
    _HURRY.on = True
    try:
        yield
    finally:
        _HURRY.on = False


def _brief() -> bool:
    return getattr(_HURRY, "on", False)


def _http(method: str, url: str, *, headers: dict, params: dict | None = None, data=None, json=None, stream: bool = False):
    # pas de redirection suivie : la réponse « 308 » de l'envoi par morceaux n'en est pas une
    return requests.request(method, url, headers=headers, params=params, data=data, json=json, stream=stream,
                            timeout=TIMEOUT_BRIEF if _brief() else TIMEOUT, allow_redirects=False)


transport: Callable = _http              # remplacé par un faux Google dans les tests
pause: Callable[[float], None] = time.sleep


def _reasons(response) -> set[str]:
    """Les motifs d'un refus : « invalid_grant » (les jetons) ou « storageQuotaExceeded » (le Drive)."""
    try:
        error = response.json().get("error")
    except (ValueError, AttributeError):
        return set()
    if not isinstance(error, dict):
        return {str(error)}
    items = [*(error.get("errors") or []), *(error.get("details") or [])]
    return {str(i["reason"]) for i in items if isinstance(i, dict) and i.get("reason")}


def _tired(status: int, reasons: set[str]) -> bool:
    """Une panne passagère, ou trop de demandes d'un coup : il suffit d'attendre un peu."""
    return status in (408, 429) or status >= 500 or bool(reasons & {"rateLimitExceeded", "userRateLimitExceeded"})


def _refused(response) -> DriveError:
    status, reasons = response.status_code, _reasons(response)
    log.warning("Google Drive refuse (HTTP %s) : %s", status, ", ".join(sorted(reasons)) or "sans motif")
    if reasons & {"accessNotConfigured", "SERVICE_DISABLED"}:
        return DriveError("L'API Google Drive n'est pas activée dans ton projet Google. Active-la, attends une minute, puis réessaie.",
                          f"https://console.cloud.google.com/apis/library/drive.googleapis.com?project={public()['projet']}")
    if "storageQuotaExceeded" in reasons:
        return DriveError("Ton Google Drive est plein : fais de la place (et vide sa corbeille).", "https://one.google.com/storage")
    if reasons & {"invalid_client", "unauthorized_client", "deleted_client"}:
        return DriveError(f"Google ne reconnaît pas l'identifiant ou le secret de l'accès : redonne-les avec « {COMMAND} ».")
    if status == 401 or reasons & {"invalid_grant", "insufficientPermissions", "ACCESS_TOKEN_SCOPE_INSUFFICIENT"}:
        return NeedLink()
    return DriveError(f"Google a refusé la demande (HTTP {status}{' : ' + ', '.join(sorted(reasons)) if reasons else ''}).")


def _down() -> DriveError:
    return DriveError("Google Drive ne répond pas pour l'instant.")


def _send(method: str, url: str, *, headers: dict | None = None, ok: tuple[int, ...] = (), **kwargs):
    """Un appel, refait quelques fois si la ligne coupe ou si Google fatigue. ``ok`` : les refus attendus, rendus tels quels."""
    for trial in range(TRIES_BRIEF if _brief() else TRIES):
        if trial:
            pause(2 ** trial)
        try:
            response = transport(method, url, headers=headers or {}, **kwargs)
        except requests.RequestException as exc:
            log.warning("Google Drive : pas de réponse (%s)", type(exc).__name__)
            continue
        if response.status_code < 400 or response.status_code in ok:
            return response
        if not _tired(response.status_code, _reasons(response)):
            raise _refused(response)
    raise _down()


# ------------------------------------------------------------------ l'autorisation
_ASKED: dict[str, dict] = {}             # les demandes en cours : la clé de chacune ne quitte pas la mémoire
_ACCESS: dict = {}                       # le jeton d'une heure, tiré de celui qui dure
_LOCK = threading.Lock()


def forget_access() -> None:
    with _LOCK:
        _ACCESS.clear()


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def authorize(redirect: str, account_id: int) -> str:
    """La page de Google où l'administrateur accepte ; elle le ramène à ``redirect``."""
    client_id = settings().get("client_id")
    if not client_id:
        raise DriveError(f"Donne d'abord au serveur l'accès créé chez Google : « {COMMAND} ».")
    now, proof, state = time.monotonic(), secrets.token_urlsafe(48), secrets.token_urlsafe(24)
    for old in [k for k, v in _ASKED.items() if v["at"] < now - ASK_SECONDS]:
        _ASKED.pop(old, None)
    _ASKED[state] = {"at": now, "proof": proof, "redirect": redirect, "account": account_id}
    return f"{AUTHORIZE}?" + urlencode({
        "client_id": client_id, "redirect_uri": redirect, "response_type": "code", "scope": SCOPE, "state": state,
        "access_type": "offline", "prompt": "select_account consent",      # un jeton qui dure : la nuit, personne n'est là pour accepter
        "code_challenge": _b64(hashlib.sha256(proof.encode()).digest()), "code_challenge_method": "S256"})


def finish(state: str, code: str, account_id: int) -> None:
    """De retour de Google : la même demande, la même personne, et pas trop tard."""
    asked = _ASKED.pop(state or "", None)
    if not asked or not code or asked["account"] != account_id or asked["at"] < time.monotonic() - ASK_SECONDS:
        raise DriveError("Cette demande n'est plus valable : recommence.")
    try:
        data = _tokens({"grant_type": "authorization_code", "code": code, "redirect_uri": asked["redirect"], "code_verifier": asked["proof"]})
    except NeedLink:                                        # le code a déjà servi, ou a expiré : rien n'est encore relié
        raise DriveError("Google n'a pas confirmé l'accès : recommence.") from None
    if SCOPE not in str(data.get("scope", "")).split() or not data.get("refresh_token"):
        raise DriveError("Google n'a pas donné l'accès au Drive : recommence, et laisse la case cochée.")
    _keep(jeton=data["refresh_token"])
    _remember(data)
    place()


def _tokens(form: dict) -> dict:
    data = settings()
    response = _send("POST", TOKEN, data={**form, "client_id": data.get("client_id"), "client_secret": data.get("client_secret")})
    try:
        answer = response.json()
    except ValueError:
        answer = None
    if not isinstance(answer, dict) or not answer.get("access_token"):
        raise _down()
    return answer


def _remember(answer: dict) -> str:
    with _LOCK:
        _ACCESS.update(jeton=answer["access_token"], fin=time.monotonic() + int(answer.get("expires_in") or 3600) - 120)
    return answer["access_token"]


def _access() -> str:
    durable = settings().get("jeton")
    if not durable:
        raise NeedLink()
    with _LOCK:
        if _ACCESS and _ACCESS["fin"] > time.monotonic():
            return _ACCESS["jeton"]
    return _remember(_tokens({"grant_type": "refresh_token", "refresh_token": durable}))


def unlink() -> None:
    """Rend l'accès à Google. Les fichiers déjà envoyés restent dans le Drive."""
    durable = settings().get("jeton")
    if durable:
        try:
            _send("POST", REVOKE, data={"token": durable})
        except DriveError as exc:                           # déjà retiré là-bas, ou Google muet : ici, on l'oublie quand même
            log.warning("Google Drive : accès pas rendu chez Google (%s)", exc)
    forget_access()
    _keep(jeton=None, compte=None)


# ------------------------------------------------------------------ le Drive
def _call(method: str, url: str, *, headers: dict | None = None, **kwargs):
    for last in (False, True):
        try:
            return _send(method, url, headers={**(headers or {}), "Authorization": f"Bearer {_access()}"}, **kwargs)
        except NeedLink:
            if last or not settings().get("jeton"):
                raise
            forget_access()                                 # le jeton d'une heure a pu tomber avant l'heure : un neuf, une fois


def place() -> dict:
    """Le compte relié, sa place et ce qu'il en reste (None : sans limite)."""
    data = _call("GET", f"{API}/about", params={"fields": "user(emailAddress),storageQuota(limit,usage)"}).json()
    quota, account = data.get("storageQuota") or {}, (data.get("user") or {}).get("emailAddress")
    if account and account != settings().get("compte"):
        _keep(compte=account)
    total = int(quota["limit"]) if quota.get("limit") else None
    return {"compte": account, "total": total,
            "libre": None if total is None else max(0, total - int(quota.get("usage") or 0))}


def _find(kind: str, fields: str) -> list[dict]:
    found, page = [], None
    while True:
        data = _call("GET", f"{API}/files", params={
            "q": f"appProperties has {{ key='foulee' and value='{kind}' }} and trashed = false", "orderBy": "createdTime desc",
            "fields": f"nextPageToken,files({fields})", "pageSize": 100, **({"pageToken": page} if page else {})}).json()
        found += data.get("files") or []
        page = data.get("nextPageToken")
        if not page:
            return found


def _file(data: dict) -> dict:
    extra = data.get("appProperties") or {}
    return {"id": data["id"], "nom": data["name"], "taille": int(data.get("size") or 0), "cree_le": data.get("createdTime"),
            "md5": data.get("md5Checksum"), "cle": extra.get("cle")}


def files() -> list[dict]:
    """Les sauvegardes que Foulée a mises sur ce Drive (sans celles jetées à la corbeille), la plus récente d'abord."""
    return [_file(f) for f in _find("sauvegarde", FIELDS)]


def folder() -> dict:
    """Le dossier « Foulée », retrouvé même déplacé ou renommé ; créé s'il n'y est pas."""
    found = _find("dossier", "id,name,webViewLink")
    if found:
        return found[0]
    return _call("POST", f"{API}/files", params={"fields": "id,name,webViewLink"}, json={
        "name": FOLDER, "mimeType": "application/vnd.google-apps.folder", "appProperties": {"foulee": "dossier"},
        "description": "Les sauvegardes de Foulée, chiffrées : seule ta clé de secours les ouvre."}).json()


def _received(response) -> int:
    seen = re.fullmatch(r"bytes=0-(\d+)", response.headers.get("Range") or "")
    return int(seen[1]) + 1 if seen else 0


def upload(path: Path, name: str, parent: str, properties: dict, progress: Callable[[int, int], None] | None = None) -> dict:
    """Envoie par morceaux ; une coupure ne fait pas tout recommencer. Le fichier reçu est comparé au nôtre."""
    size, digest = path.stat().st_size, hashlib.md5(usedforsecurity=False)
    session = _call("POST", UPLOAD, params={"uploadType": "resumable", "fields": FIELDS},
                    headers={"X-Upload-Content-Type": "application/octet-stream", "X-Upload-Content-Length": str(size)},
                    json={"name": name, "parents": [parent], "appProperties": properties}).headers["Location"]
    sent = hashed = trials = 0
    with open(path, "rb") as source:
        while True:
            source.seek(sent)
            piece = source.read(CHUNK)
            if sent + len(piece) > hashed:
                digest.update(piece[hashed - sent:])
                hashed = sent + len(piece)
            answer = _piece(session, piece, f"bytes {sent}-{sent + len(piece) - 1}/{size}")
            if answer is None:                              # coupé : Google a pu tout recevoir, une partie, ou rien
                pause(2 ** (trials + 1))
                answer = _piece(session, b"", f"bytes */{size}")
            if answer is not None and answer.status_code != 308:
                break
            received = _received(answer) if answer is not None else sent
            trials = 0 if received > sent else trials + 1
            if trials >= TRIES:
                raise _down()
            sent = received
            if progress:
                progress(sent, size)
    kept = _arrived(answer, name)
    if kept["taille"] != size or kept["md5"] != digest.hexdigest():
        delete(kept["id"])
        raise DriveError("La copie est arrivée abîmée sur ton Drive : elle est effacée, une autre partira.")
    if progress:
        progress(size, size)
    return kept


def _arrived(answer, name: str) -> dict:
    """Le fichier reçu. Après une coupure au dernier morceau, Google peut dire « j'ai tout » sans plus de détails : on le lui redemande."""
    try:
        return _file(answer.json())
    except (ValueError, KeyError, TypeError):
        found = next((f for f in files() if f["nom"] == name), None)
        if found is None:
            raise _down() from None
        return found


def _piece(session: str, data: bytes, span: str):
    """Un morceau (ou, vide, la question « où en es-tu ? »). None : pas de réponse, ou Google fatigué."""
    try:
        response = transport("PUT", session, headers={"Authorization": f"Bearer {_access()}", "Content-Range": span}, data=data)
    except requests.RequestException as exc:
        log.warning("Google Drive : envoi coupé (%s)", type(exc).__name__)
        return None
    if response.status_code in (200, 201, 308):
        return response
    if _tired(response.status_code, _reasons(response)):
        return None
    raise _refused(response)


def download(file_id: str, target: Path, size: int, progress: Callable[[int, int], None] | None = None) -> None:
    """Ramène un fichier ; coupé en route, il reprend où il en était."""
    done = trials = 0
    with open(target, "wb") as out:
        while done < size:
            response = _call("GET", f"{API}/files/{file_id}", params={"alt": "media"}, stream=True, ok=(404,),
                             headers={"Accept-Encoding": "identity", **({"Range": f"bytes={done}-"} if done else {})})
            if response.status_code == 404:
                raise DriveError("Cette sauvegarde n'y est plus.")
            before = done
            try:
                for piece in response.iter_content(1024 * 1024):
                    out.write(piece)
                    done += len(piece)
                    if progress:
                        progress(done, size)
            except requests.RequestException as exc:
                log.warning("Google Drive : retour coupé (%s)", type(exc).__name__)
            finally:
                response.close()
            trials = 0 if done > before else trials + 1
            if trials >= TRIES:
                raise _down()


def delete(file_id: str) -> None:
    _call("DELETE", f"{API}/files/{file_id}", ok=(404,))    # sans passer par la corbeille, qui compte dans la place prise
