"""Un faux Google, en mémoire : la page « Autoriser », les jetons, et un Drive où l'on dépose par morceaux.

Il refuse ce que le vrai refuse (un code d'une autre demande, un jeton périmé, un morceau mal découpé) et tombe en panne à la
demande (``pannes``), pour vérifier que Foulée reprend où elle en était."""

from __future__ import annotations

import base64
import hashlib
import re
from datetime import datetime, timedelta, timezone
from itertools import count
from urllib.parse import parse_qs, urlsplit

import requests

ID = "123456789012-abcdefghijklmnopqrstuvwxyz012345.apps.googleusercontent.com"
SECRET = "GOCSPX-" + "faux-secret-de-test"
SCOPE = "https://www.googleapis.com/auth/drive.file"
QUANTUM = 256 * 1024


class Answer:
    def __init__(self, status: int, data=None, headers: dict | None = None, content: bytes | None = None) -> None:
        self.status_code, self._data, self.headers, self.content = status, data, headers or {}, content or b""

    def json(self):
        if self._data is None:
            raise ValueError("pas du JSON")
        return self._data

    def iter_content(self, size: int):
        for start in range(0, len(self.content), size):
            yield self.content[start:start + size]

    def close(self) -> None:
        pass


def refusal(status: int, reason: str, message: str = "refus") -> Answer:
    return Answer(status, {"error": {"code": status, "message": message, "errors": [{"domain": "global", "reason": reason}]}})


class Cut:
    """Une réponse coupée en route : le début arrive, puis plus rien."""

    def __init__(self, answer: Answer, after: int) -> None:
        self._answer, self._after = answer, after
        self.status_code, self.headers, self.content = answer.status_code, answer.headers, answer.content

    json = Answer.json

    def iter_content(self, size: int):
        sent = 0
        for piece in self._answer.iter_content(size):
            if sent + len(piece) > self._after:
                raise requests.ConnectionError("coupé")
            sent += len(piece)
            yield piece

    def close(self) -> None:
        pass


class FakeGoogle:
    def __init__(self) -> None:
        self.files: dict[str, dict] = {}
        self.sessions: dict[str, dict] = {}
        self.codes: dict[str, dict] = {}
        self.access: set[str] = set()
        self.refresh: str | None = None
        self.api_on, self.limit, self.used_elsewhere = True, 15 * 10 ** 9, 0
        self.calls: list[tuple[str, str]] = []
        self.pannes: list = []                              # chacune : une fonction (méthode, adresse) → réponse, erreur ou None
        self._ids, self.now = count(1), datetime(2026, 12, 25, 3, 31, tzinfo=timezone.utc)

    # -------------------------------------------------------------- l'administrateur, devant la page de Google
    def consent(self, url: str, *, scope: str = SCOPE) -> dict:
        """Il clique « Continuer » : ce que Google ajoute à l'adresse de retour."""
        asked = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        assert asked["client_id"] == ID and asked["response_type"] == "code"
        code = f"4/faux-code-{next(self._ids)}"
        self.codes[code] = {**asked, "scope": scope}
        return {"code": code, "state": asked["state"], "scope": scope}

    # -------------------------------------------------------------- le service
    def __call__(self, method: str, url: str, *, headers: dict, params: dict | None = None, data=None, json=None,
                 stream: bool = False) -> Answer:
        self.calls.append((method, url))
        if self.pannes and (answer := self.pannes[0](method, url)) is not None:
            self.pannes.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        parts = urlsplit(url)
        params = {**{k: v[0] for k, v in parse_qs(parts.query).items()}, **(params or {})}
        if parts.netloc == "oauth2.googleapis.com":
            return self._token(data) if parts.path == "/token" else self._revoke(data)
        if headers.get("Authorization", "").removeprefix("Bearer ") not in self.access:
            return refusal(401, "authError")
        if not self.api_on:
            return refusal(403, "accessNotConfigured", "Google Drive API has not been used in project 123456789012 before")
        if parts.path.startswith("/upload/"):
            return self._begin(json, headers) if method == "POST" else self._piece(params["upload_id"], headers, data or b"")
        if parts.path == "/drive/v3/about":
            quota = {"usage": str(self.used())} | ({"limit": str(self.limit)} if self.limit else {})
            return Answer(200, {"user": {"emailAddress": "admin@exemple.fr"}, "storageQuota": quota})
        if parts.path == "/drive/v3/files":
            return self._list(params) if method == "GET" else Answer(200, self._public(self._add(json, b"")))
        file = self.files.get(parts.path.rsplit("/", 1)[1])
        if file is None:
            return refusal(404, "notFound")
        if method == "DELETE":
            del self.files[file["id"]]
            return Answer(204)
        assert params.get("alt") == "media"
        start = int(re.fullmatch(r"bytes=(\d+)-", headers.get("Range", "bytes=0-"))[1])
        return Answer(206 if start else 200, content=file["content"][start:])

    def _token(self, form: dict) -> Answer:
        def no(error: str, status: int = 400) -> Answer:
            return Answer(status, {"error": error, "error_description": "non"})
        if (form["client_id"], form["client_secret"]) != (ID, SECRET):
            return no("invalid_client", 401)
        if form["grant_type"] == "refresh_token":
            if form["refresh_token"] != self.refresh:
                return no("invalid_grant")
            return Answer(200, {"access_token": self._new_access(), "expires_in": 3599, "scope": SCOPE, "token_type": "Bearer"})
        asked = self.codes.pop(form["code"], None)
        proof = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode()
        if asked is None or asked["redirect_uri"] != form["redirect_uri"] or asked["code_challenge"] != proof:
            return no("invalid_grant")
        self.refresh = f"1//faux-jeton-durable-{next(self._ids)}"
        durable = {"refresh_token": self.refresh} if asked.get("access_type") == "offline" else {}
        return Answer(200, {"access_token": self._new_access(), "expires_in": 3599, "scope": asked["scope"], **durable})

    def _new_access(self) -> str:
        token = f"ya29.faux-{next(self._ids)}"
        self.access = {token}
        return token

    def _revoke(self, form: dict) -> Answer:
        if form["token"] == self.refresh:
            self.refresh, self.access = None, set()
        return Answer(200, {})

    def used(self) -> int:
        return self.used_elsewhere + sum(len(f["content"]) for f in self.files.values())

    def _add(self, meta: dict, content: bytes, *, when: datetime | None = None) -> dict:
        self.now += timedelta(seconds=1)
        ident = f"fichier-{next(self._ids)}"
        self.files[ident] = {"trashed": False, "appProperties": {}, **meta, "id": ident, "content": content,
                             "createdTime": (when or self.now).strftime("%Y-%m-%dT%H:%M:%S.000Z")}
        return self.files[ident]

    @staticmethod
    def _public(file: dict) -> dict:
        return {**{k: v for k, v in file.items() if k != "content"}, "size": str(len(file["content"])),
                "md5Checksum": hashlib.md5(file["content"]).hexdigest(),  # noqa: S324
                "webViewLink": f"https://drive.google.com/{file['id']}"}

    def _list(self, params: dict) -> Answer:
        kind = re.search(r"key='foulee' and value='(\w+)'", params["q"])[1]
        assert "trashed = false" in params["q"]
        found = [f for f in self.files.values() if f["appProperties"].get("foulee") == kind and not f["trashed"]]
        found.sort(key=lambda f: f["createdTime"], reverse=True)
        start, size = int(params.get("pageToken", 0)), 10
        more = {"nextPageToken": str(start + size)} if len(found) > start + size else {}
        return Answer(200, {"files": [self._public(f) for f in found[start:start + size]], **more})

    def _begin(self, meta: dict, headers: dict) -> Answer:
        if self.limit and self.used() + int(headers["X-Upload-Content-Length"]) > self.limit:
            return refusal(403, "storageQuotaExceeded")
        ident = f"envoi-{next(self._ids)}"
        self.sessions[ident] = {"meta": meta, "content": b"", "size": int(headers["X-Upload-Content-Length"])}
        return Answer(200, headers={"Location": f"https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&upload_id={ident}"})

    def _piece(self, ident: str, headers: dict, data: bytes) -> Answer:
        session = self.sessions[ident]
        asked = re.fullmatch(r"bytes (?:\*|(\d+)-(\d+))/(\d+)", headers["Content-Range"])
        assert int(asked[3]) == session["size"]
        if asked[1] is not None:
            assert int(asked[2]) - int(asked[1]) + 1 == len(data)
            if int(asked[1]) != len(session["content"]):
                return refusal(400, "badRequest")
            session["content"] += data
            assert len(session["content"]) == session["size"] or not len(data) % QUANTUM, "un morceau mal découpé"
        if len(session["content"]) < session["size"]:
            seen = {"Range": f"bytes=0-{len(session['content']) - 1}"} if session["content"] else {}
            return Answer(308, headers=seen)
        if "file" not in session:
            session["file"] = self._add(session["meta"], session["content"])
        return Answer(200, self._public(session["file"]))

    # -------------------------------------------------------------- de quoi regarder dans les tests
    def backups(self) -> list[dict]:
        return sorted((f for f in self.files.values() if f["appProperties"].get("foulee") == "sauvegarde"),
                      key=lambda f: f["createdTime"])
